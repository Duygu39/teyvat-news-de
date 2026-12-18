"""Validate genuine German HoYoLAB entries and publish a compact RSS feed."""
import datetime as dt
import email.utils
import html
import re
import textwrap
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse
from langdetect import DetectorFactory, detect_langs, LangDetectException

DetectorFactory.seed = 0
A = "{http://www.w3.org/2005/Atom}"
M = "{http://search.yahoo.com/mrss/}"
ET.register_namespace("media", M[1:-1])
SELF = "https://raw.githubusercontent.com/Duygu39/teyvat-news-de/main/genshin.xml"
NOW = dt.datetime.now(dt.timezone.utc)

def official_https(url):
    p = urlparse(url)
    return p.scheme == "https" and any(
        p.hostname == host or (p.hostname or "").endswith("." + host)
        for host in ("hoyolab.com", "hoyoverse.com", "mihoyo.com")
    ) and not p.username and not p.password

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
            url = a.get("src") or a.get("data-src") or ""
            if (official_https(url) and url not in self.images
                and not re.search(r"divider_config|(?:^|/)(?:line_\d+|icon|avatar|separator|divider)(?:[._/]|$)", urlparse(url).path, re.I)):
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

def as_html(element):
    if element is None:
        return ""
    return (element.text or "") + "".join(ET.tostring(child, encoding="unicode") for child in element)

def parse_html(value):
    p = ArticleHTML()
    p.feed(value)
    return p

def probability(value, lang):
    try:
        return next((x.prob for x in detect_langs(value) if x.lang == lang), 0.0)
    except LangDetectException:
        return 0.0

def article_date(entry):
    for name in ("published", "updated"):
        value = entry.findtext(A + name) or ""
        try:
            date = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
            if date.tzinfo is not None:
                return date.astimezone(dt.timezone.utc)
        except ValueError:
            pass
    return None

def article_link(entry):
    for link in entry.findall(A + "link"):
        url = link.get("href", "")
        p = urlparse(url)
        if official_https(url) and link.get("rel", "alternate") == "alternate":
            match = re.search(r"/article/(\d+)(?:/|$)", p.path)
            if match:
                return "https://www.hoyolab.com/article/" + match.group(1)
    return ""

def excerpt(text):
    # A short excerpt, not a copy of the complete article.
    words = text.split()
    short = " ".join(words[:25])
    short = textwrap.shorten(short, width=240, placeholder="…")
    if len(words) > 25 and not short.endswith("…"):
        short += "…"
    return short

def add(parent, tag, value, **attrs):
    child = ET.SubElement(parent, tag, attrs)
    child.text = value
    return child

def main():
    source = ET.parse(".work/genshin.xml").getroot()
    if source.tag != A + "feed":
        raise SystemExit("Expected Atom from HoYoLAB generator")
    lang = source.get("{http://www.w3.org/XML/1998/namespace}lang", "")
    if lang and not lang.lower().startswith("de"):
        raise SystemExit("Unexpected source language: " + lang)
    candidates = []
    for entry in source.findall(A + "entry"):
        date = article_date(entry)
        link = article_link(entry)
        title = parse_html(as_html(entry.find(A + "title"))).plain()
        content = parse_html(as_html(entry.find(A + "content")))
        summary = parse_html(as_html(entry.find(A + "summary")))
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
        images = content.images + summary.images
        image = next((u for u in images if "/upload/" in urlparse(u).path), next(iter(images), ""))
        candidates.append((date, link, title, short, image))

    unique = {}
    for item in sorted(candidates, reverse=True):
        unique.setdefault(item[1], item)
    items = list(unique.values())[:75]
    if len(items) < 3 or items[0][0] < NOW - dt.timedelta(days=21):
        raise SystemExit("Too few recent verified German articles; keeping previous feed")
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    add(channel, "title", "Genshin Impact – Neuigkeiten (Deutsch)")
    add(channel, "link", "https://www.hoyolab.com")
    add(channel, "description", "Kurze deutschsprachige Auszüge offizieller HoYoLAB-Meldungen.")
    add(channel, "language", "de-de")
    add(channel, "lastBuildDate", email.utils.format_datetime(items[0][0], usegmt=True))
    for date, url, title, short, image in items:
        item = ET.SubElement(channel, "item")
        add(item, "title", title)
        add(item, "link", url)
        add(item, "guid", url, isPermaLink="true")
        add(item, "pubDate", email.utils.format_datetime(date, usegmt=True))
        add(item, "author", "HoYoLAB")
        image_html = '<img src="' + html.escape(image, quote=True) + '" alt="Artikelbild">' if image else ""
        add(item, "description", image_html + "<p>" + html.escape(short) + "</p>")
        if image:
            ET.SubElement(item, M + "thumbnail", {"url": image})
    ET.indent(rss, space="  ")
    temp = Path("genshin.xml.tmp")
    ET.ElementTree(rss).write(temp, encoding="utf-8", xml_declaration=True)
    ET.parse(temp)
    temp.replace("genshin.xml")
    print(f"Published {len(items)} German entries; {sum(bool(x[4]) for x in items)} with official images.")

if __name__ == "__main__":
    main()
