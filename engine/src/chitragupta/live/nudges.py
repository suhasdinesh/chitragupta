"""Live nudges: compare what is being said with the project's ledger and memory.

Each final turn is matched against open ledger items by distinctive words (stopwords dropped, plurals folded);
the few candidates go to the local LLM in one call, which says whether the turn is specifically about one of them
and whether it contradicts it. Word overlap alone never reaches the screen.

- contradiction: a turn conflicts with an active decision/constraint (interrupts, rate-limited)
- recall: a turn is about an existing ledger item (shown quietly in the side list, once per item)
- unresolved: open questions/actions not yet discussed (side list, on a timer)
- suggestion: "anything I missed?" on demand
"""

import re
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Protocol, Sequence

from chitragupta.brief import relevance
from chitragupta.ledger import Entry

_WORD = re.compile(r"[a-z0-9]{3,}")
# A word in more than this share of ledger items (and at least 2) is project vocabulary, not a signal.
COMMON_SHARE = 0.12
STOPWORDS = frozenset("""
about above after again against also always among another anyone anything around away back because been before
being below between both bring came come comes coming could did does doing done down during each either else
even ever every everyone everything few first from gets getting give given goes going gone good great have having
here hers herself himself his how however into its itself just keep know known last later least less like likely
made make makes making many maybe might more most much must need needs never next nothing now off once one only
onto other others our ours ourselves out over own part per put quite rather really right said same say saying
says see seen should show since some something somewhere still such sure take taken tell than thank thanks that
the their theirs them themselves then there these they thing things think this those though through thus till
time together too took toward under until upon used using very via want wants was way ways well went were what
whatever when where whether which while who whole whom whose why will with within without would yeah yes yet you
your yours yourself okay fine sort kind lot lots able also basically actually already ask asked call called
told try trying started start starts and are but can for has had her him not all any too was way get got let
new use now our out may its say see two who how why yes etc
hai hain kya toh matlab nahi nahin karna karte kar raha rahe wala wali woh yeh aur bhi bas abhi ek koi kuch jo
""".split())


def _stem(word: str) -> str:
    for suffix, replacement in (("ies", "y"), ("ing", ""), ("es", ""), ("ed", ""), ("s", "")):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)] + replacement
    return word


def words(text: str) -> set[str]:
    """Content words, folded so "services" ~ "service" and "courses" ~ "course"."""
    return {_stem(w) for w in _WORD.findall(text.lower()) if w not in STOPWORDS}

CONTRADICTABLE = {"decision", "constraint"}
OPEN = {"active", "open", "parked"}


@dataclass(frozen=True)
class LiveTurn:
    speaker: str
    start_s: float
    text: str


@dataclass(frozen=True)
class Nudge:
    kind: str  # contradiction | recall | unresolved | suggestion
    text: str
    at_s: float
    entry_id: str | None = None
    where: str | None = None
    confidence: float | None = None
    interrupt: bool = False


@dataclass(frozen=True)
class NudgePolicy:
    min_interrupt_gap_s: float = 180.0
    min_confidence: float = 0.75
    candidate_min_score: int = 2       # shared distinctive words before an item goes to the judge
    max_candidates: int = 4
    min_related_confidence: float = 0.6
    unresolved_every_s: float = 900.0
    max_unresolved: int = 3
    context_turns: int = 8             # the window the judge sees and candidates are matched against
    context_s: float = 90.0
    min_judge_gap_s: float = 0.0       # the session already runs one judgement at a time on the latest window
    min_recall_gap_s: float = 45.0


def _ts(seconds: float) -> str:
    return f"{int(seconds // 60):02d}:{int(seconds % 60):02d}"


class Judge(Protocol):
    def assess(self, recent: str, candidates: Sequence[Entry]) -> dict | None:
        """{"related_id", "contradicts", "message", "confidence"} or None."""
    def suggest(self, transcript: str, open_items: Sequence[Entry]) -> list[str]: ...


@dataclass
class NudgeEngine:
    ledger: Sequence[Entry]
    judge: Judge
    title: str = ""
    attendees: Sequence[str] = ()
    policy: NudgePolicy = field(default_factory=NudgePolicy)

    def __post_init__(self):
        self._open = [e for e in self.ledger if e.status in OPEN]
        self._turns: list[LiveTurn] = []
        self._recent: deque[LiveTurn] = deque(maxlen=self.policy.context_turns)
        self._recalled: set[str] = set()
        self._alerted: set[str] = set()
        self._unresolved_shown: set[str] = set()
        self._last_interrupt_s = float("-inf")
        self._last_judge_s = float("-inf")
        self._last_recall_s = float("-inf")
        self._last_unresolved_s = 0.0
        vocab = {e.id: words(f"{e.statement} {e.owner or ''}") for e in self._open}
        df = Counter(w for ws in vocab.values() for w in ws)
        limit = max(2, COMMON_SHARE * len(vocab))
        self._distinctive = {eid: {w for w in ws if df[w] < limit} for eid, ws in vocab.items()}

    def score(self, entry: Entry, text: str) -> int:
        """Distinctive words an item shares with what was said (project-wide vocabulary ignored)."""
        return len(self._distinctive.get(entry.id, set()) & words(text))

    @property
    def transcript(self) -> str:
        return "\n".join(f"[{int(t.start_s // 60):02d}:{int(t.start_s % 60):02d}] {t.speaker}: {t.text}" for t in self._turns)

    def on_turn(self, turn: LiveTurn) -> list[Nudge]:
        self.add_turn(turn)
        return self.assess()

    def add_turn(self, turn: LiveTurn) -> None:
        self._turns.append(turn)
        self._recent.append(turn)

    def assess(self) -> list[Nudge]:
        """Judge the conversation as it stands (the window ending at the latest turn)."""
        if not self._recent:
            return []
        turn = max(self._recent, key=lambda t: t.start_s)
        window = self.window(turn.start_s)
        candidates = self.candidates(" ".join(t.text for t in window))
        if not candidates or turn.start_s - self._last_judge_s < self.policy.min_judge_gap_s:
            return []
        self._last_judge_s = turn.start_s
        recent = "\n".join(f"[{_ts(t.start_s)}] {t.speaker}: {t.text}" for t in window)
        if self.title:
            recent = f"Meeting: {self.title}\n{recent}"
        verdict = self.judge.assess(recent, candidates)
        entry = next((c for c in candidates if verdict and c.id == verdict.get("related_id")), None)
        if entry is None:
            return []
        confidence = float(verdict.get("confidence") or 0)
        if verdict.get("contradicts") and entry.type in CONTRADICTABLE:
            return self._contradiction(turn, entry, confidence, verdict.get("message") or "")
        return self._recall(turn, entry, confidence)

    def on_partial(self, turn: LiveTurn) -> list[Nudge]:
        """Words still being spoken. Nudges wait for the finished turn and the judge (word overlap is too noisy)."""
        return []

    def window(self, now_s: float) -> list[LiveTurn]:
        """The conversation the latest turn belongs to: recent turns within context_s (a lone "That could
        work." only makes sense with what came before it)."""
        return sorted((t for t in self._recent if now_s - t.start_s <= self.policy.context_s), key=lambda t: t.start_s)

    def candidates(self, text: str) -> list[Entry]:
        """Items that share enough distinctive words with `text`, best first. Already-recalled decisions and
        constraints stay eligible: they can still turn into a contradiction."""
        def eligible(e: Entry) -> bool:
            return e.id not in self._alerted and (e.id not in self._recalled or e.type in CONTRADICTABLE)

        scored = sorted(((self.score(e, text), e) for e in self._open if eligible(e)), key=lambda p: -p[0])
        return [e for s, e in scored if s >= self.policy.candidate_min_score][: self.policy.max_candidates]

    def _recall(self, turn: LiveTurn, entry: Entry, confidence: float) -> list[Nudge]:
        if entry.id in self._recalled:
            return []
        if confidence < self.policy.min_related_confidence or turn.start_s - self._last_recall_s < self.policy.min_recall_gap_s:
            return []
        self._recalled.add(entry.id)
        self._last_recall_s = turn.start_s
        due = f" (due {entry.due})" if entry.due else ""
        return [Nudge("recall", f"{entry.id} {entry.statement}{due}", turn.start_s, entry.id, entry.where, confidence)]

    def _contradiction(self, turn: LiveTurn, entry: Entry, confidence: float, message: str) -> list[Nudge]:
        if confidence < self.policy.min_confidence or turn.start_s - self._last_interrupt_s < self.policy.min_interrupt_gap_s:
            return self._recall(turn, entry, confidence)  # too soon/unsure to interrupt: show it quietly instead
        self._alerted.add(entry.id)
        self._last_interrupt_s = turn.start_s
        message = (message or entry.statement).strip()
        return [Nudge("contradiction", f"⚠ {entry.id}: {message}", turn.start_s, entry.id, entry.where, confidence, True)]

    def due_unresolved(self, now_s: float) -> list[Nudge]:
        if now_s - self._last_unresolved_s < self.policy.unresolved_every_s:
            return []
        self._last_unresolved_s = now_s
        spoken = " ".join(t.text for t in self._turns)
        pending = [
            e for e in self._open
            if e.type in {"question", "action"} and e.id not in self._unresolved_shown
            and self.score(e, spoken) < 2
        ]
        pending.sort(key=lambda e: (-relevance(e.statement, f"{self.title} {' '.join(self.attendees)}", self.attendees),
                                    e.type != "question", e.due or "9999"))
        chosen = pending[: self.policy.max_unresolved]
        self._unresolved_shown.update(e.id for e in chosen)
        return [Nudge("unresolved", f"Not discussed yet: {e.id} {e.statement}", now_s, e.id, e.where) for e in chosen]

    def suggest(self, now_s: float) -> list[Nudge]:
        open_items = [e for e in self._open if e.type in {"question", "action", "risk"}]
        return [Nudge("suggestion", text, now_s) for text in self.judge.suggest(self.transcript, open_items)]
