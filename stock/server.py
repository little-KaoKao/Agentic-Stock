"""Process-local loopback server. Does not install or register any system services."""

from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import time
import webbrowser
from contextlib import contextmanager

from . import base
from .network import is_offline


def _rpc(port, *, stop=None):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=1.0)
    try:
        if stop is not None:
            client.request(
                "POST",
                "/api/stop",
                base.dumps({"pid": stop["pid"], "home": _home_id()}).encode(),
                {"Content-Type": "application/json", "X-Stock": "local"},
            )
        else:
            client.request("GET", "/health")
        reply = client.getresponse()
        if reply.status == 200 and reply.getheader("Content-Type", "").startswith("application/json"):
            return json.loads(reply.read(2048))
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        client.close()


def _home_id():
    return base.digest(str(base.data_path()))[:16]


def port_file():
    return base.data_path() / "service.json"


def existing():
    try:
        info = json.loads(port_file().read_text(encoding="utf8"))
        port = int(info["port"])
        if not 1024 <= port <= 65535:
            return None
        status = _rpc(port)
        if (
            status
            and status["app"] == "agentic-stock"
            and status["home"] == _home_id()
            and status["pid"] == info["pid"]
        ):
            return port, status
    except (ValueError, OSError, KeyError, TypeError):
        pass
    return None


@contextmanager
def _guard():
    handle = (base.data_path() / "service.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        handle.close()


def stop():
    current = existing()
    if not current:
        print("工作台当前没有运行。")
        return
    if not _rpc(current[0], stop=current[1]):
        raise ValueError("停止请求未确认。")
    for _ in range(120):
        if not existing():
            print("工作台已停止。")
            return
        time.sleep(0.15)
    raise ValueError("服务仍在处理最后的本地任务。")


def _open_local(url):
    """Try the selected browser once. A bad association must not tear down the server."""
    try:
        if webbrowser.get().open(url):
            return
    except (OSError, ValueError, webbrowser.Error):
        pass
    print(f"未能自动打开浏览器。请复制本机地址到浏览器打开 {url}", flush=True)


def _loopback(port):
    """Reserve first. Windows permits two REUSEADDR listeners on the same port."""
    for candidate in (port, 0):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if os.name == "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", candidate))
            return sock
        except OSError:
            sock.close()
            if not candidate:
                raise


def serve(port=18771, no_open=False, offline=False, no_check=False):
    from apscheduler.schedulers.background import BackgroundScheduler
    from waitress import create_server

    from .api import Jobs, build_app

    if not 1024 <= port <= 65535:
        raise ValueError("端口应介于 1024 至 65535。")
    if offline:
        os.environ["STOCK_OFFLINE"] = "1"
    event = threading.Event()
    jobs = Jobs()
    with _guard():
        current = existing()
        if current:
            old, status = current
            url = f"http://127.0.0.1:{old}/"
            if is_offline() and not status["offline"]:
                raise ValueError("已有普通工作台，先停止再切换离线。")
            if status["offline"] and not is_offline():
                print("已有离线服务，继续保持离线。若需普通模式请先停止工作台。", flush=True)
            print(f"已复用本地工作台 {url}", flush=True)
            if not no_open:
                _open_local(url)
            return
        app = build_app(jobs, shutdown=event.set)
        listener = _loopback(port)
        try:
            srv = create_server(
                app,
                sockets=[listener],
                threads=6,
                ident="AgenticStock",
                max_request_body_size=6_000_000,
                asyncore_loop_timeout=0.35,
                clear_untrusted_proxy_headers=True,
            )
        except BaseException:
            listener.close()
            raise
        port = int(srv.effective_port)
        url = f"http://127.0.0.1:{port}/"
        worker = threading.Thread(target=srv.run, daemon=True, name="stock-http")
        worker.start()
        health = _rpc(port)
        if (
            not isinstance(health, dict)
            or health.get("app") != "agentic-stock"
            or health.get("pid") != os.getpid()
            or health.get("home") != _home_id()
            or health.get("offline") != is_offline()
        ):
            srv.close()
            srv.task_dispatcher.shutdown(cancel_pending=True, timeout=3)
            raise ValueError("本地启动检查没有通过。")
        port_file().write_text(
            base.dumps({"pid": os.getpid(), "port": port, "url": url}), encoding="utf8"
        )
    print(f"Agentic Stock · 本机访问 {url}", flush=True)
    print("关闭此窗口或按 Ctrl+C 可停止服务。另可双击停止入口。", flush=True)
    timer = None
    if not no_check and not is_offline():
        timer = BackgroundScheduler(timezone=base.CST, daemon=True)

        def check(startup=False):
            if not jobs.status()["running"]:
                try:
                    jobs.launch("check", {"startup": startup})
                except ValueError:
                    pass

        timer.add_job(check, "interval", minutes=1, max_instances=1, coalesce=True)
        timer.start()
        check(True)
    if not no_open:
        _open_local(url)
    try:
        while worker.is_alive() and not event.wait(0.8):
            pass
    except KeyboardInterrupt:
        event.set()
    finally:
        if timer:
            timer.shutdown(wait=False)
        time.sleep(0.15)
        srv.close()
        srv.task_dispatcher.shutdown(cancel_pending=True, timeout=3)
        if jobs.thread and jobs.thread.is_alive():
            jobs.thread.join(timeout=2)
        with _guard():
            if (
                port_file().exists()
                and json.loads(port_file().read_text(encoding="utf8")).get("pid") == os.getpid()
            ):
                port_file().unlink()
        print("已关闭本地工作台。", flush=True)
