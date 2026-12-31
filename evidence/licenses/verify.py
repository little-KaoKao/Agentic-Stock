"""离线核对 Windows 完整开发环境。默认只读，通过 --write 明确更新快照。"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import platform
import re
import sqlite3
import sys
import tomllib
from importlib import metadata
from pathlib import Path

import yaml
from packaging.markers import Marker
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SITE = ROOT / ".venv/Lib/site-packages"
VENDOR = ROOT / "web/vendor"
LICENSE_FILE = re.compile(r"licen[cs]e|copying|notice|copyright|^authors\b", re.IGNORECASE)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def active_names(rows):
    return {r["name"] for r in rows if not r.get("marker") or Marker(r["marker"]).evaluate()}


def groups(project, lock):
    """从当前 Windows 环境涉及的依赖边推导运行、开发分组。"""
    pkgs = {p["name"]: p for p in lock["package"]}
    require(len(pkgs) == len(lock["package"]), "不同版本共用包名，需重新核对依赖图")
    app = pkgs.pop(project["project"]["name"])
    require(app["version"] == project["project"]["version"], "项目版本与锁文件不符")
    runtime = active_names(app["dependencies"])
    dev = active_names(app["dev-dependencies"]["dev"])
    for specs, direct in (
        (project["project"]["dependencies"], runtime),
        (project["dependency-groups"]["dev"], dev),
    ):
        reqs = {canonicalize_name(r.name): r for r in map(Requirement, specs)}
        require(reqs.keys() == direct, "直接依赖与锁文件不符")
        for name, req in reqs.items():
            require(pkgs[name]["version"] in req.specifier, f"{name} 不符合项目要求")
    edges = {name: active_names(p.get("dependencies", [])) for name, p in pkgs.items()}

    def closure(names):
        result = set(names)
        pending = list(result)
        while pending:
            unseen = edges[pending.pop()] - result
            result.update(unseen)
            pending.extend(unseen)
        return result

    prod = closure(runtime)
    all_names = prod | closure(dev)
    require(all_names == pkgs.keys(), "锁定包与本机依赖图不一致，请核对平台条件")
    for name in sorted(all_names):
        parents = sorted(parent for parent, deps in edges.items() if name in deps)
        if name in runtime:
            group = "runtime-direct"
        elif name in prod:
            group = "runtime-transitive"
        elif name in dev:
            group = "dev-direct"
        else:
            group = "dev-transitive"
        yield name, pkgs[name]["version"], group, parents


def collect_notices(dist, notices):
    """核对安装清单 RECORD 中的许可、作者、子组件声明并原样归档。"""
    files = {}
    for f in sorted(dist.files or [], key=str):
        if not LICENSE_FILE.search(f.name):
            continue
        path = dist.locate_file(f).resolve()
        require(path.is_relative_to(SITE.resolve()), f"声明超出 site-packages 范围 {f}")
        data = path.read_bytes()
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        require(
            data and f.hash and f.hash.mode == "sha256" and digest == f.hash.value,
            f"声明与安装记录不符 {f}",
        )
        files[f.as_posix()] = sha(data)
        notices.append((f.as_posix(), data))
    require(files, f"{dist.name} 找不到许可原文")
    for declared in dist.metadata.get_all("License-File", []):
        require(any(f.endswith("/" + declared) for f in files), f"{dist.name} 缺少 {declared}")
    return files


def vendor_files():
    manifest = json.loads((VENDOR / "manifest.json").read_text(encoding="utf8"))
    files = {}
    for lib in manifest.values():
        files.update(lib["files"])
        for name, extra in lib.items():
            if name.endswith("_license"):
                files["licenses/LICENSE-" + name.removesuffix("_license")] = extra["sha256"]
    actual = {p.relative_to(VENDOR).as_posix() for p in VENDOR.rglob("*") if p.is_file()}
    require(set(files) | {"manifest.json"} == actual, "前端目录与清单文件集合不一致")
    for path, expected in files.items():
        require(sha((VENDOR / path).read_bytes()) == expected, f"前端文件与清单摘要不符 {path}")
    return {key: v["version"] for key, v in manifest.items()}, files


def skill_files():
    files = {"skills/NOTICE.md": sha((ROOT / "skills/NOTICE.md").read_bytes())}
    for name in ("chart-review", "etf-daily", "plan-compare"):
        path = ROOT / "skills" / name / "SKILL.md"
        header = path.read_text(encoding="utf-8-sig").split("---", 2)
        require(len(header) == 3 and not header[0].strip(), f"{name} 缺少 YAML 头")
        info = yaml.safe_load(header[1])
        require(info["name"] == name and info["description"].strip(), f"{name} 元信息不符")
        files[path.relative_to(ROOT).as_posix()] = sha(path.read_bytes())
    return files


def build():
    require(Path(sys.prefix).resolve() == SITE.parents[1].resolve(), "请用项目 .venv 运行")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf8"))
    py = platform.python_version()
    venv = (ROOT / ".venv/pyvenv.cfg").read_text(encoding="utf8")
    uv = re.search(r"^uv = ([0-9.]+)$", venv, re.MULTILINE)
    require(uv, "请核对项目虚拟环境的 uv 来源")
    require(py == (ROOT / ".python-version").read_text().strip(), "Python 与固定版本不符")
    for constraint in (project["project"]["requires-python"], lock["requires-python"]):
        require(py in SpecifierSet(constraint), "Python 不符合项目或锁文件要求")
    py_license = (Path(sys.base_prefix) / "LICENSE.txt").read_bytes()
    notices = [("sys.base_prefix/LICENSE.txt", py_license)]
    installed = list(metadata.distributions(path=[str(SITE)]))
    env = {canonicalize_name(d.name): d for d in installed}
    require(len(env) == len(installed), "有重名安装包")
    packages = []
    for name, version, group, parents in groups(project, lock):
        dist = env.pop(name, None)
        require(dist and dist.version == version, f"{name} 未安装或版本与锁文件不符")
        meta = dist.metadata
        packages.append(
            {
                "name": name,
                "distribution": dist.name,
                "group": group,
                "locked": version,
                "installed": dist.version,
                "required_by": parents,
                "release": f"https://pypi.org/project/{name}/{version}/",
                "license_expression": meta.get("License-Expression"),
                "license": meta.get("License"),
                "license_classifiers": [
                    c for c in meta.get_all("Classifier", []) if c.startswith("License")
                ],
                "notices_sha256": collect_notices(dist, notices),
            }
        )
    require(not env, f"存在未锁定包 {sorted(env)}")
    versions, files = vendor_files()
    archive = b"".join(
        b"===== " + path.encode("utf8") + b" =====\n" + data + b"\n\n" for path, data in notices
    )
    archive.decode("utf8")
    inventory = {
        "project": project["project"]["name"],
        "version": project["project"]["version"],
        "platform": sys.platform,
        "venv_created_with_uv": uv[1],
        "implementation": platform.python_implementation(),
        "python": py,
        "python_license_sha256": sha(py_license),
        "sqlite": sqlite3.sqlite_version,
        "inputs_sha256": {
            p: sha((ROOT / p).read_bytes())
            for p in (".python-version", "pyproject.toml", "uv.lock", "web/vendor/manifest.json")
        },
        "site_packages": SITE.relative_to(ROOT).as_posix(),
        "python_packages": packages,
        "notice_count_with_python": len(notices),
        "python_notices_sha256": sha(archive),
        "web_versions": versions,
        "web_files_sha256": files,
        "skill_files_sha256": skill_files(),
    }
    return {
        "inventory.json": (json.dumps(inventory, ensure_ascii=False, indent=2) + "\n").encode(),
        "PYTHON-NOTICES.txt": archive,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="按当前环境重建两份清单")
    args = parser.parse_args()
    outputs = build()
    for name, data in outputs.items():
        dest = HERE / name
        if args.write:
            dest.write_bytes(data)
        require(dest.read_bytes() == data, f"{name} 有变动，请先核对版本和来源")
    result = json.loads(outputs["inventory.json"])
    print(
        f"通过。{len(result['python_packages'])} 个包，{result['notice_count_with_python']} 份 Python 声明，"
        f"{len(result['web_files_sha256'])} 个前端文件，{len(result['skill_files_sha256'])} 个 Skill 文件。"
    )


if __name__ == "__main__":
    main()
