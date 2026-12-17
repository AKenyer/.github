#!/usr/bin/env python3
"""Draw the org profile's stat cards (profile/assets/*.svg) from the GitHub API.

The repositories are private, so the cards are drawn here with the gh CLI's
login and committed, instead of being served by a third-party stats service
that would need a token. Run it from the repository root to refresh them:

    python3 scripts/profile-stats.py --backend-tests 222

Only aggregate numbers are published: release and pull request counts, the
latest release tag and the language mix. GitHub does not count YAML, so the
Ansible code shows up only through its Jinja templates and shell scripts.
"""

import argparse
import datetime
import json
import pathlib
import subprocess
from xml.sax.saxutils import escape

ORG = "akenyer"
ASSETS = pathlib.Path("profile/assets")
WIDTH = 840
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"

THEMES = {
    "light": {"bg": "#fffaf3", "border": "#eadfcd", "text": "#2b2118", "muted": "#6b5a48",
              "accent": "#9a5418", "rule": "#eadfcd", "track": "#f1e7d8"},
    "dark": {"bg": "#17130f", "border": "#3a2f24", "text": "#f3e9dc", "muted": "#bfae98",
             "accent": "#e7a85e", "rule": "#3a2f24", "track": "#2a231b"},
}

# GitHub linguist colours, so the bar reads like the one on the repository pages.
LANGUAGE_COLORS = {
    "TypeScript": "#3178c6", "Java": "#b07219", "HTML": "#e34c26", "CSS": "#663399",
    "Jinja": "#a52a22", "Shell": "#89e051", "JavaScript": "#f1e05a", "Dockerfile": "#384d54",
}
OTHER_COLOR = "#8b949e"


def gh(path: str) -> object:
    out = subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def gh_list(path: str) -> list:
    out = subprocess.run(["gh", "api", "--paginate", "--slurp", path],
                         check=True, capture_output=True, text=True).stdout
    return [item for page in json.loads(out) for item in page]


def collect() -> dict:
    repos = [r for r in gh_list(f"orgs/{ORG}/repos?type=all&per_page=100")
             if not r["archived"] and not r["fork"]]
    releases = []
    languages: dict[str, int] = {}
    for repo in repos:
        name = repo["name"]
        releases += [r for r in gh_list(f"repos/{ORG}/{name}/releases?per_page=100") if not r["draft"]]
        for language, size in gh(f"repos/{ORG}/{name}/languages").items():
            languages[language] = languages.get(language, 0) + size
    stable = [r for r in releases if not r["prerelease"]]
    latest = max(stable or releases, key=lambda r: r["published_at"], default=None)
    merged = gh(f"search/issues?q=org:{ORG}+is:pr+is:merged&per_page=1")["total_count"]
    return {"releases": len(releases), "latest": latest["tag_name"] if latest else "–",
            "merged": merged, "languages": languages}


def card(theme: str, height: int, title: str, body: str) -> str:
    t = THEMES[theme]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
            f'viewBox="0 0 {WIDTH} {height}" role="img" aria-labelledby="t">'
            f'<title id="t">{escape(title)}</title>'
            f'<rect x="0.5" y="0.5" width="{WIDTH - 1}" height="{height - 1}" rx="12" '
            f'fill="{t["bg"]}" stroke="{t["border"]}"/>'
            f'<g font-family="{FONT}">{body}</g></svg>\n')


def stats_svg(theme: str, data: dict, backend_tests: int, updated: str) -> str:
    t = THEMES[theme]
    tiles = [
        (str(data["releases"]), "kiadás"),
        (data["latest"], "legutóbbi kiadás"),
        (str(data["merged"]), "beolvasztott pull request"),
        (str(backend_tests), "automatikus backend-teszt"),
    ]
    tile_width = WIDTH / len(tiles)
    parts = [f'<text x="28" y="38" font-size="13" font-weight="600" letter-spacing="1.5" '
             f'fill="{t["muted"]}">A KENYÉR SZÁMOKBAN</text>',
             f'<text x="{WIDTH - 28}" y="38" font-size="12" text-anchor="end" '
             f'fill="{t["muted"]}">Frissítve: {escape(updated)}</text>']
    for i, (value, label) in enumerate(tiles):
        x = i * tile_width + tile_width / 2
        if i:
            parts.append(f'<line x1="{i * tile_width:.1f}" y1="64" x2="{i * tile_width:.1f}" '
                         f'y2="136" stroke="{t["rule"]}"/>')
        parts.append(f'<text x="{x:.1f}" y="106" font-size="36" font-weight="700" '
                     f'text-anchor="middle" fill="{t["accent"]}">{escape(value)}</text>')
        parts.append(f'<text x="{x:.1f}" y="132" font-size="13" text-anchor="middle" '
                     f'fill="{t["muted"]}">{escape(label)}</text>')
    title = ", ".join(f"{label}: {value}" for value, label in tiles)
    return card(theme, 164, f"A Kenyér számokban. {title}.", "".join(parts))


def percent(share: float) -> str:
    return "&lt;0,1%" if share < 0.1 else f"{share:.1f}%".replace(".", ",")


def languages_svg(theme: str, languages: dict[str, int]) -> str:
    t = THEMES[theme]
    total = sum(languages.values())
    items = sorted(languages.items(), key=lambda kv: kv[1], reverse=True)
    if len(items) > 8:
        items = items[:7] + [("Egyéb", sum(size for _, size in items[7:]))]
    bar_x, bar_y, bar_w = 28, 64, WIDTH - 56
    parts = [f'<text x="28" y="38" font-size="13" font-weight="600" letter-spacing="1.5" '
             f'fill="{t["muted"]}">NYELVEK</text>',
             f'<clipPath id="bar"><rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="12" rx="6"/></clipPath>',
             f'<rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="12" rx="6" fill="{t["track"]}"/>',
             '<g clip-path="url(#bar)">']
    x = float(bar_x)
    for name, size in items:
        w = bar_w * size / total
        parts.append(f'<rect x="{x:.2f}" y="{bar_y}" width="{w + 0.5:.2f}" height="12" '
                     f'fill="{LANGUAGE_COLORS.get(name, OTHER_COLOR)}"/>')
        x += w
    parts.append("</g>")
    column = (WIDTH - 56) / 4
    for i, (name, size) in enumerate(items):
        cx = 28 + (i % 4) * column
        cy = 112 + (i // 4) * 30
        parts.append(f'<circle cx="{cx + 6:.1f}" cy="{cy - 4}" r="6" '
                     f'fill="{LANGUAGE_COLORS.get(name, OTHER_COLOR)}"/>')
        parts.append(f'<text x="{cx + 20:.1f}" y="{cy}" font-size="14" fill="{t["text"]}">'
                     f'{escape(name)} <tspan fill="{t["muted"]}">{percent(100 * size / total)}</tspan></text>')
    rows = (len(items) + 3) // 4
    note_y = 112 + rows * 30 + 6
    parts.append(f'<text x="28" y="{note_y}" font-size="12" fill="{t["muted"]}">A GitHub nyelvi '
                 f'statisztikája alapján, amely a YAML-t (Ansible) nem számolja.</text>')
    title = ", ".join(f"{name} {percent(100 * size / total)}" for name, size in items)
    return card(theme, note_y + 22, f"Nyelvek: {title}".replace("&lt;", "<"), "".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backend-tests", type=int, required=True,
                        help="test count from the last 'mvnw verify' of web-vekni")
    args = parser.parse_args()
    data = collect()
    updated = datetime.date.today().strftime("%Y. %m. %d.")
    ASSETS.mkdir(parents=True, exist_ok=True)
    for theme in THEMES:
        (ASSETS / f"stats-{theme}.svg").write_text(
            stats_svg(theme, data, args.backend_tests, updated), encoding="utf-8")
        (ASSETS / f"languages-{theme}.svg").write_text(
            languages_svg(theme, data["languages"]), encoding="utf-8")
    print(json.dumps({k: v for k, v in data.items() if k != "languages"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
