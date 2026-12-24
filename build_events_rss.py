#!/usr/bin/env python3
"""Build events.xml from curated events.json plus auto-collected official posts.

Auto sources (no API keys):
- SWEAT ACTIVE official site top page -> information posts
- X syndication timelines for official shop/facility accounts
- G-Selection official site top page news text

Curated events in events.json win: an auto item on the same date from the
same venue/account is skipped. Past events are dropped.
"""
import html
import os
import json
import re
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
JST = timezone(timedelta(hours=9))
TODAY = datetime.now(JST).date()
UA = {"User-Agent": "Mozilla/5.0 (compatible; north-events-rss/1.0)"}

X_ACCOUNTS = {
    "BIGGEST_Sapporo": ("BIGGEST", "札幌", "商業系ハッテン場イベント"),
    "LHB2z": ("LHB札幌", "札幌・すすきの", "商業系ハッテン場イベント"),
    "carlos_mkk": ("BAT ON", "札幌・すすきの", "ゲイバーイベント"),
    "kaeOrb": ("Bar Orb", "札幌・すすきの", "ミックスバーイベント"),
    "bili_sapporo": ("Believe×Believe札幌店", "札幌・すすきの", "ミックスバーイベント"),
    "nostlg2003": ("Nostalgie…", "札幌・すすきの", "ゲイバーイベント"),
    "SanteSapporo": ("Santé", "札幌・すすきの", "ゲイバーイベント"),
}

EVENT_WORDS = [
    "イベント", "テーマ", "周年", "クリスマス", "年越し", "大晦日", "元旦",
    "パーティー", "party", "営業", "開催", "特別", "企画", "プレゼント",
    "キャッシュバック", "割引", "無料", "ドレスコード", "スタイル",
]
SKIP_WORDS = ["通常営業", "本日も営業", "オープンしました", "閉店しました"]


def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "ignore")


def strip_tags(s):
    s = re.sub(r"<script.*?</script>", " ", s, flags=re.S)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def future_dates(text):
    """Yield future dates mentioned as M/D, M月D日, YYYY/M/D in text."""
    out = []
    for m in re.finditer(r"(?:(20\d\d)[/\-年])?\s*(\d{1,2})[/月](\d{1,2})日?", text):
        year = int(m.group(1)) if m.group(1) else TODAY.year
        try:
            d = date(year, int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
        if d < TODAY - timedelta(days=1):
            # Dec post mentioning Jan dates means next year
            if not m.group(1) and TODAY.month == 12 and d.month == 1:
                d = date(year + 1, d.month, d.day)
            else:
                continue
        if d <= TODAY + timedelta(days=120):
            out.append(d)
    return sorted(set(out))


def sweat_items():
    items = []
    try:
        top = fetch("https://www.sweat-active.fun/top")
    except Exception as e:
        print("sweat top fetch failed:", e)
        return items
    urls = sorted(set(re.findall(r"https://sweat-active\.fun/information/posts/\d+", top)))
    for url in urls:
        try:
            page = fetch(url)
        except Exception as e:
            print("sweat post fetch failed:", url, e)
            continue
        title_m = re.search(r"<title>(.*?)</title>", page, re.S)
        title = strip_tags(title_m.group(1)) if title_m else "SWEAT ACTIVE お知らせ"
        title = re.sub(r"\s*[-|].*$", "", title).strip() or "SWEAT ACTIVE お知らせ"
        text = strip_tags(page)
        # Drop site header/footer: keep from the second title occurrence
        idx = text.find(title, len(title))
        if idx > 0:
            text = text[idx + len(title):]
        text = text.split("トップへ戻る")[0].strip()
        text = re.sub(r"^\d{4}/\d{1,2}/\d{1,2}\s*", "", text)
        dates = [d for d in future_dates(text) if d >= TODAY]
        if not dates:
            continue
        d = dates[0]
        items.append({
            "id": f"auto-sweat-{url.rsplit('/',1)[-1]}-{d.isoformat()}",
            "title": f"SWEAT ACTIVE {title}" if "SWEAT" not in title else title,
            "date": d.isoformat(), "time": "", "area": "札幌・すすきの",
            "venue": "SWEAT ACTIVE", "category": "商業系ハッテン場イベント",
            "description": text[:400] + " 詳細は公式サイトで確認してください。",
            "link": url, "source": "SWEAT ACTIVE公式サイト", "auto": True,
        })
    return items


def x_items():
    items = []
    for account, (venue, area, category) in X_ACCOUNTS.items():
        time.sleep(5)
        page = None
        for attempt in range(2):
            try:
                page = fetch(f"https://syndication.twitter.com/srv/timeline-profile/screen-name/{account}")
                break
            except Exception as e:
                print("x fetch failed:", account, e)
                time.sleep(10)
        if page is None:
            continue
        m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', page, re.S)
        if not m:
            print("x no data:", account)
            continue
        try:
            data = json.loads(m.group(1))
            entries = data["props"]["pageProps"]["timeline"]["entries"]
        except Exception as e:
            print("x parse failed:", account, e)
            continue
        for entry in entries:
            tweet = entry.get("content", {}).get("tweet", {})
            text = tweet.get("full_text") or tweet.get("text") or ""
            tid = tweet.get("id_str") or ""
            created = tweet.get("created_at") or ""
            if not text or not tid:
                continue
            try:
                created_d = datetime.strptime(created, "%a %b %d %H:%M:%S %z %Y").date()
            except Exception:
                created_d = TODAY
            if created_d < TODAY - timedelta(days=21):
                continue
            if any(w in text for w in SKIP_WORDS) and "イベント" not in text:
                continue
            if not any(w in text for w in EVENT_WORDS):
                continue
            dates = [d for d in future_dates(text) if d >= TODAY]
            if not dates:
                continue
            d = dates[0]
            first = text.strip().split("\n")[0][:60]
            items.append({
                "id": f"auto-x-{tid}",
                "title": f"{venue} {first}",
                "date": d.isoformat(), "time": "", "area": area,
                "venue": venue, "category": category,
                "description": re.sub(r"https://t\.co/\S+", "", text).strip()[:500]
                               + " 詳細は公式Xで確認してください。",
                "link": f"https://x.com/{account}/status/{tid}",
                "source": f"{venue}公式X", "auto": True,
            })
    return items


def gselection_items():
    items = []
    try:
        page = fetch("https://www.g-selection.jp/")
    except Exception as e:
        print("g-selection fetch failed:", e)
        return items
    text = strip_tags(page)
    for m in re.finditer(r"[^。]{0,80}(?:イベント|キャンペーン|特別企画)[^。]{0,120}", text):
        snippet = m.group(0).strip()
        dates = [d for d in future_dates(snippet) if d >= TODAY]
        if not dates:
            continue
        d = dates[0]
        items.append({
            "id": f"auto-gsel-{d.isoformat()}-{abs(hash(snippet)) % 99999}",
            "title": f"ジーセレクション {snippet[:50]}",
            "date": d.isoformat(), "time": "", "area": "札幌・すすきの",
            "venue": "ジーセレクション", "category": "オイルトリートメント",
            "description": snippet + " 詳細は公式サイトで確認してください。",
            "link": "https://www.g-selection.jp/", "source": "ジーセレクション公式サイト",
            "auto": True,
        })
    return items


def main():
    curated = json.loads((BASE / "events.json").read_text())["events"]
    curated = [e for e in curated if e["date"] >= (TODAY - timedelta(days=1)).isoformat()]
    seen = {(e["date"], e["venue"]) for e in curated}
    seen_links = {e["link"] for e in curated}
    events = list(curated)
    auto = sweat_items() + ([] if os.environ.get('SKIP_X') else x_items()) + gselection_items()
    for item in auto:
        if (item["date"], item["venue"]) in seen or item["link"] in seen_links:
            continue
        seen.add((item["date"], item["venue"]))
        seen_links.add(item["link"])
        events.append(item)
    events.sort(key=lambda e: (e["date"], e["title"]))

    items_xml = ""
    for e in events:
        pub = datetime.fromisoformat(e["date"] + "T09:00:00+09:00").astimezone(timezone.utc)
        desc = f"{e['date']} {e.get('time','')}／{e['area']}／{e['venue']}。{e['description']}"
        items_xml += f"""    <item>
      <title>{html.escape(e['title'])}</title>
      <link>{html.escape(e['link'])}</link>
      <guid isPermaLink="false">{html.escape(e['id'])}</guid>
      <pubDate>{pub.strftime('%a, %d %b %Y %H:%M:%S GMT')}</pubDate>
      <category>{html.escape(e['category'])}</category>
      <description>{html.escape(desc)}</description>
    </item>
"""
    out_path = BASE / "events.xml"
    old = out_path.read_text() if out_path.exists() else ""
    old_items = re.search(r"(<item>.*</item>)", old, re.S)
    if old_items and old_items.group(1).strip() == items_xml.strip():
        print(f"unchanged events={len(events)}")
        return
    now = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
    rss = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>北海道ゲイ・LGBTQイベント情報</title>
    <link>https://northpls.com/</link>
    <description>北海道のゲイバーイベント、プライド、交流会、LGBTQ関連イベントの新着情報です。</description>
    <language>ja</language>
    <lastBuildDate>{now}</lastBuildDate>
{items_xml}  </channel>
</rss>
"""
    out_path.write_text(rss)
    print(f"updated events={len(events)} auto={sum(1 for e in events if e.get('auto'))}")


if __name__ == "__main__":
    main()
