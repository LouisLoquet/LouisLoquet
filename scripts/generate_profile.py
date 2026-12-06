#!/usr/bin/env python3
"""Generate minimalist neofetch-style GitHub profile SVG cards (dark and light)."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET


GRAPHQL_ENDPOINT = "https://api.github.com/graphql"
DEFAULT_USERNAME = "LouisLoquet"
MOCK_CREATED_AT = "2022-10-03T08:54:22Z"

CARD_WIDTH = 840
CARD_HEIGHT = 320
KEY_COLUMN_CHARS = 13
MAX_LINE_CHARS = 76

PROFILE_ROWS: list[tuple[str, str]] = [
    ("Location", "Belgium"),
    ("Education", "Applied Informatics @ HOGENT"),
    ("Focus", "Networking, Linux, Automation & Full-Stack"),
    ("Stack", "Ansible, Docker, Python, TypeScript, React, Cisco / Fortinet"),
    ("Homelab", "Ubuntu Server, Synology NAS, Tailscale"),
    ("Web", "louisloquet.be"),
]

# 15 cols x 9 rows modular terminal block monogram ("LL") with subtle shadow cells.
# 'C' = primary cyan block, 'G' = secondary green block, 'S' = matte shadow block
MONOGRAM_GRID: tuple[str, ...] = (
    "CC......GG.....",
    "CCS.....GGS....",
    "CCS.....GGS....",
    "CCS.....GGS....",
    "CCS.....GGS....",
    "CCS.....GGS....",
    "CCCCCC..GGGGGG.",
    "CCCCCCS.GGGGGGS",
    ".SSSSSS..SSSSSS",
)


@dataclass(frozen=True)
class Theme:
    name: str
    bg: str
    chrome_bg: str
    border: str
    divider: str
    dashed: str
    title_text: str
    user: str
    at: str
    host: str
    key: str
    stat_key: str
    dots: str
    value: str
    value_muted: str
    art_primary: str
    art_secondary: str
    art_shadow: str
    art_frame: str
    dot_red: str
    dot_yellow: str
    dot_green: str
    dot_opacity: str
    swatches: tuple[str, ...]


DARK_THEME = Theme(
    name="dark",
    bg="#0d1117",
    chrome_bg="#161b22",
    border="#30363d",
    divider="#21262d",
    dashed="#30363d",
    title_text="#8b949e",
    user="#56d4dd",
    at="#8b949e",
    host="#3fb950",
    key="#56d4dd",
    stat_key="#3fb950",
    dots="#484f58",
    value="#e6edf3",
    value_muted="#8b949e",
    art_primary="#56d4dd",
    art_secondary="#3fb950",
    art_shadow="#21262d",
    art_frame="#30363d",
    dot_red="#f85149",
    dot_yellow="#d29922",
    dot_green="#3fb950",
    dot_opacity="0.80",
    swatches=("#30363d", "#f85149", "#d29922", "#3fb950", "#56d4dd", "#79c0ff"),
)

LIGHT_THEME = Theme(
    name="light",
    bg="#ffffff",
    chrome_bg="#f6f8fa",
    border="#d0d7de",
    divider="#d8dee4",
    dashed="#d0d7de",
    title_text="#656d76",
    user="#0b7285",
    at="#656d76",
    host="#1a7f37",
    key="#0b7285",
    stat_key="#1a7f37",
    dots="#afb8c1",
    value="#1f2328",
    value_muted="#656d76",
    art_primary="#0b7285",
    art_secondary="#1a7f37",
    art_shadow="#e6ebf1",
    art_frame="#d0d7de",
    dot_red="#cf222e",
    dot_yellow="#bf8700",
    dot_green="#1a7f37",
    dot_opacity="0.78",
    swatches=("#8c959f", "#cf222e", "#bf8700", "#1a7f37", "#0b7285", "#0969da"),
)


@dataclass(frozen=True)
class GitHubStats:
    repos: int
    commits: int
    stars: int
    created_at: datetime


GRAPHQL_QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    createdAt
    contributionsCollection {
      totalCommitContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
      }
    }
    repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC, after: $cursor) {
      totalCount
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        stargazerCount
      }
    }
  }
}
"""


def parse_iso_utc(timestamp: str) -> datetime:
    cleaned = timestamp.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_uptime(created_at: datetime, now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    if current < created_at:
        return "< 1 month"

    years = current.year - created_at.year
    months = current.month - created_at.month
    if current.day < created_at.day:
        months -= 1
    if months < 0:
        years -= 1
        months += 12

    parts: list[str] = []
    if years > 0:
        parts.append(f"{years} {'year' if years == 1 else 'years'}")
    if months > 0:
        parts.append(f"{months} {'month' if months == 1 else 'months'}")
    if not parts:
        return "< 1 month"
    return ", ".join(parts)


def graphql_request(token: str, variables: dict[str, object]) -> dict[str, object]:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        GRAPHQL_ENDPOINT,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
            "User-Agent": "LouisLoquet-Profile-Generator",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error contacting GitHub GraphQL API: {exc}") from exc

    parsed = json.loads(body)
    if "errors" in parsed and parsed["errors"]:
        raise RuntimeError(f"GitHub GraphQL returned errors: {parsed['errors']}")
    return parsed


def fetch_github_stats(username: str, token: str) -> GitHubStats:
    cursor: str | None = None
    repos_count = 0
    commits_count = 0
    stars_total = 0
    created_at_str = ""

    while True:
        response = graphql_request(token, {"login": username, "cursor": cursor})
        user = response.get("data", {}).get("user")  # type: ignore[union-attr]
        if not user:
            raise RuntimeError(f"GitHub user '{username}' was not found.")

        if not created_at_str:
            created_at_str = user["createdAt"]
            contrib = user["contributionsCollection"]
            calendar_total = contrib.get("contributionCalendar", {}).get("totalContributions")
            if isinstance(calendar_total, int):
                commits_count = calendar_total
            else:
                commits_count = int(contrib.get("totalCommitContributions", 0)) + int(
                    contrib.get("restrictedContributionsCount", 0)
                )

        repos_conn = user["repositories"]
        repos_count = int(repos_conn["totalCount"])
        for node in repos_conn.get("nodes", []):
            if node and isinstance(node.get("stargazerCount"), int):
                stars_total += node["stargazerCount"]

        page_info = repos_conn["pageInfo"]
        if not page_info.get("hasNextPage"):
            break
        cursor = page_info.get("endCursor")
        if not cursor:
            break

    return GitHubStats(
        repos=repos_count,
        commits=commits_count,
        stars=stars_total,
        created_at=parse_iso_utc(created_at_str),
    )


def mock_github_stats() -> GitHubStats:
    return GitHubStats(
        repos=3,
        commits=342,
        stars=12,
        created_at=parse_iso_utc(MOCK_CREATED_AT),
    )


def build_dot_leader(key: str) -> str:
    dot_count = max(2, KEY_COLUMN_CHARS - len(key) - 2)
    return f" {'.' * dot_count} "


def render_monogram(theme: Theme, origin_x: int = 48, origin_y: int = 108) -> str:
    pitch = 9
    size = 7
    rects: list[str] = []
    color_map = {
        "C": theme.art_primary,
        "G": theme.art_secondary,
        "S": theme.art_shadow,
    }
    for row_idx, row in enumerate(MONOGRAM_GRID):
        for col_idx, cell in enumerate(row):
            fill = color_map.get(cell)
            if not fill:
                continue
            x = origin_x + col_idx * pitch
            y = origin_y + row_idx * pitch
            rects.append(
                f'      <rect x="{x}" y="{y}" width="{size}" height="{size}" rx="1" fill="{fill}" />'
            )
    return "\n".join(rects)


def render_swatches(theme: Theme, start_x: int = 50, y: int = 262) -> str:
    width = 18
    height = 8
    gap = 4
    blocks: list[str] = []
    for idx, color in enumerate(theme.swatches):
        x = start_x + idx * (width + gap)
        blocks.append(
            f'    <rect x="{x}" y="{y}" width="{width}" height="{height}" rx="1.5" fill="{color}" />'
        )
    return "\n".join(blocks)


def render_info_row(
    x: int,
    y: int,
    key: str,
    value: str,
    key_class: str,
    suffix: str = "",
) -> str:
    dots = build_dot_leader(key)
    full_len = len(key) + len(dots) + len(value) + len(suffix)
    if full_len > MAX_LINE_CHARS:
        raise ValueError(
            f"Line for '{key}' is {full_len} chars, exceeding safe card limit of {MAX_LINE_CHARS}."
        )
    suffix_markup = (
        f'<tspan class="muted">{escape(suffix)}</tspan>' if suffix else ""
    )
    return (
        f'    <text x="{x}" y="{y}" class="mono row" xml:space="preserve">'
        f'<tspan class="{key_class}">{escape(key)}</tspan>'
        f'<tspan class="dots">{escape(dots)}</tspan>'
        f'<tspan class="val">{escape(value)}</tspan>'
        f"{suffix_markup}</text>"
    )


def render_svg(theme: Theme, stats: GitHubStats, now: datetime | None = None) -> str:
    right_x = 248
    right_end_x = 812

    static_rows_svg: list[str] = []
    y = 97
    for key, value in PROFILE_ROWS:
        static_rows_svg.append(render_info_row(right_x, y, key, value, "key"))
        y += 20

    stat_entries: list[tuple[str, str, str]] = [
        ("Repos", f"{stats.repos:,}", " public"),
        ("Commits", f"{stats.commits:,}", " (past year)"),
        ("Stars", f"{stats.stars:,}", ""),
        ("Uptime", format_uptime(stats.created_at, now=now), ""),
    ]

    stat_rows_svg: list[str] = []
    stat_y = 232
    for key, value, suffix in stat_entries:
        stat_rows_svg.append(
            render_info_row(right_x, stat_y, key, value, "stat-key", suffix=suffix)
        )
        stat_y += 20

    monogram_svg = render_monogram(theme)
    swatches_svg = render_swatches(theme)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{CARD_WIDTH}" height="{CARD_HEIGHT}" viewBox="0 0 {CARD_WIDTH} {CARD_HEIGHT}" role="img" aria-label="louis@github terminal profile">
  <defs>
    <clipPath id="card-clip">
      <rect x="0.5" y="0.5" width="{CARD_WIDTH - 1}" height="{CARD_HEIGHT - 1}" rx="9.5" />
    </clipPath>
    <style>
      .mono {{
        font-family: 'JetBrains Mono', 'Fira Code', ui-monospace, 'SFMono-Regular', Menlo, Consolas, monospace;
        white-space: pre;
      }}
      .chrome-title {{
        font-size: 11px;
        fill: {theme.title_text};
      }}
      .prompt-user {{
        font-size: 13.5px;
        font-weight: 600;
        fill: {theme.user};
      }}
      .prompt-at {{
        font-size: 13.5px;
        font-weight: 400;
        fill: {theme.at};
      }}
      .prompt-host {{
        font-size: 13.5px;
        font-weight: 600;
        fill: {theme.host};
      }}
      .row {{
        font-size: 12px;
      }}
      .key {{
        font-weight: 600;
        fill: {theme.key};
      }}
      .stat-key {{
        font-weight: 600;
        fill: {theme.stat_key};
      }}
      .dots {{
        fill: {theme.dots};
      }}
      .val {{
        fill: {theme.value};
      }}
      .muted {{
        fill: {theme.value_muted};
      }}
      .art-caption {{
        font-size: 11px;
        fill: {theme.title_text};
      }}
      .art-prompt {{
        font-weight: 600;
        fill: {theme.stat_key};
      }}
    </style>
  </defs>

  <g clip-path="url(#card-clip)">
    <rect x="0" y="0" width="{CARD_WIDTH}" height="{CARD_HEIGHT}" fill="{theme.bg}" />
    <rect x="0" y="0" width="{CARD_WIDTH}" height="32" fill="{theme.chrome_bg}" />
    <line x1="0" y1="32.5" x2="{CARD_WIDTH}" y2="32.5" stroke="{theme.divider}" stroke-width="1" />
  </g>

  <rect x="0.5" y="0.5" width="{CARD_WIDTH - 1}" height="{CARD_HEIGHT - 1}" rx="10" fill="none" stroke="{theme.border}" stroke-width="1" />

  <g aria-hidden="true">
    <circle cx="18" cy="16" r="4.5" fill="{theme.dot_red}" fill-opacity="{theme.dot_opacity}" />
    <circle cx="32" cy="16" r="4.5" fill="{theme.dot_yellow}" fill-opacity="{theme.dot_opacity}" />
    <circle cx="46" cy="16" r="4.5" fill="{theme.dot_green}" fill-opacity="{theme.dot_opacity}" />
    <text x="420" y="20" text-anchor="middle" class="mono chrome-title">louis@github: ~</text>
  </g>

  <line x1="228.5" y1="54" x2="228.5" y2="294" stroke="{theme.divider}" stroke-width="1" />

  <g aria-hidden="true">
    <path d="M 34 93 V 84 H 43 M 185 84 H 194 V 93 M 34 225 V 234 H 43 M 185 234 H 194 V 225" fill="none" stroke="{theme.art_frame}" stroke-width="1" />
    <g>
{monogram_svg}
    </g>
    <text x="114" y="215" text-anchor="middle" class="mono art-caption" xml:space="preserve"><tspan class="art-prompt">$</tspan> neofetch</text>
{swatches_svg}
  </g>

  <g>
    <text x="{right_x}" y="66" class="mono" xml:space="preserve"><tspan class="prompt-user">louis</tspan><tspan class="prompt-at">@</tspan><tspan class="prompt-host">github</tspan></text>
    <line x1="{right_x}" y1="77.5" x2="{right_end_x}" y2="77.5" stroke="{theme.dashed}" stroke-width="1" stroke-dasharray="4 4" />
{chr(10).join(static_rows_svg)}
    <line x1="{right_x}" y1="212.5" x2="{right_end_x}" y2="212.5" stroke="{theme.dashed}" stroke-width="1" stroke-dasharray="2 4" />
{chr(10).join(stat_rows_svg)}
  </g>
</svg>
"""


def validate_svg_xml(svg_content: str, label: str) -> None:
    try:
        root = ET.fromstring(svg_content)
    except ET.ParseError as exc:
        raise ValueError(f"{label} is not valid XML: {exc}") from exc
    if not root.tag.endswith("svg"):
        raise ValueError(f"{label} root tag is '{root.tag}', expected 'svg'.")


def resolve_token() -> str:
    return (
        os.environ.get("PROFILE_TOKEN", "").strip()
        or os.environ.get("GITHUB_TOKEN", "").strip()
    )


def parse_args(argv: list[str]) -> argparse.Namespace:
    default_out = Path(__file__).resolve().parent.parent / "assets"
    parser = argparse.ArgumentParser(
        description="Generate dark and light neofetch SVG cards for GitHub profile README."
    )
    parser.add_argument(
        "--user",
        default=os.environ.get("GITHUB_USERNAME", DEFAULT_USERNAME),
        help="GitHub username to query (default: %(default)s).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=default_out,
        help="Output directory for dark_mode.svg and light_mode.svg.",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use deterministic mock stats locally without calling the GitHub API.",
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if args.mock:
        stats = mock_github_stats()
    else:
        token = resolve_token()
        if not token:
            print(
                "Error: neither PROFILE_TOKEN nor GITHUB_TOKEN is set. "
                "Pass --mock for local rendering without a token.",
                file=sys.stderr,
            )
            return 1
        stats = fetch_github_stats(args.user, token)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)

    outputs = (
        (DARK_THEME, args.out_dir / "dark_mode.svg"),
        (LIGHT_THEME, args.out_dir / "light_mode.svg"),
    )
    for theme, target in outputs:
        svg = render_svg(theme, stats, now=now)
        validate_svg_xml(svg, target.name)
        target.write_text(svg, encoding="utf-8", newline="\n")
        print(f"Generated {target}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
