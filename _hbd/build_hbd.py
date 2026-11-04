#!/usr/bin/env python3
"""Build stryg.in/hbd (hbd.html) from the channel's long videos on YouTube.

    build_hbd.py             render hbd.html from episodes.json
    build_hbd.py --refresh   update episodes.json from YouTube first

--refresh needs no API key: it reads the channel's Videos tab (long videos only; Shorts have
their own tab), then each video's title from oEmbed and its date and length from the watch page.

In the site repo this lives in _hbd/ (Jekyll leaves underscore folders off the site), and the
hourly Action runs it with --refresh --out hbd.html.
"""
import argparse
import html
import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHANNEL = "https://www.youtube.com/@HowBillionairesDie"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36",
    "Accept-Language": "en",
}
VIDEO_ID = re.compile(r"[\w-]{11}")


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=20) as r:
        return r.read().decode("utf-8")


def channel_video_ids():
    """IDs on the Videos tab, newest first. The tab's first page holds about 30 videos."""
    page = get(CHANNEL + "/videos")
    data = json.loads(re.search(r"var ytInitialData = (\{.*?\});</script>", page, re.S).group(1))
    ids = []

    def walk(node):
        if isinstance(node, dict):
            for key, field in (("lockupViewModel", "contentId"), ("videoRenderer", "videoId")):
                item = node.get(key)
                vid = item.get(field) if isinstance(item, dict) else None
                if isinstance(vid, str) and VIDEO_ID.fullmatch(vid) and vid not in ids:
                    ids.append(vid)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    return ids


def video(vid):
    meta = json.loads(get(f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={vid}&format=json"))
    page = get(f"https://www.youtube.com/watch?v={vid}")
    published = re.search(r'"publishDate":"([^"]+)"', page).group(1)
    seconds = int(re.search(r'"lengthSeconds":"(\d+)"', page).group(1))
    return {"id": vid, "title": meta["title"], "published": published, "seconds": seconds}


def refresh(path):
    episodes = [video(vid) for vid in channel_video_ids()]
    if not episodes:
        raise SystemExit("No videos found on the Videos tab; episodes.json left as it was.")
    path.write_text(json.dumps(episodes, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return episodes


def day(iso):
    d = datetime.fromisoformat(iso).astimezone(timezone.utc)
    return f"{d.day} {d:%b %Y}"


def length(seconds):
    h, m, s = seconds // 3600, seconds % 3600 // 60, seconds % 60
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def fill(text, fields):
    for key, value in fields.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def render(episodes, template):
    """Newest episode on top; numbers follow upload order, oldest is 01."""
    oldest_first = sorted(episodes, key=lambda e: datetime.fromisoformat(e["published"]))
    rows = []
    for n, e in enumerate(oldest_first, 1):
        if not VIDEO_ID.fullmatch(e["id"]):
            raise SystemExit(f"Bad video id in episodes: {e['id']!r}")
        rows.append({"id": e["id"], "n": f"{n:02}", "title": html.escape(e["title"]), "date": day(e["published"]), "length": length(e["seconds"])})
    latest, *older = reversed(rows)

    index = re.search(r"<!--index-->\n(.*?)<!--/index-->\n", template, re.S)
    row = re.search(r"<!--row-->(.*?)<!--/row-->", index.group(1), re.S)
    if older:
        listed = "\n  ".join(fill(row.group(1), {"row_" + k: v for k, v in r.items()}) for r in older)
        page = template.replace(index.group(0), index.group(1).replace(row.group(0), listed))
    else:
        page = template.replace(index.group(0), "")
    return fill(page, latest)


def main():
    ap = argparse.ArgumentParser(description="Build stryg.in/hbd from the channel's long videos.")
    ap.add_argument("--refresh", action="store_true", help="update episodes.json from YouTube first")
    ap.add_argument("--episodes", type=Path, default=HERE / "episodes.json")
    ap.add_argument("--out", type=Path, default=HERE / "hbd.html")
    args = ap.parse_args()

    episodes = refresh(args.episodes) if args.refresh else json.loads(args.episodes.read_text(encoding="utf-8"))
    args.out.write_text(render(episodes, (HERE / "hbd.template.html").read_text(encoding="utf-8")), encoding="utf-8")
    newest = max(episodes, key=lambda e: datetime.fromisoformat(e["published"]))
    print(f"{args.out.name}: {len(episodes)} episode(s), newest {newest['id']} {newest['title']!r}")


if __name__ == "__main__":
    main()
