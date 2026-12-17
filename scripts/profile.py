#!/usr/bin/env python3
"""Generator and leak check for the A Kenyér public organization profile.

    python3 -I scripts/profile.py --org akenyer               # regenerate profile/
    python3 -I scripts/profile.py --org akenyer --check-only  # check profile/ and every tracked file

Regenerating reads every repository the token can see, reduces the private repositories to aggregate numbers, and
writes the whole profile/README.md plus its images under profile/assets/ (banner.svg and the stack, stats and
languages cards, each in a light and a dark version) and profile/assets/stats.json, the snapshot they are drawn
from. The texts come from profile/content.json, the technologies from TECH below. The look follows the logo
(profile/assets/logo.png, embedded in the banner): charcoal and off-white, typewriter labels, dotted rules and a
four-point sparkle.

The output is deterministic: everything is drawn from stats.json, content.json, TECH and the logo, and the snapshot
date changes only when a displayed value changes, so a run without a real change rewrites every file byte for byte.

Every API call needs only the Metadata: read permission: the repository list (with topics), each active project's
languages and its weekly commit counts (stats/participation).

The leak check refuses any file under profile/ the profile does not have, any over 1 MiB, and any file there or
tracked in git whose name or content holds a private repository's name or description. The generator runs it on
its own output before writing anything.

Only the Python standard library and the GitHub CLI (`gh`) are used. `gh` reads its token from GH_TOKEN (CI) or
from its own login (local runs), so this script never handles a token itself.

Logs are public (Actions logs of a public repository): no message printed by this script may contain a repository
name, description or API path.
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
import string
import subprocess
import sys
import time
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "profile"

API_TIMEOUT_SECONDS = 60
PAGE_SIZE = 100
MAX_PAGES = 50  # bounds every paginated listing (5,000 items)
STATS_RETRIES = 6  # GitHub answers 202 while it computes repository statistics
# GitHub's special profile repositories (public and members-only) are not projects.
PROFILE_REPO_PREFIX = ".github"
ORG_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?")


# ------------------------------------------------------------------ technologies


@dataclass(frozen=True)
class Tech:
    name: str
    category: str
    topic: str = ""  # repository topic that marks a repository as using it; defaults to the slug of the name
    language: str = ""  # GitHub language whose code in an active project also marks it as used

    @property
    def slug(self) -> str:
        return self.topic or re.sub(r"[^a-z0-9]+", "-", self.name.lower()).strip("-")


# The stack card's categories, in display order.
CATEGORIES: tuple[str, ...] = ("Backend", "Frontend", "Testing", "Delivery", "Infrastructure", "Security & quality")

# Every technology the stack card may show. A technology shows when an active project carries its topic (`slug`:
# e.g. spring-boot, github-actions, tailwindcss) or, for a language, has code in it. Topics not listed here are
# ignored, so free text from a repository never reaches the profile. No versions: metadata cannot tell them.
TECH: tuple[Tech, ...] = (
    Tech("Java", "Backend", language="Java"),
    Tech("Spring Boot", "Backend"),
    Tech("Spring Security", "Backend"),
    Tech("SQLite", "Backend"),
    Tech("Angular", "Frontend"),
    Tech("TypeScript", "Frontend", language="TypeScript"),
    Tech("Tailwind CSS", "Frontend", topic="tailwindcss"),
    Tech("JUnit", "Testing"),
    Tech("Vitest", "Testing"),
    Tech("Playwright", "Testing"),
    Tech("Docker", "Delivery"),
    Tech("nginx", "Delivery"),
    Tech("GitHub Actions", "Delivery"),
    Tech("GHCR", "Delivery"),
    Tech("cosign", "Delivery"),
    Tech("Debian", "Infrastructure"),
    Tech("Ansible", "Infrastructure"),
    Tech("Cloudflare", "Infrastructure"),
    Tech("CodeQL", "Security & quality"),
    Tech("Dependabot", "Security & quality"),
    Tech("gitleaks", "Security & quality"),
    Tech("ansible-lint", "Security & quality"),
    Tech("ShellCheck", "Security & quality"),
)


def detect(languages: set[str], topics: set[str]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """The categories and technologies to show, in CATEGORIES and TECH order; empty categories are dropped."""
    used = [tech for tech in TECH if tech.slug in topics or (tech.language and tech.language in languages)]
    return tuple((category, tuple(t.name for t in used if t.category == category))
                 for category in CATEGORIES if any(t.category == category for t in used))


# Every file the profile may contain, relative to the repository root. Anything else under profile/ is refused.
ALLOWED_FILES: tuple[re.Pattern[str], ...] = tuple(re.compile(p) for p in (
    r"profile/README\.md",
    r"profile/content\.json",
    r"profile/assets/stats\.json",
    r"profile/assets/logo\.png",
    r"profile/assets/banner\.svg",
    r"profile/assets/(stack|stats|languages)-(light|dark)\.svg",
))
MAX_FILE_BYTES = 1024 * 1024


class StatsError(Exception):
    """A failure whose message is safe to print in a public log."""


class ContentError(StatsError):
    """profile/content.json is not what the generator expects. Its text is public, so messages may quote keys."""


# --------------------------------------------------------------------------- API


@dataclass(frozen=True)
class Response:
    status: int
    body: object


def gh_api(path: str) -> Response:
    """GET one API path through `gh api`; raises StatsError on any failure.

    The error message names only the HTTP status, never the path, because the
    path can contain a private repository's name.
    """
    try:
        proc = subprocess.run(
            ["gh", "api", "--include", "--method", "GET", path],
            capture_output=True,
            text=True,
            timeout=API_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise StatsError("GitHub API request timed out") from exc
    except FileNotFoundError as exc:
        raise StatsError("the GitHub CLI (gh) is not installed") from exc

    head, _, body_text = proc.stdout.replace("\r\n", "\n").partition("\n\n")
    match = re.match(r"HTTP/\S+ (\d{3})", head)
    if match is None:
        raise StatsError("GitHub API request failed before a response arrived")
    status = int(match.group(1))
    if status >= 400:
        raise StatsError(f"GitHub API request failed with HTTP {status}")
    body: object = None
    if body_text.strip():
        try:
            body = json.loads(body_text)
        except json.JSONDecodeError as exc:
            raise StatsError("GitHub API returned a body that is not JSON") from exc
    return Response(status, body)


def paginate(path: str, api: Callable[[str], Response]) -> list[dict]:
    """Every item of a list endpoint, page by page, bounded by MAX_PAGES."""
    items: list[dict] = []
    separator = "&" if "?" in path else "?"
    for page in range(1, MAX_PAGES + 1):
        body = api(f"{path}{separator}per_page={PAGE_SIZE}&page={page}").body
        if not isinstance(body, list):
            raise StatsError("GitHub API returned an unexpected list response")
        items.extend(body)
        if len(body) < PAGE_SIZE:
            return items
    raise StatsError(f"a listing has more than {MAX_PAGES} pages")


# ------------------------------------------------------------------------- model


@dataclass(frozen=True)
class Repo:
    name: str
    description: str
    private: bool
    fork: bool
    archived: bool
    topics: tuple[str, ...] = ()

    @property
    def own(self) -> bool:
        """Our own code: not a fork and not a profile repository."""
        return not self.fork and not self.name.startswith(PROFILE_REPO_PREFIX)

    @property
    def active(self) -> bool:
        return self.own and not self.archived

    @classmethod
    def from_api(cls, raw: dict) -> Repo:
        return cls(
            name=str(raw["name"]),
            description=str(raw.get("description") or ""),
            private=bool(raw["private"]),
            fork=bool(raw["fork"]),
            archived=bool(raw["archived"]),
            topics=tuple(str(topic) for topic in raw.get("topics") or ()),
        )


@dataclass(frozen=True)
class Snapshot:
    """Raw API data, before it is reduced to aggregates."""

    repos: list[Repo]
    languages: dict[str, dict[str, int]]  # active project -> bytes per language
    weekly_commits: dict[str, list[int]]  # active project -> 52 weekly counts, oldest first


OTHER_LANGUAGE = "Other"  # the folded rest of the languages; shown with content.json's label
MAX_LANGUAGES = 8  # more than this: the first 7 and the rest as Other


@dataclass(frozen=True)
class Language:
    name: str  # a GitHub language, or OTHER_LANGUAGE
    percent: float  # one decimal, as shown


@dataclass(frozen=True)
class Stats:
    """Aggregates only, exactly what the profile shows: safe to publish. Stored as profile/assets/stats.json."""

    date: str  # YYYY-MM-DD of the snapshot; "" until resolve_date sets it
    org: str
    total_repos: int
    private_repos: int
    public_repos: int
    active_projects: int
    commits_12m: int
    language_count: int
    languages: tuple[Language, ...]  # largest first, Other last
    tech: tuple[tuple[str, tuple[str, ...]], ...]  # by category; only names from TECH, never repository text


# ------------------------------------------------------------------- collection


def collect(org: str, api: Callable[[str], Response] = gh_api,
            sleep: Callable[[float], None] = time.sleep) -> Snapshot:
    """Everything the profile needs. Every call needs only Metadata: read."""
    repos = [Repo.from_api(raw) for raw in paginate(f"orgs/{org}/repos?type=all", api)]
    # Active own projects only: forks carry upstream history, and archived
    # repositories can hold bulk-imported history that is not our work.
    active = [repo.name for repo in repos if repo.active]
    languages: dict[str, dict[str, int]] = {}
    for name in active:
        body = api(f"repos/{org}/{name}/languages").body
        languages[name] = body if isinstance(body, dict) else {}
    return Snapshot(repos, languages, participation(org, active, api, sleep))


def participation(org: str, names: Sequence[str], api: Callable[[str], Response],
                  sleep: Callable[[float], None]) -> dict[str, list[int]]:
    """52 weekly commit counts on the default branch of each repository.

    GitHub answers 202 while it computes the numbers, so every repository is
    asked once, then only the pending ones are asked again, in rounds with a
    growing pause (at most about 50 seconds in total).
    """
    weekly: dict[str, list[int]] = {}
    pending = list(names)
    for attempt in range(STATS_RETRIES):
        if attempt:
            sleep(min(2 ** attempt, 20))
        still_pending = []
        for name in pending:
            response = api(f"repos/{org}/{name}/stats/participation")
            body = response.body
            if response.status == 204:  # empty repository
                weekly[name] = [0] * 52
            elif response.status == 200 and isinstance(body, dict) and isinstance(body.get("all"), list):
                counts = [int(x) for x in body["all"]]
                weekly[name] = ([0] * 52 + counts)[-52:]
            else:
                still_pending.append(name)
        pending = still_pending
        if not pending:
            return weekly
    raise StatsError("GitHub did not finish computing commit statistics; try again later")


# ---------------------------------------------------------------- aggregation


def compute(snapshot: Snapshot, org: str) -> Stats:
    """The aggregates, without a date (see resolve_date)."""
    repos = snapshot.repos
    active = [r for r in repos if r.active]
    active_names = {r.name for r in active}
    totals: dict[str, int] = {}
    for name, per_repo in snapshot.languages.items():
        if name not in active_names:
            continue
        for language, size in per_repo.items():
            if int(size) > 0:
                totals[language] = totals.get(language, 0) + int(size)
    topics = {topic for repo in active for topic in repo.topics}
    return Stats(
        date="",
        org=org,
        total_repos=len(repos),
        private_repos=sum(r.private for r in repos),
        public_repos=sum(not r.private for r in repos),
        active_projects=len(active),
        commits_12m=sum(sum(counts) for counts in snapshot.weekly_commits.values()),
        language_count=len(totals),
        languages=language_shares(totals),
        tech=detect(set(totals), topics),
    )


def language_shares(totals: dict[str, int]) -> tuple[Language, ...]:
    """Every language largest first, in percent to one decimal; past MAX_LANGUAGES the rest folds into Other."""
    grand = sum(totals.values())
    if grand == 0:
        return ()
    ranked = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    if len(ranked) > MAX_LANGUAGES:
        rest = sum(size for _, size in ranked[MAX_LANGUAGES - 1:])
        ranked = ranked[:MAX_LANGUAGES - 1] + [(OTHER_LANGUAGE, rest)]
    return tuple(Language(name, round(100 * size / grand, 1)) for name, size in ranked)


# ---------------------------------------------------------------- snapshot file


def stats_to_json(stats: Stats) -> str:
    data = {
        "date": stats.date,
        "org": stats.org,
        "repositories": {"total": stats.total_repos, "private": stats.private_repos, "public": stats.public_repos},
        "active_projects": stats.active_projects,
        "commits_12m": stats.commits_12m,
        "language_count": stats.language_count,
        "languages": [{"name": lang.name, "percent": lang.percent} for lang in stats.languages],
        "tech": [{"category": category, "items": list(names)} for category, names in stats.tech],
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def stats_from_json(text: str) -> Stats:
    data = json.loads(text)
    return Stats(
        date=str(data["date"]),
        org=str(data["org"]),
        total_repos=int(data["repositories"]["total"]),
        private_repos=int(data["repositories"]["private"]),
        public_repos=int(data["repositories"]["public"]),
        active_projects=int(data["active_projects"]),
        commits_12m=int(data["commits_12m"]),
        language_count=int(data["language_count"]),
        languages=tuple(Language(str(lang["name"]), float(lang["percent"])) for lang in data["languages"]),
        tech=tuple((str(t["category"]), tuple(str(n) for n in t["items"])) for t in data["tech"]),
    )


def resolve_date(stats: Stats, previous: str | None, today: str) -> Stats:
    """The snapshot keeps the previous date while the values stay the same, so an unchanged run writes the same bytes."""
    if previous is not None:
        try:
            old = stats_from_json(previous)
        except (ValueError, KeyError, TypeError):
            old = None  # unreadable: this run's values count as new
        if old is not None and replace(old, date="") == replace(stats, date=""):
            return replace(stats, date=old.date)
    return replace(stats, date=today)


# ---------------------------------------------------------------------- content

# Placeholders the stats tiles' notes may use.
TILE_FIELDS = ("total", "private", "public", "active", "commits", "languages")
TILE_KEYS = ("repositories", "projects", "commits", "languages")


def _text(value: object, where: str, problems: list[str]) -> str:
    if not isinstance(value, str) or not value.strip():
        problems.append(f"{where} must be a non-empty string")
        return ""
    return " ".join(value.split())


def _keys(value: object, where: str, expected: Sequence[str], problems: list[str]) -> dict:
    if not isinstance(value, dict):
        problems.append(f"{where} must be an object")
        return {}
    missing = [key for key in expected if key not in value]
    unknown = sorted(key for key in value if key not in expected)
    if missing:
        problems.append(f"{where} is missing {', '.join(missing)}")
    if unknown:
        problems.append(f"{where} has unknown keys {', '.join(unknown)}")
    return value


def _template(value: object, where: str, fields: Sequence[str], problems: list[str]) -> str:
    """A text whose only {placeholders} are `fields`, without conversions or format specs."""
    text = _text(value, where, problems)
    try:
        parsed = list(string.Formatter().parse(text))
    except ValueError:
        problems.append(f"{where} has an unbalanced brace")
        return text
    for _, field_name, spec, conversion in parsed:
        if field_name is None:
            continue
        if field_name not in fields or spec or conversion:
            problems.append(f"{where} may use only {', '.join('{' + f + '}' for f in fields)}")
            break
    return text


def _texts(value: object, where: str, problems: list[str]) -> list[str]:
    if not isinstance(value, list) or not value:
        problems.append(f"{where} must be a non-empty list")
        return []
    return [_text(item, f"{where}[{index}]", problems) for index, item in enumerate(value)]


CONTENT_KEYS = ("banner", "intro", "stack", "how_we_work", "stats", "languages", "footer")


def load_content(text: str) -> dict:
    """profile/content.json, validated and with whitespace collapsed. Raises ContentError listing every problem."""
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ContentError(f"content.json is not valid JSON (line {exc.lineno})") from exc
    problems: list[str] = []
    top = _keys(raw, "content.json", CONTENT_KEYS, problems)

    def section(key: str, fields: Sequence[str]) -> dict[str, str]:
        obj = _keys(top.get(key, {}), key, fields, problems)
        return {field: _text(obj.get(field), f"{key}.{field}", problems) for field in fields}

    content: dict = {
        "banner": section("banner", ("alt", "title", "motto", "tagline")),
        "stack": section("stack", ("title", "alt", "empty")),
        "languages": section("languages", ("title", "alt", "note", "other", "empty")),
        "footer": _text(top.get("footer"), "footer", problems),
    }
    intro = _keys(top.get("intro", {}), "intro", ("lead", "lines"), problems)
    content["intro"] = {"lead": _text(intro.get("lead"), "intro.lead", problems),
                        "lines": _texts(intro.get("lines"), "intro.lines", problems)}

    how = _keys(top.get("how_we_work", {}), "how_we_work", ("heading", "items"), problems)
    items = how.get("items")
    if not isinstance(items, list) or not items:
        problems.append("how_we_work.items must be a non-empty list")
        items = []
    content["how_we_work"] = {"heading": _text(how.get("heading"), "how_we_work.heading", problems), "items": []}
    for index, item in enumerate(items):
        where = f"how_we_work.items[{index}]"
        item = _keys(item, where, ("title", "text"), problems)
        content["how_we_work"]["items"].append({key: _text(item.get(key), f"{where}.{key}", problems)
                                                for key in ("title", "text")})

    stats = _keys(top.get("stats", {}), "stats", ("title", "alt", "updated", "tiles"), problems)
    tiles = _keys(stats.get("tiles", {}), "stats.tiles", TILE_KEYS, problems)
    content["stats"] = {
        "title": _text(stats.get("title"), "stats.title", problems),
        "alt": _text(stats.get("alt"), "stats.alt", problems),
        "updated": _template(stats.get("updated"), "stats.updated", ("date",), problems),
        "tiles": {},
    }
    for key in TILE_KEYS:
        tile = _keys(tiles.get(key, {}), f"stats.tiles.{key}", ("label", "note"), problems)
        content["stats"]["tiles"][key] = {
            "label": _text(tile.get("label"), f"stats.tiles.{key}.label", problems),
            "note": _template(tile.get("note"), f"stats.tiles.{key}.note", TILE_FIELDS, problems),
        }
    if problems:
        raise ContentError("profile/content.json: " + "; ".join(problems))
    return content


# ------------------------------------------------------------------ leak guard


def normalize(text: str) -> str:
    """Character references decoded, Unicode in NFC, whitespace collapsed: how a reader sees the text."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", html.unescape(text)))


def find_leaks(texts: dict[str, str], private_repos: Iterable[Repo]) -> list[str]:
    """Labels of the texts that contain a private repository's name or description.

    A name counts only as a whole token: letters, digits, "_" and "-" around it make it part of another word, so
    "stats" does not match "statistics" or "web-stats"; anything else ends it, a "." too, so "stats.git" matches.
    A description counts from 12 characters. Findings name the label and the kind of value, never the value,
    because they are printed to a public log.
    """
    patterns: list[tuple[str, re.Pattern[str]]] = []
    for repo in private_repos:
        name = normalize(repo.name)
        patterns.append(("name", re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])", re.IGNORECASE)))
        description = normalize(repo.description).strip()
        if len(description) >= 12:
            patterns.append(("description", re.compile(re.escape(description), re.IGNORECASE)))
    findings = []
    for label, text in texts.items():
        plain = normalize(text)
        kinds = sorted({kind for kind, pattern in patterns if pattern.search(plain)})
        findings.extend(f"{label} contains a private repository {kind}" for kind in kinds)
    return findings


def check_files(files: dict[str, bytes | None], private_repos: Sequence[Repo], *, profile_only: bool) -> list[str]:
    """Problems with files to be published, keyed by their path relative to the repository root.

    With profile_only, every file must be a regular file the profile has, of at most MAX_FILE_BYTES. A path whose
    name leaks is reported without its name.
    """
    leaking_names = sorted(path for path in files if find_leaks({"name": path}, private_repos))
    problems = ["a file name contains a private repository name" for _ in leaking_names]

    def label(path: str) -> str:
        return "a file whose name is withheld" if path in leaking_names else path

    texts: dict[str, str] = {}
    for path, data in sorted(files.items()):
        if data is None:
            problems.append(f"{label(path)}: not a regular file")
            continue
        if profile_only:
            if not any(pattern.fullmatch(path) for pattern in ALLOWED_FILES):
                problems.append(f"{label(path)}: a file the profile does not have")
                continue
            if len(data) > MAX_FILE_BYTES:
                problems.append(f"{label(path)}: larger than {MAX_FILE_BYTES} bytes")
        # Images byte for byte, so their text chunks are checked too; everything else as UTF-8.
        binary = path.endswith((".jpg", ".png"))
        texts[label(path)] = data.decode("latin-1") if binary else data.decode("utf-8", errors="replace")
    return problems + find_leaks(texts, private_repos)


def profile_files(root: Path) -> dict[str, bytes | None]:
    """Every entry under profile/ but directories, by its path relative to root; None for a link or special file."""
    files: dict[str, bytes | None] = {}
    for path in sorted((root / "profile").rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            files[rel] = None
        elif path.is_file():
            files[rel] = path.read_bytes()
    return files


def tracked_files(root: Path) -> dict[str, bytes]:
    """Every file git tracks, by its path."""
    try:
        proc = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, timeout=60,
                              check=True)
    except (subprocess.SubprocessError, FileNotFoundError) as exc:
        raise StatsError("could not list the tracked files") from exc
    files = {}
    for name in proc.stdout.decode("utf-8").split("\0"):
        if name and (root / name).is_file():
            files[name] = (root / name).read_bytes()
    return files


def private_repos_of(org: str, api: Callable[[str], Response] = gh_api) -> list[Repo]:
    repos = [Repo.from_api(raw) for raw in paginate(f"orgs/{org}/repos?type=all", api)]
    private = [repo for repo in repos if repo.private]
    # No private repository at all means the token lost access, and the check would pass without checking.
    if not private:
        raise StatsError("no private repository is visible: check the App's installation")
    return private


def check_repository(root: Path, private: Sequence[Repo]) -> list[str]:
    """Everything under profile/ (allowlist, size, names, contents) and every tracked file (names, contents)."""
    in_profile = profile_files(root)
    others = {path: data for path, data in tracked_files(root).items() if path not in in_profile}
    return check_files(in_profile, private, profile_only=True) + check_files(others, private, profile_only=False)


# ---------------------------------------------------------------------- render

WIDTH = 840
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"
MONO = "'Courier New', Courier, 'Nimbus Mono PS', 'Liberation Mono', monospace"
MONO_ADVANCE = 0.6  # Courier-family glyphs are 0.6 em wide, so chip widths can be computed

# Charcoal is the logo's own background (#1e1e1e), so the logo sits in the banner without an edge.
CHARCOAL = "#1e1e1e"
PAPER = "#f2efe8"
THEMES: dict[str, dict[str, str]] = {
    "light": {"bg": "#faf8f3", "border": "#d9d4ca", "text": CHARCOAL, "muted": "#5e5a53",
              "dots": "#b5afa4", "chip": "#ffffff"},
    "dark": {"bg": "#1b1b1b", "border": "#3a3936", "text": PAPER, "muted": "#a8a39a",
             "dots": "#5c5953", "chip": "#242424"},
}

# GitHub linguist colours, so the bar reads like the one on the repository pages.
LANGUAGE_COLORS = {
    "TypeScript": "#3178c6", "Java": "#b07219", "HTML": "#e34c26", "CSS": "#663399", "SCSS": "#c6538c",
    "Jinja": "#a52a22", "Shell": "#89e051", "JavaScript": "#f1e05a", "Dockerfile": "#384d54",
    "Python": "#3572a5", "Kotlin": "#a97bff", "Go": "#00add8", "Rust": "#dea584",
}
OTHER_COLOR = "#8b949e"


def esc(value: object) -> str:
    """For attributes and markup alike."""
    return html.escape(str(value), quote=True)


def txt(value: object) -> str:
    """For text outside attributes: quotes stay readable in the README source."""
    return html.escape(str(value), quote=False)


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
            f'<title id="t">{esc(title)}</title>'
            f'<rect x="0.5" y="0.5" width="{WIDTH - 1}" height="{height - 1}" rx="10" '
            f'fill="{t["bg"]}" stroke="{t["border"]}"/>{body}</svg>\n')


def heading(theme: str, text: str, right: str = "") -> str:
    t = THEMES[theme]
    parts = [sparkle(34, 34, 6, t["text"]),
             f'<text x="50" y="39" font-family="{MONO}" font-size="14" font-weight="700" '
             f'letter-spacing="2" fill="{t["text"]}">{esc(text)}</text>']
    if right:
        parts.append(f'<text x="{WIDTH - 28}" y="39" font-family="{MONO}" font-size="12" '
                     f'text-anchor="end" fill="{t["muted"]}">{esc(right)}</text>')
    return "".join(parts)


def render_banner(logo: bytes, content: dict) -> str:
    banner = content["banner"]
    height = 260
    data = base64.b64encode(logo).decode("ascii")
    x = 290
    return "".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{WIDTH}" height="{height}" viewBox="0 0 {WIDTH} {height}" role="img" aria-labelledby="t">',
        f'<title id="t">{esc(banner["alt"])}</title>',
        f'<rect width="{WIDTH}" height="{height}" rx="14" fill="{CHARCOAL}"/>',
        # A faint second frame, tilted like the torn paper frame of the logo.
        f'<rect x="268" y="40" width="540" height="196" fill="none" stroke="{PAPER}" '
        f'stroke-opacity="0.18" stroke-width="2" transform="rotate(-2 538 138)"/>',
        f'<image x="30" y="20" width="220" height="220" href="data:image/png;base64,{data}"/>',
        f'<text x="{x}" y="118" font-family="{SANS}" font-size="62" font-weight="800" '
        f'letter-spacing="5" fill="{PAPER}">{esc(banner["title"])}</text>',
        f'<text x="{x + 2}" y="160" font-family="{MONO}" font-size="20" fill="{PAPER}">'
        f'{esc(banner["motto"])}</text>',
        dotted(x + 2, 184, 770, "#8f8a82"),
        sparkle(784, 184, 9, PAPER),
        f'<text x="{x + 2}" y="214" font-family="{MONO}" font-size="13" letter-spacing="1" '
        f'fill="#a8a39a">{esc(banner["tagline"])}</text>',
        '</svg>\n',
    ])


def stack_alt(stats: Stats, content: dict) -> str:
    if not stats.tech:
        return f'{content["stack"]["alt"]}. {content["stack"]["empty"]}'
    return f'{content["stack"]["alt"]}. ' + " ".join(f"{area}: {', '.join(items)}." for area, items in stats.tech)


def render_stack(stats: Stats, content: dict, theme: str) -> str:
    t = THEMES[theme]
    font, pad, gap, row_h = 13, 12, 8, 30
    label_w, x0, right = 190, 28, WIDTH - 28
    parts, y = [heading(theme, content["stack"]["title"])], 64
    for i, (area, items) in enumerate(stats.tech):
        if i:
            parts.append(dotted(x0, y - 9, right, t["dots"]))
        parts.append(f'<text x="{x0}" y="{y + 19}" font-family="{MONO}" font-size="12" '
                     f'letter-spacing="1.5" fill="{t["muted"]}">{esc(area.upper())}</text>')
        x = x0 + label_w
        for item in items:
            w = len(item) * font * MONO_ADVANCE + 2 * pad
            if x + w > right:
                x, y = x0 + label_w, y + row_h + 4
            parts.append(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="{row_h - 2}" rx="4" '
                         f'fill="{t["chip"]}" stroke="{t["text"]}" stroke-opacity="0.55"/>')
            parts.append(f'<text x="{x + w / 2:.1f}" y="{y + 18.5}" font-family="{MONO}" '
                         f'font-size="{font}" text-anchor="middle" fill="{t["text"]}">{esc(item)}</text>')
            x += w + gap
        y += row_h + 20
    if not stats.tech:
        parts.append(f'<text x="{x0}" y="{y + 19}" font-family="{MONO}" font-size="13" '
                     f'fill="{t["muted"]}">{esc(content["stack"]["empty"])}</text>')
        y += row_h + 20
    return card(theme, y + 6, stack_alt(stats, content), "".join(parts))


def thousands(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def hungarian_date(iso: str) -> str:
    return f"{date.fromisoformat(iso):%Y. %m. %d.}"


def stats_tiles(stats: Stats, content: dict) -> list[tuple[str, str, str]]:
    """(value, label, note) of each tile, in display order."""
    fields = {"total": thousands(stats.total_repos), "private": thousands(stats.private_repos),
              "public": thousands(stats.public_repos), "active": thousands(stats.active_projects),
              "commits": thousands(stats.commits_12m), "languages": thousands(stats.language_count)}
    values = {"repositories": stats.total_repos, "projects": stats.active_projects,
              "commits": stats.commits_12m, "languages": stats.language_count}
    tiles = content["stats"]["tiles"]
    return [(thousands(values[key]), tiles[key]["label"], tiles[key]["note"].format(**fields)) for key in TILE_KEYS]


def stats_updated(stats: Stats, content: dict) -> str:
    return content["stats"]["updated"].format(date=hungarian_date(stats.date))


def stats_alt(stats: Stats, content: dict) -> str:
    tiles = ", ".join(f"{value} {label} ({note})" for value, label, note in stats_tiles(stats, content))
    return f'{content["stats"]["alt"]}: {tiles}; {stats_updated(stats, content)}'


def render_stats(stats: Stats, content: dict, theme: str) -> str:
    t = THEMES[theme]
    tiles = stats_tiles(stats, content)
    tile_width = WIDTH / len(tiles)
    parts = [heading(theme, content["stats"]["title"], stats_updated(stats, content))]
    for i, (value, label, note) in enumerate(tiles):
        cx = i * tile_width + tile_width / 2
        if i:
            parts.append(f'<line x1="{i * tile_width:.1f}" y1="70" x2="{i * tile_width:.1f}" y2="160" '
                         f'stroke="{t["dots"]}" stroke-width="1.6" stroke-linecap="round" '
                         f'stroke-dasharray="0.1 6"/>')
        parts.append(f'<text x="{cx:.1f}" y="112" font-family="{SANS}" font-size="38" font-weight="800" '
                     f'text-anchor="middle" fill="{t["text"]}">{esc(value)}</text>')
        parts.append(f'<text x="{cx:.1f}" y="138" font-family="{MONO}" font-size="12" letter-spacing="1" '
                     f'text-anchor="middle" fill="{t["text"]}">{esc(label.upper())}</text>')
        parts.append(f'<text x="{cx:.1f}" y="157" font-family="{MONO}" font-size="11" '
                     f'text-anchor="middle" fill="{t["muted"]}">{esc(note)}</text>')
    return card(theme, 184, stats_alt(stats, content), "".join(parts))


def percent(share: float) -> str:
    return "<0,1%" if share < 0.1 else f"{share:.1f}%".replace(".", ",")


def language_label(lang: Language, content: dict) -> str:
    return content["languages"]["other"] if lang.name == OTHER_LANGUAGE else lang.name


def language_color(lang: Language) -> str:
    return LANGUAGE_COLORS.get(lang.name, OTHER_COLOR)


def languages_alt(stats: Stats, content: dict) -> str:
    shares = ", ".join(f"{language_label(lang, content)} {percent(lang.percent)}" for lang in stats.languages)
    return f'{content["languages"]["alt"]}: {shares or content["languages"]["empty"]}'


def render_languages(stats: Stats, content: dict, theme: str) -> str:
    t = THEMES[theme]
    items = stats.languages
    total = sum(lang.percent for lang in items) or 1.0
    bar_x, bar_y, bar_w = 28, 64, WIDTH - 56
    parts = [heading(theme, content["languages"]["title"]),
             f'<clipPath id="bar"><rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="10" rx="5"/></clipPath>',
             '<g clip-path="url(#bar)">']
    if not items:
        parts.append(f'<rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="10" fill="{t["dots"]}"/>')
    x = float(bar_x)
    for lang in items:
        w = bar_w * lang.percent / total
        parts.append(f'<rect x="{x:.2f}" y="{bar_y}" width="{w + 0.5:.2f}" height="10" '
                     f'fill="{language_color(lang)}"/>')
        x += w
    parts.append("</g>")
    column = (WIDTH - 56) / 4
    for i, lang in enumerate(items):
        cx = 28 + (i % 4) * column
        cy = 108 + (i // 4) * 28
        parts.append(f'<circle cx="{cx + 5:.1f}" cy="{cy - 4}" r="5" fill="{language_color(lang)}"/>')
        parts.append(f'<text x="{cx + 18:.1f}" y="{cy}" font-family="{MONO}" font-size="13" '
                     f'fill="{t["text"]}">{esc(language_label(lang, content))} <tspan fill="{t["muted"]}">'
                     f'{esc(percent(lang.percent))}</tspan></text>')
    if not items:
        parts.append(f'<text x="28" y="108" font-family="{MONO}" font-size="13" '
                     f'fill="{t["muted"]}">{esc(content["languages"]["empty"])}</text>')
    rows = max(1, (len(items) + 3) // 4)
    note_y = 108 + rows * 28 + 4
    parts.append(f'<text x="28" y="{note_y}" font-family="{MONO}" font-size="11" fill="{t["muted"]}">'
                 f'{esc(content["languages"]["note"])}</text>')
    return card(theme, note_y + 22, languages_alt(stats, content), "".join(parts))


# ---------------------------------------------------------------------- README


def asset_url(org: str, name: str) -> str:
    """Absolute, as the profile has always used them: GitHub resolves these in <source> elements too."""
    if not ORG_NAME.fullmatch(org):
        raise StatsError("the organization name is not one GitHub allows")
    return f"https://raw.githubusercontent.com/{org}/.github/main/profile/assets/{name}"


def themed(org: str, name: str, alt: str) -> list[str]:
    """A card in its dark and light version. Inside <picture>, GitHub does not link the image to its own file."""
    return [
        "<picture>",
        f'  <source media="(prefers-color-scheme: dark)" srcset="{esc(asset_url(org, f"{name}-dark.svg"))}">',
        f'  <img alt="{esc(alt)}" src="{esc(asset_url(org, f"{name}-light.svg"))}" width="100%">',
        "</picture>",
    ]


def render_readme(stats: Stats, content: dict) -> str:
    org = stats.org
    intro = content["intro"]
    how = content["how_we_work"]
    lines = [
        "<!-- Generated by scripts/profile.py from profile/content.json and GitHub: edit those, not this file. -->",
        "",
        "<picture>",
        f'  <img alt="{esc(content["banner"]["alt"])}" src="{esc(asset_url(org, "banner.svg"))}" width="100%">',
        "</picture>",
        "",
        '<div align="center">',
        "",
        f'**{txt(intro["lead"])}**<br>',
        "<br>\n".join(txt(line) for line in intro["lines"]),
        "",
        "</div>",
        "",
        "<br>",
        "",
        *themed(org, "stack", stack_alt(stats, content)),
        "",
        f'## {txt(how["heading"])}',
        "",
    ]
    for item in how["items"]:
        lines += [f'**{txt(item["title"])}** {txt(item["text"])}', ""]
    lines += [
        *themed(org, "stats", stats_alt(stats, content)),
        "",
        *themed(org, "languages", languages_alt(stats, content)),
        "",
        "<br>",
        "",
        '<div align="center">',
        "",
        f'<sub>{txt(content["footer"])}</sub>',
        "",
        "</div>",
        "",
    ]
    return "\n".join(lines)


def render_profile(stats: Stats, content: dict, logo: bytes) -> dict[str, str]:
    """Every generated file, by its path under profile/. A pure function of its inputs."""
    files = {
        "README.md": render_readme(stats, content),
        "assets/banner.svg": render_banner(logo, content),
        "assets/stats.json": stats_to_json(stats),
    }
    for theme in THEMES:
        files[f"assets/stack-{theme}.svg"] = render_stack(stats, content, theme)
        files[f"assets/stats-{theme}.svg"] = render_stats(stats, content, theme)
        files[f"assets/languages-{theme}.svg"] = render_languages(stats, content, theme)
    return files


# ------------------------------------------------------------------------ main


def generate(snapshot: Snapshot, org: str, profile: Path, today: str) -> Stats:
    """Renders the profile into `profile`, or raises without writing anything if an output would leak."""
    private = [repo for repo in snapshot.repos if repo.private]
    if not private:
        raise StatsError("no private repository is visible: check the App's installation")
    content_text = (profile / "content.json").read_text(encoding="utf-8")
    content = load_content(content_text)
    logo = (profile / "assets" / "logo.png").read_bytes()
    previous_path = profile / "assets" / "stats.json"
    previous = previous_path.read_text(encoding="utf-8") if previous_path.is_file() else None
    stats = resolve_date(compute(snapshot, org), previous, today)
    files = render_profile(stats, content, logo)
    texts = {f"profile/{name}": text for name, text in files.items()}
    texts["profile/content.json"] = content_text
    texts["generator"] = Path(__file__).read_text(encoding="utf-8")
    leaks = find_leaks(texts, private)
    if leaks:
        raise StatsError("refusing to write: " + "; ".join(leaks))
    # Only now are the files replaced, so a failed run leaves the last good profile in place.
    for name, text in files.items():
        path = profile / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return stats


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--org", required=True)
    parser.add_argument("--check-only", action="store_true",
                        help="only check profile/ and every tracked file; write nothing")
    args = parser.parse_args(argv)
    try:
        if not ORG_NAME.fullmatch(args.org):
            raise StatsError("the organization name is not one GitHub allows")
        if args.check_only:
            problems = check_repository(ROOT, private_repos_of(args.org))
            for problem in problems:
                print(f"refused: {problem}", file=sys.stderr)
            if problems:
                return 1
            print("checked profile/ and every tracked file: nothing private, nothing unexpected")
            return 0
        snapshot = collect(args.org)
        today = f"{datetime.now(UTC):%Y-%m-%d}"
        stats = generate(snapshot, args.org, PROFILE, today)
        print(f"wrote the profile: snapshot {stats.date}, {stats.total_repos} repositories, "
              f"{stats.commits_12m} commits, {sum(len(items) for _, items in stats.tech)} technologies")
    except StatsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - public log: print the type, never the value
        print(f"error: unexpected {type(exc).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
