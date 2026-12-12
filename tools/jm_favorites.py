"""Fetch all JMComic favorites for the configured account and cache to disk."""
import json
import os
import sys
import time

from jmcomic import JmOption

USER = os.environ.get("JM_USER", "YOUR_JM_USER")
PWD = os.environ.get("JM_PWD", "YOUR_JM_PASSWORD")

BASE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(BASE, "favorites.json")


def make_client():
    c = JmOption.default().new_jm_client()
    c.login(USER, PWD)
    return c


def fetch_page(client, page_no, tries=6):
    last = None
    for attempt in range(tries):
        try:
            return client.favorite_folder(page=page_no)
        except Exception as e:
            last = e
            msg = str(e)
            print(f"  page {page_no} attempt {attempt + 1} failed: {type(e).__name__}: {msg[:120]}", flush=True)
            time.sleep(1.5 * (attempt + 1))
            try:
                client.login(USER, PWD)
            except Exception as le:
                print("  re-login failed:", type(le).__name__, str(le)[:120], flush=True)
    raise last


def fetch_all():
    client = make_client()
    items = []
    page_no = 1
    page = fetch_page(client, page_no)
    total_pages = page.page_count
    print(f"total albums={page.total} pages={total_pages}", flush=True)
    while True:
        for aid, meta in page.content:
            items.append({
                "album_id": str(aid),
                "title": meta.get("name") or "",
                "author": meta.get("author") or "",
                "category": (meta.get("category") or {}).get("title") or "",
                "tags": [t.get("name") if isinstance(t, dict) else str(t) for t in (meta.get("tags") or [])],
                "description": (meta.get("description") or "")[:300],
            })
        print(f"  fetched page {page_no}/{total_pages}, items={len(items)}", flush=True)
        page_no += 1
        if page_no > total_pages:
            break
        page = fetch_page(client, page_no)

    data = {"user": USER, "total": len(items), "items": items}
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return data


def write_markdown(data):
    lines = [f"# JM 收藏夹（{data['user']}）共 {data['total']} 部", ""]
    lines.append("| 序号 | 相册ID | 标题 | 作者 | 分类 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for i, it in enumerate(data["items"], 1):
        title = it["title"].replace("|", "\\|")
        lines.append(f"| {i} | {it['album_id']} | {title} | {it['author']} | {it['category']} |")
    path = os.path.join(BASE, "收藏列表.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


if __name__ == "__main__":
    data = fetch_all()
    md = write_markdown(data)
    print(f"OK total={data['total']} json={CACHE} md={md}")
