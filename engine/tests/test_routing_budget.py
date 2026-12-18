import datetime as dt
import json

import pytest

from chitragupta.budget import append_spend, estimate_cost_inr, month_spend
from chitragupta.routing import choose_engine


@pytest.mark.parametrize(
    ("seconds", "diarize", "expected"),
    [(3600, True, 45.0), (3600, False, 30.0), (4419.1, True, 55.24), (0, True, 0.0)],
)
def test_estimate_cost(seconds, diarize, expected):
    assert estimate_cost_inr(seconds, diarize) == pytest.approx(expected, abs=0.01)


def test_month_spend_sums_only_current_month(tmp_path):
    log = tmp_path / "spend.jsonl"
    append_spend(log, dt.date(2026, 9, 30), "a", 40.0)
    append_spend(log, dt.date(2026, 10, 1), "b", 55.24)
    append_spend(log, dt.date(2026, 10, 2), "c", 10.0)
    assert month_spend(log, dt.date(2026, 10, 15)) == pytest.approx(65.24)
    assert json.loads(log.read_text().splitlines()[1])["meeting"] == "b"


def test_month_spend_missing_log_is_zero(tmp_path):
    assert month_spend(tmp_path / "nope.jsonl", dt.date(2026, 10, 1)) == 0.0


def test_critical_cloud_ok_within_budget_uses_sarvam():
    route = choose_engine("critical", "cloud-ok", spent=100.0, budget=500.0, estimated=55.0)
    assert route.engine == "sarvam" and route.diarize


@pytest.mark.parametrize("mode", ["quiet", "assist"])
def test_non_critical_modes_are_local(mode):
    assert choose_engine(mode, "cloud-ok", 0.0, 500.0, 55.0).engine == "local"


def test_local_only_project_never_uses_sarvam():
    route = choose_engine("critical", "local-only", 0.0, 500.0, 55.0)
    assert route.engine == "local"
    assert "local-only" in route.reason


def test_over_budget_falls_back_to_local():
    route = choose_engine("critical", "cloud-ok", spent=480.0, budget=500.0, estimated=55.0)
    assert route.engine == "local"
    assert "budget" in route.reason
