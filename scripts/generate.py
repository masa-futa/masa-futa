#!/usr/bin/env python3
"""Generate the profile README cards (SVG) from the GitHub GraphQL API.

Usage:
    GH_TOKEN=... python3 scripts/generate.py

Environment:
    GH_TOKEN / GITHUB_TOKEN  token for the GraphQL API (required)
    PROFILE_USER             GitHub login (default: masa-futa)
    OUT_DIR                  output directory (default: assets)

Outputs (dark / light each):
    header-*.svg         typing header
    contributions-*.svg  heatmap + stats + day of week
    activity-*.svg       radar + monthly chart + languages
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import sys
import urllib.request
from html import escape
from pathlib import Path

USER = os.environ.get("PROFILE_USER", "masa-futa")
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
OUT_DIR = Path(os.environ.get("OUT_DIR", "assets"))
README = Path(os.environ.get("README", "README.md"))

# PROJECTS: public / non-fork / non-archived repos, most recently pushed first
PROJECT_COUNT = 4
PROJECT_EXCLUDE = {USER, "policy"}
PROJECTS_START = "<!-- PROJECTS:START -->"
PROJECTS_END = "<!-- PROJECTS:END -->"

HEADER_LINES = [
    "Hi, I'm masa-futa 👋",
    "Mobile Developer — Flutter / Swift / Kotlin",
    "Building tools for AI-assisted development",
]

THEMES = {
    "dark": {
        "bg": "#0d1117", "border": "#30363d", "line": "#21262d",
        "text": "#e6edf3", "sub": "#b1bac4", "muted": "#7d8590",
        "blue": "#58a6ff", "green": "#3fb950", "purple": "#bc8cff",
        "grid": "#21262d", "track": "#21262d",
        "heat": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"],
    },
    "light": {
        "bg": "#ffffff", "border": "#d0d7de", "line": "#eaeef2",
        "text": "#1f2328", "sub": "#3d444d", "muted": "#6e7781",
        "blue": "#0969da", "green": "#1a7f37", "purple": "#8250df",
        "grid": "#eaeef2", "track": "#eaeef2",
        "heat": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"],
    },
}

FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif"
MONO = "ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'Liberation Mono',monospace"
WIDTH = 800


# --------------------------------------------------------------------------- data

def gql(query: str) -> dict:
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query}).encode(),
        headers={"Authorization": f"bearer {TOKEN}", "User-Agent": "profile-cards"},
    )
    with urllib.request.urlopen(req, timeout=60) as res:
        body = json.load(res)
    if body.get("errors"):
        raise RuntimeError(json.dumps(body["errors"], ensure_ascii=False))
    return body["data"]


def month_starts(today: dt.date, count: int) -> list[dt.date]:
    y, m = today.year, today.month
    out = []
    for _ in range(count):
        out.append(dt.date(y, m, 1))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out[::-1]


def next_month(d: dt.date) -> dt.date:
    return dt.date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def fetch(today: dt.date) -> dict:
    u = gql(f"""query{{user(login:"{USER}"){{
        createdAt
        pullRequests{{totalCount}} issues{{totalCount}} issueComments{{totalCount}}
        contributionsCollection{{contributionCalendar{{totalContributions
            weeks{{contributionDays{{date contributionCount weekday}}}}}}}}
    }}}}""")["user"]

    # monthly breakdown (last 24 months)
    months = month_starts(today, 24)
    parts = []
    for i, start in enumerate(months):
        end = next_month(start) - dt.timedelta(days=1)
        parts.append(
            f'm{i}:contributionsCollection(from:"{start}T00:00:00Z",to:"{end}T23:59:59Z")'
            "{totalCommitContributions totalPullRequestContributions totalPullRequestReviewContributions}"
        )
    mres = gql(f'query{{user(login:"{USER}"){{{" ".join(parts)}}}}}')["user"]
    monthly = [
        (s, mres[f"m{i}"]["totalCommitContributions"],
         mres[f"m{i}"]["totalPullRequestContributions"],
         mres[f"m{i}"]["totalPullRequestReviewContributions"])
        for i, s in enumerate(months)
    ]

    # lifetime totals (contributionsCollection spans at most one year)
    first_year = int(u["createdAt"][:4])
    parts = []
    for y in range(first_year, today.year + 1):
        parts.append(
            f'y{y}:contributionsCollection(from:"{y}-01-01T00:00:00Z",to:"{y}-12-31T23:59:59Z")'
            "{totalCommitContributions totalPullRequestReviewContributions contributionCalendar{totalContributions}}"
        )
    yres = gql(f'query{{user(login:"{USER}"){{{" ".join(parts)}}}}}')["user"]
    years = list(yres.values())

    # languages across owned, non-fork repositories
    langs: dict[str, list] = {}
    cursor = None
    while True:
        after = f',after:"{cursor}"' if cursor else ""
        r = gql(f"""query{{user(login:"{USER}"){{repositories(ownerAffiliations:OWNER,isFork:false,first:100{after}){{
            pageInfo{{hasNextPage endCursor}}
            nodes{{languages(first:20){{edges{{size node{{name color}}}}}}}}}}}}}}""")["user"]["repositories"]
        for repo in r["nodes"]:
            for e in repo["languages"]["edges"]:
                name = e["node"]["name"]
                entry = langs.setdefault(name, [0, e["node"]["color"] or "#8b949e"])
                entry[0] += e["size"]
        if not r["pageInfo"]["hasNextPage"]:
            break
        cursor = r["pageInfo"]["endCursor"]

    # recently pushed public repositories for the PROJECTS list
    pres = gql(f"""query{{user(login:"{USER}"){{repositories(ownerAffiliations:OWNER,privacy:PUBLIC,isFork:false,
        first:30,orderBy:{{field:PUSHED_AT,direction:DESC}}){{
        nodes{{name url description isArchived primaryLanguage{{name}}}}}}}}}}""")["user"]["repositories"]["nodes"]
    projects = [r for r in pres if not r["isArchived"] and r["name"] not in PROJECT_EXCLUDE][:PROJECT_COUNT]

    cal = u["contributionsCollection"]["contributionCalendar"]
    return {
        "projects": projects,
        "calendar": cal,
        "monthly": monthly,
        "lifetime": {
            "Commits": sum(y["totalCommitContributions"] for y in years),
            "PRs": u["pullRequests"]["totalCount"],
            "Reviews": sum(y["totalPullRequestReviewContributions"] for y in years),
            "Issues": u["issues"]["totalCount"],
            "Comments": u["issueComments"]["totalCount"],
        },
        "all_time": sum(y["contributionCalendar"]["totalContributions"] for y in years),
        "languages": langs,
    }


# --------------------------------------------------------------------------- helpers

def fmt(n: float) -> str:
    return f"{n:,.0f}" if n == int(n) else f"{n:,.1f}"


def text(x, y, s, size=12, fill="#000", weight=400, anchor="start", family=FONT, extra=""):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{extra}>{escape(str(s))}</text>')


def text2(x, y, main, suffix, t, size=12, main_fill=None, weight=400, suffix_size=None, anchor="start", gap=" "):
    """main text followed by a muted suffix, laid out by the renderer (no width guessing)."""
    ss = suffix_size or size
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size}" text-anchor="{anchor}" '
            f'fill="{main_fill or t["text"]}" font-weight="{weight}">{escape(str(main))}'
            f'<tspan fill="{t["muted"]}" font-size="{ss}" font-weight="400">{escape(gap + str(suffix))}</tspan></text>')


def label(x, y, s, t):
    return text(x, y, s.upper(), 11, t["blue"], 600, extra=' letter-spacing="1.4"')


def card(height: int, t: dict, body: str, defs: str = "") -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" viewBox="0 0 {WIDTH} {height}">
<defs>
  <linearGradient id="cardbg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{t['blue']}" stop-opacity=".06"/>
    <stop offset=".45" stop-color="{t['blue']}" stop-opacity="0"/>
    <stop offset="1" stop-color="{t['purple']}" stop-opacity=".05"/>
  </linearGradient>
  {defs}
</defs>
<rect x=".5" y=".5" width="{WIDTH - 1}" height="{height - 1}" rx="8" fill="{t['bg']}" stroke="{t['border']}"/>
<rect x=".5" y=".5" width="{WIDTH - 1}" height="{height - 1}" rx="8" fill="url(#cardbg)"/>
{body}
</svg>
"""


def nice_ceil(v: float) -> tuple[float, float]:
    """Round the axis max up to a nice number. Returns (max, step) for 5 steps."""
    if v <= 0:
        return 5, 1
    raw = v / 5
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            step = m * mag
            return step * 5, step
    return v, v / 5


# --------------------------------------------------------------------------- header

def render_header(t: dict) -> str:
    fs, char_w, emoji_w = 15, 15 * 0.602, 15 * 1.25
    x0, y0, h = 2, 21, 30
    type_ms, hold_ms, del_ms, gap_ms = 70, 1800, 30, 400

    def width(s: str, n: int) -> float:
        return sum(emoji_w if ord(c) > 0x2FFF else char_w for c in list(s)[:n])

    # global timeline: (time_ms, active line, chars visible)
    frames: list[tuple[int, int, int]] = []
    now = 0
    for li, s in enumerate(HEADER_LINES):
        n = len(s)
        for c in range(n + 1):
            frames.append((now, li, c))
            now += type_ms if c < n else hold_ms
        for c in range(n - 1, -1, -1):
            frames.append((now, li, c))
            now += del_ms if c > 0 else gap_ms
    total = now
    key_times = ";".join(f"{f[0] / total:.5f}" for f in frames)
    dur = f"{total / 1000:.2f}s"

    body = []
    for li, s in enumerate(HEADER_LINES):
        widths = ";".join(f"{(width(s, c) if fl == li else 0):.1f}" for _, fl, c in frames)
        body.append(
            f'<clipPath id="c{li}"><rect x="{x0}" y="0" width="0" height="{h}">'
            f'<animate attributeName="width" values="{widths}" keyTimes="{key_times}" dur="{dur}" '
            f'calcMode="discrete" repeatCount="indefinite"/></rect></clipPath>'
            + text(x0, y0, s, fs, t["blue"], 500, family=MONO, extra=f' clip-path="url(#c{li})"')
        )
    cursor_x = ";".join(f"{x0 + width(HEADER_LINES[fl], c) + 1:.1f}" for _, fl, c in frames)
    body.append(
        f'<rect x="{x0}" y="{y0 - 13}" width="8" height="16" fill="{t["blue"]}" opacity=".7">'
        f'<animate attributeName="x" values="{cursor_x}" keyTimes="{key_times}" dur="{dur}" '
        f'calcMode="discrete" repeatCount="indefinite"/>'
        f'<animate attributeName="opacity" values=".7;0;.7" keyTimes="0;.5;1" dur="1s" '
        f'calcMode="discrete" repeatCount="indefinite"/></rect>'
    )
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{h}" '
            f'viewBox="0 0 {WIDTH} {h}">\n' + "\n".join(body) + "\n</svg>\n")


# --------------------------------------------------------------------------- contributions

def heat_level(n: int) -> int:
    return 0 if n == 0 else 1 if n < 3 else 2 if n < 10 else 3 if n < 30 else 4


def render_contributions(d: dict, t: dict, today: dt.date) -> str:
    cal = d["calendar"]
    weeks = [w["contributionDays"] for w in cal["weeks"]]
    days = [x for w in weeks for x in w]
    counts = [x["contributionCount"] for x in days]
    total = cal["totalContributions"]

    longest = run = 0
    for c in counts:
        run = run + 1 if c else 0
        longest = max(longest, run)
    current = 0
    tail = counts[:-1] if counts and counts[-1] == 0 else counts  # today may not have activity yet
    for c in reversed(tail):
        if not c:
            break
        current += 1

    dow = [0] * 7
    for x in days:
        dow[x["weekday"]] += x["contributionCount"]

    P = 24
    out = []
    y = 30
    out.append(label(P, y, "Contributions", t))
    y += 26
    out.append(text2(P, y, fmt(total), "  contributions in the last year", t, 15, weight=600, suffix_size=12, gap=""))

    # heatmap
    cell, gap = 11, 3
    step = cell + gap
    grid_w = len(weeks) * step - gap
    hx = P + (WIDTH - 2 * P - grid_w) / 2
    hy = y + 14
    for wi, w in enumerate(weeks):
        for x in w:
            lv = heat_level(x["contributionCount"])
            out.append(
                f'<rect x="{hx + wi * step:.1f}" y="{hy + x["weekday"] * step}" width="{cell}" height="{cell}" '
                f'rx="2" fill="{t["heat"][lv]}" stroke="#7f7f7f" stroke-opacity=".08">'
                f'<title>{x["date"]}: {x["contributionCount"]}</title></rect>'
            )
    y = hy + 7 * step + 12
    first = dt.date.fromisoformat(days[0]["date"])
    out.append(text(P, y, f"{first:%b %Y} – {today:%b %Y}", 11, t["muted"]))
    lx = WIDTH - P - 5 * 13 - 32
    out.append(text(lx - 6, y, "Less", 11, t["muted"], anchor="end"))
    for i, c in enumerate(t["heat"]):
        out.append(f'<rect x="{lx + i * 13}" y="{y - 9}" width="10" height="10" rx="2" fill="{c}"/>')
    out.append(text(lx + 5 * 13 + 2, y, "More", 11, t["muted"]))

    # divider
    y += 18
    out.append(f'<line x1="{P}" x2="{WIDTH - P}" y1="{y}" y2="{y}" stroke="{t["line"]}"/>')
    y += 28
    col2 = WIDTH / 2 + 8
    out.append(label(P, y, "Stats", t))
    out.append(label(col2, y, "Day of week", t))

    stats = [
        ("Avg", f"{total / max(1, len(counts)):.1f}", "/day"),
        ("Peak", fmt(max(counts or [0])), "/day"),
        ("Active days", fmt(sum(1 for c in counts if c)), ""),
        ("Current streak", fmt(current), "days"),
        ("Longest streak", fmt(longest), "days"),
        ("Total (all time)", fmt(d["all_time"]), ""),
    ]
    sy = y + 24
    for i, (k, v, unit) in enumerate(stats):
        cx = P + (i % 2) * 170
        cy = sy + (i // 2) * 46
        out.append(text(cx, cy, k, 11, t["muted"]))
        out.append(text2(cx, cy + 22, v, unit, t, 18, weight=600, suffix_size=11) if unit
                   else text(cx, cy + 22, v, 18, t["text"], 600))

    names = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
    dsum = sum(dow) or 1
    dmax = max(dow) or 1
    bx, bw = col2 + 36, WIDTH - P - (col2 + 36) - 96
    for i, v in enumerate(dow):
        ry = y + 20 + i * 20
        top = v == dmax and v > 0
        out.append(text(col2, ry + 8, names[i], 11.5, t["muted"]))
        out.append(f'<rect x="{bx}" y="{ry}" width="{bw}" height="9" rx="4.5" fill="{t["track"]}"/>')
        if v:
            fill = "url(#dowtop)" if top else "url(#dow)"
            glow = ' filter="url(#glow)"' if top else ""
            out.append(f'<rect x="{bx}" y="{ry}" width="{max(9, bw * v / dmax):.1f}" height="9" rx="4.5" fill="{fill}"{glow}/>')
        out.append(text2(WIDTH - P, ry + 8, fmt(v), f"({v / dsum * 100:.1f}%)", t, 11.5, main_fill=t["sub"], anchor="end"))

    height = int(max(sy + 2 * 46 + 34, y + 20 + 7 * 20 + 14))
    h = t["heat"]
    defs = f"""<linearGradient id="dow" x1="0" x2="1"><stop offset="0" stop-color="{h[1]}"/><stop offset="1" stop-color="{h[3]}"/></linearGradient>
  <linearGradient id="dowtop" x1="0" x2="1"><stop offset="0" stop-color="{h[2]}"/><stop offset="1" stop-color="{h[4]}"/></linearGradient>
  <filter id="glow" x="-20%" y="-200%" width="140%" height="500%"><feGaussianBlur stdDeviation="3" in="SourceGraphic" result="b"/>
    <feComponentTransfer in="b" result="b2"><feFuncA type="linear" slope=".45"/></feComponentTransfer>
    <feMerge><feMergeNode in="b2"/><feMergeNode in="SourceGraphic"/></feMerge></filter>"""
    return card(height, t, "\n".join(out), defs)


# --------------------------------------------------------------------------- activity

def render_activity(d: dict, t: dict) -> str:
    P = 24
    out = []
    y = 30
    out.append(label(P, y, "Overall", t))
    out.append(label(330, y, "Monthly contributions", t))

    # radar (log scale)
    axes = list(d["lifetime"].items())
    n = len(axes)
    cx, cy, R = 165, 150, 82
    levels = max(3, math.ceil(math.log10(max(v for _, v in axes) or 1)))

    def pt(i, r):
        a = -math.pi / 2 + i * 2 * math.pi / n
        return cx + r * math.cos(a), cy + r * math.sin(a)

    out.append(f'<circle cx="{cx}" cy="{cy}" r="{R + 8}" fill="url(#rbg)"/>')
    for k in range(1, levels + 1):
        pts = " ".join(f"{x:.1f},{yy:.1f}" for x, yy in (pt(i, R * k / levels) for i in range(n)))
        out.append(f'<polygon points="{pts}" fill="none" stroke="{t["grid"]}"/>')
    for i in range(n):
        x, yy = pt(i, R)
        out.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{yy:.1f}" stroke="{t["grid"]}"/>')
    for k in range(1, levels):
        v = 10 ** k
        out.append(text(cx + 4, cy - R * k / levels + 3, f"{v // 1000}k" if v >= 1000 else v, 8, t["muted"]))
    vals = [pt(i, R * min(1, math.log10(max(1, v)) / levels)) for i, (_, v) in enumerate(axes)]
    out.append(f'<polygon points="{" ".join(f"{x:.1f},{yy:.1f}" for x, yy in vals)}" '
               f'fill="url(#rf)" stroke="url(#rs)" stroke-width="1.8" stroke-linejoin="round"/>')
    for x, yy in vals:
        out.append(f'<circle cx="{x:.1f}" cy="{yy:.1f}" r="2.8" fill="url(#rs)"/>')
    for i, (name, v) in enumerate(axes):
        x, yy = pt(i, R + 20)
        anchor = "middle" if abs(x - cx) < 5 else ("start" if x > cx else "end")
        dx = {"start": -6, "end": 6, "middle": 0}[anchor]
        dy = -4 if yy < cy - 5 else 6
        out.append(text(x + dx, yy + dy, name, 11, t["text"], anchor=anchor))
        out.append(text(x + dx, yy + dy + 13, fmt(v), 10, t["muted"], 600, anchor=anchor))

    # monthly line chart
    monthly = d["monthly"]
    L, Rr, T, B = 362, WIDTH - P - 6, 48, 236
    peak = max(max(m[1], m[2], m[3]) for m in monthly)
    ymax, ystep = nice_ceil(peak)

    def X(i):
        return L + i * (Rr - L) / (len(monthly) - 1)

    def Y(v):
        return B - (B - T) * v / ymax

    k = 0.0
    while k <= ymax + 1e-9:
        out.append(f'<line x1="{L}" x2="{Rr}" y1="{Y(k):.1f}" y2="{Y(k):.1f}" stroke="{t["grid"]}"/>')
        out.append(text(L - 6, Y(k) + 3, fmt(k), 9, t["muted"], anchor="end"))
        k += ystep
    for i, m in enumerate(monthly):
        if i % 6 == 0 or i == len(monthly) - 1:
            out.append(text(X(i), B + 16, f"{m[0]:%y-%m}", 9, t["muted"], anchor="middle"))

    def series(idx):
        return " ".join(f"{X(i):.1f},{Y(m[idx]):.1f}" for i, m in enumerate(monthly))

    for idx, grad in ((1, "ga"), (2, "gb")):
        out.append(f'<polygon fill="url(#{grad})" points="{X(0):.1f},{Y(0):.1f} {series(idx)} {X(len(monthly) - 1):.1f},{Y(0):.1f}"/>')
    out.append(f'<polyline fill="none" stroke="{t["purple"]}" stroke-width="1.8" stroke-dasharray="2 3" stroke-linejoin="round" points="{series(3)}"/>')
    out.append(f'<polyline fill="none" stroke="{t["blue"]}" stroke-width="1.8" stroke-dasharray="5 3" stroke-linejoin="round" points="{series(2)}"/>')
    out.append(f'<polyline fill="none" stroke="url(#gs)" stroke-width="2" stroke-linejoin="round" points="{series(1)}"/>')
    lgx = (L + Rr) / 2 - 110
    for i, (name, col, dash) in enumerate((("Commits", t["green"], ""), ("PRs", t["blue"], "5 3"), ("Reviews", t["purple"], "2 3"))):
        x = lgx + i * 80
        da = f' stroke-dasharray="{dash}"' if dash else ""
        out.append(f'<line x1="{x}" x2="{x + 16}" y1="{B + 36}" y2="{B + 36}" stroke="{col}" stroke-width="2"{da}/>')
        out.append(text(x + 22, B + 40, name, 11, t["muted"]))

    # languages
    y = 300
    out.append(f'<line x1="{P}" x2="{WIDTH - P}" y1="{y}" y2="{y}" stroke="{t["line"]}"/>')
    y += 28
    out.append(label(P, y, "Languages", t))
    langs = sorted(d["languages"].items(), key=lambda kv: -kv[1][0])
    total = sum(v[0] for _, v in langs) or 1
    top = [(n, v[0] / total * 100, v[1]) for n, v in langs[:7]]
    rest = 100 - sum(p for _, p, _ in top)
    if rest > 0.05:
        top.append(("Other", rest, "#8b949e"))
    by = y + 14
    bw = WIDTH - 2 * P
    defs = []
    out.append(f'<clipPath id="barclip"><rect x="{P}" y="{by}" width="{bw}" height="8" rx="4"/></clipPath><g clip-path="url(#barclip)">')
    x = P
    for i, (name, pct, col) in enumerate(top):
        w = bw * pct / 100
        defs.append(f'<linearGradient id="lg{i}" x1="0" x2="1"><stop offset="0" stop-color="{col}"/>'
                    f'<stop offset="1" stop-color="{col}" stop-opacity=".7"/></linearGradient>')
        out.append(f'<rect x="{x:.1f}" y="{by}" width="{max(0, w - 2):.1f}" height="8" fill="url(#lg{i})"/>')
        x += w
    out.append("</g>")
    per_row, col_w = 5, (WIDTH - 2 * P) / 5
    for i, (name, pct, col) in enumerate(top):
        lx = P + (i % per_row) * col_w
        ly = by + 30 + (i // per_row) * 22
        out.append(f'<circle cx="{lx + 4:.1f}" cy="{ly - 4}" r="4" fill="{col}"/>')
        out.append(text2(lx + 13, ly, name, f"{pct:.1f}%", t, 12, main_fill=t["sub"]))
    height = int(by + 30 + ((len(top) - 1) // per_row) * 22 + 24)

    defs_s = f"""<linearGradient id="rf" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{t['blue']}" stop-opacity=".32"/><stop offset="1" stop-color="{t['purple']}" stop-opacity=".12"/></linearGradient>
  <linearGradient id="rs" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{t['blue']}"/><stop offset="1" stop-color="{t['purple']}"/></linearGradient>
  <radialGradient id="rbg"><stop offset="0" stop-color="{t['blue']}" stop-opacity=".08"/><stop offset="1" stop-color="{t['blue']}" stop-opacity="0"/></radialGradient>
  <linearGradient id="ga" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{t['green']}" stop-opacity=".45"/><stop offset="1" stop-color="{t['green']}" stop-opacity="0"/></linearGradient>
  <linearGradient id="gb" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{t['blue']}" stop-opacity=".3"/><stop offset="1" stop-color="{t['blue']}" stop-opacity="0"/></linearGradient>
  <linearGradient id="gs" x1="{L}" x2="{Rr}" y1="0" y2="0" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="{t['green']}" stop-opacity=".55"/><stop offset="1" stop-color="{t['green']}"/></linearGradient>
  """ + "\n  ".join(defs)
    return card(height, t, "\n".join(out), defs_s)


# --------------------------------------------------------------------------- README projects

def render_projects(projects: list[dict]) -> str:
    lines = []
    for r in projects:
        desc = (r["description"] or "").strip()
        if len(desc) > 60:
            desc = desc[:59].rstrip() + "…"
        lang = (r["primaryLanguage"] or {}).get("name")
        meta = " · ".join(x for x in (desc, lang) if x)
        lines.append(f"- [{r['name']}]({r['url']})" + (f" <sub>{escape(meta, quote=False)}</sub>" if meta else ""))
    return "\n".join(lines)


def update_readme(projects: list[dict]) -> None:
    if not README.exists():
        return
    src = README.read_text(encoding="utf-8")
    start, end = src.find(PROJECTS_START), src.find(PROJECTS_END)
    if start < 0 or end < start:
        print(f"skip README: markers {PROJECTS_START} / {PROJECTS_END} not found", file=sys.stderr)
        return
    body = render_projects(projects)
    new = src[: start + len(PROJECTS_START)] + "\n" + body + "\n" + src[end:]
    if new != src:
        README.write_text(new, encoding="utf-8")


# --------------------------------------------------------------------------- main

def main() -> int:
    if not TOKEN:
        print("GH_TOKEN (or GITHUB_TOKEN) is required", file=sys.stderr)
        return 1
    today = dt.datetime.now(dt.timezone.utc).date()
    data = fetch(today)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, t in THEMES.items():
        (OUT_DIR / f"header-{name}.svg").write_text(render_header(t), encoding="utf-8")
        (OUT_DIR / f"contributions-{name}.svg").write_text(render_contributions(data, t, today), encoding="utf-8")
        (OUT_DIR / f"activity-{name}.svg").write_text(render_activity(data, t), encoding="utf-8")
    update_readme(data["projects"])
    print(f"wrote cards to {OUT_DIR}/ and projects to {README}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
