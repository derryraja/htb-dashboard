#!/usr/bin/env python3
"""Fetch Hack The Box Labs stats and save a public-safe snapshot.

Reads your HTB App Token from the HTB_TOKEN environment variable, calls the
HTB Labs v4 API and writes:

  docs/data.json     latest snapshot the renderer reads (public, allowlisted fields only)
  docs/avatar.*      your HTB avatar, if it can be downloaded
  data/history.csv   one row per day, so the dashboard can chart progress over time

Safety notes
  * The token is only ever sent to the API host. Redirects to any other host are refused,
    so the Authorization header can't leak elsewhere.
  * Only an allowlist of public profile fields is saved - nothing like your email address.
  * --debug prints the *shape* of each response (keys and types), never the values.

Standard library only, so it runs anywhere Python 3.9+ is installed.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
DATA = ROOT / "data"
SNAPSHOT = DOCS / "data.json"
HISTORY = DATA / "history.csv"

API_BASE = os.environ.get("HTB_API_BASE", "https://labs.hackthebox.com/api/v4").rstrip("/")
USER_AGENT = os.environ.get("HTB_USER_AGENT", "Mozilla/5.0 (X11; Linux x86_64) htb-dashboard/1.0")
PROFILE_URL = os.environ.get("HTB_PROFILE_URL", "https://app.hackthebox.com/profile/{id}")
TIMEOUT = 30

# Public profile fields worth showing. Everything else in the response is dropped.
PROFILE_FIELDS = (
    "id", "name", "rank", "rank_id", "ranking", "points",
    "system_owns", "user_owns", "system_bloods", "user_bloods", "challenge_bloods", "respects",
    "current_rank_progress", "next_rank", "next_rank_points",
    "rank_ownership", "rank_requirement",
    "country_name", "country_code", "university_name",
)

HISTORY_FIELDS = (
    "date", "points", "global_rank", "system_owns", "user_owns",
    "challenges_solved", "sherlocks_solved", "bloods", "respects", "rank",
)

DEBUG = False


class ApiError(Exception):
    pass


# --------------------------------------------------------------------------- HTTP

class SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """Follow redirects only within the same host, so the token never leaves it."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlparse(newurl).hostname != urlparse(req.full_url).hostname:
            raise ApiError(f"refused a redirect to another host ({urlparse(newurl).hostname})")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(SameHostRedirect)

HTTP_HINTS = {
    401: "the token was rejected - it may have expired or been revoked. Create a new App Token "
         "on HTB and update the HTB_TOKEN secret.",
    403: "access was blocked. If this keeps happening, try setting a different HTB_USER_AGENT.",
    404: "endpoint not found - HTB may have changed this part of the API.",
    429: "rate limited by HTB.",
}


def api_get(path: str, token: str):
    base = API_BASE
    if path.startswith("v5:"):  # a few endpoints have moved to /api/v5
        path = path[3:]
        base = API_BASE[:-3] + "/v5" if API_BASE.endswith("/v4") else API_BASE
    url = f"{base}/{path.lstrip('/')}"
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    })
    for attempt in range(3):
        try:
            with OPENER.open(req, timeout=TIMEOUT) as resp:
                body = resp.read().decode("utf-8")
            data = json.loads(body)
            if DEBUG:
                print(f"[debug] /{path} shape:\n{json.dumps(shape(data), indent=2)}")
            return data
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            raise ApiError(f"GET /{path} -> HTTP {e.code}: {HTTP_HINTS.get(e.code, 'unexpected error')}") from None
        except urllib.error.URLError as e:
            if attempt < 2:
                time.sleep(5)
                continue
            raise ApiError(f"GET /{path} -> {e.reason}") from None
        except json.JSONDecodeError:
            raise ApiError(f"GET /{path} -> response was not JSON (maybe a block page)") from None
    raise ApiError(f"GET /{path} failed")


def shape(obj, depth: int = 0, max_depth: int = 4):
    """Keys and value types only - safe to print in public CI logs."""
    if isinstance(obj, dict):
        if depth >= max_depth:
            return "{...}"
        return {k: shape(v, depth + 1, max_depth) for k, v in obj.items()}
    if isinstance(obj, list):
        return [shape(obj[0], depth + 1, max_depth), f"... {len(obj)} items"] if obj else []
    return type(obj).__name__


# --------------------------------------------------------------------------- parsing helpers

def num(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        text = str(value).replace(",", "").replace("%", "").strip()
        return float(text) if "." in text else int(text)
    except ValueError:
        return None


def first_num(d: dict, keys):
    for k in keys:
        v = num(d.get(k))
        if v is not None:
            return v
    return None


def unwrap(resp, *keys):
    cur = resp
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


def find_named_list(obj, depth: int = 0):
    """First list of dicts that carry a 'name' key, searched breadth-first."""
    if depth > 4:
        return None
    if isinstance(obj, list) and obj and all(isinstance(i, dict) for i in obj) and "name" in obj[0]:
        return obj
    if isinstance(obj, dict):
        for v in obj.values():
            if isinstance(v, list):
                found = find_named_list(v, depth + 1)
                if found:
                    return found
        for v in obj.values():
            if isinstance(v, dict):
                found = find_named_list(v, depth + 1)
                if found:
                    return found
    return None


def find_solved_total(obj, depth: int = 0):
    """First {solved|owned, total} pair, e.g. profile.machine_owns."""
    if depth > 3 or not isinstance(obj, dict):
        return None
    solved = first_num(obj, ("solved", "owned", "completed"))
    total = first_num(obj, ("total",))
    if solved is not None and total is not None:
        return {"owned": solved, "total": total}
    for v in obj.values():
        found = find_solved_total(v, depth + 1)
        if found:
            return found
    return None


OWNED_KEYS = ("owned_machines", "owned_flags", "owned_sherlocks", "owned_challenges",
              "owned", "solved", "completed")
TOTAL_KEYS = ("total_machines", "total_flags", "total_sherlocks", "total_challenges", "total")


def find_preferred_list(resp, keys):
    """A named list under one of `keys` (searched a few levels deep), if present."""
    stack = [resp]
    while stack:
        cur = stack.pop(0)
        if isinstance(cur, dict):
            for k in keys:
                if isinstance(cur.get(k), list) and cur[k]:
                    return cur[k]
            stack.extend(v for v in cur.values() if isinstance(v, dict))
    return None


def normalise_progress(resp, prefer=()):
    items = (find_preferred_list(resp, prefer) if prefer else None) or find_named_list(resp) or []
    out = []
    for item in items:
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        owned = first_num(item, OWNED_KEYS)
        total = first_num(item, TOTAL_KEYS)
        pct = num(item.get("completion_percentage"))
        if pct is None and owned is not None and total:
            pct = owned / total * 100
        if pct is None:
            continue
        out.append({"name": name[:40], "owned": owned, "total": total,
                    "percent": round(max(0.0, min(100.0, float(pct))), 1)})
    if not out:
        note(f"no progress items recognised; response shape was:\n{json.dumps(shape(resp), indent=2)}")
    return out


def normalise_activity(resp, limit: int = 25):
    items = unwrap(resp, "profile", "activity")
    if not isinstance(items, list):
        items = unwrap(resp, "data") if isinstance(unwrap(resp, "data"), list) else None
    if not isinstance(items, list):
        items = find_named_list(resp) or []
    out = []
    for a in items[:limit]:
        if not isinstance(a, dict):
            continue
        out.append({
            "date": str(a.get("date") or a.get("created_at") or a.get("completed_at")
                        or a.get("owned_at") or "")[:25],
            "object_type": str(a.get("object_type") or a.get("content_type") or "")[:20],
            "type": str(a.get("type") or a.get("own_type") or "")[:20],
            "name": str(a.get("name") or a.get("content_name") or a.get("title") or "")[:60],
            "points": num(a.get("points")),
            "first_blood": bool(a.get("first_blood")),
            "category": str(a.get("challenge_category") or a.get("category") or "")[:40],
        })
    return out


def clean_profile(raw: dict) -> dict:
    profile = {k: raw.get(k) for k in PROFILE_FIELDS if raw.get(k) not in (None, "")}
    team = raw.get("team")
    if isinstance(team, dict) and team.get("name"):
        profile["team_name"] = str(team["name"])[:40]
    for k in ("name", "rank", "next_rank", "country_name", "university_name"):
        if k in profile:
            profile[k] = str(profile[k])[:60]
    profile["profile_url"] = PROFILE_URL.format(id=profile.get("id", ""))
    return profile


def note(msg: str):
    print(f"::warning::{msg}" if os.environ.get("GITHUB_ACTIONS") else f"warning: {msg}")


# --------------------------------------------------------------------------- avatar

def sniff_image(blob: bytes) -> str | None:
    if blob.startswith(b"\x89PNG"):
        return "png"
    if blob.startswith(b"\xff\xd8"):
        return "jpg"
    if blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
        return "webp"
    if blob[:4] == b"GIF8":
        return "gif"
    return None


def download_avatar(avatar_path: str) -> str | None:
    """Save the public avatar image. No token is sent with this request."""
    if not avatar_path:
        return None
    api = urlparse(API_BASE)
    if avatar_path.startswith("http"):
        candidates = [avatar_path]
    else:
        path = "/" + avatar_path.lstrip("/")
        candidates = [f"{api.scheme}://{api.netloc}{path}",
                      f"https://www.hackthebox.com{path}",
                      f"https://app.hackthebox.com{path}",
                      f"https://account.hackthebox.com{path}"]
    for url in candidates:
        host = urlparse(url).hostname or ""
        if urlparse(url).scheme != "https" and host != api.hostname:
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "image/*"})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # no Authorization header here
                blob = resp.read(1_000_001)
        except Exception as e:  # noqa: BLE001 - any failure just means "try the next candidate"
            note(f"avatar: {host} -> {getattr(e, 'code', '') or type(e).__name__}")
            continue
        ext = sniff_image(blob)
        if not ext or len(blob) > 1_000_000:
            note(f"avatar: {host} returned something that isn't a small image")
            continue
        for old in DOCS.glob("avatar.*"):
            old.unlink()
        out = DOCS / f"avatar.{ext}"
        out.write_bytes(blob)
        return out.name
    note("could not download avatar; the card will show initials instead")
    return None


# --------------------------------------------------------------------------- history

def update_history(snapshot: dict):
    p = snapshot["profile"]
    totals = snapshot["totals"]
    row = {
        "date": snapshot["generated_at"][:10],
        "points": p.get("points", ""),
        "global_rank": p.get("ranking", "") if num(p.get("ranking")) is not None else "",
        "system_owns": p.get("system_owns", ""),
        "user_owns": p.get("user_owns", ""),
        "challenges_solved": (totals.get("challenges") or {}).get("owned", ""),
        "sherlocks_solved": (totals.get("sherlocks") or {}).get("owned", ""),
        "bloods": sum(num(p.get(k)) or 0 for k in ("system_bloods", "user_bloods", "challenge_bloods")),
        "respects": p.get("respects", ""),
        "rank": p.get("rank", ""),
    }
    rows = []
    if HISTORY.exists():
        with HISTORY.open(newline="", encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f) if r.get("date") and r["date"] != row["date"]]
    rows.append({k: row.get(k, "") for k in HISTORY_FIELDS})
    rows.sort(key=lambda r: r["date"])
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    with HISTORY.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HISTORY_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return len(rows)


# --------------------------------------------------------------------------- main

def main() -> int:
    global DEBUG
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--debug", action="store_true", help="print response shapes (keys/types only)")
    ap.add_argument("--no-avatar", action="store_true", help="skip downloading the avatar")
    args = ap.parse_args()
    DEBUG = args.debug

    token = os.environ.get("HTB_TOKEN", "").strip()
    if not token:
        print("error: HTB_TOKEN is not set. In GitHub: Settings > Secrets and variables > Actions > "
              "New repository secret, name it HTB_TOKEN and paste your HTB App Token.", file=sys.stderr)
        return 1

    previous = {}
    if SNAPSHOT.exists():
        try:
            previous = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            previous = {}

    try:
        info = unwrap(api_get("user/info", token), "info") or {}
        user_id = info.get("id")
        if not user_id:
            raise ApiError("user/info did not return a user id")
        raw_profile = unwrap(api_get(f"user/profile/basic/{user_id}", token), "profile") or {}
        if not raw_profile:
            raise ApiError("profile/basic returned no profile")
    except ApiError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    profile = clean_profile(raw_profile)
    print(f"Fetched profile for {profile.get('name', '?')} (rank: {profile.get('rank', '?')})")

    def optional(section: str, paths, parse):
        """Fetch an optional section; on failure keep the previous run's data."""
        for path in paths:
            try:
                resp = api_get(path.format(id=user_id), token)
                return resp, parse(resp)
            except ApiError as e:
                note(f"{section}: {e}")
        return None, previous.get(section, [])

    m_resp, machines = optional("machines_by_os",
                                ["user/profile/progress/machines/os/{id}",
                                 "user/profile/progress/machines/{id}"],
                                lambda r: normalise_progress(r, ("machine_os", "operating_systems", "os")))
    c_resp, challenges = optional("challenges_by_category",
                                  ["user/profile/progress/challenges/{id}"], normalise_progress)
    s_resp, sherlocks = optional("sherlocks_by_category",
                                 ["user/profile/progress/sherlocks/{id}"], normalise_progress)
    _, activity = optional("activity", ["v5:user/profile/activity/{id}?per_page=10",
                                       "user/profile/activity/{id}"], normalise_activity)

    def total(resp, items, prev_key):
        found = find_solved_total(resp) if resp else None
        if found:
            return found
        if items and all(i.get("owned") is not None and i.get("total") for i in items):
            return {"owned": sum(i["owned"] for i in items), "total": sum(i["total"] for i in items)}
        return (previous.get("totals") or {}).get(prev_key)

    snapshot = {
        "schema": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "profile": profile,
        "totals": {
            "machines": total(m_resp, machines, "machines"),
            "challenges": total(c_resp, challenges, "challenges"),
            "sherlocks": total(s_resp, sherlocks, "sherlocks"),
        },
        "machines_by_os": machines,
        "challenges_by_category": challenges,
        "sherlocks_by_category": sherlocks,
        "activity": activity,
    }

    DOCS.mkdir(parents=True, exist_ok=True)
    if not args.no_avatar:
        avatar = download_avatar(str(raw_profile.get("avatar") or ""))
        if not avatar:  # keep last run's avatar if this download failed
            prev_avatar = (previous.get("profile") or {}).get("avatar_file")
            avatar = prev_avatar if prev_avatar and (DOCS / prev_avatar).exists() else None
        snapshot["profile"]["avatar_file"] = avatar
    SNAPSHOT.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    days = update_history(snapshot)
    print(f"Saved {SNAPSHOT.relative_to(ROOT)} and {HISTORY.relative_to(ROOT)} ({days} day(s) of history)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
