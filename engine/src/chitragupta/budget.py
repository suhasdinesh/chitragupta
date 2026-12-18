"""Sarvam cost estimates and the monthly spend log (vault/spend.jsonl)."""

import datetime as dt
import json
from pathlib import Path

# Sarvam batch STT, INR per audio hour (published pricing, Oct 2026).
RATE_INR_PER_HOUR = 30.0
RATE_INR_PER_HOUR_DIARIZED = 45.0


def estimate_cost_inr(duration_s: float, diarize: bool) -> float:
    rate = RATE_INR_PER_HOUR_DIARIZED if diarize else RATE_INR_PER_HOUR
    return round(duration_s / 3600 * rate, 2)


def append_spend(log: Path, day: dt.date, meeting: str, cost_inr: float) -> None:
    record = {"date": day.isoformat(), "meeting": meeting, "cost_inr": round(cost_inr, 2)}
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def month_spend(log: Path, today: dt.date) -> float:
    if not log.exists():
        return 0.0
    month = today.strftime("%Y-%m")
    total = 0.0
    for line in log.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if record["date"].startswith(month):
            total += float(record["cost_inr"])
    return total
