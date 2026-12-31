"""Dedicated entry point for Agentic Stock. Run with the adapter's Python and -I -B -X utf8."""

import asyncio
import io
import logging
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def no_network(event, args):
    # Defensive guard for this process only. The host runs in a separate process.
    if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.startfile"}:
        raise PermissionError("该适配器只使用本地标准输入输出。")


def restrict_storage(event, args):
    if event == "sqlite3.connect":
        if args[0] not in ALLOWED_DATABASES:
            raise PermissionError("只允许打开两份市场快照。")
    elif event == "open" and isinstance(args[0], str) and args[0].lower() != os.devnull:
        path = Path(os.path.abspath(args[0]))
        if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            raise PermissionError("工具不写入文件。")
        if path.is_relative_to(ROOT) and not (
            path.is_relative_to(HERE) or path.is_relative_to(ROOT / "stock")
        ):
            raise PermissionError("工具不读取项目私有文件。")


ALLOWED_DATABASES = {
    (ROOT / "data" / name).as_uri() + "?mode=ro&immutable=1"
    for name in ("research.sqlite3", "etf/shares.sqlite3")
}


if sys.platform == "win32":
    import msvcrt
    from asyncio.windows_utils import PipeHandle, pipe

    class _WakeWriter(io.FileIO):
        send = io.FileIO.write

    class StdioLoop(asyncio.ProactorEventLoop):
        """CPython 3.11 for Windows normally wakes its event loop with a local TCP socket pair."""

        def _make_self_pipe(self):
            reader, writer = pipe(overlapped=(True, False))
            self._ssock = PipeHandle(reader)
            self._csock = _WakeWriter(msvcrt.open_osfhandle(writer, os.O_WRONLY | os.O_BINARY), "wb")
            self._internal_fds += 1


def main():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 11):
        raise SystemExit("该离线适配器需要 Windows 和 CPython 3.11。")
    sys.dont_write_bytecode = True
    sys.addaudithook(no_network)
    sys.addaudithook(restrict_storage)
    logging.disable(logging.CRITICAL)
    temp = str(ROOT / ".cache" / "tmp")
    tempfile.tempdir = temp
    os.environ.update(STOCK_OFFLINE="1", OTEL_SDK_DISABLED="true", TEMP=temp, TMP=temp)
    os.environ.pop("STOCK_DATA_DIR", None)
    sys.path[:0] = [str(HERE), str(ROOT)]
    from tools_local import serve

    with asyncio.Runner(loop_factory=StdioLoop) as runner:
        runner.run(serve())


if __name__ == "__main__":
    main()
