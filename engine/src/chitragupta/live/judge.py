"""Local LLM judge for live nudges (Qwen3.5-4B, 4-bit, via MLX, thinking off). Runs fully on the Mac.

Chosen on experiments/nudges/judge_cases.json (32 cases from the Acme ledger): Qwen3.5-4B caught 9/10
contradictions vs 8/10 for Qwen3-4B-2507; Qwen3.5-2B caught 1/10. ~5-9 s per call on an M1, so the fixed
system prompt is prefilled once and its KV cache reused for every call.
"""

import copy
import json
import re
from typing import Sequence

from chitragupta.ledger import Entry

DEFAULT_MODEL = "mlx-community/Qwen3.5-4B-MLX-4bit"

ASSESS_SYSTEM = """You follow a live meeting for the user and compare it with the project's ledger (earlier
decisions, constraints, actions, questions, risks, ideas). You get the last minute or so of conversation (latest
statement last) and a few ledger items that share words with it.
Answer with one JSON object only:
{"related_id": "<id or empty>", "contradicts": true|false, "message": "<max 18 words>", "confidence": 0.0-1.0}
- related_id: the ONE item the conversation right now is specifically about (same concrete subject: the same
  deadline, owner, service, rule, program or open question). Sharing generic words is not enough; when unsure,
  leave it empty.
- contradicts: true ONLY if the conversation clearly proposes or decides something different from that item
  (a different deadline, owner, placement, scope or rule). Describing the current state, discussing, repeating,
  explaining, agreeing with, or asking about it is NOT a contradiction.
- message: for a contradiction, remind the user what was decided, e.g. "Discovery was capped at one month
  (Priya, 3 Mar)."; otherwise empty.
- confidence: how sure you are about related_id (and contradicts, if true).
The conversation may be Hindi-English code-mixed (Devanagari or Roman) and contain transcription errors."""

def suggest_system(user_names: Sequence[str] = ()) -> str:
    """The user appears as "Me" in transcripts; their names (config user_names) help with mentions by others."""
    called = f" (also called {', '.join(user_names)})" if user_names else ""
    return (f'You help the user, shown as "Me" in the transcript{called}, during a live meeting.\n'
            "Given the conversation so far and the project's open items, suggest up to 3 short questions or points "
            "the user should raise now that have NOT been covered yet.\n"
            'Cite ledger ids like Q-003 when relevant. Output only bullet lines starting with "- ", each under 20 words.')

_JSON = re.compile(r"\{.*?\}", re.DOTALL)


def parse_verdict(text: str) -> dict | None:
    """The first JSON object in the model's reply, or None if it names no related item."""
    for match in _JSON.finditer(text):
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            continue
        related = str(data.get("related_id") or "").strip()
        if not related:
            return None
        try:
            confidence = float(data.get("confidence") or 0)
        except (TypeError, ValueError):
            confidence = 0.0
        return {"related_id": related, "contradicts": bool(data.get("contradicts")),
                "message": str(data.get("message") or "").strip(), "confidence": confidence}
    return None


_ID = re.compile(r"\b[DACQRI]-\d{3}\b")


def parse_bullets(text: str, limit: int = 3, known_ids: set[str] | None = None) -> list[str]:
    """Bullet lines without wrapping quotes; ids the model invented (not in known_ids) are removed."""
    bullets = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith(("- ", "* ")):
            continue
        bullet = re.sub(r'["“”]', "", stripped[2:]).strip()
        bullet = re.sub(r"\((?:cites?|see)\s+([^)]*)\)", r"(\1)", bullet, flags=re.IGNORECASE)
        if known_ids is not None:
            bullet = _ID.sub(lambda m: m.group(0) if m.group(0) in known_ids else "", bullet)
            bullet = re.sub(r"^[\s:,(\-–]+|\(\s*\)", "", bullet).strip()
        if bullet:
            bullets.append(bullet)
    return bullets[:limit]


def assess_prompt(recent: str, candidates: Sequence[Entry]) -> str:
    items = "\n".join(f"{c.id} ({c.type}, {c.status}, {c.meeting}): {c.statement}" for c in candidates)
    return f"Ledger items:\n{items}\n\nConversation (latest statement last):\n{recent}\n\nJSON:"


def suggest_prompt(transcript: str, open_items: Sequence[Entry], max_chars: int = 6000) -> str:
    items = "\n".join(f"{e.id} ({e.type}): {e.statement}" for e in open_items[:25])
    return f"Open items:\n{items}\n\nConversation so far:\n{transcript[-max_chars:]}\n\nSuggestions:"


class LocalJudge:
    """Loads the model once; every call is greedy (temperature 0) and short."""

    def __init__(self, model: str = DEFAULT_MODEL, user_names: Sequence[str] = ()):
        from mlx_lm import load  # heavy import, only when live mode starts

        self.model, self.tokenizer = load(model)
        self._suggest_system = suggest_system(user_names)
        self._prefixes: dict[str, tuple[str, object]] = {}  # system prompt -> (prefix text, prefilled KV cache)

    def _template(self, system: str, user: str) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        # enable_thinking=False: Qwen3.5 would otherwise reason at length first (ignored by templates without it)
        return self.tokenizer.apply_chat_template(messages, add_generation_prompt=True, tokenize=False,
                                                  enable_thinking=False)

    def _prefix(self, system: str) -> tuple[str, object]:
        """The chat template up to the user's text, prefilled once per system prompt."""
        if system not in self._prefixes:
            from mlx_lm import generate
            from mlx_lm.models.cache import make_prompt_cache

            marker = "\x00USER\x00"
            text = self._template(system, marker)
            prefix = text[: text.index(marker)]
            cache = make_prompt_cache(self.model)
            generate(self.model, self.tokenizer, prompt=self.tokenizer.encode(prefix), max_tokens=1, prompt_cache=cache)
            self._prefixes[system] = (prefix, cache)
        return self._prefixes[system]

    def _chat(self, system: str, user: str, max_tokens: int) -> str:
        from mlx_lm import generate
        from mlx_lm.sample_utils import make_sampler

        prefix, cached = self._prefix(system)
        rest = self._template(system, user)[len(prefix):]
        cache = copy.deepcopy(cached)  # each call extends its own copy; the prefilled prefix stays clean
        tokens = self.tokenizer.encode(rest, add_special_tokens=False)
        return generate(self.model, self.tokenizer, prompt=tokens, max_tokens=max_tokens,
                        sampler=make_sampler(temp=0.0), prompt_cache=cache)

    def assess(self, recent: str, candidates: Sequence[Entry]) -> dict | None:
        return parse_verdict(self._chat(ASSESS_SYSTEM, assess_prompt(recent, candidates), 100))

    def suggest(self, transcript: str, open_items: Sequence[Entry]) -> list[str]:
        reply = self._chat(self._suggest_system, suggest_prompt(transcript, open_items), 160)
        return parse_bullets(reply, known_ids={e.id for e in open_items})
