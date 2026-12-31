"""Local-only JSON API for the research application. No general filesystem or shell endpoints."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from threading import Lock, Thread
from urllib.parse import urlsplit

from flask import Flask, Response, abort, request, send_file
from werkzeug.exceptions import HTTPException

from . import __version__, base, calibration, desk, dividend, feeder, lessons, quotes, reports, research
from .network import is_offline

WEB = base.ROOT / "web"
TEMPLATES = base.ROOT / "templates"
TEMPLATE_FILES = {"ohlc.csv", "nav.csv", "portfolio.csv", "portfolio-sample.csv"}
WEB_FILES = {
    "index.html",
    "style.css",
    "money.css",
    "app.js",
    "lib.js",
    "chart.js",
    "etf.js",
    "study.js",
    "weekdays.js",
    "money.js",
    "research.js",
    "desk.js",
    "brand.svg",
    "vendor/echarts.min.js",
    "vendor/lucide.min.js",
}


def etf_module():
    from . import etf

    if not hasattr(etf, "status"):
        from .etf import service as etf
    return etf


def etf_status():
    return etf_module().status()


def overview():
    try:
        shares = etf_status()
    except (sqlite3.Error, OSError, ValueError, RuntimeError):
        shares = {"latest": None, "warnings": ["份额数据库暂不可用。请在每日份额页面检查。"]}
    return {
        "version": __version__,
        "today": base.today(),
        "offline": is_offline(),
        "symbols": quotes.symbols(),
        "shares": shares,
        "notes": research.notes(),
        "reports": reports.listing(),
        "watch": desk.watching(),
        "draft": base.preference("draft"),
        "recent": base.preference("recent", []),
    }


def draft(value, checkpoint=False):
    if not isinstance(value, dict) or len(base.dumps(value)) > 200000:
        raise ValueError("工作区草稿太大。")
    uid = quotes.resolve(value.get("symbol"))
    if uid != value.get("symbol"):
        raise ValueError("请用标的的完整身份保存草稿。")
    original = value.get("returnTo")
    if type(checkpoint) is not bool or (checkpoint and (uid != base.SAMPLE or original is not None)):
        raise ValueError("只有固定练习草稿支持恢复点。")
    if original is not None and (
        not isinstance(original, dict) or original.get("symbol") != uid or original.get("returnTo")
    ):
        raise ValueError("返回草稿应属于当前标的，不能嵌套其他回放。")
    with base.db(True) as conn:
        if checkpoint:
            conn.execute(
                "INSERT OR REPLACE INTO prefs SELECT 'practice-before-reset',value FROM prefs WHERE key=?",
                ("chart:" + uid,),
            )
        conn.execute("INSERT OR REPLACE INTO prefs VALUES (?,?)", ("draft", base.dumps(value)))
        saved = value.get("returnTo") or value
        conn.execute("INSERT OR REPLACE INTO prefs VALUES (?,?)", ("chart:" + uid, base.dumps(saved)))
        row = conn.execute("SELECT value FROM prefs WHERE key='recent'").fetchone()
        recents = json.loads(row[0]) if row else []
        summary = {
            "symbol": uid,
            "stamp": base.now(),
            "day": saved.get("asof"),
            "period": saved.get("period"),
            "count": len(saved.get("drawings", [])) + len(saved.get("other", [])),
        }
        conn.execute(
            "INSERT OR REPLACE INTO prefs VALUES (?,?)",
            ("recent", base.dumps([summary] + [x for x in recents if x["symbol"] != uid][:11])),
        )
    return {"ok": True}


def resume_chart(symbol, before_reset=False):
    uid = quotes.resolve(symbol)
    if type(before_reset) is not bool or (before_reset and uid != base.SAMPLE):
        raise ValueError("只有固定练习草稿支持恢复点。")
    if before_reset:
        return {"value": base.preference("practice-before-reset")}
    return {"value": base.preference("chart:" + uid)}


def watch(symbol):
    code = quotes.resolve(symbol)
    items = desk.watching()
    items.remove(code) if code in items else items.append(code)
    base.set_pref("watch", items)
    return items


def compute(kind, params):
    calls = {
        "chart": research.chart,
        "strategy": research.experiment,
        "weekdays": research.weekdays,
        "dividend": dividend.compare,
        "feeder": feeder.compare,
    }
    if kind == "etf":
        return etf_module().analyze(**params)
    if kind == "detail" and isinstance(params, dict):
        return etf_module().detail(**params)
    if kind not in calls or not isinstance(params, dict):
        raise ValueError("未知的研究类型。")
    return calls[kind](**params)


def publish(kind, params, expected=None):
    if kind == "archived":
        return reports.saved(**params)
    result = compute(kind, params)
    if expected is not None and base.digest(result) != expected:
        raise ValueError(
            "查看后数据或披露状态已更新，未生成旧画面与新数据混合的报告。请重新打开页面，核对后再次导出。"
        )
    return reports.export(kind, result)


def get_note(uid):
    entry = research.note(uid)
    # SVG served via /figures only, embedded through <img>.
    entry.pop("figure", None)
    return entry


def portfolio(action, **params):
    from . import portfolio as p

    allowed = {
        "status": p.status,
        "preview": p.preview,
        "commit": p.commit,
        "undo": p.undo,
        "marks": p.marks,
    }
    if action not in allowed or not set(params).issubset(
        {"text", "digest", "sample", "batch_id", "asof"}
    ):
        raise ValueError("持仓操作无效。")
    return allowed[action](**params)


def simulate(action, symbol=base.SAMPLE, book="history", scenario="main", **params):
    from . import paper

    if not set(params).issubset({"asof", "start", "refresh", *research.PARAMS}):
        raise ValueError("模拟参数无效。")
    if action == "run":
        return paper.task(symbol=symbol, book=book, scenario=scenario, **params)
    if action in ("stop", "resume", "status"):
        return getattr(paper, action)(symbol, book=book, scenario=scenario)
    raise ValueError("不支持该模拟操作。")


class Jobs:
    def __init__(self):
        self._lock = Lock()
        self.result = {"running": False}
        self.history = {}
        self.thread = None

    def status(self, uid=None):
        with self._lock:
            if uid is not None and self.result.get("id") != uid:
                if uid not in self.history:
                    raise ValueError("任务状态已过期，请核对最近的成功时间。")
                return self.history[uid].copy()
            return self.result.copy()

    def launch(self, task, params=None):
        params = params or {}
        allowed = {
            "etf": {"market", "start", "end", "force"},
            "dividend": {"scope"},
            "watch": {"stale_only"},
            "notices": {"code", "market", "start", "end"},
            "turnover": {"code", "market", "end"},
            "sz-nav": {"start", "end"},
            "sh-nav": {"code", "start", "end"},
            "quote": {"symbol"},
            "check": {"startup"},
            "paper": {"symbol", "scenario", "book"},
        }
        if task not in allowed or not set(params).issubset(allowed[task]):
            raise ValueError("更新任务参数不合法。")
        if is_offline():
            raise ValueError("离线模式已启用，保留本地数据。")
        with self._lock:
            if self.result["running"]:
                raise ValueError("已有任务进行中，请等待该任务完成。")
            if "id" in self.result:
                self.history[self.result["id"]] = self.result
                if len(self.history) > 12:
                    self.history.pop(next(iter(self.history)))
            self.result = {"running": True, "id": uuid.uuid4().hex, "task": task, "started": base.now()}
            self.thread = Thread(target=self._run, args=(task, params), daemon=True)
            self.thread.start()
            return self.result.copy()

    def _run(self, task, params):
        try:
            if task == "etf":
                r = etf_module().refresh(**params)
            elif task == "check":
                r = etf_module().check(**params)
            elif task == "dividend":
                r = dividend.update(**params)
            elif task == "watch":
                r = desk.refresh_watch(**params)
            elif task == "notices":
                from .etf.disclosures import lookup

                r = lookup(**params, refresh=True)
            elif task == "turnover":
                from .etf.turnover import lookup

                r = lookup(**params, refresh=True)
            elif task == "sz-nav":
                from .etf.sz_nav import status

                r = status(**params, refresh=True)
            elif task == "sh-nav":
                from .etf.sh_nav import status

                r = status(**params, refresh=True)
            elif task == "paper":
                r = simulate(action="run", **params)
            else:
                r = quotes.refresh(**params)
            end = {"result": r}
        except Exception as e:  # noqa: BLE001 - terminate the job and redact unexpected worker errors.
            end = {
                "error": str(e)[:300]
                if isinstance(e, (ValueError, RuntimeError))
                else "任务未完成，请查看数据状态。"
            }
        with self._lock:
            self.result.update(running=False, finished=base.now(), **end)


def build_app(jobs=None, shutdown=None):
    research.prepare()
    app = Flask("stock", static_folder=None)
    app.config.update(MAX_CONTENT_LENGTH=5_000_000, JSON_AS_ASCII=False)
    jobs = jobs or Jobs()
    trend_lock = Lock()
    app.extensions["stock_jobs"] = jobs

    @app.before_request
    def local_requests():
        if request.remote_addr not in ("127.0.0.1", "::1") or urlsplit(
            "//" + request.host
        ).hostname not in ("127.0.0.1", "localhost"):
            abort(403)
        origin = request.headers.get("Origin")
        if origin and origin != "http://" + request.host:
            abort(403)
        if request.headers.get("Sec-Fetch-Site") == "cross-site" and request.path != "/":
            abort(403)
        if request.method == "POST" and (
            request.headers.get("X-Stock") != "local" or not request.is_json
        ):
            abort(403)

    @app.after_request
    def boundary(response):
        response.headers.update(
            {
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Cache-Control": "no-store"
                if "/vendor/" not in request.path
                else "private, max-age=604800",
                "Content-Security-Policy": "default-src 'none'; img-src 'self' data:; connect-src 'self'; media-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            }
        )
        return response

    def response(result, status=200):
        return Response(
            base.dumps(result), status=status, content_type="application/json; charset=utf-8"
        )

    @app.errorhandler(Exception)
    def errors(e):
        if isinstance(e, HTTPException):
            return response(
                {"error": "请求被拒绝或资源不存在。" if e.code != 413 else "文件太大，不能超过 5 MB。"},
                e.code,
            )
        if isinstance(e, (ValueError, RuntimeError)):
            return response({"error": str(e)[:450]}, 400)
        if isinstance(e, (TypeError, KeyError, AttributeError)):
            return response({"error": "请求字段、类型或组件版本不匹配。请刷新页面后重试。"}, 400)
        app.logger.exception("request failure")
        return response({"error": "无法完成该操作。已保留本地已有记录。"}, 500)

    @app.get("/")
    def home():
        return send_file(WEB / "index.html")

    @app.get("/assets/<path:name>")
    def asset(name):
        if name not in WEB_FILES:
            abort(404)
        return send_file(WEB / name)

    @app.get("/templates/<name>")
    def template(name):
        if name not in TEMPLATE_FILES:
            abort(404)
        return send_file(TEMPLATES / name, as_attachment=True)

    @app.get("/audio/<int:i>")
    def audio(i):
        return send_file(lessons.audio_path(i), mimetype="audio/mp4", conditional=True)

    @app.get("/reports/<uid>/<name>")
    def report(uid, name):
        return send_file(reports.find(uid, name), as_attachment=name.endswith((".zip", ".json", ".md")))

    @app.get("/figures/<uid>")
    def figure(uid):
        item = research.note(uid)
        if "figure" not in item:
            abort(404)
        return Response(item["figure"], content_type="image/svg+xml; charset=utf-8")

    @app.get("/health")
    def health():
        return response(
            {
                "app": "agentic-stock",
                "version": __version__,
                "pid": os.getpid(),
                "home": base.digest(str(base.data_path()))[:16],
                "offline": is_offline(),
            }
        )

    @app.post("/api/<name>")
    def operation(name):
        data = request.get_json()
        if not isinstance(data, dict):
            raise ValueError("请求正文应为 JSON 对象。")  # noqa: TRY004 - public validation error
        if name == "stop" and shutdown:
            if (
                data.get("pid") != os.getpid()
                or data.get("home") != base.digest(str(base.data_path()))[:16]
            ):
                raise ValueError("进程或数据目录已经变化，请重新核实要停止的工作台。")
            shutdown()
            return response({"ok": True})
        operations = {
            "home": overview,
            "desk": desk.snapshot,
            "draft": draft,
            "resume-chart": resume_chart,
            "watch": watch,
            "chart": research.chart,
            "decide": research.decide,
            "review": research.review,
            "note": get_note,
            "notes": research.notes,
            "calibration": calibration.summarize,
            "export": publish,
            "lesson": lessons.search,
            "strategy": research.experiment,
            "weekdays": research.weekdays,
            "save-test": research.save_experiment,
            "fundamentals": dividend.fundamentals,
            "dividend": dividend.compare,
            "feeder": feeder.compare,
            "portfolio": portfolio,
            "simulate": simulate,
            "import": quotes.csv_import,
            "job": jobs.status,
            "refresh": jobs.launch,
            "etf-status": etf_status,
        }
        if name == "notices":
            from .etf.disclosures import lookup

            if set(data) - {"code", "market", "start", "end"}:
                raise ValueError("公告查询仅接收市场、代码和日期。")
            return response(lookup(**data))
        if name == "etf-search":
            return response(etf_module().search(**data))
        if name == "sz-nav":
            from .etf.sz_nav import status

            if set(data) - {"start", "end"}:
                raise ValueError("查询深交所净值仅接收开始与结束日期。")
            return response(status(**data))
        if name in ("etf", "trend", "detail", "pause"):
            if set(data) - {
                "scope",
                "end",
                "start",
                "market",
                "code",
                "paused",
                "days",
                "index_code",
                "industry",
                "mapping_day",
            }:
                raise ValueError("份额查询参数无效。")
            func = getattr(etf_module(), "analyze" if name == "etf" else name)
            if name == "trend":
                # Parallel decoding of the same tens of thousands of SQLite rows is far
                # slower and can occupy all Waitress workers during rapid filter changes.
                with trend_lock:
                    return response(func(**data))
            res = response(func(**data))
            if name in ("etf", "detail"):
                res.headers["X-Stock-Revision"] = base.digest(res.get_data())
            return res
        if name == "weekly":
            from .weekly import reference

            return response(reference(**data))
        if name == "examples":
            from .teaching import examples

            return response(examples(**data))
        if name == "events":
            from .etf.events import study

            return response(study(**data))
        if name not in operations:
            abort(404)
        return response(operations[name](**data))

    return app
