"""Read the explicit fund and index fields from the 14 locked report versions, no arbitrary input."""

from __future__ import annotations

import re
import zlib
from functools import cache


def page_reader(data: bytes):
    """Only called with files that passed the manifest check in verify.py."""
    raw = {int(n): body for n, body in re.findall(rb"(\d+)\s+0\s+obj\s*(.*?)endobj", data, re.S)}

    @cache
    def stream(key):
        payload = raw[int(key)].split(b"stream", 1)[1].lstrip(b"\r\n").split(b"endstream", 1)[0]
        return zlib.decompress(payload)

    # Some reports store resource dictionaries inside ObjStm.
    for k, block in list(raw.items()):
        if b"/ObjStm" not in block:
            continue
        body = stream(k)
        first = int(re.search(rb"/First\s*(\d+)", block)[1])
        nums = list(map(int, re.findall(rb"\d+", body[:first])))
        for i in range(0, len(nums), 2):
            key, offset = nums[i : i + 2]
            end = nums[i + 3] if i + 3 < len(nums) else len(body) - first
            raw[key] = body[first + offset : first + end]

    (parent,) = [b for b in raw.values() if re.search(rb"/Type\s*/Pages\b", b)]
    page_ids = [int(x) for x in re.findall(rb"(\d+) 0 R", parent)]

    @cache
    def mapping(font):
        ref = re.search(rb"/ToUnicode\s*(\d+) 0 R", raw[font])
        if not ref:
            return {}
        out = {}
        cmap = stream(int(ref[1]))
        for block in re.findall(rb"beginbfchar(.*?)endbfchar", cmap, re.S):
            for cid, val in re.findall(rb"<([\da-fA-F]{4})>\s*<([\da-fA-F]{4})>", block):
                out[int(cid, 16)] = chr(int(val, 16))
        for block in re.findall(rb"beginbfrange(.*?)endbfrange", cmap, re.S):
            for start, end, chars in re.findall(
                rb"<([\da-fA-F]{4})>\s*<([\da-fA-F]{4})>\s*\[(.*?)\]", block, re.S
            ):
                values = re.findall(rb"<([\da-fA-F]{4})>", chars)
                n = int(start, 16)
                assert len(values) == int(end, 16) - n + 1
                out.update({n + i: chr(int(c, 16)) for i, c in enumerate(values)})
            block = re.sub(rb"<[\da-fA-F]{4}>\s*<[\da-fA-F]{4}>\s*\[.*?\]", b"", block, flags=re.S)
            for start, end, char in re.findall(
                rb"<([\da-fA-F]{4})>\s*<([\da-fA-F]{4})>\s*<([\da-fA-F]{4})>", block
            ):
                n = int(start, 16)
                for x in range(n, int(end, 16) + 1):
                    out[x] = chr(int(char, 16) + x - n)
        return out

    @cache
    def read(page_number):
        page = raw[page_ids[page_number - 1]]
        fonts = {k: int(i) for k, i in re.findall(rb"/(F[A-Z0-9]+)\s*(\d+) 0 R", page)}
        body = stream(int(re.search(rb"/Contents\s*(\d+) 0 R", page)[1]))
        tokens = re.findall(rb"/(F[A-Z0-9]+)\s+[\d.]+\s+Tf|<([0-9a-fA-F]+)>|\(([^()]*)\)", body)
        out = []
        current = {}
        for name, codes, plain in tokens:
            if name:
                current = mapping(fonts[name])
            elif plain:
                if not plain.startswith((b"en-", b"zh-", b"x-none")):
                    out.append(plain.decode("ascii", errors="ignore"))
            elif codes:
                out.extend(current.get(int(c, 16), "□") for c in re.findall(rb".{4}", codes))
        return re.sub(r"\s+", "", "".join(out))

    return read
