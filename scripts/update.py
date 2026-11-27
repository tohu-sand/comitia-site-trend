#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Append newly published COMITIA circle lists to the DATA array in index.html.

Looks for https://www.comitia.co.jp/history/{N}list.html for the events after the
latest one already in DATA, counts each circle's registered URL by site type, and
appends one row per new event. Nothing else in index.html is touched.

Usage:
    python scripts/update.py index.html            # update in place
    python scripts/update.py index.html --dry-run  # only report what would be added

When run in GitHub Actions it writes `changed` and `events` to $GITHUB_OUTPUT.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from html.parser import HTMLParser
from urllib.parse import urlsplit

BASE = "https://www.comitia.co.jp/history/"
USER_AGENT = "Mozilla/5.0 (compatible; comitia-site-trend-updater)"
MARK = "const DATA = "
META_KEYS = ("event", "date", "circles", "with_site")

# ---------------------------------------------------------------- classification

def host_of(u):
    u = u.strip()
    if "://" not in u:
        u = "http://" + u
    return (urlsplit(u).hostname or "").lower().removeprefix("www.").rstrip(".")


def is_(h, *doms):  # exact domain or any subdomain
    return any(h == d or h.endswith("." + d) for d in doms)


BLOG = ["ameblo.jp", "blog.livedoor.jp", "livedoor.blog", "livedoor.biz", "blog.jp", "doorblog.jp",
        "blog.goo.ne.jp", "hatenablog.com", "hatenablog.jp", "hateblo.jp", "hatenadiary.jp",
        "hatenadiary.org", "hatenadiary.com", "d.hatena.ne.jp", "jugem.jp", "jugem.cc", "seesaa.net",
        "blog.shinobi.jp", "sblo.jp", "exblog.jp", "plaza.rakuten.co.jp", "cocolog-nifty.com",
        "blogspot.com", "blogspot.jp", "wordpress.com", "webry.info", "ss-blog.jp", "blog.so-net.ne.jp",
        "muragon.com", "blog.ocn.ne.jp", "yaplog.jp", "blog.ap.teacup.com", "blog.crooz.jp",
        "fc2blog.us", "fc2blog.net", "blog.fc2.com", "diary.to", "dreamlog.jp", "blog.excite.co.jp",
        "blogs.yahoo.co.jp", "blog.naver.com", "tea-nifty.com", "air-nifty.com", "way-nifty.com",
        "cocolog-wbs.com", "blog.sakura.ne.jp", "anime-blog.jp", "blog.kuruten.jp", "jp.bloguru.com", "sizu.me"]
SHOP = ["ci-en.dlsite.com", "ci-en.net", "dlsite.com", "melonbooks.co.jp", "toranoana.jp",
        "toranoana.shop", "minne.com", "creema.jp", "thebase.in", "base.shop", "theshop.jp",
        "base.ec", "buyshop.jp", "shopselect.net", "official.ec", "stores.jp", "storeinfo.jp",
        "skeb.jp", "patreon.com", "ko-fi.com", "suzuri.jp", "gumroad.com", "alice-books.com",
        "comiczin.jp", "shop.comiczin.jp", "iichi.com", "tetote-market.jp", "dmm.co.jp", "dmm.com",
        "amazon.co.jp", "amzn.to", "amzn.asia", "rakuten.co.jp", "mercari.com", "jp.mercari.com",
        "fanbox.pixiv.net", "pictspace.net", "booklive.jp", "kindle", "bookwalker.jp", "fanme.link",
        "itch.io", "steampowered.com", "melonbooks.com", "gamemarket.jp", "dlsite.net"]
OTHER = ["t.co", "facebook.com", "fb.com", "threads.net", "threads.com", "tiktok.com",
         "mstdn.jp", "pawoo.net", "fedibird.com", "mastodon.social", "nicovideo.jp",
         "nico.ms", "kakuyomu.jp", "syosetu.com", "alphapolis.co.jp", "estar.jp", "manga-no.com",
         "scrapbox.io", "cosense.io", "circle.ms", "foriio.com", "fori.io", "profcard.info", "aboutme.style",
         "piku.page", "artstation.com", "deviantart.com", "behance.net", "poipiku.com", "pictbland.net",
         "privatter.net", "fusetter.com", "tinami.com", "nijie.info", "horne.red", "pictsquare.net",
         "comic-days.com", "twitch.tv", "soundcloud.com", "bandcamp.com", "nana-music.com",
         "linkedin.com", "discord.gg", "discord.com", "line.me", "lin.ee", "bit.ly", "goo.gl",
         "comitia.co.jp", "comitia-webcatalog.net", "webcatalog.circle.ms", "pixivision.net",
         "sketch.pixiv.net", "linkco.re", "bio.link", "solo.to", "lnk.bio", "linkbio.co", "tapbio.net",
         "flowlink.jp", "profu.link", "instabio.cc", "taplink.cc", "skima.jp", "coconala.com",
         "vgen.co", "picrew.me", "bilibili.com", "weibo.com", "lofter.com", "x.gd", "tunecore.co.jp",
         "spotify.com", "music.apple.com", "nizima.com", "booth.pixiv.net", "comic-walker.com",
         "shonenjumpplus.com", "comico.jp", "mangahot.jp", "pocket.shonenmagazine.com", "creatorsbank.com",
         "bento.me", "emotionflow.com", "bio.site", "twpf.jp"]
MISSKEY = ["misskey.io", "misskey.design", "misskey.art", "oekakiskey.com", "nijimiss.moe"]

CATS = [  # key, matcher (checked in order; the first match wins)
    ("twitter",   lambda h: is_(h, "twitter.com")),
    ("x",         lambda h: is_(h, "x.com")),
    ("instagram", lambda h: is_(h, "instagram.com", "instagr.am")),
    ("litlink",   lambda h: is_(h, "lit.link")),
    ("fanbox",    lambda h: is_(h, "fanbox.cc") or h == "fanbox.pixiv.net"),
    ("booth",     lambda h: is_(h, "booth.pm")),
    ("pixiv",     lambda h: is_(h, "pixiv.net", "pixiv.me") and not is_(h, "sketch.pixiv.net", "pixivision.net")),
    ("tumblr",    lambda h: is_(h, "tumblr.com")),
    ("potofu",    lambda h: is_(h, "potofu.me")),
    ("xfolio",    lambda h: is_(h, "xfolio.jp")),
    ("note",      lambda h: is_(h, "note.com", "note.mu")),
    ("youtube",   lambda h: is_(h, "youtube.com", "youtu.be")),
    ("bluesky",   lambda h: is_(h, "bsky.app", "bsky.social")),
    ("misskey",   lambda h: is_(h, *MISSKEY)),
    ("fantia",    lambda h: is_(h, "fantia.jp")),
    ("linktree",  lambda h: is_(h, "linktr.ee", "linktree.com")),
    ("blog",      lambda h: is_(h, *BLOG) or bool(re.search(r"(^|\.)blog\d*\.fc2\.com$", h))),
    ("shop",      lambda h: is_(h, *SHOP)),
    ("other",     lambda h: is_(h, *OTHER) or h == ""),
    ("hp",        lambda h: True),
]
CAT_KEYS = [k for k, _ in CATS] + ["none"]


def classify(url):
    h = host_of(url)
    for key, match in CATS:
        if match(h):
            return key

# ---------------------------------------------------------------- fetching / parsing

def fetch(url, tries=3):
    """Return the page text, or None when the server answers 404."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except urllib.error.URLError as e:
            err = e
        if attempt < tries:
            time.sleep(5 * attempt)
    raise RuntimeError(f"could not fetch {url}: {err}")


class CircleListParser(HTMLParser):
    """Rows of <table id="circle_list">: [space, name] cells plus the row's link, if any."""

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table" and a.get("id") == "circle_list":
            self.depth += 1
        elif self.depth and tag == "tr":
            self.row = {"cells": [], "hrefs": []}
        elif self.depth and self.row is not None and tag == "td":
            self.cell = []
        elif self.depth and self.row is not None and tag == "a" and a.get("href"):
            self.row["hrefs"].append(a["href"].strip())

    def handle_endtag(self, tag):
        if tag == "table" and self.depth:
            self.depth -= 1
        elif self.depth and tag == "td" and self.cell is not None:
            self.row["cells"].append("".join(self.cell).strip())
            self.cell = None
        elif self.depth and tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def count_list(html):
    p = CircleListParser()
    p.feed(html)
    circles = [r for r in p.rows if len(r["cells"]) >= 2]  # header rows have one cell
    counts = Counter()
    for c in circles:
        counts[classify(c["hrefs"][0]) if c["hrefs"] else "none"] += 1
    return len(circles), counts


def history_info(html):
    """{event number: (YYYY-MM-DD, announced circle count or None)} from the history index page."""
    info = {}
    pat = re.compile(r'heading_2">COMITIA(\d+)<br>\s*<span>(\d{4})年(\d{1,2})月(\d{1,2})日([^<]*)')
    for m in pat.finditer(html):
        n = int(m.group(1))
        date = f"{m.group(2)}-{int(m.group(3)):02d}-{int(m.group(4)):02d}"
        announced = re.search(r"参加:(\d+)", m.group(5))
        info[n] = (date, int(announced.group(1)) if announced else None)
    return info

# ---------------------------------------------------------------- main

def set_output(**kv):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("index", help="path to index.html")
    ap.add_argument("--lookahead", type=int, default=3,
                    help="how many event numbers after the latest one to try (skips cancelled events)")
    ap.add_argument("--dry-run", action="store_true", help="report only; do not write index.html")
    args = ap.parse_args()

    with open(args.index, encoding="utf-8", newline="") as f:
        text = f.read()
    if text.count(MARK) != 1:
        sys.exit(f"::error::expected exactly one '{MARK}' in {args.index}")
    start = text.index(MARK) + len(MARK)
    rows, end = json.JSONDecoder().raw_decode(text, start)

    keys = list(rows[-1].keys())
    missing = [k for k in CAT_KEYS if k not in keys]
    if missing:
        sys.exit(f"::error::DATA rows lack columns the classifier produces: {missing}")

    latest = max(r["event"] for r in rows)
    print(f"Latest event in DATA: COMITIA{latest}")

    new_rows, history = [], None
    for n in range(latest + 1, latest + 1 + args.lookahead):
        url = f"{BASE}{n}list.html"
        html = fetch(url)
        if html is None:
            print(f"COMITIA{n}: no list yet ({url} -> 404)")
            continue
        total, counts = count_list(html)
        if total == 0:
            sys.exit(f"::error::COMITIA{n}: {url} exists but no circles were parsed; the page layout may have changed")
        if history is None:
            history = history_info(fetch(BASE) or "")
        if n not in history:
            print(f"::warning::COMITIA{n}: list found but its date is not on {BASE} yet; will retry next run")
            break
        date, announced = history[n]
        if announced and abs(announced - total) > max(2, announced * 0.01):
            print(f"::warning::COMITIA{n}: parsed {total} circles but the history page says {announced}")
        row = {"event": n, "date": date, "circles": total, "with_site": total - counts["none"]}
        row.update({k: counts.get(k, 0) for k in keys if k not in META_KEYS})
        new_rows.append({k: row[k] for k in keys})
        print(f"COMITIA{n} ({date}): {total} circles, {row['with_site']} with a site -> "
              + ", ".join(f"{k}={row[k]}" for k in keys if k not in META_KEYS and row[k]))
        time.sleep(2)

    if not new_rows:
        print("No new lists.")
        set_output(changed="false", events="")
        return

    added = ",".join(str(r["event"]) for r in new_rows)
    if args.dry_run:
        print(f"Dry run: would add COMITIA{added}")
        set_output(changed="false", events=added)
        return

    rows.extend(new_rows)
    rows.sort(key=lambda r: r["event"])
    data = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    with open(args.index, "w", encoding="utf-8", newline="") as f:
        f.write(text[:start] + data + text[end:])
    print(f"::notice::Added COMITIA{added} to {args.index}")
    set_output(changed="true", events=added)


if __name__ == "__main__":
    main()
