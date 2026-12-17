#!/usr/bin/env python3
"""Draw the org profile's images (profile/assets/*.svg).

The look follows the A Kenyér logo: charcoal and off-white, typewriter
labels, dotted rules and a four-point sparkle. The banner embeds
profile/assets/logo.png; the stack card lists the technologies below; the
stats and language cards are counted from the GitHub API with the gh CLI's
login. The repositories are private, so the images are drawn here and
committed instead of being served by a third-party stats service that would
need a token. Run it from the repository root to refresh them:

    python3 scripts/profile-stats.py

Only aggregate, org-wide numbers are published. GitHub does not count YAML,
so the Ansible code shows up only through its Jinja templates and shell
scripts.
"""

import base64
import datetime
import json
import pathlib
import re
import subprocess
from xml.sax.saxutils import escape

ORG = "akenyer"
ASSETS = pathlib.Path("profile/assets")
WIDTH = 840
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"
MONO = "'Courier New', Courier, 'Nimbus Mono PS', 'Liberation Mono', monospace"
MONO_ADVANCE = 0.6  # Courier-family glyphs are 0.6 em wide, so chip widths can be computed

# Charcoal is the logo's own background (#1e1e1e), so the logo sits in the banner without an edge.
CHARCOAL = "#1e1e1e"
PAPER = "#f2efe8"
THEMES = {
    "light": {"bg": "#faf8f3", "border": "#d9d4ca", "text": CHARCOAL, "muted": "#5e5a53",
              "dots": "#b5afa4", "chip": "#ffffff"},
    "dark": {"bg": "#1b1b1b", "border": "#3a3936", "text": PAPER, "muted": "#a8a39a",
             "dots": "#5c5953", "chip": "#242424"},
}

STACK = [
    ("Backend", ["Java 25", "Spring Boot 4.1", "Spring Security", "SQLite"]),
    ("Frontend", ["Angular 22", "TypeScript", "Tailwind CSS 4"]),
    ("Tesztelés", ["JUnit", "Vitest", "Playwright"]),
    ("Szállítás", ["Docker", "nginx", "GitHub Actions", "GHCR", "cosign"]),
    ("Üzemeltetés", ["Debian 13", "Ansible", "Cloudflare"]),
    ("Minőség", ["CodeQL", "Dependabot", "gitleaks", "ansible-lint", "ShellCheck"]),
]

# GitHub linguist colours, so the bar reads like the one on the repository pages.
LANGUAGE_COLORS = {
    "TypeScript": "#3178c6", "Java": "#b07219", "HTML": "#e34c26", "CSS": "#663399",
    "Jinja": "#a52a22", "Shell": "#89e051", "JavaScript": "#f1e05a", "Dockerfile": "#384d54",
    "Python": "#3572a5",
}
OTHER_COLOR = "#8b949e"


def gh(path: str) -> object:
    out = subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def gh_list(path: str) -> list:
    out = subprocess.run(["gh", "api", "--paginate", "--slurp", path],
                         check=True, capture_output=True, text=True).stdout
    return [item for page in json.loads(out) for item in page]


def commit_count(repo: dict) -> int:
    """Commits on the default branch: with one commit per page, the last page number is the count."""
    out = subprocess.run(["gh", "api", "-i", f"repos/{ORG}/{repo['name']}/commits"
                          f"?sha={repo['default_branch']}&per_page=1"],
                         check=True, capture_output=True, text=True).stdout
    last = re.search(r'[?&]page=(\d+)>; rel="last"', out)
    return int(last.group(1)) if last else (0 if out.rstrip().endswith("[]") else 1)


def collect() -> dict:
    repos = [r for r in gh_list(f"orgs/{ORG}/repos?type=all&per_page=100")
             if not r["archived"] and not r["fork"]]
    languages: dict[str, int] = {}
    commits = runs = 0
    for repo in repos:
        commits += commit_count(repo)
        runs += gh(f"repos/{ORG}/{repo['name']}/actions/runs?per_page=1")["total_count"]
        for language, size in gh(f"repos/{ORG}/{repo['name']}/languages").items():
            languages[language] = languages.get(language, 0) + size
    merged = gh(f"search/issues?q=org:{ORG}+is:pr+is:merged&per_page=1")["total_count"]
    return {"repos": len(repos), "commits": commits, "merged": merged, "runs": runs,
            "languages": languages}


def sparkle(cx: float, cy: float, r: float, fill: str) -> str:
    """The four-point star from the logo's dotted line."""
    k = r * 0.22
    return (f'<path d="M{cx} {cy - r} L{cx + k} {cy - k} L{cx + r} {cy} L{cx + k} {cy + k} '
            f'L{cx} {cy + r} L{cx - k} {cy + k} L{cx - r} {cy} L{cx - k} {cy - k} Z" fill="{fill}"/>')


def dotted(x1: float, y: float, x2: float, color: str) -> str:
    return (f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{color}" stroke-width="1.6" '
            f'stroke-linecap="round" stroke-dasharray="0.1 6"/>')


def card(theme: str, height: int, title: str, body: str) -> str:
    t = THEMES[theme]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
            f'viewBox="0 0 {WIDTH} {height}" role="img" aria-labelledby="t">'
            f'<title id="t">{escape(title)}</title>'
            f'<rect x="0.5" y="0.5" width="{WIDTH - 1}" height="{height - 1}" rx="10" '
            f'fill="{t["bg"]}" stroke="{t["border"]}"/>{body}</svg>\n')


def heading(theme: str, text: str, right: str = "") -> str:
    t = THEMES[theme]
    parts = [sparkle(34, 34, 6, t["text"]),
             f'<text x="50" y="39" font-family="{MONO}" font-size="14" font-weight="700" '
             f'letter-spacing="2" fill="{t["text"]}">{escape(text)}</text>']
    if right:
        parts.append(f'<text x="{WIDTH - 28}" y="39" font-family="{MONO}" font-size="12" '
                     f'text-anchor="end" fill="{t["muted"]}">{escape(right)}</text>')
    return "".join(parts)


def banner_svg(logo: bytes) -> str:
    height = 260
    data = base64.b64encode(logo).decode("ascii")
    x = 290
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{WIDTH}" height="{height}" viewBox="0 0 {WIDTH} {height}" role="img" aria-labelledby="t">',
        '<title id="t">A Kenyér – Több mint egy pékség...</title>',
        f'<rect width="{WIDTH}" height="{height}" rx="14" fill="{CHARCOAL}"/>',
        # A faint second frame, tilted like the torn paper frame of the logo.
        f'<rect x="268" y="40" width="540" height="196" fill="none" stroke="{PAPER}" '
        f'stroke-opacity="0.18" stroke-width="2" transform="rotate(-2 538 138)"/>',
        f'<image x="30" y="20" width="220" height="220" href="data:image/png;base64,{data}"/>',
        f'<text x="{x}" y="118" font-family="{SANS}" font-size="62" font-weight="800" '
        f'letter-spacing="5" fill="{PAPER}">A KENYÉR</text>',
        f'<text x="{x + 2}" y="160" font-family="{MONO}" font-size="20" fill="{PAPER}">'
        f'Több mint egy pékség...</text>',
        dotted(x + 2, 184, 770, "#8f8a82"),
        sparkle(784, 184, 9, PAPER),
        f'<text x="{x + 2}" y="214" font-family="{MONO}" font-size="13" letter-spacing="1" '
        f'fill="#a8a39a">saját szoftver · saját infrastruktúra · saját üzemeltetés</text>',
        '</svg>\n',
    ]
    return "".join(parts)


def stack_svg(theme: str) -> str:
    t = THEMES[theme]
    font, pad, gap, row_h = 13, 12, 8, 30
    label_w, x0, right = 150, 28, WIDTH - 28
    parts, y = [heading(theme, "AMIVEL DOLGOZUNK")], 64
    for i, (area, items) in enumerate(STACK):
        if i:
            parts.append(dotted(x0, y - 9, right, t["dots"]))
        parts.append(f'<text x="{x0}" y="{y + 19}" font-family="{MONO}" font-size="12" '
                     f'letter-spacing="1.5" fill="{t["muted"]}">{escape(area.upper())}</text>')
        x = x0 + label_w
        for item in items:
            w = len(item) * font * MONO_ADVANCE + 2 * pad
            if x + w > right:
                x, y = x0 + label_w, y + row_h + 4
            parts.append(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="{row_h - 2}" rx="4" '
                         f'fill="{t["chip"]}" stroke="{t["text"]}" stroke-opacity="0.55"/>')
            parts.append(f'<text x="{x + w / 2:.1f}" y="{y + 18.5}" font-family="{MONO}" '
                         f'font-size="{font}" text-anchor="middle" fill="{t["text"]}">{escape(item)}</text>')
            x += w + gap
        y += row_h + 20
    title = "Amivel dolgozunk. " + " ".join(f"{a}: {', '.join(i)}." for a, i in STACK)
    return card(theme, y + 6, title, "".join(parts))


def thousands(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def stats_svg(theme: str, data: dict, updated: str) -> str:
    t = THEMES[theme]
    tiles = [
        (thousands(data["repos"]), "repó"),
        (thousands(data["commits"]), "commit"),
        (thousands(data["merged"]), "beolvasztott PR"),
        (thousands(data["runs"]), "automatizált futás"),
    ]
    tile_width = WIDTH / len(tiles)
    parts = [heading(theme, "SZÁMOKBAN", f"frissítve: {updated}")]
    for i, (value, label) in enumerate(tiles):
        cx = i * tile_width + tile_width / 2
        if i:
            parts.append(f'<line x1="{i * tile_width:.1f}" y1="70" x2="{i * tile_width:.1f}" y2="140" '
                         f'stroke="{t["dots"]}" stroke-width="1.6" stroke-linecap="round" '
                         f'stroke-dasharray="0.1 6"/>')
        parts.append(f'<text x="{cx:.1f}" y="112" font-family="{SANS}" font-size="38" font-weight="800" '
                     f'text-anchor="middle" fill="{t["text"]}">{escape(value)}</text>')
        parts.append(f'<text x="{cx:.1f}" y="138" font-family="{MONO}" font-size="12" letter-spacing="1" '
                     f'text-anchor="middle" fill="{t["muted"]}">{escape(label.upper())}</text>')
    title = ", ".join(f"{value} {label}" for value, label in tiles)
    return card(theme, 166, f"Számokban: {title}.", "".join(parts))


def percent(share: float) -> str:
    return "&lt;0,1%" if share < 0.1 else f"{share:.1f}%".replace(".", ",")


def languages_svg(theme: str, languages: dict[str, int]) -> str:
    t = THEMES[theme]
    total = sum(languages.values())
    items = sorted(languages.items(), key=lambda kv: kv[1], reverse=True)
    if len(items) > 8:
        items = items[:7] + [("Egyéb", sum(size for _, size in items[7:]))]
    bar_x, bar_y, bar_w = 28, 64, WIDTH - 56
    parts = [heading(theme, "NYELVEK"),
             f'<clipPath id="bar"><rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="10" rx="5"/></clipPath>',
             '<g clip-path="url(#bar)">']
    x = float(bar_x)
    for name, size in items:
        w = bar_w * size / total
        parts.append(f'<rect x="{x:.2f}" y="{bar_y}" width="{w + 0.5:.2f}" height="10" '
                     f'fill="{LANGUAGE_COLORS.get(name, OTHER_COLOR)}"/>')
        x += w
    parts.append("</g>")
    column = (WIDTH - 56) / 4
    for i, (name, size) in enumerate(items):
        cx = 28 + (i % 4) * column
        cy = 108 + (i // 4) * 28
        parts.append(f'<circle cx="{cx + 5:.1f}" cy="{cy - 4}" r="5" '
                     f'fill="{LANGUAGE_COLORS.get(name, OTHER_COLOR)}"/>')
        parts.append(f'<text x="{cx + 18:.1f}" y="{cy}" font-family="{MONO}" font-size="13" '
                     f'fill="{t["text"]}">{escape(name)} <tspan fill="{t["muted"]}">'
                     f'{percent(100 * size / total)}</tspan></text>')
    rows = (len(items) + 3) // 4
    note_y = 108 + rows * 28 + 4
    parts.append(f'<text x="28" y="{note_y}" font-family="{MONO}" font-size="11" fill="{t["muted"]}">'
                 f'A GitHub nyelvi statisztikája alapján, amely a YAML-t (Ansible) nem számolja.</text>')
    title = ", ".join(f"{name} {percent(100 * size / total)}" for name, size in items)
    return card(theme, note_y + 22, f"Nyelvek: {title}".replace("&lt;", "<"), "".join(parts))


def main() -> None:
    data = collect()
    updated = datetime.date.today().strftime("%Y. %m. %d.")
    (ASSETS / "banner.svg").write_text(banner_svg((ASSETS / "logo.png").read_bytes()), encoding="utf-8")
    for theme in THEMES:
        (ASSETS / f"stack-{theme}.svg").write_text(stack_svg(theme), encoding="utf-8")
        (ASSETS / f"stats-{theme}.svg").write_text(stats_svg(theme, data, updated), encoding="utf-8")
        (ASSETS / f"languages-{theme}.svg").write_text(languages_svg(theme, data["languages"]),
                                                       encoding="utf-8")
    print(json.dumps({k: v for k, v in data.items() if k != "languages"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
