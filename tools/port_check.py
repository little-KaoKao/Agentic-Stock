"""Exercise two project directories really listening on Windows at the same time."""

import json

from check_env import ROOT, base, command, isolated, request, started


def run():
    proof = {"started": base.now(), "sessions": []}
    with isolated(False) as a, started(a, offline=True) as first:
        left = request(first["port"])
        assert left["pid"] == first["pid"]
        with isolated(False) as b, started(b, offline=True) as second:
            right = request(second["port"])
            assert right["pid"] == second["pid"] and left["pid"] != right["pid"]
            assert left["home"] != right["home"] and first["port"] != second["port"]
            assert first["requested_port"] == second["requested_port"] == 18771
            for x in [first, second]:
                proof["sessions"].append({k: x[k] for k in ("port", "pid", "offline", "requested_port")})
            assert second["url"] in command("离线启动 Agentic Stock", "--no-open", "--no-check")
            for s, own, other in ((first, left, right), (second, right, left)):
                for change in ({"pid": other["pid"]}, {"home": other["home"]}):
                    invalid = {"pid": own["pid"], "home": own["home"], **change}
                    try:
                        request(s["port"], "stop", invalid)
                    except ValueError as exc:
                        assert "进程或数据目录" in str(exc)
                    else:
                        raise AssertionError("A different workspace stopped this service")
                    assert request(s["port"]) == own
            for _ in range(12):
                assert request(first["port"]) == left
                assert request(second["port"]) == right
            assert (
                request(first["port"], "home")["offline"] and request(second["port"], "home")["offline"]
            )
        assert request(first["port"]) == left
        assert first["url"] in command("离线启动 Agentic Stock", "--no-open", "--no-check")
    proof.update(
        ok=True,
        misdirected_stops_rejected=4,
        repeated_health_checks=24,
        independent_shutdown=True,
        same_folder_reused=True,
        stopped=True,
        finished=base.now(),
    )
    (ROOT / "evidence/delivery/ports.json").write_text(base.dumps(proof, True), encoding="utf-8")
    print(json.dumps(proof))


if __name__ == "__main__":
    run()
