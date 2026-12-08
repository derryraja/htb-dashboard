#!/usr/bin/env python3
"""Render the README card, LinkedIn preview image and dashboard page.

Reads docs/data.json and data/history.csv (written by fetch_htb.py) and writes:

  docs/card.svg    stats card for a GitHub README
  docs/card.png    the same card as a PNG (upload to LinkedIn "Featured")
  docs/og.png      1200x630 link-preview image used when the page is shared
  docs/index.html  the full dashboard, served by GitHub Pages

PNG output needs `rsvg-convert` (librsvg). Without it the PNGs are skipped.
Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import html
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
SNAPSHOT = DOCS / "data.json"
HISTORY = ROOT / "data" / "history.csv"

# Dark theme. ACCENT is validated for dark surfaces (lightness band + contrast).
PAGE = "#0f1623"
SURFACE = "#161f2e"
GRID = "#253043"
BASELINE = "#3a4659"
INK = "#e8edf5"
INK2 = "#9aa6b8"
ACCENT = "#76b300"
TRACK = "#2b4024"
UP = "#53c556"
FONT = "system-ui, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"


# --------------------------------------------------------------------------- helpers

def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def num(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        text = str(value).replace(",", "").strip()
        return float(text) if "." in text else int(text)
    except ValueError:
        return None


def fmt_int(value) -> str:
    n = num(value)
    return f"{int(round(n)):,}" if n is not None else "—"


def fmt_rank(value) -> str:
    n = num(value)
    return f"#{int(n):,}" if n else "Unranked"


def parse_date(text):
    try:
        return dt.date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def fmt_date(text, year: bool = True) -> str:
    d = parse_date(text)
    if not d:
        return ""
    return f"{d.day} {d:%b %Y}" if year else f"{d.day} {d:%b}"


def initials(name: str) -> str:
    letters = [c for c in name if c.isalnum()]
    return "".join(letters[:2]).upper() or "?"


def trunc(text: str, n: int) -> str:
    text = str(text)
    return text if len(text) <= n else text[: n - 1] + "…"


def avatar_data_uri(profile) -> str | None:
    name = profile.get("avatar_file")
    if not name:
        return None
    path = DOCS / name
    if not path.exists():
        return None
    mime = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}
    return f"data:{mime.get(path.suffix[1:], 'image/png')};base64,{base64.b64encode(path.read_bytes()).decode()}"


def nice_ticks(lo: float, hi: float, count: int = 4):
    if hi <= lo:
        hi = lo + 1
    raw = (hi - lo) / count
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = math.floor(lo / step) * step
    ticks, t = [], start
    while t < hi + step * 0.999:
        ticks.append(round(t, 6))
        t += step
    return ticks


def compact(n: float) -> str:
    if abs(n) >= 10_000:
        return f"{n / 1000:.0f}K" if n % 1000 == 0 else f"{n / 1000:.1f}K"
    return f"{n:,.0f}"


def bar_path(x: float, y: float, w: float, h: float, r: float = 4) -> str:
    """Bar with a 4px rounded data-end and a square baseline end."""
    r = min(r, w, h / 2)
    if w <= 0:
        return ""
    return (f"M{x:.1f},{y:.1f}h{w - r:.1f}a{r},{r} 0 0 1 {r},{r}v{h - 2 * r:.1f}"
            f"a{r},{r} 0 0 1 {-r},{r}h{-(w - r):.1f}z")


def tip_attr(lines) -> str:
    return esc(json.dumps([str(x) for x in lines]))


# --------------------------------------------------------------------------- data

def load():
    if not SNAPSHOT.exists():
        sys.exit("error: docs/data.json not found - run scripts/fetch_htb.py first")
    snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    history = []
    if HISTORY.exists():
        with HISTORY.open(newline="", encoding="utf-8") as f:
            history = [r for r in csv.DictReader(f) if parse_date(r.get("date"))]
    history.sort(key=lambda r: r["date"])
    return snap, history


def week_delta(history, key):
    """Change in `key` versus the latest row at least 7 days older than today's."""
    if len(history) < 2:
        return None
    latest = history[-1]
    cutoff = parse_date(latest["date"]) - dt.timedelta(days=7)
    older = [r for r in history[:-1] if parse_date(r["date"]) <= cutoff and num(r.get(key)) is not None]
    if not older or num(latest.get(key)) is None:
        return None
    return num(latest[key]) - num(older[-1][key])


# --------------------------------------------------------------------------- card (SVG)

CARD_W, CARD_H = 500, 214


def card_body(snap, watermark: str = "") -> str:
    p = snap["profile"]
    t = snap.get("totals") or {}
    name = trunc(p.get("name", "Unknown"), 22)
    rank = p.get("rank") or "Unranked"
    avatar = avatar_data_uri(p)

    out = [f'<rect x="0.5" y="0.5" width="{CARD_W - 1}" height="{CARD_H - 1}" rx="12" fill="{SURFACE}" '
           f'stroke="#ffffff" stroke-opacity="0.08"/>']
    if avatar:
        out.append('<clipPath id="av"><circle cx="46" cy="46" r="22"/></clipPath>')
        out.append(f'<image href="{avatar}" x="24" y="24" width="44" height="44" clip-path="url(#av)" '
                   f'preserveAspectRatio="xMidYMid slice"/>')
    else:
        out.append(f'<circle cx="46" cy="46" r="22" fill="{GRID}"/>')
        out.append(f'<text x="46" y="51" text-anchor="middle" font-size="15" font-weight="600" fill="{INK}">'
                   f'{esc(initials(p.get("name", "")))}</text>')
    out.append(f'<text x="82" y="42" font-size="17" font-weight="600" fill="{INK}">{esc(name)}</text>')
    out.append(f'<text x="82" y="62" font-size="12" fill="{INK2}">{esc(rank)} · Hack The Box</text>')
    out.append(f'<text x="476" y="38" text-anchor="end" font-size="11" fill="{INK2}">Global rank</text>')
    out.append(f'<text x="476" y="64" text-anchor="end" font-size="22" font-weight="600" fill="{INK}">'
               f'{esc(fmt_rank(p.get("ranking")))}</text>')
    out.append(f'<line x1="24" y1="86" x2="476" y2="86" stroke="{GRID}" stroke-width="1"/>')

    bloods = sum(num(p.get(k)) or 0 for k in ("system_bloods", "user_bloods", "challenge_bloods"))
    stats = [
        ("Points", p.get("points")),
        ("System owns", p.get("system_owns")),
        ("User owns", p.get("user_owns")),
        ("Challenges", (t.get("challenges") or {}).get("owned")),
        ("Bloods", bloods),
    ]
    for i, (label, value) in enumerate(stats):
        x = 24 + i * 92
        out.append(f'<text x="{x}" y="120" font-size="19" font-weight="600" fill="{INK}">{esc(fmt_int(value))}</text>')
        out.append(f'<text x="{x}" y="138" font-size="11" fill="{INK2}">{esc(label)}</text>')

    progress = num(p.get("current_rank_progress"))
    next_rank = p.get("next_rank")
    if progress is not None and next_rank:
        pct = max(0.0, min(100.0, float(progress)))
        out.append(f'<text x="24" y="166" font-size="12" fill="{INK2}">Progress to {esc(trunc(next_rank, 30))}</text>')
        out.append(f'<text x="476" y="166" text-anchor="end" font-size="12" font-weight="600" fill="{INK}">'
                   f'{pct:.0f}%</text>')
        out.append(f'<rect x="24" y="174" width="452" height="8" rx="4" fill="{TRACK}"/>')
        if pct > 0:
            out.append(f'<rect x="24" y="174" width="{max(8, 452 * pct / 100):.1f}" height="8" rx="4" fill="{ACCENT}"/>')
    else:
        out.append(f'<text x="24" y="166" font-size="12" fill="{INK2}">{esc(rank)}</text>')

    left = watermark or "Hack The Box Labs"
    out.append(f'<text x="24" y="203" font-size="10" fill="{INK2}">{esc(left)}</text>')
    out.append(f'<text x="476" y="203" text-anchor="end" font-size="10" fill="{INK2}">'
               f'Updated {esc(fmt_date(snap.get("generated_at")))}</text>')
    return "\n  ".join(out)


def card_svg(snap, watermark: str = "") -> str:
    p = snap["profile"]
    title = f"{p.get('name', '')} on Hack The Box: {p.get('rank', '')}, global rank {fmt_rank(p.get('ranking'))}, " \
            f"{fmt_int(p.get('points'))} points"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{CARD_W}" height="{CARD_H}" '
            f'viewBox="0 0 {CARD_W} {CARD_H}" font-family="{FONT}" role="img" aria-labelledby="t">\n'
            f'  <title id="t">{esc(title)}</title>\n  {card_body(snap, watermark)}\n</svg>\n')


def mini_card_svg(snap, watermark: str = "") -> str:
    """Compact README card: who, plus the latest completed boxes (or a short note if none yet)."""
    p = snap["profile"]
    W = 500
    seen, recent = set(), []
    for a in snap.get("activity") or []:
        key = (a.get("name"), a.get("object_type"))
        if not a.get("name") or key in seen:
            continue
        seen.add(key)
        recent.append(a)
        if len(recent) == 3:
            break
    H = 76 + (26 + 22 * len(recent) if recent else 52) + (14 if watermark else 0)
    avatar = avatar_data_uri(p)
    out = [f'<rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="10" fill="{SURFACE}" '
           f'stroke="#ffffff" stroke-opacity="0.08"/>']
    if avatar:
        out.append('<clipPath id="mav"><circle cx="36" cy="34" r="16"/></clipPath>')
        out.append(f'<image href="{avatar}" x="20" y="18" width="32" height="32" clip-path="url(#mav)" '
                   f'preserveAspectRatio="xMidYMid slice"/>')
    else:
        out.append(f'<circle cx="36" cy="34" r="16" fill="{GRID}"/>')
        out.append(f'<text x="36" y="38" text-anchor="middle" font-size="11" font-weight="600" fill="{INK}">'
                   f'{esc(initials(p.get("name", "")))}</text>')
    out.append(f'<text x="62" y="31" font-size="14" font-weight="600" fill="{INK}">Hack The Box</text>')
    out.append(f'<text x="62" y="48" font-size="11" fill="{INK2}">{esc(trunc(p.get("name", ""), 24))} · Labs</text>')
    owned = (num(p.get("system_owns")) or 0)
    pts = num(p.get("points")) or 0
    right = (f"{fmt_int(owned)} boxes owned · {fmt_int(pts)} pts" if owned or pts
             else f"Updated {fmt_date(snap.get('generated_at'))}")
    out.append(f'<text x="{W - 20}" y="39" text-anchor="end" font-size="11" fill="{INK2}">{esc(right)}</text>')
    out.append(f'<line x1="20" y1="64" x2="{W - 20}" y2="64" stroke="{GRID}" stroke-width="1"/>')
    if recent:
        out.append(f'<text x="20" y="86" font-size="11" fill="{INK2}">Recently completed</text>')
        for i, a in enumerate(recent):
            y = 108 + i * 22
            out.append(f'<circle cx="24" cy="{y - 4}" r="3" fill="{ACCENT}"/>')
            out.append(f'<text x="34" y="{y}" font-size="12" font-weight="600" fill="{INK}">{esc(trunc(a["name"], 28))}</text>')
            out.append(f'<text x="{W - 20}" y="{y}" text-anchor="end" font-size="11" fill="{INK2}">'
                       f'{esc(activity_kind(a))} · {esc(fmt_date(a.get("date"), year=False))}</text>')
    else:
        out.append(f'<text x="20" y="90" font-size="12" fill="{INK}">Working through Hack The Box Labs machines</text>')
        out.append(f'<text x="20" y="108" font-size="11" fill="{INK2}">Completed boxes appear here automatically</text>')
    if watermark:
        out.append(f'<text x="{W - 20}" y="{H - 10}" text-anchor="end" font-size="10" fill="{INK2}">{esc(watermark)}</text>')
    title = f"{p.get('name', '')} on Hack The Box" + (": recently completed " + ", ".join(a["name"] for a in recent) if recent else "")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
            f'font-family="{FONT}" role="img" aria-labelledby="mt">\n  <title id="mt">{esc(title)}</title>\n  '
            + "\n  ".join(out) + "\n</svg>\n")


def og_svg(snap, site_url: str, watermark: str = "") -> str:
    scale = 2.0
    x = (1200 - CARD_W * scale) / 2
    label = site_url.replace("https://", "").rstrip("/") if site_url else "Hack The Box progress"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630" '
            f'font-family="{FONT}">\n  <rect width="1200" height="630" fill="{PAGE}"/>\n'
            f'  <g transform="translate({x:.0f},70) scale({scale})">\n  {card_body(snap, watermark)}\n  </g>\n'
            f'  <text x="600" y="575" text-anchor="middle" font-size="24" fill="{INK2}">{esc(label)}</text>\n</svg>\n')


# --------------------------------------------------------------------------- charts (inline SVG)

DIFFICULTY = {"easy": 0, "medium": 1, "hard": 2, "insane": 3}


def bar_chart(items, chart_id: str, noun: str) -> str:
    if not items:
        return '<p class="empty">No data yet.</p>'
    if {i["name"].lower() for i in items} <= set(DIFFICULTY):
        rows = sorted(items, key=lambda i: DIFFICULTY[i["name"].lower()])
    else:
        rows = sorted(items, key=lambda i: (-i["percent"], -(num(i.get("total")) or 0), i["name"]))
    W, label_w, right = 440, 112, 44
    x0, x1 = label_w, W - right
    row_h, bar_h, top = 30, 12, 6
    plot_h = top + row_h * len(rows)
    H = plot_h + 24
    span = x1 - x0
    parts = [f'<svg class="chart" viewBox="0 0 {W} {H}" role="group" aria-labelledby="{chart_id}-h">']
    for pct in (0, 50, 100):
        gx = x0 + span * pct / 100
        parts.append(f'<line x1="{gx:.1f}" y1="{top - 4}" x2="{gx:.1f}" y2="{plot_h}" '
                     f'stroke="{BASELINE if pct == 0 else GRID}" stroke-width="1"/>')
        parts.append(f'<text class="tick" x="{gx:.1f}" y="{plot_h + 16}" text-anchor="middle">{pct}%</text>')
    for i, item in enumerate(rows):
        y = top + i * row_h
        by = y + (row_h - bar_h) / 2
        w = span * item["percent"] / 100
        owned, total = item.get("owned"), item.get("total")
        count = f"{fmt_int(owned)} of {fmt_int(total)} {noun}" if owned is not None and total else ""
        tip = [f"{item['percent']:g}% complete", item["name"]] + ([count] if count else [])
        aria = f"{item['name']}: {item['percent']:g}% complete" + (f", {count}" if count else "")
        parts.append(f'<g class="row" tabindex="0" data-tip="{tip_attr(tip)}" aria-label="{esc(aria)}">')
        parts.append(f'<rect class="hit" x="0" y="{y}" width="{W}" height="{row_h}" fill="transparent"/>')
        parts.append(f'<text class="label" x="{x0 - 10}" y="{by + bar_h - 2}" text-anchor="end">'
                     f'{esc(trunc(item["name"], 16))}</text>')
        if w > 0:
            parts.append(f'<path class="bar" d="{bar_path(x0, by, w, bar_h)}" fill="{ACCENT}"/>')
        parts.append(f'<text class="value" x="{x0 + w + 6:.1f}" y="{by + bar_h - 2}">{item["percent"]:.0f}%</text>')
        parts.append('</g>')
    parts.append('</svg>')

    table = ["<details><summary>Show as table</summary><table><thead><tr><th>Name</th>"
             "<th class='n'>Owned</th><th class='n'>Total</th><th class='n'>Complete</th></tr></thead><tbody>"]
    for item in rows:
        table.append(f"<tr><td>{esc(item['name'])}</td><td class='n'>{esc(fmt_int(item.get('owned')))}</td>"
                     f"<td class='n'>{esc(fmt_int(item.get('total')))}</td>"
                     f"<td class='n'>{item['percent']:g}%</td></tr>")
    table.append("</tbody></table></details>")
    return "\n".join(parts) + "\n" + "".join(table)


def line_chart(history, key: str, chart_id: str, unit: str) -> str:
    pts = [(parse_date(r["date"]), num(r.get(key))) for r in history]
    pts = [(d, v) for d, v in pts if d and v is not None]
    if len(pts) < 2:
        return ('<p class="empty">Progress history builds up from the first run - one point is saved each day, '
                'so this chart fills in over the coming days.</p>')
    W, H = 960, 250
    ml, mr, mt, mb = 56, 84, 14, 30
    d0, d1 = pts[0][0], pts[-1][0]
    days = max(1, (d1 - d0).days)
    vals = [v for _, v in pts]
    lo, hi = min(vals), max(vals)
    pad = max(1, (hi - lo) * 0.1)
    ticks = nice_ticks(max(0, lo - pad), hi + pad)
    y_lo, y_hi = ticks[0], ticks[-1]

    def sx(d):
        return ml + (W - ml - mr) * (d - d0).days / days

    def sy(v):
        return mt + (H - mt - mb) * (1 - (v - y_lo) / (y_hi - y_lo))

    parts = [f'<svg class="chart line" id="{chart_id}-svg" viewBox="0 0 {W} {H}" role="img" '
             f'aria-labelledby="{chart_id}-h">']
    for t in ticks:
        parts.append(f'<line x1="{ml}" y1="{sy(t):.1f}" x2="{W - mr}" y2="{sy(t):.1f}" '
                     f'stroke="{BASELINE if t == y_lo else GRID}" stroke-width="1"/>')
        parts.append(f'<text class="tick" x="{ml - 8}" y="{sy(t) + 4:.1f}" text-anchor="end">{compact(t)}</text>')
    tick_dates = [d0, d1] if days < 14 else [d0, d0 + dt.timedelta(days=days // 2), d1]
    for d in tick_dates:
        anchor = "start" if d == d0 else "end" if d == d1 else "middle"
        parts.append(f'<text class="tick" x="{sx(d):.1f}" y="{H - 8}" text-anchor="{anchor}">'
                     f'{esc(fmt_date(d.isoformat(), year=days > 300))}</text>')
    coords = " ".join(f"{sx(d):.1f},{sy(v):.1f}" for d, v in pts)
    parts.append(f'<polyline points="{coords}" fill="none" stroke="{ACCENT}" stroke-width="2" '
                 f'stroke-linejoin="round" stroke-linecap="round"/>')
    ex, ey = sx(pts[-1][0]), sy(pts[-1][1])
    parts.append(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="4" fill="{ACCENT}" stroke="{SURFACE}" stroke-width="2"/>')
    parts.append(f'<text class="endlabel" x="{ex + 10:.1f}" y="{ey + 4:.1f}">{esc(fmt_int(pts[-1][1]))} {esc(unit)}</text>')
    parts.append(f'<line class="xhair" x1="0" y1="{mt}" x2="0" y2="{H - mb}" stroke="{INK2}" stroke-width="1"/>')
    parts.append(f'<circle class="xdot" r="4" fill="{ACCENT}" stroke="{SURFACE}" stroke-width="2"/>')
    series = [{"x": round(sx(d), 1), "y": round(sy(v), 1), "tip": [f"{fmt_int(v)} {unit}", fmt_date(d.isoformat())]}
              for d, v in pts]
    parts.append(f'<rect class="overlay" x="{ml}" y="{mt}" width="{W - ml - mr}" height="{H - mt - mb}" '
                 f'fill="transparent" tabindex="0" data-series="{esc(json.dumps(series))}" '
                 f'aria-label="Hover or use arrow keys to read values"/>')
    parts.append('</svg>')

    table = ["<details><summary>Show as table</summary><table><thead><tr><th>Date</th>"
             f"<th class='n'>{esc(unit.capitalize())}</th></tr></thead><tbody>"]
    for d, v in reversed(pts):
        table.append(f"<tr><td>{esc(fmt_date(d.isoformat()))}</td><td class='n'>{esc(fmt_int(v))}</td></tr>")
    table.append("</tbody></table></details>")
    return "\n".join(parts) + "\n" + "".join(table)


# --------------------------------------------------------------------------- page

def activity_kind(a) -> str:
    obj, typ = a.get("object_type", "").lower(), a.get("type", "").lower()
    if obj == "machine":
        return "System own" if typ in ("root", "system") else "User own"
    if obj == "challenge":
        return f"Challenge · {a['category']}" if a.get("category") else "Challenge"
    return obj.capitalize() or "Solve"


def stat_tile(label, value, delta=None, better="up", unit="") -> str:
    d = ""
    if delta:
        good = (delta > 0) == (better == "up")
        arrow = "▲" if good else "▼"
        amount = f"{abs(int(delta)):,}{unit}"
        d = (f'<div class="delta {"good" if good else ""}"><span aria-hidden="true">{arrow}</span> '
             f'{esc(amount)} in 7 days</div>')
    return (f'<div class="tile"><div class="tile-label">{esc(label)}</div>'
            f'<div class="tile-value">{esc(value)}</div>{d}</div>')


def page_html(snap, history, site_url: str, watermark: str, repo_url: str) -> str:
    p = snap["profile"]
    t = snap.get("totals") or {}
    name = p.get("name", "Unknown")
    rank = p.get("rank") or "Unranked"
    bloods = sum(num(p.get(k)) or 0 for k in ("system_bloods", "user_bloods", "challenge_bloods"))
    machines, challenges = t.get("machines") or {}, t.get("challenges") or {}
    sherlocks = t.get("sherlocks") or {}

    def of(x):
        return f"{fmt_int(x.get('owned'))} / {fmt_int(x.get('total'))}" if x.get("total") else fmt_int(x.get("owned"))

    rank_delta = week_delta(history, "global_rank")
    tiles = [
        stat_tile("Points", fmt_int(p.get("points")), week_delta(history, "points")),
        stat_tile("System owns", fmt_int(p.get("system_owns")), week_delta(history, "system_owns")),
        stat_tile("User owns", fmt_int(p.get("user_owns")), week_delta(history, "user_owns")),
        stat_tile("Challenges solved", of(challenges), week_delta(history, "challenges_solved")),
        stat_tile("Sherlocks solved", of(sherlocks), week_delta(history, "sherlocks_solved")) if sherlocks else "",
        stat_tile("First bloods", fmt_int(bloods)),
        stat_tile("Respect", fmt_int(p.get("respects"))),
    ]
    hero_delta = ""
    if rank_delta:
        good = rank_delta < 0
        hero_delta = (f'<div class="delta {"good" if good else ""}"><span aria-hidden="true">{"▲" if good else "▼"}'
                      f'</span> {abs(int(rank_delta)):,} places in 7 days</div>')

    progress = num(p.get("current_rank_progress"))
    meter = ""
    if progress is not None and p.get("next_rank"):
        pct = max(0.0, min(100.0, float(progress)))
        own, req = num(p.get("rank_ownership")), num(p.get("rank_requirement"))
        sub = (f"Ownership {own:g}% of the {req:g}% needed" if own is not None and req is not None else "")
        meter = f"""
    <section class="card">
      <div class="meter-head"><h2>Progress to {esc(p['next_rank'])}</h2><span class="meter-value">{pct:.0f}%</span></div>
      <div class="meter" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="{pct:.0f}"
           aria-label="Progress from {esc(rank)} to {esc(p['next_rank'])}"><div style="width:{pct:.1f}%"></div></div>
      <p class="sub">{esc(rank)} → {esc(p['next_rank'])}{(' · ' + esc(sub)) if sub else ''}</p>
    </section>"""

    avatar = (f'<img class="avatar" src="{esc(p["avatar_file"])}" alt="" width="64" height="64">'
              if p.get("avatar_file") and (DOCS / p["avatar_file"]).exists()
              else f'<div class="avatar initials" aria-hidden="true">{esc(initials(name))}</div>')
    meta_bits = [b for b in (p.get("country_name"), p.get("team_name") and f"Team {p['team_name']}",
                             p.get("university_name")) if b]

    rows = []
    for a in snap.get("activity") or []:
        fb = '<span class="pill">First blood</span>' if a.get("first_blood") else ""
        rows.append(f"<tr><td class='n'>{esc(fmt_date(a.get('date')))}</td><td>{esc(a.get('name'))} {fb}</td>"
                    f"<td>{esc(activity_kind(a))}</td><td class='n'>{esc(fmt_int(a.get('points')))}</td></tr>")
    activity = ("<table class='activity'><thead><tr><th class='n'>Date</th><th>Name</th><th>Type</th>"
                "<th class='n'>Points</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
                if rows else '<p class="empty">No recent activity.</p>')

    machine_items = snap.get('machines_by_os') or []
    by_difficulty = bool(machine_items) and {i["name"].lower() for i in machine_items} <= {"easy", "medium", "hard", "insane"}
    machine_title = "Machines by difficulty" if by_difficulty else "Machines by operating system"

    sherlock_section = ""
    if snap.get("sherlocks_by_category"):
        sherlock_section = f"""
      <section class="card">
        <h2 id="sh-h">Sherlocks by category</h2>
        <p class="sub">Defensive investigation labs, share completed</p>
        {bar_chart(snap['sherlocks_by_category'], 'sh', 'Sherlocks')}
      </section>"""

    desc = (f"{rank} on Hack The Box · global rank {fmt_rank(p.get('ranking'))} · {fmt_int(p.get('points'))} points · "
            f"{fmt_int(p.get('system_owns'))} system owns")
    og = ""
    if site_url:
        base = site_url.rstrip("/") + "/"
        og = (f'<meta property="og:image" content="{esc(base)}og.png">\n'
              f'<meta property="og:image:width" content="1200">\n<meta property="og:image:height" content="630">\n'
              f'<meta property="og:url" content="{esc(base)}">\n'
              f'<meta name="twitter:card" content="summary_large_image">\n'
              f'<meta name="twitter:image" content="{esc(base)}og.png">')
    banner = f'<div class="banner">{esc(watermark)}</div>' if watermark else ""
    footer_repo = f' · <a href="{esc(repo_url)}">Source</a>' if repo_url else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(name)} · Hack The Box progress</title>
<meta name="description" content="{esc(desc)}">
<meta property="og:type" content="website">
<meta property="og:title" content="{esc(name)} · Hack The Box progress">
<meta property="og:description" content="{esc(desc)}">
{og}
<style>
  :root {{ color-scheme: dark; --page:{PAGE}; --surface:{SURFACE}; --grid:{GRID}; --base:{BASELINE};
          --ink:{INK}; --ink2:{INK2}; --accent:{ACCENT}; --track:{TRACK}; --up:{UP}; }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; background:var(--page); color:var(--ink); font:14px/1.5 {FONT}; }}
  main {{ max-width:1080px; margin:0 auto; padding:32px 20px 48px; }}
  a {{ color:var(--ink); }}
  .banner {{ background:var(--surface); border:1px solid var(--base); color:var(--ink2); border-radius:8px;
            padding:8px 12px; margin-bottom:20px; font-size:13px; }}
  header {{ display:flex; align-items:center; gap:16px; flex-wrap:wrap; margin-bottom:24px; }}
  .avatar {{ width:64px; height:64px; border-radius:50%; object-fit:cover; flex:none; }}
  .initials {{ display:grid; place-items:center; background:var(--grid); font-weight:600; font-size:22px; }}
  h1 {{ margin:0; font-size:26px; font-weight:600; }}
  .who {{ flex:1; min-width:220px; }}
  .who p {{ margin:2px 0 0; color:var(--ink2); }}
  .links {{ text-align:right; color:var(--ink2); font-size:13px; }}
  .links a {{ display:inline-block; margin-bottom:4px; }}
  .card {{ background:var(--surface); border:1px solid rgba(255,255,255,.08); border-radius:12px; padding:20px; }}
  .grid-top {{ display:grid; grid-template-columns: minmax(220px, 1fr) 3fr; gap:16px; margin-bottom:16px; }}
  .hero-label, .tile-label {{ color:var(--ink2); font-size:13px; }}
  .hero-value {{ font-size:52px; font-weight:600; line-height:1.1; margin:6px 0 4px; }}
  .tiles {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(150px, 1fr)); gap:16px; }}
  .tile-value {{ font-size:26px; font-weight:600; margin-top:2px; }}
  .tiles .tile {{ background:var(--surface); border:1px solid rgba(255,255,255,.08); border-radius:12px; padding:16px; }}
  .delta {{ color:var(--ink2); font-size:12px; margin-top:2px; }}
  .delta.good {{ color:var(--up); }}
  h2 {{ margin:0; font-size:16px; font-weight:600; }}
  .sub {{ color:var(--ink2); margin:2px 0 12px; font-size:13px; }}
  .meter-head {{ display:flex; justify-content:space-between; align-items:baseline; }}
  .meter-value {{ font-weight:600; font-size:16px; }}
  .meter {{ height:8px; border-radius:4px; background:var(--track); margin:12px 0 8px; overflow:hidden; }}
  .meter > div {{ height:100%; background:var(--accent); border-radius:4px; }}
  .stack {{ display:grid; gap:16px; margin-top:16px; }}
  .two {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(380px, 1fr)); gap:16px; }}
  svg.chart {{ width:100%; height:auto; display:block; overflow:visible; }}
  svg text {{ font-family:{FONT}; }}
  .tick {{ fill:var(--ink2); font-size:11px; font-variant-numeric:tabular-nums; }}
  .label {{ fill:var(--ink); font-size:12px; }}
  .value, .endlabel {{ fill:var(--ink2); font-size:12px; }}
  .endlabel {{ fill:var(--ink); }}
  .row {{ cursor:default; outline:none; }}
  .row:hover .bar, .row:focus .bar {{ filter:brightness(1.25); }}
  .row:focus-visible .hit {{ stroke:var(--ink2); stroke-width:1; }}
  .xhair, .xdot {{ visibility:hidden; pointer-events:none; }}
  .overlay {{ outline:none; }}
  .overlay:focus-visible {{ stroke:var(--ink2); stroke-width:1; }}
  details {{ margin-top:10px; color:var(--ink2); font-size:13px; }}
  summary {{ cursor:pointer; }}
  table {{ width:100%; border-collapse:collapse; margin-top:8px; color:var(--ink); }}
  th {{ text-align:left; font-weight:500; color:var(--ink2); font-size:12px; border-bottom:1px solid var(--base); padding:6px 8px; }}
  td {{ border-bottom:1px solid var(--grid); padding:8px; }}
  .n {{ text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }}
  table.activity td:first-child, table.activity th:first-child {{ text-align:left; }}
  .pill {{ display:inline-block; font-size:11px; color:var(--ink); border:1px solid var(--base); border-radius:999px;
          padding:0 8px; margin-left:6px; }}
  .empty {{ color:var(--ink2); margin:8px 0 0; }}
  #tip {{ position:fixed; pointer-events:none; background:#0b111b; border:1px solid var(--base); border-radius:8px;
         padding:8px 10px; font-size:12px; color:var(--ink2); display:none; z-index:10; max-width:260px; }}
  #tip strong {{ display:block; color:var(--ink); font-size:14px; font-weight:600; }}
  footer {{ color:var(--ink2); font-size:12px; margin-top:28px; }}
  @media (max-width: 760px) {{ .grid-top, .two {{ grid-template-columns:1fr; }} .links {{ text-align:left; }}
                               .hero-value {{ font-size:48px; }} }}
</style>
</head>
<body>
<main>
  {banner}
  <header>
    {avatar}
    <div class="who">
      <h1>{esc(name)}</h1>
      <p>{esc(rank)} · Hack The Box{(' · ' + ' · '.join(esc(b) for b in meta_bits)) if meta_bits else ''}</p>
    </div>
    <div class="links">
      <a href="{esc(p.get('profile_url', '#'))}" rel="noopener">View profile on Hack The Box ↗</a><br>
      Updated {esc(fmt_date(snap.get('generated_at')))}
    </div>
  </header>

  <div class="grid-top">
    <section class="card">
      <div class="hero-label">Global rank</div>
      <div class="hero-value">{esc(fmt_rank(p.get('ranking')))}</div>
      {hero_delta}
    </section>
    <div class="tiles">{''.join(tiles)}</div>
  </div>
  {meter}

  <div class="stack">
    <section class="card">
      <h2 id="pts-h">Points over time</h2>
      <p class="sub">One snapshot per day</p>
      {line_chart(history, 'points', 'pts', 'pts')}
    </section>
    <div class="two">
      <section class="card">
        <h2 id="os-h">{machine_title}</h2>
        <p class="sub">Share of machines owned{(' · ' + esc(of(machines)) + ' overall') if machines else ''}</p>
        {bar_chart(snap.get('machines_by_os') or [], 'os', 'machines')}
      </section>
      <section class="card">
        <h2 id="ch-h">Challenges by category</h2>
        <p class="sub">Share of challenges solved</p>
        {bar_chart(snap.get('challenges_by_category') or [], 'ch', 'challenges')}
      </section>
{sherlock_section}
    </div>
    <section class="card">
      <h2>Recent activity</h2>
      {activity}
    </section>
  </div>

  <footer>Data from the Hack The Box Labs API, refreshed daily by GitHub Actions{footer_repo}.
  Not affiliated with Hack The Box.</footer>
</main>
<div id="tip" role="status" aria-live="polite"></div>
<script>
(() => {{
  const tip = document.getElementById('tip');
  function show(lines, x, y) {{
    tip.replaceChildren();
    lines.forEach((line, i) => {{
      const el = document.createElement(i === 0 ? 'strong' : 'div');
      el.textContent = line;
      tip.appendChild(el);
    }});
    tip.style.display = 'block';
    const r = tip.getBoundingClientRect();
    tip.style.left = Math.min(x + 14, innerWidth - r.width - 8) + 'px';
    tip.style.top = Math.max(8, y - r.height - 10) + 'px';
  }}
  const hide = () => {{ tip.style.display = 'none'; }};

  document.querySelectorAll('[data-tip]').forEach(el => {{
    const lines = JSON.parse(el.dataset.tip);
    el.addEventListener('pointermove', e => show(lines, e.clientX, e.clientY));
    el.addEventListener('pointerleave', hide);
    el.addEventListener('focus', () => {{ const b = el.getBoundingClientRect(); show(lines, b.left + b.width / 2, b.top); }});
    el.addEventListener('blur', hide);
  }});

  document.querySelectorAll('.overlay[data-series]').forEach(ov => {{
    const svg = ov.ownerSVGElement, pts = JSON.parse(ov.dataset.series);
    const xh = svg.querySelector('.xhair'), dot = svg.querySelector('.xdot');
    let idx = pts.length - 1;
    function place(i, cx, cy) {{
      idx = Math.max(0, Math.min(pts.length - 1, i));
      const p = pts[idx];
      xh.setAttribute('x1', p.x); xh.setAttribute('x2', p.x);
      dot.setAttribute('cx', p.x); dot.setAttribute('cy', p.y);
      xh.style.visibility = dot.style.visibility = 'visible';
      if (cx === undefined) {{
        const m = svg.getScreenCTM();
        cx = m.a * p.x + m.e; cy = m.d * p.y + m.f;
      }}
      show(p.tip, cx, cy);
    }}
    function clear() {{ xh.style.visibility = dot.style.visibility = 'hidden'; hide(); }}
    ov.addEventListener('pointermove', e => {{
      const pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY;
      const x = pt.matrixTransform(svg.getScreenCTM().inverse()).x;
      let best = 0;
      pts.forEach((p, i) => {{ if (Math.abs(p.x - x) < Math.abs(pts[best].x - x)) best = i; }});
      place(best, e.clientX, e.clientY);
    }});
    ov.addEventListener('pointerleave', clear);
    ov.addEventListener('focus', () => place(idx));
    ov.addEventListener('blur', clear);
    ov.addEventListener('keydown', e => {{
      if (e.key === 'ArrowLeft') {{ place(idx - 1); e.preventDefault(); }}
      if (e.key === 'ArrowRight') {{ place(idx + 1); e.preventDefault(); }}
    }});
  }});
}})();
</script>
</body>
</html>
"""


# --------------------------------------------------------------------------- main

def to_png(svg_path: Path, png_path: Path, zoom: float = 1.0) -> bool:
    exe = shutil.which("rsvg-convert")
    if not exe:
        print(f"note: rsvg-convert not found, skipped {png_path.name}")
        return False
    subprocess.run([exe, "-z", str(zoom), "-o", str(png_path), str(svg_path)], check=True)
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--site-url", default="", help="public URL of the GitHub Pages site (for link previews)")
    ap.add_argument("--repo-url", default="", help="link to the source repo, shown in the page footer")
    ap.add_argument("--watermark", default="", help="optional note shown on every output (e.g. for previews)")
    args = ap.parse_args()

    snap, history = load()
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / ".nojekyll").touch()

    card = DOCS / "card.svg"
    card.write_text(card_svg(snap, args.watermark), encoding="utf-8")
    to_png(card, DOCS / "card.png", zoom=2)
    (DOCS / "card-mini.svg").write_text(mini_card_svg(snap, args.watermark), encoding="utf-8")

    og = DOCS / "og.svg"
    og.write_text(og_svg(snap, args.site_url, args.watermark), encoding="utf-8")
    to_png(og, DOCS / "og.png")

    (DOCS / "index.html").write_text(page_html(snap, history, args.site_url, args.watermark, args.repo_url),
                                     encoding="utf-8")
    print("Rendered docs/card.svg, docs/card-mini.svg, docs/card.png, docs/og.png and docs/index.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
