"""Private probability practice is opt-in, append-only and cannot reveal unreviewed quotes."""

from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import pytest

from stock import api, base, calibration, quotes, reports, research
from stock.__main__ import execute

CUT = "2025-09-16"
DUE = "2025-09-19"


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    parent = base.ROOT / ".cache" / "tests"
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=parent) as root:
        monkeypatch.setenv("STOCK_DATA_DIR", root)
        monkeypatch.setenv("STOCK_OFFLINE", "1")
        research.prepare()
        yield Path(root)


def decide(p=70, day=CUT, due=DUE, period="day"):
    return research.decide({"asof": day, "period": period}, "私人预期", "私密理由", "私人反例", due, p)[
        "id"
    ]


@pytest.mark.parametrize("p", [False, True, 0, 5, 100, 91, 73, "78%", 70.25, float("nan"), [70], {}])
def test_invalid(p):
    with pytest.raises(ValueError, match="上涨概率"):
        decide(p)
    assert research.notes() == []


def test_no_implicit_reveal_or_forward_lookup(monkeypatch):
    uid = decide("70")
    before = calibration.summarize()
    assert before["reviewed"] == 0 and before["practice"]["bins"] == []
    assert before["practice"]["pending"] == 1 and before["practice"]["brier"] is None
    assert "1.106" not in base.dumps(before)
    preview = research.review(uid, DUE)
    assert (preview["initial"], preview["close"], preview["above"], preview["brier"]) == (
        1.118,
        1.106,
        False,
        0.49,
    )
    assert calibration.summarize() == before
    research.opinion(uid, "研究助手", "不能影响分数")
    assert calibration.summarize() == before
    research.review(uid, DUE, "主动保存复查")
    research.prepare()
    monkeypatch.setattr(quotes, "load", lambda *a, **kw: pytest.fail("No quote lookup allowed"))
    data = calibration.summarize()
    g = data["practice"]
    assert data["registered"] == data["reviewed"] == g["reviewed"] == 1
    assert g["observed_pct"] == 0 and g["predicted_pct"] == 70 and g["brier"] == 0.49
    assert g["bins"][0]["probability"] == 70
    assert uid not in base.dumps(data) and "私人" not in base.dumps(data)
    client = api.build_app().test_client()
    assert client.post("/api/calibration", json={}, headers={"X-Stock": "local"}).json == data
    assert execute({"command": "calibration"}) == data
    by_symbol = calibration.summarize(base.SAMPLE)
    assert by_symbol["symbol"] == base.SAMPLE and by_symbol["practice"] == g
    with pytest.raises(ValueError):
        calibration.summarize("not-a-symbol")


def test_duplicate_judgments_cannot_cherry_pick_later_forecast():
    decide(None)
    decide("")
    first = decide(90)
    last = decide(10)
    research.review(last, DUE, "第二条复查")
    x = calibration.summarize()
    assert (x["unscored"], x["duplicates"], x["reviewed"], x["registered"]) == (2, 1, 0, 1)
    research.review(first, DUE, "第一条复查")
    v = calibration.summarize()
    assert v["practice"]["brier"] == 0.81
    research.review(first, "2025-09-25", "再复查")
    assert v == calibration.summarize()
    assert len(research.notes("review")) == 3
    assert research.note(first)["up_probability"] == 90
    assert len(research.notes("decision")) == 4


def test_true_time_and_replay_separated_by_local_date(monkeypatch):
    # A historical clock is used to validate the boundary. Never backdate production notes.
    monkeypatch.setattr(research, "now", lambda: DUE + "T00:00:00+08:00")
    practiced = decide(80)
    monkeypatch.setattr(research, "now", lambda: "2025-09-18T23:59:59+08:00")
    prior = decide(50, day="2025-09-15")
    pending = decide(20, due="2099-01-01")
    for uid in [prior, practiced]:
        research.review(uid, DUE, "复查")
    x = calibration.summarize()
    assert x["practice"]["brier"] == 0.64 and x["prior"]["brier"] == 0.25
    assert x["prior"]["registered"] == 2 and x["prior"]["reviewed"] == 1
    assert x["prior"]["pending"] == 1 and x["prior"]["due"] == 0
    assert research.note(pending)["up_probability"] == 20


def test_week_and_day_are_distinct_and_same_observed_bar_counts_once():
    decide(80, day="2025-09-12")
    decide(70, day="2025-09-13")
    decide(50, day="2025-09-12", period="week")
    s = calibration.summarize()
    assert (s["registered"], s["duplicates"]) == (2, 1)


def test_prompt_and_answer_never_in_market_export():
    uid = decide(70)
    research.review(uid, DUE, "个人心得")
    bundle = reports.saved(uid)
    directory = reports.location() / Path(bundle["path"]).name
    with ZipFile(directory / "research.zip") as archive:
        for file in archive.namelist():
            raw = archive.read(file).decode("utf-8")
            assert not any(x in raw for x in ("私人", "私密", "个人心得", "up_probability", "brier"))


def test_flat_does_not_count_as_positive_and_weight_is_by_observation():
    assert not calibration.score(70, 1, 1)["above"]
    assert calibration.score(70, 1, 1)["brier"] == 0.49
    assert calibration.score(70, 1, 1.1)["brier"] == 0.09
    raw = [(70, True), (70, False), (10, False)]
    x = calibration._stats(raw)
    assert (x["reviewed"], x["predicted_pct"], x["observed_pct"]) == (3, 50, 33.33)
    assert x["brier"] == round((0.09 + 0.49 + 0.01) / 3, 6)


def test_migration_keeps_unscored_decisions():
    uid = decide(None)
    with base.db(True) as conn:
        conn.execute("DROP TABLE forecasts")
    research.prepare()
    assert calibration.summarize()["unscored"] == 1
    assert "up_probability" not in research.note(uid)
    assert "brier" not in research.review(uid, DUE, "没有输入概率")
