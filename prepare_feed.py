"""Publish compact RSS with genuine German HoYoLAB text and designated covers."""
import datetime as dt
import email.utils
import html
import json
import re
import textwrap
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse, parse_qs, urlunparse
from langdetect import DetectorFactory, detect_langs, LangDetectException

DetectorFactory.seed = 0
M = "{http://search.yahoo.com/mrss/}"
T = "{https://github.com/Duygu39/teyvat-news-de}"
ET.register_namespace("media", M[1:-1])
ET.register_namespace("teyvat", T[1:-1])
NOW = dt.datetime.now(dt.timezone.utc)
# Verified official 7.3 Trailer artwork, 1200 x 675, no localized event text.
# https://genshin.hoyoverse.com/en/news/detail/167646
KEY_ART = {"7.3": "https://fastcdn.hoyoverse.com/content-v2/hk4e/167646/a191483fa70d17eec90b5b126717d504_5439607903165845821.jpg"}
VERSION_RE = re.compile(r"\bVersion\s+(\d+\.\d+)\b", re.I)
UPDATE_RE = re.compile(r"^Erläuterungen zur Aktualisierung auf Version\s+(\d+\.\d+)\b", re.I)
TECH_RE = re.compile(r"Anleitung|Editor|Tutorial|Benutzeroberfläche|Problembehebung|Talent.Kolumne|Aufladezentrum", re.I)

def official_https(value):
    p = urlparse(value)
    return p.scheme == "https" and any(
        p.hostname == host or (p.hostname or "").endswith("." + host)
        for host in ("hoyolab.com", "hoyoverse.com", "mihoyo.com")
    ) and not p.username and not p.password

def image_url(value):
    if not isinstance(value, str) or not official_https(value):
        return ""
    p = urlparse(value)
    if re.search(r"divider_config|(?:^|/)(?:line_\d+|icon|avatar|separator|divider)(?:[._/]|$)", p.path, re.I):
        return ""
    if not re.search(r"\.(?:png|jpe?g|webp|gif)$", p.path, re.I):
        return ""
    # HoYoLAB's transform query can fail for direct links. Use the same
    # original public file whenever the only query parameter is resizing.
    if p.hostname == "upload-os-bbs.hoyolab.com" and set(parse_qs(p.query)) <= {"x-oss-process"}:
        return urlunparse(p._replace(query="", fragment=""))
    return value

class ArticleHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text = []
        self.images = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        if tag in ("p", "div", "br", "li", "h1", "h2", "h3"):
            self.text.append(" ")
        if tag == "img":
            a = dict(attrs)
            url = image_url(a.get("src") or a.get("data-src") or "")
            if url and url not in self.images:
                self.images.append(url)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        if tag in ("p", "div", "li", "h1", "h2", "h3"):
            self.text.append(" ")

    def handle_data(self, data):
        if not self.skip:
            self.text.append(data)

    def plain(self):
        return " ".join(html.unescape("".join(self.text)).split())

def parse_html(value):
    p = ArticleHTML()
    p.feed(value or "")
    return p

def probability(value, lang):
    try:
        return next((x.prob for x in detect_langs(value) if x.lang == lang), 0.0)
    except LangDetectException:
        return 0.0

def article_date(item):
    value = item.get("date_published", "")
    try:
        date = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if date.tzinfo is not None:
            return date.astimezone(dt.timezone.utc)
    except (ValueError, AttributeError):
        pass
    return None

def article_link(value):
    if official_https(value):
        match = re.search(r"/article/(\d+)(?:/|$)", urlparse(value).path)
        if match:
            return "https://www.hoyolab.com/article/" + match.group(1)
    return ""

def excerpt(text):
    text = re.sub(r"^(?:Hallo|Olah|Lieber|Liebe|Werter|Werte|Grüße)\s*,?\s+(?:liebe[rn]?\s+)?Reisende[rn]?[!~,.]*\s*", "", text, flags=re.I)
    text = text.strip(" -–")
    section = re.search(r"\s+(?:[-–]\s*)?(?:Aktionszeitraum|Teilnahmebedingungen|Aktionsbelohnungen|Wunschzeit|Eventzeitraum|Aktionsdauer)\b", text, re.I)
    if section and len(text[:section.start()].split()) >= 8 and text[:section.start()].rstrip().endswith((".", "!", "?")):
        text = text[:section.start()].rstrip()
    parts = re.split(r"(?<=[.!?])\s+", text)
    selected = []
    for part in parts:
        candidate = " ".join(selected + [part])
        if len(candidate.split()) > 25 or len(candidate) > 240:
            break
        selected.append(part)
    if selected and selected[-1].endswith((".", "!", "?")):
        return " ".join(selected)
    words = text.split()
    short = textwrap.shorten(" ".join(words[:25]), width=240, placeholder="…")
    if len(words) > 25 and not short.endswith("…"):
        short += "…"
    return short

def add(parent, tag, value, **attrs):
    child = ET.SubElement(parent, tag, attrs)
    child.text = value
    return child

def main():
    source = json.loads(Path(".work/genshin.json").read_text(encoding="utf-8"))
    if not str(source.get("language", "")).lower().startswith("de"):
        raise SystemExit("Unexpected source language")
    candidates = []
    for entry in source.get("items", []):
        date = article_date(entry)
        link = article_link(entry.get("url", ""))
        title = parse_html(entry.get("title", "")).plain()
        content = parse_html(entry.get("content_html", ""))
        summary = parse_html(entry.get("summary", ""))
        body = content.plain() or summary.plain()
        if not date or not link or not title or not body:
            continue
        if probability(title + " " + body[:3500], "de") < 0.80:
            continue
        if len(re.findall(r"\w+", title)) >= 5 and probability(title, "en") > 0.85:
            continue
        if len(body) >= 100 and probability(body[:3500], "de") < 0.65:
            continue
        short = excerpt(body)
        if len(short) >= 70 and probability(short, "de") < 0.55:
            continue
        # The JSON writer exposes the publisher's actual cover_list[0].
        # Never choose an arbitrary inline screenshot instead of the cover.
        cover = image_url(entry.get("image", ""))
        if TECH_RE.search(title) and cover in content.images:
            cover = ""
        candidates.append((date, link, title, short, cover, body))

    unique = {}
    for item in sorted(candidates, reverse=True):
        unique.setdefault(item[1], item)
    items = list(unique.values())[:75]
    if len(items) < 3 or items[0][0] < NOW - dt.timedelta(days=21):
        raise SystemExit("Too few recent verified German articles; keeping previous feed")

    # Learn future version artwork from named official version-update covers.
    # This prevents an old 7.3 image from being used for later versions.
    art = dict(KEY_ART)
    releases = []
    for date, link, title, short, cover, body in items:
        match = UPDATE_RE.match(title)
        if match:
            version = match.group(1)
            releases.append((date, version))
            if cover:
                art.setdefault(version, cover)
    releases.sort(reverse=True)

    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    add(channel, "title", "Genshin Impact – Neuigkeiten (Deutsch)")
    add(channel, "link", "https://www.hoyolab.com")
    add(channel, "description", "Kurze deutschsprachige Auszüge offizieller HoYoLAB-Meldungen.")
    add(channel, "language", "de-de")
    add(channel, "lastBuildDate", email.utils.format_datetime(items[0][0], usegmt=True))
    cover_count = fallback_count = 0
    for date, url, title, short, cover, body in items:
        item = ET.SubElement(channel, "item")
        add(item, "title", title)
        # Keep the canonical GUID unchanged (deduplication), but open German.
        add(item, "link", url + "?lang=de-de")
        add(item, "guid", url, isPermaLink="true")
        add(item, "pubDate", email.utils.format_datetime(date, usegmt=True))
        add(item, T + "datum", date.strftime("%d.%m.%Y"))
        add(item, "author", "HoYoLAB")
        version_match = VERSION_RE.search(title + " " + body[:500])
        version = version_match.group(1) if version_match else next(
            (v for released, v in releases if released <= date), ""
        )
        image = cover or art.get(version, "")
        if cover:
            cover_count += 1
            label = "Offizielles Artikelcover"
        elif image:
            fallback_count += 1
            label = "Offizielles Versionsmotiv " + version
        else:
            label = ""
        add(item, T + "bildquelle", label)
        image_html = '<img src="' + html.escape(image, quote=True) + '" alt="' + html.escape(label, quote=True) + '">' if image else ""
        add(item, "description", image_html + "<p>" + html.escape(short) + "</p>")
        if image:
            ET.SubElement(item, M + "thumbnail", {"url": image})
    ET.indent(rss, space="  ")
    temp = Path("genshin.xml.tmp")
    ET.ElementTree(rss).write(temp, encoding="utf-8", xml_declaration=True)
    ET.parse(temp)
    temp.replace("genshin.xml")
    print(f"Published {len(items)} German entries; {cover_count} official covers; {fallback_count} matching version motifs; {len(items)-cover_count-fallback_count} intentionally without image.")

if __name__ == "__main__":
    main()
