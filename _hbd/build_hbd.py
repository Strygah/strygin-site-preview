#!/usr/bin/env python3
"""Build stryg.in/hbd (hbd.html) from the channel's long videos on YouTube.

    build_hbd.py             render hbd.html from episodes.json
    build_hbd.py --refresh   update episodes.json from YouTube first

--refresh needs no API key: it reads the channel's Videos tab (long videos only; Shorts have
their own tab) and each video's title from oEmbed. Dates and lengths, once in episodes.json,
are kept. A new video's date and length come from its watch page, or, where YouTube blocks the
watch page (it does on GitHub's servers), from the length and age the Videos tab shows.

In the site repo this lives in _hbd/ (Jekyll leaves underscore folders off the site), and the
hourly Action runs it with --refresh --out hbd.html.
"""
import argparse
import html
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHANNEL = "https://www.youtube.com/@HowBillionairesDie"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36",
    "Accept-Language": "en",
    # YouTube's consent choice "reject all", so a runner in the EU doesn't get the consent page instead.
    "Cookie": "SOCS=CAI",
}
VIDEO_ID = re.compile(r"[\w-]{11}")
CLOCK = re.compile(r"\d{1,2}(?::\d{2}){1,2}")
AGO = re.compile(r"(\d+) (second|minute|hour|day|week|month|year)s? ago")
UNIT_SECONDS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 604800, "month": 2629800, "year": 31557600}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=20) as r:
        return r.read().decode("utf-8")


def strings(node):
    if isinstance(node, dict):
        for value in node.values():
            yield from strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from strings(value)
    elif isinstance(node, str):
        yield node


def channel_videos():
    """The Videos tab, newest first: {id: (length shown, age shown)}. Its first page holds about 30 videos.
    Now and then YouTube answers GitHub's servers without the page data, so this tries three times."""
    page = ""
    for attempt in range(3):
        if attempt:
            time.sleep(15)
        try:
            page = get(CHANNEL + "/videos")
        except urllib.error.URLError as e:
            page = f"<title>{e}</title>"
            continue
        initial = re.search(r"var ytInitialData = (\{.*?\});</script>", page, re.S)
        if initial:
            break
    else:
        title = re.search(r"<title>(.*?)</title>", page, re.S)
        raise SystemExit(f"Videos tab came back without its data 3 times (page title {title.group(1).strip() if title else None!r}); episodes.json left as it was.")
    data = json.loads(initial.group(1))
    found = {}

    def walk(node):
        if isinstance(node, dict):
            for key, field in (("lockupViewModel", "contentId"), ("videoRenderer", "videoId")):
                item = node.get(key)
                vid = item.get(field) if isinstance(item, dict) else None
                if isinstance(vid, str) and VIDEO_ID.fullmatch(vid) and vid not in found:
                    texts = list(strings(item))
                    found[vid] = (next((t for t in texts if CLOCK.fullmatch(t)), None), next((m for m in map(AGO.search, texts) if m), None))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    return found


def seconds_of(clock):
    total = 0
    for part in clock.split(":"):
        total = total * 60 + int(part)
    return total


def video(vid, shown, known):
    try:
        title = json.loads(get(f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={vid}&format=json"))["title"]
    except (urllib.error.URLError, KeyError, ValueError):
        if not known:
            raise SystemExit(f"No title for {vid}; episodes.json left as it was.")
        title = known["title"]
    if known:
        return {"id": vid, "title": title, "published": known["published"], "seconds": known["seconds"]}

    try:
        page = get(f"https://www.youtube.com/watch?v={vid}")
    except urllib.error.URLError:
        page = ""
    date, secs = re.search(r'"publishDate":"([^"]+)"', page), re.search(r'"lengthSeconds":"(\d+)"', page)
    if date and secs:
        return {"id": vid, "title": title, "published": date.group(1), "seconds": int(secs.group(1))}
    clock, ago = shown
    if clock and ago:
        published = datetime.now(timezone.utc) - timedelta(seconds=int(ago.group(1)) * UNIT_SECONDS[ago.group(2)])
        return {"id": vid, "title": title, "published": published.isoformat(timespec="seconds"), "seconds": seconds_of(clock)}
    print(f"Skipped {vid}: no date or length yet (an upcoming premiere?)")
    return None


def refresh(path):
    known = {e["id"]: e for e in json.loads(path.read_text(encoding="utf-8"))} if path.exists() else {}
    episodes = [e for e in (video(vid, info, known.get(vid)) for vid, info in channel_videos().items()) if e]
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
