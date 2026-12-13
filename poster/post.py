#!/usr/bin/env python3
"""DropOrbit auto-poster (free): posts to the Facebook Page and Instagram via the Meta Graph API.

Usage:
  python3 post.py check                     # verify the access key, list Page + IG account
  python3 post.py <week.json> <slot>        # publish every post in that slot (e.g. tue-2100)
  python3 post.py due <schedule.json>       # publish posts due now (run at each posting time)

Auth: reads META_USER_TOKEN from the environment if set; otherwise relies on a
network secret that adds the token for graph.facebook.com. The token is never printed.
"""
import json, os, sys, time, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timezone

G = "https://graph.facebook.com/v21.0/"
PAGE_ID = "1525780683945519"
USER_TOKEN = os.environ.get("META_USER_TOKEN", "").strip()


def call(method, path, params=None, token=None):
    params = dict(params or {})
    tok = token or USER_TOKEN
    if tok:
        params["access_token"] = tok
    data = None
    url = G + path
    if method == "GET":
        url += "?" + urllib.parse.urlencode(params)
    else:
        data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(url, data=data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        raise SystemExit(f"Graph API error on {method} {path}: {body}")


def page_info():
    r = call("GET", "me/accounts", {"fields": "id,name,access_token,instagram_business_account{id,username}"})
    for p in r.get("data", []):
        if p["id"] == PAGE_ID:
            return p
    raise SystemExit("DropOrbit Page not found in me/accounts: " + json.dumps([x.get("name") for x in r.get("data", [])]))


def key(caption):
    return " ".join(caption.split())[:60]


def already_on_fb(ptok, caption):
    r = call("GET", f"{PAGE_ID}/posts", {"fields": "message", "limit": 15}, ptok)
    return any(key(x.get("message", "")) == key(caption) for x in r.get("data", []))


def already_on_ig(ig, caption):
    r = call("GET", f"{ig}/media", {"fields": "caption", "limit": 15})
    return any(key(x.get("caption", "")) == key(caption) for x in r.get("data", []))


def wait_ready(cid, label):
    for _ in range(60):
        s = call("GET", cid, {"fields": "status_code,status"})
        if s.get("status_code") == "FINISHED":
            return
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            raise SystemExit(f"{label}: Instagram processing failed: {s}")
        time.sleep(10)
    raise SystemExit(f"{label}: Instagram processing timed out")


def post_fb(p, ptok):
    if already_on_fb(ptok, p["caption"]):
        return "skipped (already on Facebook)"
    if p["type"] == "photo":
        r = call("POST", f"{PAGE_ID}/photos", {"url": p["urls"][0], "message": p["caption"]}, ptok)
        return "posted " + r.get("post_id", r.get("id", ""))
    if p["type"] == "photos":
        ids = [call("POST", f"{PAGE_ID}/photos", {"url": u, "published": "false"}, ptok)["id"] for u in p["urls"]]
        params = {"message": p["caption"]}
        for i, mid in enumerate(ids):
            params[f"attached_media[{i}]"] = json.dumps({"media_fbid": mid})
        r = call("POST", f"{PAGE_ID}/feed", params, ptok)
        return "posted " + r.get("id", "")
    raise SystemExit("unknown fb type " + p["type"])


def post_ig(p, ig):
    if already_on_ig(ig, p["caption"]):
        return "skipped (already on Instagram)"
    if p["type"] == "reel":
        c = call("POST", f"{ig}/media", {"media_type": "REELS", "video_url": p["urls"][0],
                                         "caption": p["caption"], "share_to_feed": "true"})["id"]
    elif p["type"] == "carousel":
        kids = []
        for u in p["urls"]:
            k = call("POST", f"{ig}/media", {"image_url": u, "is_carousel_item": "true"})["id"]
            wait_ready(k, "carousel item")
            kids.append(k)
        c = call("POST", f"{ig}/media", {"media_type": "CAROUSEL", "children": ",".join(kids),
                                         "caption": p["caption"]})["id"]
    elif p["type"] == "photo":
        c = call("POST", f"{ig}/media", {"image_url": p["urls"][0], "caption": p["caption"]})["id"]
    else:
        raise SystemExit("unknown ig type " + p["type"])
    wait_ready(c, p["type"])
    r = call("POST", f"{ig}/media_publish", {"creation_id": c})
    return "posted " + r.get("id", "")


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "check":
        pg = page_info()
        ig = pg.get("instagram_business_account") or {}
        print(f"OK: Page '{pg['name']}' ({pg['id']}), Instagram @{ig.get('username')} ({ig.get('id')}), page key present: {bool(pg.get('access_token'))}")
        return
    if sys.argv[1] == "due":
        # post everything whose time is between 100 minutes ago and 10 minutes from now
        src = sys.argv[2]
        posts = json.load(open(src)) if os.path.exists(src) else json.loads(urllib.request.urlopen(src).read())
        now = datetime.now(timezone.utc)
        todo = [p for p in posts
                if -10 * 60 <= (now - datetime.fromisoformat(p["at"])).total_seconds() <= 100 * 60]
        slot = "due"
        if not todo:
            print(f"Nothing due at {now.isoformat(timespec='minutes')} UTC.")
            return
    else:
        week, slot = sys.argv[1], sys.argv[2]
        posts = json.load(open(week)) if os.path.exists(week) else json.loads(urllib.request.urlopen(week).read())
        todo = [p for p in posts if p["slot"] == slot]
        if not todo:
            raise SystemExit("no posts for slot " + slot)
    pg = page_info()
    ig = (pg.get("instagram_business_account") or {}).get("id")
    ok = True
    for p in todo:
        try:
            res = post_fb(p, pg["access_token"]) if p["platform"] == "fb" else post_ig(p, ig)
        except SystemExit as e:
            ok, res = False, f"FAILED: {e}"
        print(f"{p['slot']} {p['platform']} {p['type']}: {res}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
