"""Post-meeting pipeline: recorded tracks → transcript.md (+ FLAC audio, meta updates, spend log)."""

import datetime as dt
import json
import logging
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Sequence

import numpy as np

from chitragupta.audio import SAMPLE_RATE, align_tracks, compress_to_flac, load_track, mix, write_flac
from chitragupta.budget import append_spend, estimate_cost_inr, month_spend
from chitragupta.meetings import Project, load_config, load_project, read_meta, update_meta
from chitragupta.routing import Route, choose_engine
from chitragupta.speakers import label_by_energy
from chitragupta.settings import user_names
from chitragupta.speaker_labels import label, recording_start_ms
from chitragupta.speakerlog import OUTPUT as SPEAKER_SIGNALS
from chitragupta.speakerlog import extract_for_meeting
from chitragupta.mutes import for_meeting as mute_spans
from chitragupta.mutes import silence
from chitragupta.stt import BatchTranscriber, LocalTranscriber, glossary_prompt
from chitragupta.transcript import Utterance, clean, drop_echoes, format_ts, merge, render_markdown, unclear_spans
from chitragupta.vad import Span, chunk_regions, pack_regions

log = logging.getLogger(__name__)

TRACK_SPEAKERS = {"me": "Me", "others": "Others"}


@dataclass(frozen=True)
class Engines:
    local: LocalTranscriber
    sarvam: BatchTranscriber | None  # the cloud transcriber for Critical meetings (Sarvam or Deepgram)
    vad: Callable[[np.ndarray], list[Span]]
    cloud_name: str = "sarvam"  # which one is configured, even when its key is missing


@dataclass(frozen=True)
class Result:
    utterances: tuple[Utterance, ...]
    unclear: list[Span]
    cost_inr: float


def _without_echoes(utterances: tuple[Utterance, ...]) -> tuple[tuple[Utterance, ...], int]:
    kept = drop_echoes(utterances)
    return kept, len(utterances) - len(kept)


def _transcribe_local(tracks: dict[str, np.ndarray], project: Project, in_person: bool, engines: Engines,
                      progress: Callable[[float, Sequence[Utterance]], None] | None = None) -> Result:
    """Each track on its own (speaker = track). The others' track goes first: it holds most of the meeting, so the
    partial transcript is useful early. `progress` gets the fraction done and the utterances so far."""
    prompt = glossary_prompt(project.vocabulary)
    order = sorted(tracks, key=lambda name: name != "others")
    regions = {name: engines.vad(tracks[name]) for name in order}
    packed = hasattr(engines.local, "transcribe_packed")  # ~28 s windows, sentence timestamps from word timings
    windows = {name: pack_regions(regions[name]) if packed else chunk_regions(regions[name]) for name in order}
    total = max(1, sum(len(w) for w in windows.values()))
    done_before = 0
    per_track, unclear = [], []
    for name in order:
        speaker = "Room" if in_person else TRACK_SPEAKERS.get(name, name.title())

        def report(index: int, _count: int, pieces, speaker=speaker, base=done_before) -> None:
            if progress:
                partial = clean(Utterance(start, end, speaker, text) for start, end, text in pieces)
                progress((base + index) / total, merge(*per_track, partial))

        if packed:
            pieces = engines.local.transcribe_packed(tracks[name], windows[name], prompt, on_window=report)
        else:
            pieces = engines.local.transcribe(tracks[name], windows[name], prompt)
        utterances = clean(Utterance(start, end, speaker, text) for start, end, text in pieces)
        per_track.append(utterances)
        unclear += unclear_spans(regions[name], utterances)
        done_before += len(windows[name])
    return Result(merge(*per_track), sorted(unclear), 0.0)


def _transcribe_sarvam(folder: Path, tracks: dict[str, np.ndarray], project: Project, route: Route, engines: Engines) -> Result:
    mixed = mix(list(tracks.values()))
    mix_path = write_flac(folder / "mix.flac", mixed)
    try:
        entries = engines.sarvam.transcribe_file(mix_path, project.vocabulary, _diarize(route, tracks))
    finally:
        mix_path.unlink(missing_ok=True)

    spans = [(start, end, speaker_id) for start, end, speaker_id, _ in entries]
    if "me" in tracks and "others" in tracks:
        labels = label_by_energy(spans, tracks["me"], tracks["others"])
    else:
        labels = [f"Speaker {speaker_id}" for _, _, speaker_id in spans]
    utterances = clean(
        Utterance(start, end, label, text) for (start, end, _, text), label in zip(entries, labels)
    )
    utterances = merge(utterances)
    duration = len(mixed) / SAMPLE_RATE
    return Result(utterances, unclear_spans(engines.vad(mixed), utterances),
                  _cloud_estimate(engines, duration, _diarize(route, tracks)))


def _diarize(route: Route, tracks: dict) -> bool:
    """Online calls have separate Me / Others tracks, which already say who spoke (and the browser probe names
    the others), so paying the cloud to diarize only helps single-track in-person recordings."""
    return route.diarize and not ("me" in tracks and "others" in tracks)


def _cloud_estimate(engines: Engines, duration_s: float, diarize: bool) -> float:
    estimate = getattr(engines.sarvam, "estimate_inr", None)
    return estimate(duration_s, diarize) if estimate else estimate_cost_inr(duration_s, diarize)


def _cloud_label(engines: Engines) -> str:
    return getattr(engines.sarvam, "name", None) or engines.cloud_name


PARTIAL = "transcript.partial.md"


def _progress_writer(folder: Path, meta: dict, project: str):
    """Stream local transcription to the app: progress (and an ETA) in meta.toml after every window, and the
    transcript so far in transcript.partial.md every few windows."""
    started = time.monotonic()
    calls = {"n": 0}

    def write(fraction: float, utterances: Sequence[Utterance]) -> None:
        calls["n"] += 1
        elapsed = time.monotonic() - started
        remaining = elapsed / fraction * (1 - fraction) if fraction > 0.02 else None
        update_meta(folder, progress=round(fraction, 3),
                    progress_eta_s=round(remaining) if remaining is not None else -1)
        if calls["n"] % 3 == 1 or fraction >= 1:
            title = meta.get("title") or folder.name
            (folder / PARTIAL).write_text(render_markdown(title, {"Project": project, "Status": "transcribing…"},
                                                          utterances, []), encoding="utf-8")

    return write


def _respect_mute(home: Path, folder: Path, meta: dict, tracks: dict, duration: float) -> tuple[dict, float]:
    """Your track goes silent (for transcription only) while the meeting page showed you muted."""
    if "me" not in tracks or not _config_flag(home, "respect_mute", True):
        return tracks, 0.0
    start_ms = recording_start_ms(folder, meta)
    if start_ms is None:
        return tracks, 0.0
    spans = mute_spans(home, folder, start_ms, start_ms + duration * 1000, meta.get("meet_code"))
    if not spans:
        return tracks, 0.0
    quiet, muted_s = silence(tracks["me"], spans, SAMPLE_RATE)
    update_meta(folder, muted_s=round(muted_s, 1))
    return {**tracks, "me": quiet}, muted_s


def _config_flag(home: Path, key: str, default: bool) -> bool:
    path = home / "config.toml"
    if not path.exists():
        return default
    import tomllib

    return bool(tomllib.loads(path.read_text(encoding="utf-8")).get(key, default))


def _attach_speaker_signals(home: Path, folder: Path, meta: dict) -> None:
    """Keep the browser's who-is-speaking log for this meeting, if the speaker probe was running. Never fails it."""
    try:
        count = extract_for_meeting(home, folder, meta)
        if count:
            log.info("%s: kept %d speaker signals from the browser", folder.name, count)
    except Exception:
        log.exception("%s: could not attach speaker signals", folder.name)


def _name_speakers(folder: Path, meta: dict, utterances: tuple[Utterance, ...],
                   names: Sequence[str]) -> tuple[tuple[Utterance, ...], dict[str, int]]:
    """Put names on "Others" lines from the browser's speaker signals, when there are any. Never fails the meeting."""
    probe = folder / SPEAKER_SIGNALS
    try:
        start_ms = recording_start_ms(folder, meta)
        if not probe.exists() or start_ms is None:
            return utterances, {}
        labelled, counts = label(utterances, json.loads(probe.read_text(encoding="utf-8"))["sessions"], start_ms, names)
        if counts:
            log.info("%s: named %s", folder.name, ", ".join(f"{name} ({n})" for name, n in counts.items()))
        return labelled, counts
    except Exception:
        log.exception("%s: could not name speakers", folder.name)
        return utterances, {}


def _has_audio(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def recover_tracks(folder: Path) -> dict[str, dict]:
    """Track list for a meeting whose app died before writing it: whatever track files exist."""
    return {
        name: {"file": f"{name}.caf", "start_offset_s": 0.0}
        for name in TRACK_SPEAKERS
        if (folder / f"{name}.caf").exists()
    }


def process_meeting(folder: Path, vault: Path, engines: Engines, today: dt.date | None = None) -> dict:
    """Transcribe one recorded meeting. Never raises: failures are recorded in meta.toml."""
    today = today or dt.date.today()
    meta = read_meta(folder)
    try:
        update_meta(folder, status="processing")
        project = load_project(folder.parent.parent)
        attendees = tuple(a for a in meta.get("attendees", []) if a and a not in project.glossary)
        project = replace(project, glossary=tuple(project.glossary) + attendees)  # names help STT spell them
        config = load_config(vault)

        track_meta = meta.get("tracks") or recover_tracks(folder)
        # A track whose capture died at the start (e.g. the mic went silent) leaves an empty file: transcribe the
        # rest of the meeting rather than failing it.
        usable = {name: track for name, track in track_meta.items() if _has_audio(folder / track["file"])}
        for name in track_meta.keys() - usable.keys():
            log.warning("%s: %s track is empty; skipping it", folder.name, name)
        tracks = align_tracks({
            name: (load_track(folder / track["file"]), float(track.get("start_offset_s", 0.0)))
            for name, track in usable.items()
        })
        if not tracks:
            raise ValueError("no track has audio")
        duration = len(next(iter(tracks.values()))) / SAMPLE_RATE
        tracks, muted_s = _respect_mute(vault, folder, meta, tracks, duration)

        spend_log = vault / "spend.jsonl"
        route = choose_engine(
            meta.get("mode", "quiet"),
            project.privacy,
            month_spend(spend_log, today),
            config.monthly_budget_inr,
            _cloud_estimate(engines, duration, diarize=not ("me" in tracks and "others" in tracks)),
        )
        cloud = _cloud_label(engines)
        if route.engine == "sarvam" and engines.sarvam is None:
            route = Route("local", False, f"no {cloud.capitalize()} API key configured")
        log.info("%s: %s (%s)", folder.name, cloud if route.engine == "sarvam" else route.engine, route.reason)

        in_person = meta.get("source") == "in-person"
        result = None
        if route.engine == "sarvam":
            try:
                result = _transcribe_sarvam(folder, tracks, project, route, engines)
            except Exception as error:  # e.g. out of credits: the meeting must still get a transcript
                log.warning("%s: %s failed (%s); falling back to local", folder.name, cloud, error)
                route = Route("local", False, f"{cloud.capitalize()} failed: {str(error)[:200]}")
        if result is None:
            result = _transcribe_local(tracks, project, in_person, engines, _progress_writer(folder, meta, project.name))

        header = {
            "Title": meta.get("title", ""),
            "Description": meta.get("description", ""),
            "Project": project.name,
            "Started": meta.get("started_at", ""),
            "Duration": format_ts(duration),
            "Mode": meta.get("mode", "quiet"),
            "Engine": cloud if route.engine == "sarvam" else route.engine,
        }
        if muted_s:
            log.info("%s: left out %.0f s of your mic while you were muted", folder.name, muted_s)
        utterances, echoes_removed = _without_echoes(result.utterances)
        _attach_speaker_signals(vault, folder, meta)
        utterances, named = _name_speakers(folder, meta, utterances, user_names(vault))
        header = {key: value for key, value in header.items() if value}
        markdown = render_markdown(meta.get("title") or folder.name, header, utterances, result.unclear)
        (folder / "transcript.md").write_text(markdown, encoding="utf-8")
        (folder / PARTIAL).unlink(missing_ok=True)

        if result.cost_inr:
            append_spend(spend_log, today, f"{project.name}/{folder.name}", result.cost_inr)

        compressed = {
            name: {**track, "file": compress_to_flac(folder / track["file"]).name}
            if name in usable and (folder / track["file"]).suffix != ".flac" else track
            for name, track in track_meta.items()
        }
        return update_meta(
            folder,
            status="transcribed",
            engine=cloud if route.engine == "sarvam" else route.engine,
            engine_reason=route.reason,
            cost_inr=result.cost_inr,
            transcript="transcript.md",
            unclear_count=len(result.unclear),
            echo_lines_removed=echoes_removed,
            named_lines=named,
            processed_at=dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            tracks=compressed,
        )
    except Exception as error:  # recorded, not swallowed: the meeting is marked failed with the reason
        log.exception("%s failed", folder.name)
        return update_meta(folder, status="failed", error=f"{type(error).__name__}: {error}")
