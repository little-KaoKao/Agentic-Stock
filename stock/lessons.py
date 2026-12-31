"""Reuse the existing listening page's JSON index without evaluating its scripts."""

import json
from functools import lru_cache

from .base import MATERIAL


@lru_cache(maxsize=1)
def catalog():
    try:
        text = (MATERIAL / "听课.html").read_text(encoding="utf-8-sig")
        entries = json.JSONDecoder().raw_decode(text.split("const data=", 1)[1].lstrip())[0]
        for d in entries:
            folder = (MATERIAL / d["folder"]).resolve()
            if not folder.is_relative_to(MATERIAL.resolve()) or folder.parent.name not in (
                "专题",
                "定投",
            ):
                raise ValueError
        return entries
    except (ValueError, OSError, KeyError, IndexError):
        raise ValueError("本地听课索引缺失或格式有变化。") from None


def audio_path(i):
    if not 0 <= i < len(catalog()):
        raise ValueError("课程编号无效。")
    p = (MATERIAL / catalog()[i]["folder"] / "音频.m4a").resolve()
    if not p.is_relative_to(MATERIAL.resolve()) or not p.is_file():
        raise ValueError("未找到原音文件。")
    return p


def search(q="", course=None):
    q = q.strip().casefold()
    if len(q) > 100:
        raise ValueError("检索词过长。")
    result = []
    active = None
    courses = catalog()
    for i, c in enumerate(courses):
        hit_title = bool(q and q in c["title"].casefold())
        hits = [n for n, (_, _, s) in enumerate(c["lines"]) if q in s.casefold()]
        if hits or hit_title:
            result.append(
                {
                    "id": i,
                    "title": c["title"],
                    "duration": c["duration"],
                    "count": len(hits),
                    "author": c["author"],
                }
            )
        if course == i or (course is None and active is None and (hit_title or hits)):
            active = {
                "id": i,
                "title": c["title"],
                "url": c["url"],
                "author": c["author"],
                "duration": c["duration"],
                "hits": hits,
                "lines": c["lines"],
            }
    return {
        "courses": result,
        "active": active,
        "total": len(courses),
        "matches": sum(x["count"] for x in result),
    }
