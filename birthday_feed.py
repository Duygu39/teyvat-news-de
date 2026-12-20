"""Append verified official German birthdays to the existing RSS feed.
Run after prepare_feed.py. Only public HoYoLAB endpoints; no Discord access.
The state and RSS must be committed together by the existing workflow.
"""
from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import html
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlencode, urlsplit

UTC = dt.timezone.utc
ACCOUNT = "1015537"
API = "https://bbs-api-os.hoyolab.com/community/post/wapi/"
HEADERS = {"X-Rpc-Language":"de-de", "Origin":"https://www.hoyolab.com",
           "Referer":"https://www.hoyolab.com/", "Accept":"application/json"}
PATTERNS = [
    re.compile(r"(?:🎂\s*)?([^,!?\r\n]{1,70}),\s*(?:herzlichen Glückwunsch|alles Gute) zum Geburtstag[!.]?", re.I),
    re.compile(r"(?:🎂\s*)?(?:Herzlichen Glückwunsch|Alles Gute) zum Geburtstag,\s*([^,!?\r\n]{1,70})[!.]?", re.I),
]
MEDIA = "{http://search.yahoo.com/mrss/}"
TEYVAT = "{https://github.com/Duygu39/teyvat-news-de}"
ET.register_namespace("media", MEDIA[1:-1])
ET.register_namespace("teyvat", TEYVAT[1:-1])
REFS = {"47867686", "47854048"}
MAX_AGE = dt.timedelta(days=2)
RETENTION = dt.timedelta(days=21)


def utc(s):
    v = dt.datetime.fromisoformat(s)
    if v.tzinfo is None:
        raise ValueError("Missing timezone")
    return v.astimezone(UTC)


def canonical(identifier):
    if not re.fullmatch(r"[0-9]+", str(identifier)):
        raise ValueError("Invalid article ID")
    return "https://www.hoyolab.com/article/" + str(identifier)


def title_name(title):
    for pattern in PATTERNS:
        match = pattern.fullmatch(title.strip())
        if match:
            return match.group(1).strip()
    return None


def get(route, **params):
    req = urllib.request.Request(API + route + "?" + urlencode(params), headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as response:
        obj = json.load(response)
    if obj.get("retcode") != 0:
        raise RuntimeError(f"HoYoLAB {route}: status {obj.get('retcode')}")
    return obj["data"]


def profile():
    # Follow server-provided cursors, not category IDs. Bounded to avoid
    # excessive requests. The two-day window catches delayed generator runs.
    rows, seen_offsets = [], {0}
    offset = 0
    horizon = dt.datetime.now(UTC) - MAX_AGE
    for _ in range(5):
        data = get("userPost", uid=ACCOUNT, size=20, offset=offset)
        page = data.get("list")
        if not isinstance(page, list) or (not page and not rows):
            raise ValueError("Empty profile response")
        rows.extend(page)
        if not page or data.get("is_last") is True:
            break
        # A pinned historical entry must not truncate profile pagination.
        recent = [row for row in page if not row.get("tags",{}).get("is_user_top")]
        times = [dt.datetime.fromtimestamp(int(row["post"]["created_at"]),UTC)
                 for row in recent]
        if times and min(times) < horizon:
            break
        cursor = data.get("next_offset")
        if cursor is None or cursor in seen_offsets or cursor == "":
            break
        seen_offsets.add(cursor)
        offset = cursor
    return rows


def detail(identifier):
    return get("getPostFull", gids=2, post_id=identifier)["post"]


def image_available(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent":"TeyvatNews RSS validation"})
        with urllib.request.urlopen(req, timeout=20) as response:
            # Final URL must remain on the verified official image host.
            return urlsplit(response.geturl()).hostname == "upload-os-bbs.hoyolab.com" and response.headers.get_content_type().startswith("image/")
    except OSError:
        return False


def normalize(wrapper):
    try:
        p, u = wrapper["post"], wrapper["user"]
        name = title_name(p["subject"])
        if not name or str(p["uid"]) != ACCOUNT or str(u["uid"]) != ACCOUNT:
            return None
        if not u.get("certification", {}).get("type") or p.get("game_id") != 2 or p.get("is_deleted"):
            return None
        if p.get("lang") != "de-de" or p.get("origin_lang") != "de-de":
            return None
        identifier = str(p["post_id"])
        canonical(identifier)
        date = dt.datetime.fromtimestamp(int(p["created_at"]), UTC)
        for pic in wrapper.get("image_list", []) + wrapper.get("cover_list", []):
            image = urlsplit(pic.get("url", ""))
            if image.scheme == "https" and image.netloc == "upload-os-bbs.hoyolab.com" and re.fullmatch(r"/upload/\d{4}/\d{2}/\d{2}/[\w-]+\.(?:png|jpe?g|webp)", image.path, re.I) and min(int(pic.get("width",0)), int(pic.get("height",0))) >= 500:
                return dict(id=identifier, date=date.isoformat(), title="🎂 "+p["subject"].strip().removeprefix("🎂").strip(), character=name, image=image._replace(query="",fragment="").geturl())
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
        pass
    return None


def regular_ids(root):
    ids=set()
    for item in root.findall("./channel/item"):
        match=re.fullmatch(r"https://www\.hoyolab\.com/article/(\d+)", item.findtext("guid") or "")
        if match:
            ids.add(match.group(1))
    return ids


def rss_item(item):
    node=ET.Element("item")
    url=canonical(item["id"])
    date=utc(item["date"])
    label="Offizielles Geburtstagsbild"
    desc=f"Offizieller Geburtstagsgruß von Genshin Impact für {item['character']}. Entdecke die Originalillustration im vollständigen Beitrag."
    for tag, value in (("title",item["title"]),("link",url+"?lang=de-de"),
                       ("guid",url),("pubDate",email.utils.format_datetime(date,usegmt=True)),
                       (TEYVAT+"datum",date.strftime("%d.%m.%Y")),("author","HoYoLAB"),
                       (TEYVAT+"bildquelle",label),
                       ("description",'<img src="'+html.escape(item["image"],quote=True)+'" alt="'+label+'"><p>'+html.escape(desc)+'</p>')):
        ET.SubElement(node,tag).text=value
    node.find("guid").set("isPermaLink","true")
    ET.SubElement(node,MEDIA+"thumbnail",{"url":item["image"]})
    return node


def prepare(root, state, now, fetch=profile, fetch_detail=detail, check_image=image_available):
    regular=regular_ids(root)
    if not regular:
        raise ValueError("No existing regular RSS items")
    if state is None:
        # First successful run: baseline only. No article can be published.
        rows=fetch()
        baseline={str(row["post"]["post_id"]) for row in rows}
        if not baseline or any(not re.fullmatch(r"[0-9]+",i) for i in baseline):
            raise ValueError("Invalid baseline")
        return {"schema":1,"start_utc":now.isoformat(),
                "seen":sorted(baseline|regular|REFS),"entries":{}}, 0, "Baseline saved; zero birthday publications"
    if state.get("schema")!=1 or not isinstance(state.get("seen"),list) or not isinstance(state.get("entries"),dict):
        raise ValueError("Invalid state; refuse to recreate it")
    start=utc(state["start_utc"])
    if start>now:
        raise ValueError("Activation timestamp in future")
    seen=set(state["seen"])|regular|REFS
    entries=dict(state["entries"])
    # Persist IDs indefinitely, but keep only recent accepted entries in output.
    entries={k:v for k,v in entries.items() if now-RETENTION <= utc(v["date"]) <= now}
    added=0
    status="Source fetched"
    try:
        rows=fetch()
        for row in rows:
            post=row.get("post",{})
            identifier=str(post.get("post_id",""))
            if identifier in seen or not re.fullmatch(r"[0-9]+",identifier) or not title_name(post.get("subject","")):
                continue
            try:
                listed_at=dt.datetime.fromtimestamp(int(post["created_at"]),UTC)
            except (KeyError,ValueError,TypeError,OverflowError):
                continue
            if listed_at<=start or listed_at<now-MAX_AGE or listed_at>now:
                continue
            try:
                item=normalize(fetch_detail(identifier))
                if not item or item["id"]!=identifier:
                    continue
                published=utc(item["date"])
                if published!=listed_at or published<=start or published<now-MAX_AGE or published>now:
                    continue
                if not check_image(item["image"]):
                    continue
            except (OSError,ValueError,RuntimeError,KeyError,TypeError) as err:
                print(f"Birthday detail unavailable for {identifier}: {type(err).__name__}; retry next run")
                continue
            entries[identifier]=item
            seen.add(identifier)
            added+=1
    except (OSError,ValueError,RuntimeError,KeyError,TypeError) as err:
        status=f"Birthday source unavailable ({type(err).__name__}); retained verified entries"
    # Deduplicate against the current regular feed; never alter its items.
    channel=root.find("channel")
    for identifier,item in entries.items():
        if identifier not in regular:
            node=rss_item(item)
            published=utc(item["date"])
            for index,existing in enumerate(list(channel)):
                if existing.tag=="item" and published>email.utils.parsedate_to_datetime(existing.findtext("pubDate")):
                    channel.insert(index,node)
                    break
            else:
                channel.append(node)
    if entries:
        latest=max(email.utils.parsedate_to_datetime(x.findtext("pubDate")) for x in channel.findall("item"))
        channel.find("lastBuildDate").text=email.utils.format_datetime(latest,usegmt=True)
    return {"schema":1,"start_utc":start.isoformat(),"seen":sorted(seen),"entries":entries}, added, status


def self_test():
    from copy import deepcopy
    now=dt.datetime(2026,12,20,12,tzinfo=UTC)
    image="https://upload-os-bbs.hoyolab.com/upload/2026/12/18/test-image.png"
    def post(identifier, date, title="Neue Figur, herzlichen Glückwunsch zum Geburtstag!"):
        return {"post":{"post_id":identifier,"uid":ACCOUNT,"game_id":2,"lang":"de-de","origin_lang":"de-de",
                        "subject":title,"created_at":int(date.timestamp()),"is_deleted":0},
                "user":{"uid":ACCOUNT,"certification":{"type":1}},
                "image_list":[{"url":image,"width":1000,"height":1000}]}
    def feed():
        return ET.fromstring("<rss><channel><lastBuildDate>Sun, 20 Dec 2026 10:00:00 GMT</lastBuildDate><item><title>Normale Nachricht</title><guid>https://www.hoyolab.com/article/1</guid><pubDate>Sun, 20 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>")
    old=post("47867686",now-dt.timedelta(days=1),"Layla, herzlichen Glückwunsch zum Geburtstag!")
    root=feed()
    original=root.find("./channel/item")
    before=ET.tostring(original)
    state,num,_=prepare(root,None,now,fetch=lambda:[old])
    assert num==0 and len(root.findall("./channel/item"))==1
    newer=post("99999999",now+dt.timedelta(hours=1))
    state,num,_=prepare(root,state,now+dt.timedelta(hours=2),fetch=lambda:[old,newer],fetch_detail=lambda _:newer,check_image=lambda _:True)
    items=root.findall("./channel/item")
    assert num==1 and len(items)==2 and ET.tostring(original)==before
    assert items[0].findtext("guid")==canonical("99999999") and items[0].findtext("title").startswith("🎂")
    assert items[0].find(MEDIA+"thumbnail").get("url")==image
    assert items[0].findtext("link")==canonical("99999999")+"?lang=de-de"
    root=feed()
    state,num,_=prepare(root,state,now+dt.timedelta(hours=3),fetch=lambda:[newer],fetch_detail=lambda _:newer,check_image=lambda _:True)
    assert num==0 and len(root.findall("./channel/item"))==2
    foreign=deepcopy(newer); foreign["user"]["uid"]="9"
    english=deepcopy(newer); english["post"]["origin_lang"]="en-us"
    fanart=deepcopy(newer); fanart["post"]["subject"]="Meine Fan-Art"
    assert normalize(foreign) is None and normalize(english) is None and normalize(fanart) is None
    def failure():
        raise OSError("test outage")
    root=feed()
    state,num,status=prepare(root,state,now+dt.timedelta(hours=4),fetch=failure)
    assert num==0 and len(root.findall("./channel/item"))==2 and "unavailable" in status
    root=feed()
    root.find("./channel/item/guid").text=canonical("99999999")
    state,num,_=prepare(root,state,now+dt.timedelta(hours=5),fetch=lambda:[newer])
    assert len(root.findall("./channel/item"))==1
    root=feed()
    stale=post("99999998",now-dt.timedelta(minutes=1))
    state,num,_=prepare(root,state,now+dt.timedelta(hours=5),fetch=lambda:[stale],fetch_detail=lambda _:stale,check_image=lambda _:True)
    assert num==0 and "99999998" not in state["entries"]
    print("PASS: baseline, new character, canonical GUID, original RSS unchanged, repeat, foreign, English, fan-art, source failure, regular dedup, old date.")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--feed",type=Path,default=Path("genshin.xml"))
    parser.add_argument("--state",type=Path,default=Path("birthday_state.json"))
    parser.add_argument("--preview",action="store_true",help="Validate live source only; never write files")
    parser.add_argument("--self-test",action="store_true")
    args=parser.parse_args()
    if args.self_test:
        self_test()
        return
    state=json.loads(args.state.read_text(encoding="utf-8")) if args.state.exists() else None
    tree=ET.parse(args.feed)
    now=dt.datetime.now(UTC)
    new,added,status=prepare(tree.getroot(),state,now)
    print(status, "new birthdays:",added)
    if args.preview:
        return
    ET.indent(tree,space="  ")
    temp_feed=args.feed.with_suffix(".birthday.tmp")
    temp_state=args.state.with_suffix(".birthday.tmp")
    tree.write(temp_feed,encoding="utf-8",xml_declaration=True)
    ET.parse(temp_feed)
    temp_state.write_text(json.dumps(new,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    # GitHub publishes only the completed pair; errors cause the workflow to stop.
    temp_feed.replace(args.feed)
    temp_state.replace(args.state)


if __name__=="__main__":
    main()
