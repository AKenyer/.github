"""Unit tests for scripts/profile.py. Synthetic data only (made-up repository names); no network."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
ROOT = SCRIPTS.parent


def load_profile_module():
    """scripts/profile.py by path, under another name: `profile` is also a standard library module."""
    if "ak_profile" in sys.modules:
        return sys.modules["ak_profile"]
    spec = importlib.util.spec_from_file_location("ak_profile", SCRIPTS / "profile.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["ak_profile"] = module
    spec.loader.exec_module(module)
    return module


p = load_profile_module()

TODAY = "2026-06-15"
ORG = "example-org"
CONTENT_TEXT = (ROOT / "profile" / "content.json").read_text(encoding="utf-8")
LOGO = b"\x89PNG\r\n\x1a\nsynthetic logo"


def repo(name: str, *, private: bool = True, fork: bool = False, archived: bool = False,
         description: str = "", topics: tuple[str, ...] = ()) -> p.Repo:
    return p.Repo(name, description, private, fork, archived, topics)


def raw_repo(name: str, **overrides: object) -> dict:
    raw = {"name": name, "description": None, "private": True, "fork": False, "archived": False}
    raw.update(overrides)
    return raw


def snapshot() -> p.Snapshot:
    repos = [
        repo("app-orchard", description="A synthetic shop front for testing", topics=("spring-boot", "docker")),
        repo("ops-granary", topics=("ansible", "made-up-topic")),
        repo("old-mill", archived=True, topics=("cloudflare",)),
        repo("borrowed-oven", fork=True, private=False, topics=("playwright",)),
        repo(".github", private=False),
    ]
    weekly = {"app-orchard": [2] * 52, "ops-granary": [1] * 52}
    languages = {"app-orchard": {"Java": 600, "TypeScript": 300, "Go": 0},
                 "ops-granary": {"Shell": 80, "Jinja": 20}}
    return p.Snapshot(repos, languages, weekly)


def stats(today: str = TODAY) -> p.Stats:
    return p.resolve_date(p.compute(snapshot(), ORG), None, today)


def content() -> dict:
    return p.load_content(CONTENT_TEXT)


class FakeApi:
    """Answers API paths from a dict of path prefix -> list of responses."""

    def __init__(self, routes: dict[str, list[p.Response]]) -> None:
        self.routes = routes
        self.calls: list[str] = []

    def __call__(self, path: str) -> p.Response:
        self.calls.append(path)
        for prefix, responses in self.routes.items():
            if path.startswith(prefix):
                return responses.pop(0) if len(responses) > 1 else responses[0]
        raise AssertionError(f"unexpected path {path}")


class ComputeTests(unittest.TestCase):
    def test_counts(self) -> None:
        s = stats()
        self.assertEqual(s.total_repos, 5)
        self.assertEqual((s.private_repos, s.public_repos), (3, 2))
        self.assertEqual(s.active_projects, 2)  # forks, archived and profile repositories excluded
        self.assertEqual(s.commits_12m, 3 * 52)
        self.assertEqual(s.language_count, 4)  # a language without code is not counted

    def test_language_shares_largest_first(self) -> None:
        self.assertEqual(stats().languages, (
            p.Language("Java", 60.0), p.Language("TypeScript", 30.0), p.Language("Shell", 8.0),
            p.Language("Jinja", 2.0)))

    def test_languages_past_the_cap_fold_into_other(self) -> None:
        totals = {f"L{i}": 100 - i for i in range(10)}
        shares = p.language_shares(totals)
        self.assertEqual(len(shares), p.MAX_LANGUAGES)
        self.assertEqual(shares[-1].name, p.OTHER_LANGUAGE)
        self.assertEqual(p.language_shares({}), ())

    def test_languages_of_inactive_repositories_are_ignored(self) -> None:
        snap = snapshot()
        languages = dict(snap.languages, **{"old-mill": {"Rust": 10_000}, ".github": {"Python": 10_000}})
        s = p.compute(p.Snapshot(snap.repos, languages, snap.weekly_commits), ORG)
        self.assertNotIn("Rust", [lang.name for lang in s.languages])
        self.assertNotIn("Python", [lang.name for lang in s.languages])


class DetectTests(unittest.TestCase):
    def test_languages_and_topics_of_active_projects_only(self) -> None:
        self.assertEqual(stats().tech, (
            ("Backend", ("Java", "Spring Boot")),
            ("Frontend", ("TypeScript",)),
            ("Delivery", ("Docker",)),
            ("Infrastructure", ("Ansible",)),  # Cloudflare: archived; Playwright: a fork
        ))

    def test_unknown_topics_and_languages_are_ignored(self) -> None:
        self.assertEqual(p.detect({"Go", "Shell"}, {"made-up-topic", "spring boot", "<script>"}), ())

    def test_topic_slugs(self) -> None:
        slugs = {tech.name: tech.slug for tech in p.TECH}
        self.assertEqual(slugs["GitHub Actions"], "github-actions")
        self.assertEqual(slugs["ansible-lint"], "ansible-lint")
        self.assertEqual(slugs["Tailwind CSS"], "tailwindcss")
        self.assertEqual(slugs["Spring Security"], "spring-security")
        self.assertEqual(len(set(slugs.values())), len(p.TECH))  # no two technologies share a topic

    def test_every_technology_has_a_known_category_and_every_category_is_used(self) -> None:
        self.assertEqual({tech.category for tech in p.TECH}, set(p.CATEGORIES))

    def test_a_language_shows_only_through_its_own_entry(self) -> None:
        self.assertEqual(p.detect({"TypeScript"}, set()), (("Frontend", ("TypeScript",)),))
        self.assertEqual(p.detect(set(), {"typescript"}), (("Frontend", ("TypeScript",)),))

    def test_order_follows_categories_and_tech(self) -> None:
        detected = p.detect(set(), {tech.slug for tech in p.TECH})
        self.assertEqual([category for category, _ in detected], list(p.CATEGORIES))
        self.assertEqual([name for _, names in detected for name in names], [tech.name for tech in p.TECH])


class SnapshotFileTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        s = stats()
        self.assertEqual(p.stats_from_json(p.stats_to_json(s)), s)

    def test_holds_only_displayed_values(self) -> None:
        data = json.loads(p.stats_to_json(stats()))
        self.assertEqual(set(data), {"date", "org", "repositories", "active_projects", "commits_12m",
                                     "language_count", "languages", "tech"})

    def test_date_kept_when_values_are_unchanged(self) -> None:
        old = p.stats_to_json(stats("2026-06-01"))
        self.assertEqual(p.resolve_date(p.compute(snapshot(), ORG), old, TODAY).date, "2026-06-01")

    def test_date_moves_when_a_value_changes(self) -> None:
        old = p.stats_to_json(replace(stats("2026-06-01"), commits_12m=1))
        self.assertEqual(p.resolve_date(p.compute(snapshot(), ORG), old, TODAY).date, TODAY)

    def test_unreadable_previous_snapshot_counts_as_changed(self) -> None:
        self.assertEqual(p.resolve_date(p.compute(snapshot(), ORG), "{not json", TODAY).date, TODAY)


class ContentTests(unittest.TestCase):
    def valid(self) -> dict:
        return json.loads(CONTENT_TEXT)

    def problems(self, data: object) -> str:
        with self.assertRaises(p.ContentError) as ctx:
            p.load_content(json.dumps(data))
        return str(ctx.exception)

    def test_committed_content_is_valid(self) -> None:
        c = content()
        self.assertEqual(set(c["stats"]["tiles"]), set(p.TILE_KEYS))
        self.assertTrue(c["how_we_work"]["items"])

    def test_missing_and_unknown_keys(self) -> None:
        data = self.valid()
        del data["footer"]
        data["extra"] = "x"
        del data["stats"]["tiles"]["commits"]
        message = self.problems(data)
        self.assertIn("content.json is missing footer", message)
        self.assertIn("content.json has unknown keys extra", message)
        self.assertIn("stats.tiles is missing commits", message)

    def test_empty_or_wrong_types(self) -> None:
        data = self.valid()
        data["banner"]["motto"] = "   "
        data["how_we_work"]["items"] = "not a list"
        data["intro"]["lines"] = []
        data["languages"]["note"] = 3
        message = self.problems(data)
        self.assertIn("banner.motto must be a non-empty string", message)
        self.assertIn("how_we_work.items must be a non-empty list", message)
        self.assertIn("intro.lines must be a non-empty list", message)
        self.assertIn("languages.note must be a non-empty string", message)

    def test_how_we_work_items(self) -> None:
        data = self.valid()
        data["how_we_work"]["items"].append({"title": "Only a title"})
        self.assertIn("how_we_work.items[4] is missing text", self.problems(data))

    def test_placeholders_are_checked(self) -> None:
        for note in ("{secret}", "{private!r}", "{private:>9}", "{private", "{0}"):
            with self.subTest(note=note):
                data = self.valid()
                data["stats"]["tiles"]["repositories"]["note"] = note
                self.assertIn("stats.tiles.repositories.note", self.problems(data))
        data = self.valid()
        data["stats"]["updated"] = "{private}"
        self.assertIn("stats.updated may use only {date}", self.problems(data))

    def test_not_json(self) -> None:
        with self.assertRaises(p.ContentError):
            p.load_content("{")

    def test_whitespace_is_collapsed(self) -> None:
        data = self.valid()
        data["footer"] = "two\n   lines"
        self.assertEqual(p.load_content(json.dumps(data))["footer"], "two lines")


class LeakGuardTests(unittest.TestCase):
    private = [repo("app-secretbakery", description="Very confidential recipe manager")]

    def test_finds_name_case_insensitively_without_echoing_it(self) -> None:
        findings = p.find_leaks({"card.svg": "<text>App-SecretBakery</text>"}, self.private)
        self.assertEqual(findings, ["card.svg contains a private repository name"])
        self.assertNotIn("secretbakery", " ".join(findings).lower())

    def test_finds_description(self) -> None:
        findings = p.find_leaks({"README.md": "a very CONFIDENTIAL\n  recipe manager"}, self.private)
        self.assertEqual(findings, ["README.md contains a private repository description"])

    def test_finds_values_behind_character_references(self) -> None:
        self.assertEqual(p.find_leaks({"a.svg": "app&#45;secretbakery"}, self.private),
                         ["a.svg contains a private repository name"])

    def test_names_match_only_as_whole_tokens(self) -> None:
        private = [repo("stats")]
        self.assertEqual(p.find_leaks({"a.svg": "statistics and stats-card and app-stats"}, private), [])
        for text in ("see (stats) for details", "github.com/example-org/stats/issues", "clone stats.git"):
            with self.subTest(text=text):
                self.assertEqual(p.find_leaks({"a.md": text}, private), ["a.md contains a private repository name"])

    def test_short_descriptions_are_not_needles(self) -> None:
        self.assertEqual(p.find_leaks({"a.svg": "Bakery app"}, [repo("x1y2z3", description="Bakery")]), [])

    def test_generator_and_content_name_no_private_repository(self) -> None:
        source = (SCRIPTS / "profile.py").read_text(encoding="utf-8")
        self.assertEqual(p.find_leaks({"generator": source, "content": CONTENT_TEXT}, self.private), [])


class FileCheckTests(unittest.TestCase):
    private = [repo("app-secretbakery", description="Very confidential recipe manager")]

    def clean(self) -> dict[str, bytes | None]:
        return {
            "profile/README.md": b"# Hello",
            "profile/content.json": b"{}",
            "profile/assets/stats.json": b"{}",
            "profile/assets/logo.png": LOGO,
            "profile/assets/banner.svg": b"<svg/>",
            "profile/assets/stack-dark.svg": b"<svg/>",
            "profile/assets/stats-light.svg": b"<svg/>",
            "profile/assets/languages-dark.svg": b"<svg/>",
        }

    def test_clean_profile_passes(self) -> None:
        self.assertEqual(p.check_files(self.clean(), self.private, profile_only=True), [])

    def test_refuses_a_leaking_file(self) -> None:
        files = self.clean() | {"profile/README.md": b"Built by app-secretbakery"}
        self.assertEqual(p.check_files(files, self.private, profile_only=True),
                         ["profile/README.md contains a private repository name"])

    def test_refuses_a_leak_inside_a_binary_file(self) -> None:
        files = self.clean() | {"profile/assets/logo.png": b"\x89PNG\x00tEXt app-secretbakery \xff"}
        self.assertEqual(p.check_files(files, self.private, profile_only=True),
                         ["profile/assets/logo.png contains a private repository name"])

    def test_refuses_an_unexpected_file(self) -> None:
        for path in ("profile/notes.txt", "profile/assets/extra.svg", "profile/assets/stack.svg",
                     "profile/assets/stats-sepia.svg", "profile/assets/sub/banner.svg", "profile/logo.png"):
            with self.subTest(path=path):
                files = self.clean() | {path: b"harmless"}
                self.assertEqual(p.check_files(files, self.private, profile_only=True),
                                 [f"{path}: a file the profile does not have"])

    def test_refuses_an_oversized_file(self) -> None:
        files = self.clean() | {"profile/assets/banner.svg": b"x" * (p.MAX_FILE_BYTES + 1)}
        self.assertEqual(p.check_files(files, self.private, profile_only=True),
                         [f"profile/assets/banner.svg: larger than {p.MAX_FILE_BYTES} bytes"])

    def test_refuses_links_and_special_files(self) -> None:
        files = self.clean() | {"profile/assets/stack-light.svg": None}
        self.assertEqual(p.check_files(files, self.private, profile_only=True),
                         ["profile/assets/stack-light.svg: not a regular file"])

    def test_a_leaking_file_name_is_withheld(self) -> None:
        files = self.clean() | {"profile/assets/app-secretbakery.svg": b"<svg/>"}
        problems = p.check_files(files, self.private, profile_only=True)
        self.assertEqual(problems, ["a file name contains a private repository name",
                                    "a file whose name is withheld: a file the profile does not have"])
        self.assertNotIn("secretbakery", " ".join(problems))

    def test_tracked_files_are_checked_for_leaks_but_not_against_the_allowlist(self) -> None:
        files = {"scripts/tool.py": b"print('ok')", "docs/big.bin": b"x" * (p.MAX_FILE_BYTES + 1)}
        self.assertEqual(p.check_files(files, self.private, profile_only=False), [])
        files["tests/x.py"] = "# Very confidential recipe manager".encode()
        self.assertEqual(p.check_files(files, self.private, profile_only=False),
                         ["tests/x.py contains a private repository description"])

    def test_check_repository_walks_profile_and_tracked_files(self) -> None:
        if shutil.which("git") is None:
            self.skipTest("git is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "profile" / "assets").mkdir(parents=True)
            (root / "profile" / "README.md").write_text("clean", encoding="utf-8")
            (root / "notes.md").write_text("mentions app-secretbakery", encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
            (root / "profile" / "assets" / "stray.txt").write_text("untracked", encoding="utf-8")
            self.assertEqual(p.check_repository(root, self.private), [
                "profile/assets/stray.txt: a file the profile does not have",
                "notes.md contains a private repository name",
            ])

    def test_the_committed_profile_passes_the_allowlist(self) -> None:
        files = p.profile_files(ROOT)
        self.assertIn("profile/assets/stats.json", sorted(files))
        self.assertEqual(p.check_files(files, self.private, profile_only=True), [])

    def test_no_visible_private_repository_fails(self) -> None:
        api = FakeApi({"orgs/o/repos": [p.Response(200, [raw_repo("pub", private=False)])]})
        with self.assertRaises(p.StatsError):
            p.private_repos_of("o", api)


class ApiTests(unittest.TestCase):
    def test_participation_polls_only_pending_repositories_in_rounds(self) -> None:
        api = FakeApi({
            "repos/o/a/stats/participation": [p.Response(202, {}), p.Response(200, {"all": [2] * 52})],
            "repos/o/b/stats/participation": [p.Response(200, {"all": [1] * 52})],
        })
        sleeps: list[float] = []
        weekly = p.participation("o", ["a", "b"], api, sleeps.append)
        self.assertEqual(weekly, {"a": [2] * 52, "b": [1] * 52})
        self.assertEqual(sleeps, [2])
        self.assertEqual(api.calls.count("repos/o/b/stats/participation"), 1)

    def test_participation_empty_repository(self) -> None:
        api = FakeApi({"repos/o/r/stats/participation": [p.Response(204, None)]})
        self.assertEqual(p.participation("o", ["r"], api, lambda _: None), {"r": [0] * 52})

    def test_participation_pads_short_series(self) -> None:
        api = FakeApi({"repos/o/r/stats/participation": [p.Response(200, {"all": [5, 6]})]})
        self.assertEqual(p.participation("o", ["r"], api, lambda _: None)["r"][-3:], [0, 5, 6])

    def test_participation_gives_up_without_a_final_pause(self) -> None:
        api = FakeApi({"repos/o/r/stats/participation": [p.Response(202, {})]})
        sleeps: list[float] = []
        with self.assertRaises(p.StatsError):
            p.participation("o", ["r"], api, sleeps.append)
        self.assertEqual(len(api.calls), p.STATS_RETRIES)
        self.assertEqual(len(sleeps), p.STATS_RETRIES - 1)

    def test_paginate_follows_full_pages(self) -> None:
        api = FakeApi({"orgs/o/repos": [p.Response(200, [{}] * 100), p.Response(200, [{}] * 3)]})
        self.assertEqual(len(p.paginate("orgs/o/repos?type=all", api)), 103)
        self.assertIn("&per_page=100&page=2", api.calls[1])

    def test_paginate_rejects_non_list(self) -> None:
        api = FakeApi({"x": [p.Response(200, {"message": "nope"})]})
        with self.assertRaises(p.StatsError):
            p.paginate("x", api)

    def test_gh_api_error_does_not_echo_the_path(self) -> None:
        done = subprocess.CompletedProcess([], 1, stdout="HTTP/2.0 404 Not Found\nA: b\n\n{}", stderr="")
        with mock.patch.object(p.subprocess, "run", return_value=done):
            with self.assertRaises(p.StatsError) as ctx:
                p.gh_api("repos/o/app-secretbakery/languages")
        self.assertIn("404", str(ctx.exception))
        self.assertNotIn("secretbakery", str(ctx.exception))

    def test_gh_api_parses_status_and_body(self) -> None:
        done = subprocess.CompletedProcess([], 0, stdout='HTTP/2.0 200 OK\r\nA: b\r\n\r\n{"Java": 1}', stderr="")
        with mock.patch.object(p.subprocess, "run", return_value=done):
            self.assertEqual(p.gh_api("p"), p.Response(200, {"Java": 1}))

    def test_gh_api_timeout(self) -> None:
        with mock.patch.object(p.subprocess, "run", side_effect=subprocess.TimeoutExpired("gh", 60)):
            with self.assertRaises(p.StatsError):
                p.gh_api("p")

    def test_collect_uses_metadata_endpoints_only(self) -> None:
        api = FakeApi({
            "orgs/o/repos": [p.Response(200, [
                raw_repo("app-a", topics=["angular", "vitest"]),
                raw_repo("f", fork=True, private=False),
                raw_repo("gone", archived=True),
                raw_repo(".github", private=False),
            ])],
            "repos/o/app-a/languages": [p.Response(200, {"TypeScript": 10})],
            "repos/o/app-a/stats/participation": [p.Response(200, {"all": [1] * 52})],
        })
        snap = p.collect("o", api, lambda _: None)
        self.assertEqual(snap.languages, {"app-a": {"TypeScript": 10}})
        self.assertEqual(snap.repos[0].topics, ("angular", "vitest"))
        self.assertEqual(list(snap.weekly_commits), ["app-a"])
        endpoint = re.compile(r"orgs/o/repos\?type=all&per_page=100&page=\d+|repos/o/[^/]+/(languages|stats/participation)")
        for call in api.calls:
            self.assertRegex(call, endpoint)


class ImageTests(unittest.TestCase):
    def files(self, s: p.Stats | None = None) -> dict[str, str]:
        return p.render_profile(s or stats(), content(), LOGO)

    def test_every_generated_image_is_well_formed(self) -> None:
        svgs = {name: text for name, text in self.files().items() if name.endswith(".svg")}
        self.assertEqual(sorted(svgs), ["assets/banner.svg", "assets/languages-dark.svg", "assets/languages-light.svg",
                                        "assets/stack-dark.svg", "assets/stack-light.svg", "assets/stats-dark.svg",
                                        "assets/stats-light.svg"])
        for name, svg in svgs.items():
            with self.subTest(image=name):
                ET.fromstring(svg)
                self.assertNotIn("<script", svg)

    def test_stats_card_shows_the_snapshot_date_and_numbers(self) -> None:
        svg = self.files()["assets/stats-light.svg"]
        self.assertIn("frissítve: 2026. 06. 15.", svg)
        self.assertIn(">156<", svg)
        self.assertIn("3 privát · 2 nyilvános", svg)
        self.assertNotIn("merged", svg.lower())

    def test_stack_card_shows_detected_technologies_only(self) -> None:
        svg = self.files()["assets/stack-dark.svg"]
        for name in ("Java", "Spring Boot", "TypeScript", "Docker", "Ansible", "BACKEND", "INFRASTRUCTURE"):
            self.assertIn(f">{name}<", svg)
        for name in ("Cloudflare", "Playwright", "TESTING"):
            self.assertNotIn(f">{name}<", svg)

    def test_empty_profile_renders(self) -> None:
        s = p.resolve_date(p.compute(p.Snapshot([repo("app-a")], {}, {"app-a": [0] * 52}), ORG), None, TODAY)
        files = self.files(s)
        for name, text in files.items():
            if name.endswith(".svg"):
                ET.fromstring(text)
        self.assertIn(content()["stack"]["empty"], files["assets/stack-light.svg"])
        self.assertIn(content()["languages"]["empty"], files["assets/languages-light.svg"])

    def test_text_is_escaped(self) -> None:
        self.assertEqual(p.esc('<a & "b">'), "&lt;a &amp; &quot;b&quot;&gt;")
        self.assertIn("&lt;0,1%", p.render_languages(replace(stats(), languages=(p.Language("Java", 0.0),)),
                                                     content(), "light"))

    def test_numbers_and_dates_in_hungarian_style(self) -> None:
        self.assertEqual(p.thousands(12345), "12 345")
        self.assertEqual(p.percent(12.25), "12,2%")
        self.assertEqual(p.hungarian_date("2026-01-05"), "2026. 01. 05.")


IMG = re.compile(r"<img\b[^>]*>")
TAG = re.compile(r"<(/?)(a|picture)\b[^>]*>")


class ReadmeTests(unittest.TestCase):
    def readme(self) -> str:
        return p.render_profile(stats(), content(), LOGO)["README.md"]

    def test_sections_in_order(self) -> None:
        readme = self.readme()
        c = content()
        order = ["banner.svg", c["intro"]["lead"], "stack-dark.svg", f'## {c["how_we_work"]["heading"]}',
                 "stats-dark.svg", "languages-dark.svg", "<sub>A repók"]
        positions = [readme.index(marker) for marker in order]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(re.findall(r"^## (.+)$", readme, re.MULTILINE), ["✦ Hogyan dolgozunk"])

    def test_every_image_is_in_a_picture_and_none_is_a_link(self) -> None:
        readme = self.readme()
        self.assertNotIn("<a ", readme)
        for match in IMG.finditer(readme):
            before = readme[: match.start()]
            self.assertGreater(before.count("<picture>"), before.count("</picture>"), match.group(0))
        self.assertEqual(readme.count("<picture>"), 4)
        self.assertEqual(readme.count('media="(prefers-color-scheme: dark)"'), 3)

    def test_images_point_at_the_org_profile_on_main(self) -> None:
        for url in re.findall(r'(?:src|srcset)="([^"]+)"', self.readme()):
            self.assertRegex(url, rf"^https://raw\.githubusercontent\.com/{ORG}/\.github/main/profile/assets/"
                                  r"[a-z]+(-dark|-light)?\.svg$")

    def test_alt_texts_carry_the_data(self) -> None:
        readme = self.readme()
        self.assertIn("Tech stack. Backend: Java, Spring Boot. Frontend: TypeScript.", readme)
        self.assertIn("Számokban: 5 repository (3 privát · 2 nyilvános), 2 aktív projekt (saját, nem archivált), "
                      "156 commit (az elmúlt 12 hónapban), 4 nyelv (az aktív projektekben); "
                      "frissítve: 2026. 06. 15.", readme)
        self.assertIn("Nyelvek: Java 60,0%, TypeScript 30,0%, Shell 8,0%, Jinja 2,0%", readme)

    def test_content_texts_are_used(self) -> None:
        readme = self.readme()
        c = content()
        self.assertIn(f'**{c["intro"]["lead"]}**<br>', readme)
        for item in c["how_we_work"]["items"]:
            self.assertIn(f'**{item["title"]}** {p.txt(item["text"])}', readme)
        self.assertIn(p.txt(c["footer"]), readme)

    def test_private_repository_names_never_appear(self) -> None:
        files = p.render_profile(stats(), content(), LOGO)
        private = [r for r in snapshot().repos if r.private]
        self.assertEqual(p.find_leaks(files, private), [])

    def test_odd_organization_names_are_refused(self) -> None:
        with self.assertRaises(p.StatsError):
            p.render_readme(replace(stats(), org='x"><script>'), content())


class DeterminismTests(unittest.TestCase):
    def test_same_input_gives_identical_bytes(self) -> None:
        self.assertEqual(p.render_profile(stats(), content(), LOGO), p.render_profile(stats(), content(), LOGO))

    def make_profile(self, tmp: Path) -> Path:
        profile = tmp / "profile"
        (profile / "assets").mkdir(parents=True)
        (profile / "content.json").write_text(CONTENT_TEXT, encoding="utf-8")
        (profile / "assets" / "logo.png").write_bytes(LOGO)
        return profile

    def written(self, profile: Path) -> dict[str, bytes]:
        return {path.relative_to(profile).as_posix(): path.read_bytes()
                for path in sorted(profile.rglob("*")) if path.is_file()}

    def test_an_unchanged_rerun_on_a_later_day_rewrites_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = self.make_profile(Path(tmp))
            p.generate(snapshot(), ORG, profile, "2026-06-15")
            first = self.written(profile)
            p.generate(snapshot(), ORG, profile, "2026-06-16")
            self.assertEqual(self.written(profile), first)
            self.assertIn(b'"date": "2026-06-15"', first["assets/stats.json"])

    def test_a_change_moves_the_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = self.make_profile(Path(tmp))
            p.generate(snapshot(), ORG, profile, "2026-06-15")
            snap = snapshot()
            more = p.Snapshot(snap.repos, snap.languages, dict(snap.weekly_commits, **{"ops-granary": [2] * 52}))
            p.generate(more, ORG, profile, "2026-06-16")
            self.assertIn("frissítve: 2026. 06. 16.",
                          (profile / "assets" / "stats-light.svg").read_text(encoding="utf-8"))

    def test_refuses_to_write_when_output_would_leak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = self.make_profile(Path(tmp))
            data = json.loads(CONTENT_TEXT)
            data["footer"] = "We build app-orchard."
            (profile / "content.json").write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(p.StatsError) as ctx:
                p.generate(snapshot(), ORG, profile, TODAY)
            self.assertNotIn("app-orchard", str(ctx.exception))
            self.assertFalse((profile / "README.md").exists())

    def test_refuses_without_any_visible_private_repository(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = self.make_profile(Path(tmp))
            public = p.Snapshot([repo("app-a", private=False)], {}, {"app-a": [0] * 52})
            with self.assertRaises(p.StatsError):
                p.generate(public, ORG, profile, TODAY)


class MainTests(unittest.TestCase):
    def test_unexpected_errors_print_only_the_type(self) -> None:
        err = io.StringIO()
        with mock.patch.object(p, "collect", side_effect=KeyError("app-secretbakery")), \
                contextlib.redirect_stderr(err):
            self.assertEqual(p.main(["--org", "o"]), 1)
        self.assertEqual(err.getvalue().strip(), "error: unexpected KeyError")

    def test_check_only_reports_problems_and_fails(self) -> None:
        err = io.StringIO()
        with mock.patch.object(p, "private_repos_of", return_value=[repo("app-x")]), \
                mock.patch.object(p, "check_repository", return_value=["profile/x: a file the profile does not have"]), \
                contextlib.redirect_stderr(err):
            self.assertEqual(p.main(["--org", "o", "--check-only"]), 1)
        self.assertIn("refused: profile/x", err.getvalue())


if __name__ == "__main__":
    unittest.main()
