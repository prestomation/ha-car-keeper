"""Unit tests for the ``Docs:`` trailer in ``ci/release-issues.py``.

A bullet that fixes an issue names the guide pages of the change. The release comment
links each page on the rendered site, and ``--check-docs`` fails a PR whose trailer is
missing or wrong. These tests pin the parser, the route map, the checks, the exact
comment text, and the command line.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import ClassVar

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _ROOT / "ci" / "release-issues.py"


def _load():
    # The filename has a hyphen, so it is not importable as a module name.
    spec = importlib.util.spec_from_file_location("release_issues_docs", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_mod = _load()

JOBS = "docs/guide/cars/jobs.md"
CARDS = "docs/guide/views/cards.md"
TRACKED = {JOBS, CARDS}
LIVE = "https://prestomation.github.io/ha-car-keeper/"
NEXT = "https://prestomation.github.io/ha-car-keeper/next/"
RELEASE = "https://github.com/prestomation/ha-car-keeper/releases/tag/v0.2.0b1"


def _changelog(body: str) -> str:
    return "# Changelog\n\nIntro.\n\n## [0.2.0b1]\n\n### Fixed\n\n" + textwrap.dedent(
        body
    )


# Line 9 of the file is the first line of the body of ``_changelog``.
_FIRST = 9


class TestGuideRoute:
    @pytest.mark.parametrize(
        ("path", "route"),
        [
            (JOBS, "/docs/guide/jobs"),
            (CARDS, "/docs/guide/cards"),
            # The group directory sets only the sidebar category.
            ("docs/guide/automation/services.md", "/docs/guide/services"),
            # An index page keeps its name: the build writes docs/guide/index.html.
            ("docs/guide/start/index.md", "/docs/guide/index"),
            ("docs/guide/start/home-keeper.md", "/docs/guide/home-keeper"),
        ],
    )
    def test_a_guide_page_maps_to_its_route(self, path, route):
        assert _mod.guide_route(path) == route

    @pytest.mark.parametrize(
        "path",
        [
            "docs/guide/jobs.md",  # no group directory
            "docs/guide/cars/sub/jobs.md",  # too deep
            "docs/guide/cars/jobs.txt",
            "docs/guide/cars/.md",
            "docs/guide/cars/../cars/jobs.md",
            "docs/guide/cars/./jobs.md",
            "/docs/guide/cars/jobs.md",
            "docs\\guide\\cars\\jobs.md",
            "docs/EVENTS.md",
            "README.md",
            "",
        ],
    )
    def test_a_path_that_is_not_a_guide_page_has_no_route(self, path):
        assert _mod.guide_route(path) is None
        assert _mod.path_problem(path) is not None

    def test_the_live_routes_of_doc_map_match(self):
        # Every authored page maps to the route that doc-map.mjs gives it.
        doc_map = (_ROOT / "website" / "scripts" / "doc-map.mjs").read_text()
        assert "return `docs/guide/${spec.group}/${spec.slug}.md`;" in doc_map
        assert "return `/docs/guide/${spec.slug}`;" in doc_map
        for page in sorted((_ROOT / "docs" / "guide").glob("*/*.md")):
            rel = page.relative_to(_ROOT).as_posix()
            assert _mod.guide_route(rel) == f"/docs/guide/{page.stem}"


class TestPathProblem:
    def test_messages(self):
        assert _mod.path_problem(JOBS) is None
        assert _mod.path_problem("") == "an empty page name"
        assert _mod.path_problem("/x") == "'/x' is not a relative POSIX path"
        assert _mod.path_problem("a\\b") == "'a\\b' is not a relative POSIX path"
        assert (
            _mod.path_problem("docs/guide/../x.md")
            == "'docs/guide/../x.md' has an empty, '.' or '..' part"
        )
        assert (
            _mod.path_problem("docs//guide/a/b.md")
            == "'docs//guide/a/b.md' has an empty, '.' or '..' part"
        )
        assert _mod.path_problem("docs/x.md") == "'docs/x.md' is not under docs/guide/"
        assert _mod.path_problem("docs/guide/x.md") == (
            "'docs/guide/x.md' is not a page docs/guide/<group>/<page>.md"
        )


class TestDocsPages:
    def test_none_alone_is_no_page(self):
        assert _mod.docs_pages("none") == ([], [])

    def test_several_pages_with_spaces(self):
        assert _mod.docs_pages(f" {JOBS} ,{CARDS} ") == ([JOBS, CARDS], [])

    def test_a_repeated_page_is_kept_once(self):
        assert _mod.docs_pages(f"{JOBS}, {JOBS}") == ([JOBS], [])

    def test_none_mixed_with_a_page_is_rejected(self):
        assert _mod.docs_pages(f"none, {JOBS}") == (
            [JOBS],
            ["'none' is mixed with a page"],
        )

    def test_an_empty_value_is_rejected(self):
        assert _mod.docs_pages("") == ([], ["an empty page name"])

    def test_an_empty_item_is_rejected(self):
        assert _mod.docs_pages(f"{JOBS},") == ([JOBS], ["an empty page name"])

    def test_none_is_case_sensitive(self):
        pages, problems = _mod.docs_pages("None")
        assert pages == []
        assert problems == ["'None' is not under docs/guide/"]


class TestParseBullets:
    def test_a_docs_line_is_kept_out_of_the_text(self):
        text = f"- **Lead.** Text. (Fixes #4)\n  Docs: {JOBS}\n"
        [bullet] = _mod.parse_bullets(text)
        assert bullet.text == "**Lead.** Text. (Fixes #4)"
        assert bullet.line == 1
        assert bullet.docs == [(2, JOBS)]

    def test_crlf_and_a_trailing_space(self):
        text = f"- **Lead.** (Fixes #4) \r\n  Docs: {JOBS} \r\n"
        [bullet] = _mod.parse_bullets(text)
        assert bullet.text == "**Lead.** (Fixes #4)"
        assert bullet.docs == [(2, JOBS)]

    def test_a_lazy_docs_line_belongs_to_the_bullet(self):
        [bullet] = _mod.parse_bullets(f"- **Lead.** (Fixes #4)\nDocs: {JOBS}\n")
        assert bullet.docs == [(2, JOBS)]

    def test_a_docs_line_in_a_fence_is_ignored(self):
        text = f"- **Lead.** (Fixes #4)\n  ```\n  Docs: {JOBS}\n  ```\n"
        [bullet] = _mod.parse_bullets(text)
        assert bullet.docs == []

    def test_a_docs_line_outside_a_bullet_is_ignored(self):
        assert _mod.parse_bullets(f"Docs: {JOBS}\n") == []

    def test_a_nested_bullet_has_its_own_docs_line(self):
        text = (
            f"- **Parent.** (Fixes #1)\n  Docs: {JOBS}\n"
            f"  - **Child.** (Fixes #2)\n    Docs: {CARDS}\n"
        )
        parent, child = _mod.parse_bullets(text)
        assert (parent.line, parent.docs) == (1, [(2, JOBS)])
        assert (child.line, child.text, child.docs) == (
            3,
            "**Child.** (Fixes #2)",
            [(4, CARDS)],
        )

    def test_bullets_keeps_its_old_shape(self):
        assert _mod.bullets(f"- A\n  Docs: {JOBS}\n- B\n") == ["A", "B"]


class TestIssuesDocs:
    def test_live_links(self):
        text = f"- **Lead.** (Fixes #4)\n  Docs: {JOBS}, {CARDS}\n"
        assert _mod.issues(text) == [
            {
                "number": 4,
                "summary": "**Lead.** (Fixes #4)",
                "docs": [
                    {"path": JOBS, "url": f"{LIVE}docs/guide/jobs"},
                    {"path": CARDS, "url": f"{LIVE}docs/guide/cards"},
                ],
            }
        ]

    def test_next_links_with_or_without_a_slash(self):
        text = f"- **Lead.** (Fixes #4)\n  Docs: {JOBS}\n"
        for base in (NEXT, NEXT.rstrip("/")):
            [entry] = _mod.issues(text, base)
            assert entry["docs"] == [{"path": JOBS, "url": f"{NEXT}docs/guide/jobs"}]

    def test_several_fixes_share_the_docs(self):
        found = _mod.issues(f"- **Lead.** (Fixes #4, fixes #5)\n  Docs: {JOBS}\n")
        assert [e["number"] for e in found] == [4, 5]
        assert found[0]["docs"] == found[1]["docs"]
        assert len(found[1]["docs"]) == 1

    def test_none_and_a_missing_line_give_no_link(self):
        text = "- **A.** (Fixes #4)\n  Docs: none\n- **B.** (Fixes #5)\n"
        assert [e["docs"] for e in _mod.issues(text)] == [[], []]

    def test_a_bad_page_is_dropped_at_release_time(self):
        text = f"- **A.** (Fixes #4)\n  Docs: none, docs/guide/../x.md, {JOBS}\n"
        [entry] = _mod.issues(text)
        assert entry["docs"] == [{"path": JOBS, "url": f"{LIVE}docs/guide/jobs"}]

    def test_pages_of_2_docs_lines_are_merged(self):
        text = f"- **A.** (Fixes #4)\n  Docs: {JOBS}\n  Docs: {CARDS}, {JOBS}\n"
        [entry] = _mod.issues(text)
        assert [d["path"] for d in entry["docs"]] == [JOBS, CARDS]


def _beta_without_docs() -> str:
    # The text of Home Keeper's notify-issues job, with the product name changed.
    return (
        "<!-- car-keeper-release v0.2.0b1 -->\n"
        "**Fixed in Car Keeper v0.2.0b1**, out now as a beta.\n"
        "\n> **Lead.** (Fixes #4)\n"
        "\n"
        "To try it before it ships to everyone, open Car Keeper in Home Assistant "
        "Marketplace, turn on **Include pre-releases** in the ⋮ menu and update. "
        "This issue stays open until the fix reaches a stable release.\n\n"
        f"[Release notes]({RELEASE})"
    )


class TestComment:
    entry: ClassVar[dict[str, object]] = {
        "number": 4,
        "summary": "**Lead.** (Fixes #4)",
        "docs": [],
    }

    def test_beta_without_docs_is_the_home_keeper_text(self):
        assert (
            _mod.render_comment(self.entry, "0.2.0b1", True, RELEASE)
            == _beta_without_docs()
        )

    def test_stable_without_docs_is_the_home_keeper_text(self):
        url = RELEASE.replace("0.2.0b1", "0.2.0")
        assert _mod.render_comment(self.entry, "0.2.0", False, url) == (
            "<!-- car-keeper-release v0.2.0 -->\n"
            "**Shipped in Car Keeper v0.2.0.** "
            "Update in Home Assistant Marketplace to get it.\n"
            "\n> **Lead.** (Fixes #4)\n"
            "\n"
            "Closing this out. If you still run into it after updating, reopen the "
            "issue or leave a comment and it'll be picked back up.\n\n"
            f"[Release notes]({url})"
        )

    def test_no_summary_gives_no_quote(self):
        entry = {"number": 4, "summary": "", "docs": []}
        body = _mod.render_comment(entry, "0.2.0b1", True, RELEASE)
        assert body == _beta_without_docs().replace("\n> **Lead.** (Fixes #4)\n", "")
        assert ">" not in body.split("\n")[2]

    def test_the_docs_section_with_titles(self):
        entry = {
            **self.entry,
            "docs": [
                {"path": JOBS, "url": f"{NEXT}docs/guide/jobs"},
                {"path": CARDS, "url": f"{NEXT}docs/guide/cards"},
            ],
        }
        titles = {JOBS: "Jobs and service log"}
        body = _mod.render_comment(entry, "0.2.0b1", True, RELEASE, titles)
        assert body == _beta_without_docs().replace(
            "(Fixes #4)\n\nTo try",
            "(Fixes #4)\n"
            "\n**Docs for this change:**\n\n"
            f"- [Jobs and service log]({NEXT}docs/guide/jobs)\n"
            f"- [{CARDS}]({NEXT}docs/guide/cards)\n"
            "\nTo try",
        )

    def test_the_docs_section_on_a_stable(self):
        entry = {
            **self.entry,
            "docs": [{"path": JOBS, "url": f"{LIVE}docs/guide/jobs"}],
        }
        body = _mod.render_comment(entry, "0.2.0", False, RELEASE)
        assert (
            f"\n**Docs for this change:**\n\n- [{JOBS}]({LIVE}docs/guide/jobs)\n"
            in body
        )
        assert body.startswith("<!-- car-keeper-release v0.2.0 -->\n**Shipped in")
        assert body.endswith(f"[Release notes]({RELEASE})")


class TestCheckDocs:
    def _check(self, body: str, site_dir: Path | None = None) -> list[str]:
        return _mod.check_docs(_changelog(body), TRACKED, site_dir)

    def test_the_current_changelog_passes(self):
        text = (_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        assert _mod.check_docs(text, set()) == []

    def test_a_good_section_passes(self):
        body = f"""\
            - **A.** (Fixes #1)
              Docs: {JOBS}, {CARDS}
            - **B.** (Fixes #2)
              Docs: none
            - **C.** A bullet with no fix needs no Docs line.
            """
        assert self._check(body) == []

    def test_a_missing_docs_line(self):
        assert self._check("- **Lead.** Text. (Fixes #4)\n") == [
            f"CHANGELOG.md:{_FIRST}: the bullet '**Lead.** Text. (Fixes #4)' fixes #4 "
            "and has no Docs line. Fix: add an indented line "
            "'Docs: docs/guide/<group>/<page>.md' or 'Docs: none'."
        ]

    def test_several_fixes_give_1_line(self):
        [error] = self._check("- **Lead.** (Fixes #5) (Closes #4) (resolves #5)\n")
        assert "fixes #4, #5 and has no Docs line" in error

    def test_a_long_lead_is_cut(self):
        [error] = self._check("- **Lead.** " + "word " * 20 + "(Fixes #4)\n")
        lead = ("**Lead.** " + "word " * 20)[:57] + "..."
        assert f"the bullet '{lead}' fixes #4" in error

    def test_a_nested_bullet_is_checked_on_its_own(self):
        body = f"""\
            - **Parent.** (Fixes #1)
              Docs: {JOBS}
              - **Child.** (Fixes #2)
            """
        [error] = self._check(body)
        assert error.startswith(f"CHANGELOG.md:{_FIRST + 2}: the bullet '**Child.**")

    def test_a_docs_line_in_a_fence_does_not_count(self):
        body = f"""\
            - **Lead.** (Fixes #4)
              ```
              Docs: {JOBS}
              ```
            """
        [error] = self._check(body)
        assert "has no Docs line" in error

    def test_a_fixes_in_a_fence_needs_no_docs_line(self):
        assert self._check("- **Lead.**\n  ```\n  Fixes #4\n  ```\n") == []

    def test_crlf_and_a_trailing_space_pass(self):
        text = _changelog(f"- **Lead.** (Fixes #4) \n  Docs: {JOBS} \n")
        assert _mod.check_docs(text.replace("\n", "\r\n"), TRACKED) == []

    def test_dot_dot_is_rejected(self):
        assert self._check(
            "- **L.** (Fixes #4)\n  Docs: docs/guide/../README.md\n"
        ) == [
            f"CHANGELOG.md:{_FIRST + 1}: the Docs line of '**L.** (Fixes #4)' is "
            "wrong: 'docs/guide/../README.md' has an empty, '.' or '..' part. Fix: "
            "write 'Docs: none', or only paths docs/guide/<group>/<page>.md "
            "separated by commas."
        ]

    def test_a_path_outside_the_guide_is_rejected(self):
        [error] = self._check("- **L.** (Fixes #4)\n  Docs: docs/EVENTS.md\n")
        assert "is wrong: 'docs/EVENTS.md' is not under docs/guide/." in error

    def test_none_mixed_with_a_path_is_rejected(self):
        [error] = self._check(f"- **L.** (Fixes #4)\n  Docs: none, {JOBS}\n")
        assert "is wrong: 'none' is mixed with a page." in error

    def test_a_page_that_is_not_in_git(self):
        assert self._check(
            "- **L.** (Fixes #4)\n  Docs: docs/guide/cars/gone.md\n"
        ) == [
            f"CHANGELOG.md:{_FIRST + 1}: the Docs page 'docs/guide/cars/gone.md' of "
            "'**L.** (Fixes #4)' is not in git. Fix: correct the path, or add the page."
        ]

    def test_2_docs_lines(self):
        body = f"- **L.** (Fixes #4)\n  Docs: {JOBS}\n  Docs: {CARDS}\n"
        assert self._check(body) == [
            f"CHANGELOG.md:{_FIRST + 2}: the bullet '**L.** (Fixes #4)' has more than "
            "1 Docs line. Fix: put all pages on 1 line, separated by commas."
        ]

    def test_only_the_top_section_is_checked(self):
        text = _changelog(f"- **A.** (Fixes #1)\n  Docs: {JOBS}\n") + (
            "\n## [0.1.0]\n\n- **Old.** (Fixes #9)\n"
        )
        assert _mod.check_docs(text, TRACKED) == []

    def test_no_section_passes(self):
        assert _mod.check_docs("# Changelog\n\n- **A.** (Fixes #1)\n", TRACKED) == []

    def test_the_name_is_in_the_message(self):
        [error] = _mod.check_docs(
            _changelog("- **A.** (Fixes #1)\n"), TRACKED, None, "X.md"
        )
        assert error.startswith(f"X.md:{_FIRST}: ")

    def test_the_built_site(self, tmp_path):
        (tmp_path / "docs" / "guide").mkdir(parents=True)
        (tmp_path / "docs" / "guide" / "jobs.html").write_text("x")
        (tmp_path / "docs" / "guide" / "cards").mkdir()
        (tmp_path / "docs" / "guide" / "cards" / "index.html").write_text("x")
        assert (
            self._check(f"- **L.** (Fixes #4)\n  Docs: {JOBS}, {CARDS}\n", tmp_path)
            == []
        )
        (tmp_path / "docs" / "guide" / "jobs.html").unlink()
        assert self._check(f"- **L.** (Fixes #4)\n  Docs: {JOBS}\n", tmp_path) == [
            f"CHANGELOG.md:{_FIRST + 1}: the Docs page '{JOBS}' of '**L.** (Fixes #4)' "
            "is not in the built site at /docs/guide/jobs. Fix: add the page to "
            "USER_SECTIONS in website/scripts/doc-map.mjs, or correct the path."
        ]


class TestTopSection:
    def test_first_section(self):
        version, first, text = _mod.top_section(_changelog("- **A.**\n"))
        assert (version, first) == ("0.2.0b1", 5)
        assert text.splitlines()[0] == "## [0.2.0b1]"

    def test_no_section(self):
        assert _mod.top_section("# Changelog\n") == ("", 0, "")


class TestPageTitles:
    def test_reads_the_first_heading(self, tmp_path):
        page = tmp_path / "docs" / "guide" / "cars" / "jobs.md"
        page.parent.mkdir(parents=True)
        page.write_text("Intro\n## Not this\n# Jobs\n# Second\n")
        assert _mod.page_titles([JOBS, CARDS], tmp_path) == {JOBS: "Jobs"}

    def test_the_real_pages(self):
        assert _mod.page_titles([JOBS]) == {JOBS: "Jobs and service log"}


def _run(*args: str, changelog: Path | None = None) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(_SCRIPT), *args]
    if changelog is not None:
        cmd += ["--changelog", str(changelog)]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


class TestCommandLine:
    @pytest.fixture
    def changelog(self, tmp_path):
        path = tmp_path / "CHANGELOG.md"
        path.write_text(_changelog(f"- **Lead.** (Fixes #4)\n  Docs: {JOBS}\n"))
        return path

    def test_json_has_the_docs(self, changelog):
        result = _run(
            "--version", "0.2.0b1", "--json", "--docs-base", NEXT, changelog=changelog
        )
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == [
            {
                "number": 4,
                "summary": "**Lead.** (Fixes #4)",
                "docs": [{"path": JOBS, "url": f"{NEXT}docs/guide/jobs"}],
            }
        ]

    def test_json_defaults_to_the_live_site(self, changelog):
        result = _run("--version", "0.2.0b1", "--json", changelog=changelog)
        assert (
            json.loads(result.stdout)[0]["docs"][0]["url"] == f"{LIVE}docs/guide/jobs"
        )

    def test_comments(self, changelog):
        result = _run(
            "--version",
            "0.2.0b1",
            "--comments",
            "--docs-base",
            NEXT,
            "--release-url",
            RELEASE,
            "--prerelease",
            "true",
            changelog=changelog,
        )
        assert result.returncode == 0, result.stderr
        [entry] = json.loads(result.stdout)
        assert entry["number"] == 4
        assert entry["body"] == _beta_without_docs().replace(
            "(Fixes #4)\n\nTo try",
            "(Fixes #4)\n\n**Docs for this change:**\n\n"
            f"- [Jobs and service log]({NEXT}docs/guide/jobs)\n\nTo try",
        )
        # One line of JSON, so the workflow can write it to $GITHUB_OUTPUT.
        assert result.stdout.count("\n") == 1

    def test_other_modes_need_a_version(self):
        result = _run("--json")
        assert result.returncode == 2
        assert (
            "--version is required except with --scan and --check-docs" in result.stderr
        )

    def test_comments_needs_its_flags(self, changelog):
        result = _run("--version", "0.2.0b1", "--comments", changelog=changelog)
        assert result.returncode == 2
        assert "--comments needs --release-url and --prerelease" in result.stderr

    def test_check_docs_passes_on_the_repository(self):
        result = _run("--check-docs")
        assert result.returncode == 0, result.stdout + result.stderr
        assert (
            result.stdout
            == "Docs lines of the top section of CHANGELOG.md: OK (pages in git).\n"
        )

    def test_check_docs_fails_with_an_annotation(self, tmp_path):
        path = tmp_path / "CHANGELOG.md"
        path.write_text(_changelog("- **Lead.** (Fixes #4)\n"))
        result = _run("--check-docs", changelog=path)
        assert result.returncode == 1
        assert result.stdout.startswith(f"::error::{path}:{_FIRST}: the bullet")
        assert result.stdout.count("::error::") == 1

    def test_check_docs_needs_the_site_dir(self, tmp_path):
        result = _run("--check-docs", "--site-dir", str(tmp_path / "missing"))
        assert result.returncode == 1
        assert "does not exist" in result.stderr

    def test_check_docs_with_a_site_dir(self, tmp_path):
        result = _run("--check-docs", "--site-dir", str(tmp_path))
        assert result.returncode == 0
        assert f"and in {tmp_path})" in result.stdout
