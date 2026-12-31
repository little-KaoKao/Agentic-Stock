"""The application boundary: isolated databases, deterministic cutoffs and portable exports."""

from __future__ import annotations

import hashlib
import json
import socket
import tempfile
from pathlib import Path
from zipfile import ZipFile

import pytest

from stock import api, base, lessons, network, quotes, reports, research, technical

ROOT = base.ROOT
CASE = base.SAMPLE
HEADERS = {"X-Stock": "local"}
CUTOFF = "2025-09-16"
RAW = (ROOT / "templates" / "ohlc.csv").read_text(encoding="utf-8-sig")
NAV = (ROOT / "templates" / "nav.csv").read_text(encoding="utf-8-sig")


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    cache = ROOT / ".cache" / "tests"
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as folder:
        monkeypatch.setenv("STOCK_DATA_DIR", folder)
        monkeypatch.setenv("STOCK_OFFLINE", "1")
        research.prepare()
        yield Path(folder)


@pytest.fixture
def client():
    return api.build_app().test_client()


def post(client, endpoint, body=None, **headers):
    return client.post("/api/" + endpoint, json=body or {}, headers={**HEADERS, **headers})


def upload(text):
    preview = quotes.csv_import(text)
    assert preview["valid"] and not preview["committed"]
    return quotes.csv_import(text, preview["token"])


def test_local_only_http_and_origin(client):
    assert client.get("/health").json["offline"]
    assert client.get("/health", headers={"Host": "fake.example"}).status_code == 403
    assert client.get("/health", environ_overrides={"REMOTE_ADDR": "10.2.1.5"}).status_code == 403
    assert post(client, "home", Origin="https://remote.example").status_code == 403
    assert post(client, "home", **{"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post("/api/home", json={}).status_code == 403
    assert client.post("/api/home", headers=HEADERS, data="{}").status_code == 403
    assert post(client, "home", Origin="http://localhost").status_code == 200
    assert post(client, "home").headers["Cache-Control"] == "no-store"
    assert "script-src 'self'" in client.get("/").headers["Content-Security-Policy"]
    assert "Access-Control-Allow-Origin" not in post(client, "home").headers


@pytest.mark.parametrize(
    "url",
    [
        "/data/research.sqlite3",
        "/个人文件背景/链接资料/听课.html",
        "/assets/../stock/base.py",
        "/assets/index.html.bak",
        "/templates/../private.csv",
        "/assets/%2E%2E/data/etf/shares.sqlite3",
        "/audio/12345",
        "/reports/xxxx/data.json",
        "/figures/not-a-note",
    ],
)
def test_no_filesystem_server(client, url):
    response = client.get(url)
    assert response.status_code in (400, 404) and "SQLite format" not in response.text
    assert str(ROOT) not in response.text
    response.close()


def test_offline_does_not_enter_network_stack(monkeypatch, client):
    def blocked(*args, **kwargs):
        pytest.fail("Offline operation touched the network stack")

    for name in ("getaddrinfo", "create_connection", "socket"):
        monkeypatch.setattr(socket, name, blocked)
    with pytest.raises(ValueError, match="离线"):
        quotes.refresh("SZ.ETF.159770")
    assert post(client, "refresh", {"task": "etf"}).status_code == 400
    assert post(client, "chart", {"asof": CUTOFF}).json["actual"] == CUTOFF
    assert post(client, "strategy", {"end": CUTOFF}).json["end"] == CUTOFF
    assert post(client, "etf-status").json["offline"] is True
    assert post(client, "examples", {"asof": CUTOFF}).json["visible"] > 350
    assert lessons.search("固定市值")["matches"] > 0


@pytest.mark.parametrize(
    "proxy",
    [
        "https://127.0.0.1:8000",
        "http://8.8.8.8:1",
        "http://localhost.evil:5",
        "http://user:secret@127.0.0.1:2",
        "socks5://localhost:1080",
    ],
)
def test_never_use_disallowed_or_authenticated_proxy(proxy, monkeypatch):
    monkeypatch.delenv("STOCK_OFFLINE")
    monkeypatch.setenv("STOCK_PROXY", proxy)
    with pytest.raises(network.OfflineError) as e:
        network.proxy_address()
    assert "secret" not in str(e.value)


def test_failed_proxy_no_fallback(monkeypatch):
    monkeypatch.delenv("STOCK_OFFLINE")
    monkeypatch.setenv("STOCK_PROXY", "http://localhost:1")
    monkeypatch.setenv("NO_PROXY", "*")
    calls = []

    def refuse(addr, *a, **kw):
        calls.append(addr)
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "create_connection", refuse)
    with pytest.raises(network.OfflineError, match="未直连"):
        network.fetch("https://www.csindex.com.cn/")
    assert calls == [("127.0.0.1", 1)]
    with pytest.raises(ValueError):
        network.fetch("https://www.csindex.com.cn.example/")
    assert len(calls) == 1


def test_import_revision_and_idempotency(client):
    preview = post(client, "import", {"text": RAW}).json
    assert preview["added"] == 3 and len(quotes.symbols()) == 1
    assert (
        post(
            client, "import", {"text": RAW.replace(",raw,", ",qfq,"), "token": preview["token"]}
        ).status_code
        == 400
    )
    r = post(client, "import", {"text": RAW, "token": preview["token"]}).json
    symbol = r["symbol"]
    assert quotes.load(symbol)[1][-1]["close"] == 1.01
    assert post(client, "import", {"text": RAW, "token": preview["token"]}).status_code == 400
    assert upload(RAW)["revision"] == r["revision"]
    new = upload(RAW.replace("1.010,13000", "1.017,13000"))
    assert new["revised"] == 1 and new["count"] == 3 and new["revision"] != r["revision"]
    assert quotes.load(symbol)[1][-1]["close"] == 1.017
    assert quotes.load(symbol, r["revision"])[1][-1]["close"] == 1.01
    with pytest.raises(ValueError):
        quotes.load(CASE, r["revision"])
    assert len(quotes.symbols("虚拟价格")) == 1


@pytest.mark.parametrize(
    "invalid,line",
    [
        (RAW.replace("1.060", "NaN"), 3),
        (RAW.replace("0.990", "2.900"), 4),
        (RAW.replace("1.000", "0"), 2),
        (RAW.replace("13000", "-5"), 4),
        (RAW.replace("2025-01-06", "2025-01-03"), 4),
        (NAV.replace(",A,", ",,"), 2),
        (NAV.replace("990001", "1"), 2),
        (NAV.replace("1.0300", "1e500"), 3),
        (NAV.replace("2025-01-08", "2024-01-01"), 5),
        ('"not-closed', 1),
    ],
)
def test_invalid_upload_is_atomic(invalid, line):
    r = upload(RAW)
    prev = quotes.load(r["symbol"])
    x = quotes.csv_import(invalid)
    assert not x["valid"] and not x["committed"] and x["errors"][0]["line"] == line
    assert quotes.load(r["symbol"]) == prev


def test_late_unit_value_no_synthetic_ohlc():
    uid = upload(NAV)["symbol"]
    r = research.chart(uid)
    assert r["asof"] == "2025-01-08" and r["actual"] == "2025-01-07"
    assert r["kind"] == "nav" and r["price_label"] == "净值"
    assert all(b["low"] is b["high"] is b["open"] is None for b in r["bars"])
    assert len(research.chart(uid, "2025-01-07")["bars"]) == 3
    assert quotes.symbols("990001")[0]["last_available"] == r["asof"]
    assert research.experiment(uid, end=r["asof"])["days"] == 4


def test_weekend_records_dont_repaint_frozen_week():
    series = [
        {"date": s, "close": n}
        for s, n in zip(("2025-09-19", "2025-09-20", "2025-09-22", "2025-09-26"), (1, 2, 3, 4))
    ]
    prior = technical.analyze(series, "2025-09-19", "week")
    following = technical.analyze(series, "2025-09-20", "week", freeze="2025-09-19")
    assert prior["bars"] == following["bars"]
    assert technical.analyze(series, "2025-09-26", "week")["bars"][1]["sessions"] == 3
    assert research._clock(series, "2025-09-19", "week", 1) == "2025-09-26"


def test_rewrite_all_future_prices_cannot_affect_past():
    m, bars, _ = quotes.load()
    a = research.chart(asof=CUTOFF, freeze=CUTOFF)
    x = research.experiment(end=CUTOFF)
    for b in bars:
        if b["date"] > CUTOFF:
            for f in ("open", "high", "low", "close", "volume"):
                b[f] *= 50
    quotes.save(m, bars)
    b = research.chart(asof=CUTOFF, freeze=CUTOFF)
    y = research.experiment(end=CUTOFF)
    assert research.render(a) == research.render(b)
    for before, after in ((a, b), (x, y)):
        assert before.pop("revision") != after.pop("revision")
        assert before == after


def test_daily_weekly_steps_and_back():
    r = research.chart(asof=CUTOFF, freeze=CUTOFF, step=3)
    assert r["actual"] == "2025-09-19"
    assert r["lines"]["support"]["invalid"]["date"] == "2025-09-19"
    back = research.chart(asof=r["asof"], freeze=CUTOFF, step=-1)
    assert "2025-09-19" not in base.dumps(back)
    assert not back["lines"]["support"]["invalid"]
    assert research.chart(asof=CUTOFF, period="week")["actual"] == "2025-09-12"
    assert research.chart(asof=CUTOFF, period="week", step=1)["actual"] == "2025-09-19"
    assert research.chart(asof=CUTOFF, freeze="2025-09-25")["freeze"] == CUTOFF


def test_persistent_decision_and_separate_agent_opinion(client):
    req = {"asof": CUTOFF, "view": {"side": "resistance"}}
    s = research.decide(req, "检验", "已看两个点", "收盘越线", "2025-09-19")
    stored = research.note(s["id"])
    assert s["id"] and stored["figure"] and stored["counter"] == "收盘越线"
    assert stored["result"]["view"]["side"] == "resistance"
    assert "未画入主图" in stored["figure"]
    assert "2025-09-19" not in stored["figure"]
    with pytest.raises(ValueError):
        research.review(s["id"], "2025-09-18")
    research.prepare()
    observed = research.review(s["id"], "2025-10-01", "核对量价")
    assert observed["close"] == 1.106 and observed["actual"] == "2025-09-19"
    note = research.opinion(s["id"], "独立复核", "只做追加")
    assert note["parent"] == s["id"] and len(research.notes()) == 3
    assert research.note(s["id"]) == stored
    assert post(client, "note", {"uid": s["id"]}).json.get("figure") is None
    assert post(client, "opinion", {"uid": s["id"]}).status_code == 404
    assert research.notes("decision")[0]["reviewed"]


def test_review_prevents_splicing_when_quote_revised():
    r = upload(RAW)
    uid = research.decide(
        {"symbol": r["symbol"], "asof": "2025-01-06"}, "原判断", "条件", "反证", "2025-01-07"
    )["id"]
    revised = (
        RAW.replace("1.010,13000", "1.025,13000")
        + RAW.splitlines()[-1].replace("2025-01-06", "2025-01-07")
        + "\n"
    )
    upload(revised)
    with pytest.raises(ValueError, match="修订"):
        research.review(uid, "2025-01-08")


def test_review_multiple_delayed_values_same_day():
    csv = NAV.replace("1.0300,,nav,2025-01-06", "1.0300,,nav,2025-01-07")
    symbol = upload(csv)["symbol"]
    uid = research.decide(
        {"symbol": symbol, "asof": "2025-01-03"}, "测试", "净值", "后续", "2025-01-04"
    )["id"]
    r = research.review(uid, "2025-01-08")
    assert r["actual"] == "2025-01-06" and r["close"] == 0.98
    assert "0.99" not in r["observation"]


def test_render_untrusted_text_as_text_and_no_private_files():
    untrusted = RAW.replace("虚拟价格样例", "<script>alert(3)</script>")
    sym = upload(untrusted)["symbol"]
    result = research.chart(sym)
    research.decide({"symbol": sym}, "测试", "SECRET_USER_TEXT", "不可包含", "2025-01-07")
    report = reports.export("chart", result)
    with ZipFile(reports.find(report["id"], "research.zip")) as z:
        manifest = json.loads(z.read("manifest.json"))
        for f, h in manifest["sha256"].items():
            b = z.read(f)
            assert hashlib.sha256(b).hexdigest() == h and b"SECRET_USER_TEXT" not in b
        for f in ("chart.svg", "index.html"):
            assert b"<script>" not in z.read(f)
    with pytest.raises(ValueError):
        reports.find(report["id"], "../data.json")
    assert reports.listing()[0]["id"] == report["id"]


def test_job_status_belongs_to_the_requested_generation(monkeypatch):
    monkeypatch.delenv("STOCK_OFFLINE")
    monkeypatch.setattr(quotes, "refresh", lambda symbol: {"id": symbol})
    jobs = api.Jobs()
    ids = []
    for symbol in ("first", "second"):
        ids.append(jobs.launch("quote", {"symbol": symbol})["id"])
        jobs.thread.join(timeout=2)
    assert jobs.status(ids[0])["result"] == {"id": "first"}
    assert jobs.status(ids[1])["result"] == {"id": "second"}
    with pytest.raises(ValueError):
        jobs.status("missing")


def test_catalog_audio_and_range(client):
    data = post(client, "lesson", {"q": "固定市值"}).json
    assert data["matches"] > 0 and data["total"] == 38
    x = client.get("/audio/" + str(data["active"]["id"]), headers={"Range": "bytes=0-127"})
    assert x.status_code == 206 and x.mimetype == "audio/mp4" and len(x.data) == 128
    assert b"ftyp" in x.data
    x.close()
    assert all(lessons.audio_path(i).is_file() for i in range(data["total"]))


def test_frozen_tplusone_uses_publication_clock():
    uid = upload(NAV)["symbol"]
    frozen = "2025-01-03"
    first = research.chart(uid, frozen, freeze=frozen)
    assert first["actual"] == "2025-01-02"
    cursor = frozen
    for when, expected in [
        ("2025-01-06", "2025-01-03"),
        ("2025-01-07", "2025-01-06"),
        ("2025-01-08", "2025-01-07"),
    ]:
        r = research.chart(uid, cursor, freeze=frozen, step=1)
        assert (r["asof"], r["actual"]) == (when, expected)
        assert r["bars"][:1] == first["bars"]
        cursor = when
    assert len(r["bars"]) == 4


def test_ignored_late_insert_does_not_create_blank_step():
    rows = [{"date": f"2025-01-0{d}", "close": d} for d in (1, 2, 3, 5)]
    rows[1]["available_date"] = "2025-01-04"
    assert research._clock(rows, "2025-01-03", "day", 1, "2025-01-03") == "2025-01-05"
    assert research._clock(rows, "2025-01-03", "day", 1, None) == "2025-01-04"


def test_unfinished_week_does_not_lose_tplusone_nav():
    rows = [
        {"date": d, "available_date": known, "close": price}
        for d, known, price in [
            ("2025-09-11", "2025-09-12", 1.0),
            ("2025-09-12", "2025-09-15", 1.1),
            ("2025-09-16", "2025-09-17", 1.2),
            ("2025-09-17", "2025-09-18", 1.3),
        ]
    ]
    # Already frozen on Friday, so we cannot insert Friday's late NAV retrospectively.
    early = technical.analyze(rows, "2025-09-12", "week")
    r = technical.analyze(rows, "2025-09-19", "week", freeze="2025-09-12")
    assert r["bars"][:1] == early["bars"]
    assert research._clock(rows, "2025-09-12", "week", 1, "2025-09-12") == "2025-09-19"
    mid = technical.analyze(rows, "2025-09-19", "week", freeze="2025-09-16")
    assert [b["sessions"] for b in mid["bars"]] == [2, 2]


@pytest.mark.parametrize("kind", ["line", "zone"])
def test_later_drawing_on_old_anchors_is_not_visible_on_rewind(kind):
    markers = [
        {
            "type": kind,
            "created_asof": "2025-09-19",
            "points": [{"date": "2025-09-04", "price": 0.98}, {"date": "2025-09-11", "price": 1.044}],
        }
    ]
    latest = research.chart(asof="2025-09-19", drawings=markers)
    assert latest["drawings"] == markers
    earlier = research.chart(asof=CUTOFF, drawings=markers)
    assert earlier == research.chart(asof=CUTOFF)
    assert technical.svg(earlier, drawings=markers) == technical.svg(earlier)
    assert "2025-09-19" not in base.dumps(earlier)
    exported = reports.export("chart", earlier)
    assert "2025-09-19" not in reports.find(exported["id"], "data.json").read_text(encoding="utf8")
    with pytest.raises(ValueError, match="晚于作画"):
        research.chart(asof=CUTOFF, drawings=[{**markers[0], "created_asof": "2025-09-10"}])


def test_original_draft_is_separate_from_temporary_replay(client):
    original = {
        "symbol": CASE,
        "asof": "2025-09-18",
        "period": "week",
        "other": [{"type": "line"}],
        "drawings": [{"type": "zone"}],
    }
    temp = {"symbol": CASE, "asof": CUTOFF, "period": "day", "drawings": [], "returnTo": original}
    assert post(client, "draft", {"value": temp}).status_code == 200
    assert post(client, "home").json["draft"] == temp
    assert post(client, "resume-chart", {"symbol": CASE}).json["value"] == original
    assert (
        post(client, "draft", {"value": {**temp, "returnTo": {"symbol": "SH.ETF.510300"}}}).status_code
        == 400
    )
    assert post(client, "resume-chart", {"symbol": CASE}).json["value"] == original


def test_post_freeze_tplusone_week_cannot_repaint_or_change_review():
    lines = [
        ("2025-09-11", "2025-09-12", 1.52),
        ("2025-09-12", "2025-09-15", 1.53),
        ("2025-09-18", "2025-09-19", 1.57),
        ("2025-09-19", "2025-09-22", 1.58),
        ("2025-09-25", "2025-09-26", 1.62),
        ("2025-09-26", "2025-09-29", 1.63),
    ]
    sym = upload(
        NAV.splitlines()[0]
        + "\n"
        + "".join(f"OF,FUND,990011,C,周线样例,{d},,,,{v},,nav,{k},1\n" for d, k, v in lines)
    )["symbol"]
    req = {
        "symbol": sym,
        "asof": "2025-09-19",
        "period": "week",
        "freeze": "2025-09-12",
        "drawings": [
            {
                "type": "line",
                "created_asof": "2025-09-19",
                "points": [{"date": "2025-09-11", "price": 1.52}, {"date": "2025-09-18", "price": 1.57}],
            }
        ],
    }
    before = research.chart(**req)
    after = research.chart(**req, step=1)
    assert after["asof"] == "2025-09-26" and after["bars"][:-1] == before["bars"]
    assert after["drawings"] == before["drawings"] == req["drawings"]
    uid = research.decide(req, "试验", "低点", "复查", "2025-09-25")["id"]
    a = research.review(uid, "2025-09-26")
    b = research.review(uid, "2025-09-29")
    assert a == b and b["actual"] == "2025-09-25" and b["close"] == 1.62
    assert research.chart(sym, "2025-09-29", "week")["actual"] == "2025-09-26"


def test_delayed_insert_after_freeze_only_available_after_unfreezing():
    rows = [{"date": f"2025-01-0{d}", "close": d} for d in (1, 2, 3, 5)]
    rows[1]["available_date"] = "2025-01-04"
    before = technical.analyze(rows, "2025-01-03", freeze="2025-01-01")
    after = technical.analyze(rows, "2025-01-05", freeze="2025-01-01")
    assert after["bars"][:-1] == before["bars"]
    assert after["excluded_late"] == [{"date": "2025-01-02", "available_date": "2025-01-04"}]
    assert before["excluded_late"] == []
    assert research._clock(rows, "2025-01-03", "day", 1, "2025-01-01") == "2025-01-05"
    assert len(technical.analyze(rows, "2025-01-05")["bars"]) == 4


def test_saved_report_does_not_recompute_or_copy_journal_text(monkeypatch, client):
    uid = research.decide(
        {"asof": CUTOFF}, "PRIVATE_LABEL", "PRIVATE_REASON", "PRIVATE_COUNTER", "2025-09-19"
    )["id"]
    note = research.note(uid)
    exp = research.save_experiment({"end": CUTOFF}, "PRIVATE_EXP")["id"]

    def unexpected(*args, **kwargs):
        pytest.fail("archived output recomputed from current code")

    for obj, fn in [(reports, "render"), (research, "experiment"), (research, "chart")]:
        monkeypatch.setattr(obj, fn, unexpected)
    resp = post(client, "export", {"kind": "archived", "params": {"uid": uid}})
    assert resp.status_code == 200
    assert reports.find(resp.json["id"], "chart.svg").read_bytes() == note["figure"].encode()
    for r in (resp.json, reports.saved(exp)):
        with ZipFile(reports.find(r["id"], "research.zip")) as z:
            for name in z.namelist():
                assert b"PRIVATE_" not in z.read(name)
            assert "原计算规则" in z.read("report.md").decode()
    with pytest.raises(ValueError, match="完整可比日"):
        reports.export("etf", {"ok": False})


def test_same_numeric_parameters_produce_exact_ledger_text():
    assert research.experiment(threshold=8) == research.experiment(threshold=8.0)


def test_watch_plan_no_writes_and_late_nav(monkeypatch, client):
    from stock import desk

    uid = upload(NAV)["symbol"]
    base.set_pref("watch", [uid, CASE, uid])
    monkeypatch.setattr(base, "today", lambda: "2025-01-07")
    monkeypatch.setattr(quotes, "refresh", lambda *a: pytest.fail("Unexpected network action"))
    data = post(client, "desk").json
    assert [x["id"] for x in data["watch"]] == [uid, CASE]
    assert data["watch"][0]["last"] == "2025-01-06"
    assert data["watch"][0]["close"] == 0.98
    assert data["watch"][0]["series"][-1]["value"] == 0.98
    assert desk.refresh_watch(plan=True)["skipped"] == [uid, CASE]
    assert desk.refresh_watch()["results"] == []


def test_watch_refresh_failure_keeps_prior_and_does_not_block_others(monkeypatch):
    from stock import desk
    from stock.etf import calendar

    watch = ["SZ.ETF.159770", "SH.ETF.510300", CASE]
    for code, market, dt in [("159770", "SZ", "2025-12-26"), ("510300", "SH", "2025-12-25")]:
        meta = quotes.metadata(market, "ETF", code, code, "tencent", "raw")
        quotes.save(meta, [quotes.row(dt, 1.1, 1.1, 1.1, 1.1, 0)])
    base.set_pref("watch", watch)
    monkeypatch.setattr(calendar, "due_session", lambda _: "2025-12-26")
    calls = []

    def fetch(uid):
        calls.append(uid)
        if uid == watch[0]:
            raise ValueError("来源暂不可用")
        return {"last": "2025-12-26", "revision": 2, "revised": 0, "added": 1}

    monkeypatch.setattr(quotes, "refresh", fetch)
    plan = desk.refresh_watch(stale_only=True, plan=True)
    assert not calls and plan["requested"] == watch[1:2] and plan["skipped"] == watch[::2]
    with pytest.raises(ValueError, match="离线"):
        desk.refresh_watch()
    assert not calls
    monkeypatch.delenv("STOCK_OFFLINE")
    result = desk.refresh_watch()
    assert calls == watch[:2] and result["all_ok"] is False
    first, second = result["results"]
    assert not first["success"] and first["last"] == first["previous"] == "2025-12-26"
    assert second["success"] and second["added"] == 1
    with pytest.raises(ValueError, match="布尔"):
        desk.refresh_watch(stale_only="false")


def test_dated_catalogue_is_not_an_estimate_of_expected_products():
    from stock.etf.analysis import _event
    from stock.etf.catalog import mappings
    from stock.etf.store import connection

    with connection() as db:
        prior, _ = mappings(db, "2026-05-18")
        assert ("SZ", "159530") not in prior
        before, roster = mappings(db, "2026-12-03")
        after, latest = mappings(db, "2026-12-04")
        assert not roster and not latest
        assert before["SZ", "159530"]["index_code"] == "980022"
        assert before["SZ", "159530"]["effective"] == "2026-11-04"
        assert after["SZ", "159530"]["effective"] == "2026-12-04"
        assert after["SZ", "159206"]["index_source"].startswith("https://www.cnindex.com.cn/")
        assert after["SZ", "159770"]["index_code"] == "H30590"
        assert after["SH", "588080"]["index_code"] == "000688"
        for code in ("159673", "159919"):
            x = after["SZ", code]
            assert x["index_code"] == "000300" and x["raw_index"] == "399300" and x["alias"]
            assert len(x["mapping_hash"]) == 64 and x["snapshot"] is False
        assert ("SZ", "159528") not in after
        assert ("SZ", "159528") in mappings(db, "2026-11-27")[0]
        assert _event(("SZ", "159528"), "2026-11-27") is None
        assert _event(("SZ", "159528"), "2026-11-30")["kind"] == "终止上市"
        assert ("SZ", "159895") in mappings(db, "2026-12-21")[0]
        assert ("SZ", "159895") not in mappings(db, "2026-12-22")[0]


def test_notice_post_only_fixed_url_and_small_query(monkeypatch):
    endpoint = "https://www.szse.cn/api/disc/announcement/annList"
    monkeypatch.setattr(socket, "create_connection", lambda *a: pytest.fail("No connections"))
    for url, data in [
        (endpoint + "x", b"{}"),
        (endpoint, b"invalid"),
        (endpoint, b"[]"),
        (endpoint, b"{}"),
        (endpoint, b"x" * 1025),
        ("https://www.sse.com.cn/", b'{"a":1}'),
    ]:
        with pytest.raises(ValueError, match="公告"):
            network.fetch(url, json_body=data)
    with pytest.raises(network.OfflineError, match="离线"):
        network.fetch(endpoint, json_body=b'{"keyword":"123456"}')


@pytest.mark.parametrize(
    "params",
    [
        {"offset": -1},
        {"limit": False},
        {"limit": 201},
        {"q": ["a"]},
        {"market": "X"},
        {"end": "2026-12-27"},
    ],
)
def test_search_rejects_bad_bounds_and_closed_days(client, params):
    assert post(client, "etf-search", params).status_code == 400


def test_search_no_data_keeps_requested_end(client):
    r = post(client, "etf-search", {"q": "机器人", "end": "2026-12-25"}).json
    assert r["end"] == "2026-12-25" and not r["available"] and r["items"] == []


def test_report_blocks_revision_race(client, monkeypatch):
    from stock import etf

    result = {"end": "2026-12-25", "ok": True, "nav": 0.7890, "catalog": {"SH": "a"}}
    monkeypatch.setattr(etf, "analyze", lambda **kw: result)
    sent = []

    def record(kind, data):
        sent.append((kind, data))
        return {"ok": True}

    monkeypatch.setattr(reports, "export", record)
    preview = post(client, "etf", {"days": 1})
    assert preview.headers["X-Stock-Revision"] == base.digest(preview.json)
    body = {"kind": "etf", "params": {"days": 1}, "expected": preview.headers["X-Stock-Revision"]}
    assert post(client, "export", body).json["ok"] and len(sent) == 1
    for change in ({"nav": 0.7892}, {"nav": 0.789, "catalog": {"SH": "b"}}, {"end": "2026-12-28"}):
        result.update(change)
        failure = post(client, "export", body)
        assert failure.status_code == 400 and "重新打开" in failure.json["error"] and len(sent) == 1


def test_weekday_api_archive(client):
    q = {"symbol": CASE, "start": "2024-01-02", "end": "2025-11-07", "fee": 0.05}
    data = post(client, "weekdays", q).json
    assert data["assets"] == [63337.32, 63359.8, 63272.92, 63171.95, 63099.92]
    assert data["rolling"]["sole_top"] == 2 and data["rolling"]["count"] == 18
    export = post(client, "export", {"kind": "weekdays", "params": q}).json
    archived = json.loads(Path(export["path"], "data.json").read_bytes())
    assert archived["result"] == data and "weekdays" in archived["reproduce"]
    assert post(client, "weekdays", dict(q, end="2099-01-01")).status_code == 400


@pytest.mark.parametrize("value", ["true", " YES ", "1", "On"])
def test_offline_overrides_all_enforcement_paths(value, client, monkeypatch):
    from stock.etf import sources

    monkeypatch.setenv("STOCK_OFFLINE", value)
    assert sources.offline() and network.is_offline()
    assert client.get("/health").json["offline"] and post(client, "home").json["offline"]
    with pytest.raises(network.OfflineError, match="离线"):
        network.proxy_address()
    with pytest.raises(ValueError, match="离线"):
        api.Jobs().launch("check", {})


def test_practice_checkpoint_survives_restart_and_swap(client):
    original = {"symbol": CASE, "asof": "2025-09-19", "drawings": [{"client": "练习"}]}
    reset = {"symbol": CASE, "asof": "2025-09-16", "drawings": []}
    assert post(client, "draft", {"value": original}).status_code == 200
    assert post(client, "draft", {"value": reset, "checkpoint": True}).status_code == 200
    app2 = api.build_app().test_client()

    def show(prior):
        return post(app2, "resume-chart", {"symbol": CASE, "before_reset": prior}).json["value"]

    assert show(False) == reset and show(True) == original
    assert post(app2, "draft", {"value": show(True), "checkpoint": True}).status_code == 200
    assert (show(False), show(True)) == (original, reset)
    assert (
        post(app2, "draft", {"value": dict(reset, returnTo=original), "checkpoint": True}).status_code
        == 400
    )
    assert post(app2, "draft", {"value": reset, "checkpoint": 1}).status_code == 400
    assert show(False) == original and show(True) == reset


def test_viewport_preserves_analytical_cutoff_and_is_clipped():
    q = {"asof": CUTOFF, "freeze": CUTOFF, "view": {"window": 24, "viewport_end": "2025-09-09"}}
    r = research.chart(**q)
    assert r["actual"] == CUTOFF and r["view"]["viewport_end"] == "2025-09-09"
    assert r["lines"] == research.chart(asof=CUTOFF, freeze=CUTOFF)["lines"]
    svg = research.render(r)
    assert "至 2025-09-09" in svg and "读图依据截至 2025-09-16" in svg
    assert "2025-09-19" not in svg
    for date in ("2025-09-14", "2025-09-17", "2025-09-19", "2010-01-01"):
        with pytest.raises(ValueError, match="视窗"):
            research.chart(asof=CUTOFF, view={"viewport_end": date})
