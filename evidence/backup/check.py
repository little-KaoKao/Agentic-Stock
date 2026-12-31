"""Rehearse real CMD entrypoints and an offline restart, strictly in a disposable workspace."""

import http.client
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
os.chdir(ROOT)
from check_env import base, cli, request, started
from tests.test_backup import seed

from stock import paper, portfolio, quotes, reports, research


def get(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        assert response.status == 200
        return response.read()
    finally:
        conn.close()


def run():
    assert os.name == "nt"
    os.environ["STOCK_OFFLINE"] = "1"
    evidence = {
        "created": base.now(),
        "source": "隔离生成的测试数据，未访问正式数据，不是实盘结果。",
        "checks": [],
    }

    def passed(name, **fields):
        evidence["checks"].append({"name": name, **fields})
        print(name, flush=True)

    with tempfile.TemporaryDirectory(dir=ROOT / ".cache", prefix="backup check 空格 ") as tmp:
        data = Path(tmp)
        os.environ["STOCK_DATA_DIR"] = tmp
        assert base.data_path() == data and data.is_relative_to(ROOT / ".cache")
        base.initialize()
        code, note, report, source = seed(data)
        # Reserve the teaching slot with synthetic bars so the test server does
        # not import anything from the user's original course materials.
        m = quotes.metadata("SZ", "ETF", "159770", "备份测试占位", "sample", "sample", suffix="CASE")
        quotes.save(m, quotes.load(code)[1])
        assets = portfolio.status()
        books = {book: paper.status(code, book=book) for book in ("clock", "history")}
        expected = base.digest(reports.find(report["id"], "research.zip").read_bytes())
        figure = base.digest(note["figure"].encode())
        call = subprocess.run(
            [str(ROOT / "备份研究数据.cmd"), "--no-pause"],
            cwd=data,
            env=os.environ.copy(),
            capture_output=True,
            text=True,
            encoding="utf8",
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=40,
        )
        result = json.loads(call.stdout)
        path = Path(result["path"])
        assert path.is_relative_to(data) and result["ok"] and result["files"] == 13
        assert result["missing_report_files"] == result["missing_source_files"] == 0 and result[
            "sha256"
        ] == base.digest(path.read_bytes())
        passed(
            "双击脚本从不同目录执行",
            files=result["files"],
            bytes=result["bytes"],
            databases=result["databases"],
            missing_report_files=result["missing_report_files"],
            missing_source_files=result["missing_source_files"],
        )
        checked = cli("backup", "verify", path.name)
        assert checked["sha256"] == result["sha256"] and checked["databases"] == result["databases"]
        passed("命令行逐文件校验和 SQLite 检查", sha256=result["sha256"])
        base.set_pref("watch", ["AFTER"])
        copy = Path(cli("backup", "restore")["restored_data"])
        new = Path(cli("backup", "restore", path.name)["restored_data"])
        assert copy.is_relative_to(data / "restored") and copy != new
        assert base.preference("watch") == ["AFTER"]
        passed("两次恢复目录不同，原库后续记录保留")
        os.environ["STOCK_DATA_DIR"] = str(copy)
        assert research.note(note["id"]) == note
        assert portfolio.status() == assets and all(
            paper.status(code, book=b) == books[b] for b in books
        )
        assert (copy / "sources" / "csi" / source).read_bytes() == b"public-source-example"
        passed("重读判断、原图、持仓、两本模拟记录和外部来源样本")
        with started(copy, conflict=True, offline=True) as service:
            port = service["port"]
            home = request(port, "home")
            assert home["offline"] and home["watch"] == [code]
            assert request(port, "note", {"uid": note["id"]})["counter"] == note["counter"]
            assert base.digest(get(port, "/figures/" + note["id"])) == figure
            assert base.digest(get(port, report["zip"])) == expected
            passed(
                "离线服务启动后按原 ID 访问反证、SVG 与报告压缩包",
                figure_sha256=figure,
                report_sha256=expected,
            )
            try:
                cli("backup")
            except subprocess.CalledProcessError as exc:
                assert "停止" in exc.stderr
            else:
                raise AssertionError("running service was not detected")
            passed("运行期间拒绝备份")
        assert cli("backup")["ok"]
        passed("停止后可从恢复副本再次备份")
    evidence.update(status="pass", finished=base.now(), temporary_workspace_removed=not data.exists())
    (Path(__file__).parent / "exercise.json").write_text(base.dumps(evidence, True), encoding="utf-8")


if __name__ == "__main__":
    run()
