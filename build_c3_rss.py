#!/usr/bin/env python3
"""c3.011810.com 最新コメントを監視用RSSに変換する。投稿者名がある場合はスレッドページから拾う。"""
import re, html, urllib.request
from datetime import datetime, timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape

SRC = "https://c3.011810.com/index.cgi"
OUT = "c3-comments.xml"

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")

page = fetch(SRC)
items = []
for m in re.finditer(r'<a[^>]+href="(/index\.cgi\?cmd=list&bbs=([^"]+))"[^>]*>(.*?)</a>', page, re.S):
    href, bbs, inner = m.group(1), m.group(2), m.group(3)
    tm = re.search(r"PPNElapsedTime\(\s*'([^']+)'", inner)
    title = re.sub(r"<script.*?</script>", "", inner, flags=re.S)
    title = re.sub(r"<[^>]+>", "", title)
    title = html.unescape(title).strip().lstrip("📝").strip()
    if not title:
        continue
    items.append({"title": title, "bbs": bbs,
                  "link": "https://c3.011810.com" + html.unescape(href),
                  "ts": tm.group(1) if tm else "", "author": ""})

# スレッドページから投稿者名（👤）を時刻で突き合わせる
cache = {}
for it in items:
    if not it["ts"]:
        continue
    if it["bbs"] not in cache:
        try:
            cache[it["bbs"]] = fetch(it["link"])
        except Exception:
            cache[it["bbs"]] = ""
    thread = cache[it["bbs"]]
    # 投稿ブロック: 本文 ... 👤名前 ... ⏰YYYY/MM/DD(曜) HH:MM
    dt = datetime.fromisoformat(it["ts"])
    stamp = dt.strftime("%Y/%m/%d") + r"\([^)]*\)\s*" + dt.strftime("%H:%M")
    for pm in re.finditer(r"(?:👤\s*([^<⏰]+?)\s*)?(?:<[^>]+>\s*)*⏰\s*" + stamp, thread):
        if pm.group(1):
            it["author"] = html.unescape(re.sub(r"<[^>]+>", "", pm.group(1))).strip()
        break

now = format_datetime(datetime.now(timezone.utc))
out = ['<?xml version="1.0" encoding="UTF-8"?>',
       '<rss version="2.0"><channel>',
       '<title>810コメント 最新投稿（監視用）</title>',
       f'<link>{SRC}</link>',
       '<description>c3.011810.com 最新コメントの監視用フィード</description>',
       f'<lastBuildDate>{now}</lastBuildDate>']
for it in items:
    title = it["title"]
    out += ['<item>', f'<title>{escape(title)}</title>',
            f'<link>{escape(it["link"])}</link>',
            f'<guid isPermaLink="false">{escape(it["link"] + "#" + (it["ts"] or it["title"]))}</guid>']
    if it["author"]:
        out.append(f'<author>{escape(it["author"])}</author>')
    if it["ts"]:
        try:
            out.append(f'<pubDate>{format_datetime(datetime.fromisoformat(it["ts"]))}</pubDate>')
        except ValueError:
            pass
    out.append('</item>')
out.append('</channel></rss>')
open(OUT, "w", encoding="utf-8").write("\n".join(out))
named = sum(1 for i in items if i["author"])
print(f"{len(items)} items ({named} with author) -> {OUT}")

# --- Events RSS auto-collection (piggybacks this hourly workflow) ---
# The GitHub integration cannot create/edit workflow files, so the events
# builder runs from here once a day (10:xx JST) and commits events.xml
# itself. Failures here must never break the c3 feed above.
try:
    import subprocess as _sp
    from datetime import timedelta as _td, timezone as _tz
    _jst_now = datetime.now(_tz(_td(hours=9)))
    if _jst_now.hour == 10:
        _sp.run(["python3", "build_events_rss.py"], timeout=600, check=False)
    _sp.run(["git", "config", "user.name", "github-actions[bot]"], check=False)
    _sp.run(["git", "config", "user.email",
             "41898282+github-actions[bot]@users.noreply.github.com"], check=False)
    _sp.run(["git", "add", "c3-comments.xml", "events.xml"], check=False)
    _diff = _sp.run(["git", "diff", "--cached", "--quiet"], check=False)
    if _diff.returncode != 0:
        _sp.run(["git", "commit", "-m", "Update RSS feeds (auto)"], check=False)
        _sp.run(["git", "push"], timeout=120, check=False)
except Exception as _e:
    print("events auto-collection skipped:", _e)
