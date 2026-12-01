#!/usr/bin/env python3
"""Replace the top-5+'other' language pie chart in profile-bw-dual.svg with
all languages across every non-fork repository owned by the GitHub user.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import urllib.error
import urllib.request
from typing import Any

GITHUB_GRAPHQL_URL = os.environ.get("GITHUB_ENDPOINT", "https://api.github.com/graphql")
GITHUB_REST_URL = "https://api.github.com"

# Fallback GitHub Linguist colors for unauthenticated REST runs.
LINGUIST_COLORS: dict[str, str] = {
    "Assembly": "#6E4C13",
    "Batchfile": "#C1F12E",
    "C": "#555555",
    "C#": "#178600",
    "C++": "#f34b7d",
    "CMake": "#DA3434",
    "CSS": "#663399",
    "Dart": "#00B4AB",
    "Dockerfile": "#384d54",
    "Go": "#00ADD8",
    "HTML": "#e34c26",
    "Java": "#b07219",
    "JavaScript": "#f1e05a",
    "JSON": "#292929",
    "Jupyter Notebook": "#DA5B0B",
    "Kotlin": "#A97BFF",
    "Lua": "#000080",
    "Makefile": "#427819",
    "Markdown": "#083fa1",
    "PHP": "#4F5D95",
    "PLpgSQL": "#336790",
    "PowerShell": "#012456",
    "Python": "#3572A5",
    "Ruby": "#701516",
    "Rust": "#dea584",
    "SCSS": "#c6538c",
    "Shell": "#89e051",
    "SQL": "#e38c00",
    "Svelte": "#ff3e00",
    "Swift": "#F05138",
    "TypeScript": "#3178c6",
    "Vue": "#41b883",
    "YAML": "#cb171e",
}

FALLBACK_PALETTE = [
    "#3178c6",
    "#f1e05a",
    "#e34c26",
    "#f34b7d",
    "#663399",
    "#3572A5",
    "#00ADD8",
    "#dea584",
    "#89e051",
    "#00B4AB",
    "#A97BFF",
    "#b07219",
]


def _request_json(url: str, headers: dict[str, str], payload: dict[str, Any] | None = None) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_languages_graphql(username: str, token: str) -> list[dict[str, Any]]:
    query = """
    query($login: String!, $cursor: String) {
      user(login: $login) {
        repositories(first: 100, after: $cursor, ownerAffiliations: OWNER, isFork: false) {
          pageInfo {
            hasNextPage
            endCursor
          }
          nodes {
            name
            languages(first: 30, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node {
                  name
                  color
                }
              }
            }
          }
        }
      }
    }
    """
    headers = {
        "Authorization": f"bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "zero-sus-all-languages-svg",
    }
    totals: dict[str, dict[str, Any]] = {}
    cursor: str | None = None

    while True:
        res = _request_json(
            GITHUB_GRAPHQL_URL,
            headers,
            {"query": query, "variables": {"login": username, "cursor": cursor}},
        )
        if "errors" in res and res["errors"]:
            raise RuntimeError(f"GraphQL error: {res['errors']}")
        repos = res["data"]["user"]["repositories"]
        for repo in repos["nodes"]:
            for edge in repo["languages"]["edges"]:
                name = edge["node"]["name"]
                color = edge["node"]["color"] or LINGUIST_COLORS.get(name)
                size = int(edge["size"])
                if size <= 0:
                    continue
                if name not in totals:
                    totals[name] = {"language": name, "color": color, "bytes": 0}
                elif not totals[name]["color"] and color:
                    totals[name]["color"] = color
                totals[name]["bytes"] += size
        if not repos["pageInfo"]["hasNextPage"]:
            break
        cursor = repos["pageInfo"]["endCursor"]

    return _finalize_languages(totals)


def fetch_languages_rest(username: str, token: str | None = None) -> list[dict[str, Any]]:
    headers = {"User-Agent": "zero-sus-all-languages-svg"}
    if token:
        headers["Authorization"] = f"bearer {token}"

    totals: dict[str, dict[str, Any]] = {}
    page = 1
    while True:
        url = f"{GITHUB_REST_URL}/users/{username}/repos?per_page=100&page={page}&type=owner"
        repos = _request_json(url, headers)
        if not repos:
            break
        for repo in repos:
            if repo.get("fork"):
                continue
            langs = _request_json(repo["languages_url"], headers)
            for name, size in langs.items():
                size = int(size)
                if size <= 0:
                    continue
                if name not in totals:
                    totals[name] = {
                        "language": name,
                        "color": LINGUIST_COLORS.get(name),
                        "bytes": 0,
                    }
                totals[name]["bytes"] += size
        if len(repos) < 100:
            break
        page += 1

    return _finalize_languages(totals)


def _finalize_languages(totals: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    items = sorted(totals.values(), key=lambda x: (-x["bytes"], x["language"].lower()))
    for idx, item in enumerate(items):
        if not item["color"]:
            item["color"] = LINGUIST_COLORS.get(
                item["language"], FALLBACK_PALETTE[idx % len(FALLBACK_PALETTE)]
            )
    return items


def xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def format_pct(pct: float) -> str:
    if pct >= 1.0:
        return f"{pct:.1f}%"
    return f"{pct:.2f}%"


def animate_values(index: int, total: int, steps: int = 5) -> str:
    vals = []
    for i in range(total + steps):
        if i < index:
            vals.append("0")
        else:
            v = min((i - index) / steps, 1.0)
            vals.append("1" if v == 1.0 else f"{v:.2g}")
    return ";".join(vals)


def compute_slice_angles(languages: list[dict[str, Any]], min_deg: float = 2.0) -> list[float]:
    """Compute sweep angles in degrees summing to 360.0 while keeping tiny slices visible."""
    total_bytes = sum(x["bytes"] for x in languages)
    if total_bytes <= 0:
        return []
    if len(languages) == 1:
        return [360.0]

    effective_min = min(min_deg, 180.0 / len(languages))
    raw = [x["bytes"] / total_bytes * 360.0 for x in languages]
    small_idx = [i for i, a in enumerate(raw) if a < effective_min]
    large_idx = [i for i, a in enumerate(raw) if a >= effective_min]
    if not small_idx or not large_idx:
        return raw

    deficit = sum(effective_min - raw[i] for i in small_idx)
    large_total = sum(raw[i] for i in large_idx)
    angles = list(raw)
    for i in small_idx:
        angles[i] = effective_min
    for i in large_idx:
        angles[i] = raw[i] - deficit * (raw[i] / large_total)
    return angles


def donut_arc_path(cx: float, cy: float, r_outer: float, r_inner: float, start_deg: float, end_deg: float) -> str:
    """SVG path for an annular sector where 0 deg is 12 o'clock and angles increase clockwise."""
    if end_deg - start_deg >= 359.99:
        # Full ring as two half-arcs
        return (
            f"M {cx:.3f},{cy - r_outer:.3f} "
            f"A {r_outer:.3f},{r_outer:.3f} 0 1,1 {cx:.3f},{cy + r_outer:.3f} "
            f"A {r_outer:.3f},{r_outer:.3f} 0 1,1 {cx:.3f},{cy - r_outer:.3f} Z "
            f"M {cx:.3f},{cy - r_inner:.3f} "
            f"A {r_inner:.3f},{r_inner:.3f} 0 1,0 {cx:.3f},{cy + r_inner:.3f} "
            f"A {r_inner:.3f},{r_inner:.3f} 0 1,0 {cx:.3f},{cy - r_inner:.3f} Z"
        )

    a0 = math.radians(start_deg - 90.0)
    a1 = math.radians(end_deg - 90.0)
    large_arc = 1 if (end_deg - start_deg) > 180.0 else 0

    ox0 = cx + r_outer * math.cos(a0)
    oy0 = cy + r_outer * math.sin(a0)
    ox1 = cx + r_outer * math.cos(a1)
    oy1 = cy + r_outer * math.sin(a1)

    ix1 = cx + r_inner * math.cos(a1)
    iy1 = cy + r_inner * math.sin(a1)
    ix0 = cx + r_inner * math.cos(a0)
    iy0 = cy + r_inner * math.sin(a0)

    return (
        f"M {ox0:.3f},{oy0:.3f} "
        f"A {r_outer:.3f},{r_outer:.3f} 0 {large_arc},1 {ox1:.3f},{oy1:.3f} "
        f"L {ix1:.3f},{iy1:.3f} "
        f"A {r_inner:.3f},{r_inner:.3f} 0 {large_arc},0 {ix0:.3f},{iy0:.3f} Z"
    )


def build_donut_group(languages: list[dict[str, Any]], is_animated: bool = True) -> str:
    if not languages:
        return ""

    total_bytes = sum(x["bytes"] for x in languages)
    n = len(languages)

    # Group positioned in bottom-left empty triangle of the 1280x850 canvas.
    origin_x = 30
    origin_y = 518
    cx = 108.0
    cy = 138.0
    r_outer = 106.0
    r_inner = 61.0

    sweeps = compute_slice_angles(languages, min_deg=2.2)
    pad_deg = 0.7 if n > 1 else 0.0

    parts: list[str] = [
        f'<!-- ALL_LANGUAGES_START --><g id="all-languages-chart" transform="translate({origin_x}, {origin_y})">'
    ]

    # Donut ring
    parts.append(f'<g transform="translate({cx:.1f}, {cy:.1f})">')
    cur_deg = 0.0
    for idx, (lang, sweep) in enumerate(zip(languages, sweeps)):
        s_deg = cur_deg + pad_deg / 2.0
        e_deg = cur_deg + sweep - pad_deg / 2.0
        if e_deg <= s_deg:
            e_deg = cur_deg + sweep
            s_deg = cur_deg
        d_path = donut_arc_path(0.0, 0.0, r_outer, r_inner, s_deg, e_deg)
        pct = lang["bytes"] / total_bytes * 100.0
        title = xml_escape(f'{lang["language"]}: {pct:.2f}% ({lang["bytes"]:,} bytes)')
        anim = ""
        if is_animated:
            vals = animate_values(idx, n)
            anim = f'<animate attributeName="fill-opacity" values="{vals}" dur="3s" repeatCount="1"></animate>'
        parts.append(
            f'<path d="{d_path}" style="fill: {lang["color"]};" stroke="none">'
            f"<title>{title}</title>{anim}</path>"
        )
        cur_deg += sweep

    # Center summary inside donut hole
    parts.append(
        f'<text x="0" y="-5" text-anchor="middle" dominant-baseline="central" '
        f'class="fill-strong" font-size="28px" font-weight="bold">{n}</text>'
    )
    parts.append(
        f'<text x="0" y="19" text-anchor="middle" dominant-baseline="central" '
        f'class="fill-weak" font-size="10.5px" font-weight="600" letter-spacing="1.4">LANGUAGES</text>'
    )
    parts.append("</g>")

    # Multi-column legend to the right of the donut, avoiding 3D bars above and stats below.
    if n <= 7:
        cols = 1
        col_xs = [238]
        col_width = 215
        row_step = 30
        start_y = 60
    elif n <= 14:
        cols = 2
        col_xs = [238, 412]
        col_width = 156
        rows_per_col = math.ceil(n / cols)
        row_step = 27 if rows_per_col <= 6 else 24
        start_y = 92 if rows_per_col <= 6 else 86
    else:
        cols = 3
        col_xs = [234, 370, 506]
        col_width = 124
        rows_per_col = math.ceil(n / cols)
        row_step = max(18, min(24, int(170 / max(rows_per_col, 1))))
        start_y = 94

    rows_per_col = math.ceil(n / cols)
    swatch_size = 13 if cols <= 2 else 11
    font_size = 14 if cols <= 2 else 12
    pct_font_size = 12 if cols <= 2 else 10.5

    parts.append("<g>")
    for idx, lang in enumerate(languages):
        col = idx // rows_per_col
        row = idx % rows_per_col
        lx = col_xs[col]
        ly = start_y + row * row_step

        pct = lang["bytes"] / total_bytes * 100.0
        pct_text = format_pct(pct)
        name = xml_escape(lang["language"])
        title = xml_escape(f'{lang["language"]}: {pct:.2f}% ({lang["bytes"]:,} bytes)')
        anim = ""
        if is_animated:
            vals = animate_values(idx, n)
            anim = f'<animate attributeName="fill-opacity" values="{vals}" dur="3s" repeatCount="1"></animate>'

        parts.append(
            f'<rect x="{lx}" y="{ly - swatch_size / 2:.1f}" width="{swatch_size}" '
            f'height="{swatch_size}" rx="3" fill="{lang["color"]}" '
            f'stroke="#888888" stroke-opacity="0.35" stroke-width="0.75">'
            f"<title>{title}</title>{anim}</rect>"
        )
        parts.append(
            f'<text x="{lx + swatch_size + 7}" y="{ly:.1f}" dominant-baseline="central" '
            f'class="fill-fg" font-size="{font_size}px" font-weight="600">{name}'
            f"<title>{title}</title>{anim}</text>"
        )
        parts.append(
            f'<text x="{lx + col_width}" y="{ly:.1f}" dominant-baseline="central" '
            f'text-anchor="end" class="fill-weak" font-size="{pct_font_size}px">{pct_text}'
            f"<title>{title}</title>{anim}</text>"
        )
    parts.append("</g>")
    parts.append("</g><!-- ALL_LANGUAGES_END -->")
    return "".join(parts)


def patch_svg(svg_path: str, languages: list[dict[str, Any]]) -> None:
    with open(svg_path, "r", encoding="utf-8") as f:
        svg = f.read()

    # Match either an already-patched block or the original (40, 520) pie group.
    pattern = re.compile(
        r"(<!-- ALL_LANGUAGES_START -->.*?<!-- ALL_LANGUAGES_END -->)|"
        r'(<g id="all-languages-chart"[^>]*>.*?</g><g>.*?</g></g>)|'
        r'(<g transform="translate\(40, 520\)"><g transform="translate\([^)]+\)">.*?</g><g transform="translate\([^)]+\)">.*?</g></g>)',
        re.DOTALL,
    )
    match = pattern.search(svg)
    if not match:
        raise RuntimeError(f"Could not locate language pie chart group in {svg_path}")

    new_group = build_donut_group(languages, is_animated=True)
    updated_svg = svg[: match.start()] + new_group + svg[match.end() :]

    with open(svg_path, "w", encoding="utf-8") as f:
        f.write(updated_svg)


def main() -> int:
    username = (
        (sys.argv[1] if len(sys.argv) > 1 else "")
        or os.environ.get("GH_USERNAME")
        or os.environ.get("GITHUB_REPOSITORY_OWNER")
        or "ZERO-SUS"
    )
    token = os.environ.get("GH_STATS_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    svg_path = os.environ.get("SVG_PATH", "profile-3d-contrib/profile-bw-dual.svg")

    languages: list[dict[str, Any]] = []
    if token:
        try:
            languages = fetch_languages_graphql(username, token)
        except Exception as exc:
            print(f"GraphQL fetch failed ({exc}); falling back to REST API...", file=sys.stderr)

    if not languages:
        languages = fetch_languages_rest(username, token or None)

    if not languages:
        print("No repository languages found; leaving SVG unchanged.", file=sys.stderr)
        return 0

    total_bytes = sum(x["bytes"] for x in languages)
    print(f"Found {len(languages)} languages across {username}'s repositories ({total_bytes:,} bytes):")
    for lang in languages:
        pct = lang["bytes"] / total_bytes * 100.0
        print(f"  - {lang['language']}: {pct:.2f}% ({lang['bytes']:,} bytes) [{lang['color']}]")

    patch_svg(svg_path, languages)
    print(f"Updated {svg_path} successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
