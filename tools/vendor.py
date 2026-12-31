"""获取预构建浏览器资源，无须 Node 构建或启动时访问 CDN。"""

import base64
import hashlib
import io
import json
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import time

from stock.network import OfflineError
from stock.network import fetch as _get


def fetch(url, **kw):
    for attempt in range(4):
        try:
            return _get(url, **kw)
        except OfflineError:
            if attempt == 3:
                raise
            time.sleep(1 + attempt)


TARGET = ROOT / "web" / "vendor"
ASSETS = {
    ("echarts", "6.0.0"): ["dist/echarts.min.js", "LICENSE", "NOTICE"],
    ("lucide", "0.468.0"): ["dist/umd/lucide.min.js", "LICENSE"],
}


def supplemental_licenses(manifest):
    (TARGET / "licenses").mkdir(parents=True, exist_ok=True)
    for lib, key, path in (
        ("echarts", "d3", "apache/echarts/6.0.0/licenses/LICENSE-d3"),
        ("echarts", "zrender", "ecomfe/zrender/6.0.0/LICENSE"),
        ("lucide", "feather", "feathericons/feather/v4.29.2/LICENSE"),
    ):
        url = "https://raw.githubusercontent.com/" + path
        target = TARGET / "licenses" / ("LICENSE-" + key)
        prev = manifest[lib].get(key + "_license", {})
        if (
            target.exists()
            and prev.get("url") == url
            and hashlib.sha256(target.read_bytes()).hexdigest() == prev.get("sha256")
        ):
            continue
        blob = fetch(url, allowed={"raw.githubusercontent.com"}, limit=15000)
        if b"Copyright" not in blob or b"software" not in blob.lower():
            raise ValueError("Unexpected license contents")
        target.write_bytes(blob)
        manifest[lib][key + "_license"] = {"url": url, "sha256": hashlib.sha256(blob).hexdigest()}


def main():
    TARGET.mkdir(exist_ok=True, parents=True)
    manifest = {}
    old = TARGET / "manifest.json"
    known = json.loads(old.read_text(encoding="utf-8")) if old.exists() else {}
    for (lib, version), files in ASSETS.items():
        valid = {"registry.npmjs.org"}
        url = f"https://registry.npmjs.org/{lib}/{version}"
        dist = json.loads(fetch(url, allowed=valid))["dist"]
        digest = dist["integrity"]
        if known.get(lib, {}).get("version") == version and known[lib]["integrity"] != digest:
            raise ValueError("同一版本的发布包摘要有变化")
        raw = fetch(dist["tarball"], limit=60_000_000, allowed=valid, timeout=65)
        if digest != "sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode():
            raise ValueError("下载校验失败")
        info = {"version": version, "url": dist["tarball"], "integrity": digest, "files": {}}
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
            for file in files:
                member = "package/" + file
                if member not in tar.getnames() and file == "NOTICE":
                    continue
                blob = tar.extractfile(member).read()
                name = Path(file).name if "/" in file else f"{lib}-{file}.txt"
                (TARGET / name).write_bytes(blob)
                info["files"][name] = hashlib.sha256(blob).hexdigest()
        manifest[lib] = info
        print(lib, version, info["files"])
    supplemental_licenses(manifest)
    old.write_text(json.dumps(manifest, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
