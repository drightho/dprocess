"""Story 130: implement-story runs no tests — only build, vet and typecheck.

Text pins over plugins/dprocess/skills/implement-story/SKILL.md, plugin.json, README.md and
CLAUDE.md. Wording is free: the checks are loose, case-insensitive regexes on key phrases, so the
implementer may reword the bullets as long as what they say is still there. The step numbers stay
put — only the wording of steps 4 (the dev's checks), 6 (the parent's checks after the cherry-pick)
and 8 (the report) changes.

Tests named *_guard pass before the feature exists on purpose. No server is started.
"""
import ast
import json
import os
import re
import unittest

from harness import ROOT

SKILL = os.path.join(ROOT, "plugins", "dprocess", "skills", "implement-story", "SKILL.md")
TEST_STORY = os.path.join(ROOT, "plugins", "dprocess", "skills", "test-story", "SKILL.md")
PLUGIN_JSON = os.path.join(ROOT, "plugins", "dprocess", ".claude-plugin", "plugin.json")
README = os.path.join(ROOT, "README.md")
CLAUDE_MD = os.path.join(ROOT, "CLAUDE.md")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def step(text, n):
    """Text of numbered step n: from its '<n>. **' line to the next numbered step."""
    m = re.search(rf"^{n}\. \*\*.*?(?=^\d+\. \*\*|\Z)", text, re.M | re.S)
    assert m, f"no step {n}"
    return m.group(0)


def front_matter(text):
    """The `---` front-matter block of a SKILL.md, front matter only."""
    m = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    assert m, "no front matter"
    return m.group(0)


def section(text, heading):
    """Body of the section `heading`, up to the next heading of the same or higher level.

    Fenced code blocks are skipped, so a shell comment ("# ...") is not taken for a heading.
    """
    body, level, fenced = [], None, False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        m = None if fenced else re.match(r"^(#+)\s+(.*?)\s*$", line)
        if m and level is None:
            if m.group(2) == heading:
                level = len(m.group(1))
            continue
        if m and level is not None and len(m.group(1)) <= level:
            break
        if level is not None:
            body.append(line)
    assert level is not None, f"no section {heading!r}"
    return "\n".join(body)


def has(pattern, text):
    return re.search(pattern, text, re.I | re.S) is not None


class NoTestsInSkillTest(unittest.TestCase):  # AC1
    """The implement skill must not tell the dev or the parent to run any test.

    The words "tests", "testing" and "ready_for_testing" legitimately stay (the dev does not write
    the story's tests, the tester answers questions from them, the story moves to ready_for_testing),
    so these pins are on the commands and the two sentences, never on a bare "test".
    """

    def setUp(self):
        self.text = read(SKILL)

    def test_no_make_check(self):
        # `make gen-api` also contains "make", so the exact string is what is pinned.
        self.assertNotIn("make check", self.text)

    def test_no_go_test(self):
        self.assertFalse(has(r"\bgo test\b", self.text), "the skill still tells someone to run go test")

    def test_no_vitest(self):
        self.assertFalse(has(r"\bvitest\b", self.text), "the skill still mentions vitest")

    def test_no_own_quick_checks(self):
        self.assertFalse(has(r"your own (?:quick|ad[- ]hoc|spot) checks?", self.text), self.text)

    def test_no_failures_are_not_a_reason_to_stop(self):
        # Today: "failures are **not** a reason to stop" — the bold markers sit between the words.
        self.assertFalse(has(r"not\b.{0,6}a reason to stop", self.text), self.text)


class DevChecksTest(unittest.TestCase):  # AC2
    """Step 4: the dev's checks are build, vet and — when web/ changed — typecheck."""

    def setUp(self):
        self.s4 = step(read(SKILL), 4)

    def test_runs_go_build(self):
        self.assertTrue(has(r"go build \./\.\.\.", self.s4), self.s4)

    def test_runs_go_vet(self):
        self.assertTrue(has(r"\bgo vet\b(?: \./\.\.\.)?", self.s4), self.s4)

    def test_runs_typecheck_when_web_changed(self):
        # Not pinned as the literal `cd web && npm run typecheck`: "typecheck in web/" is fine too.
        self.assertTrue(has(r"typecheck.{0,80}\bweb\b|\bweb\b.{0,80}typecheck", self.s4), self.s4)
        self.assertTrue(has(r"\bwhen\b|\bif\b|\bonly\b", self.s4), self.s4)

    def test_before_committing(self):
        self.assertTrue(has(r"before (?:you )?commit|before committing", self.s4), self.s4)

    def test_gen_api_still_runs_for_spec_changes_guard(self):
        # A generation step, not a test: it must survive the rewrite of this bullet.
        self.assertTrue(has(r"make gen-api", self.s4), self.s4)
        self.assertTrue(has(r"openapi\.yaml", self.s4), self.s4)


class ParentChecksTest(unittest.TestCase):  # AC3
    """Step 6: the same commands again after the cherry-pick, and where a failure goes."""

    def setUp(self):
        self.s6 = step(read(SKILL), 6)

    def test_reruns_the_same_commands_after_the_cherry_pick(self):
        self.assertTrue(has(r"cherry-?pick", self.s6), self.s6)
        self.assertTrue(has(r"again|re-?run|the same", self.s6), self.s6)
        self.assertTrue(has(r"go build", self.s6), self.s6)
        self.assertTrue(has(r"\bgo vet\b", self.s6), self.s6)

    def test_a_failure_goes_back_to_the_dev(self):
        self.assertTrue(has(r"back to the dev|send s?/?it back to the dev", self.s6), self.s6)

    def test_vet_failure_from_a_signature_mismatch_counts_as_a_build_failure(self):
        self.assertTrue(has(r"signature.{0,60}(?:mismatch|doesn.t match|not match|differ)"
                            r"|mismatch.{0,60}signature", self.s6), self.s6)
        self.assertTrue(has(r"as a build failure", self.s6), self.s6)
        self.assertTrue(has(r"back to the dev|send s?/?it back to the dev", self.s6), self.s6)

    def test_relayed_in_words_without_test_code_or_positions(self):
        # Same phrasing family as the tester bullet of step 4: "in prose", "Never paste or quote
        # test code or give file and line positions of assertions".
        self.assertTrue(has(r"prose|in words", self.s6), self.s6)
        self.assertTrue(has(r"(?:without|no|never)\s+.{0,24}\btest code\b", self.s6), self.s6)
        self.assertTrue(has(r"position|file and line", self.s6), self.s6)


class ReportTest(unittest.TestCase):  # AC4
    """Step 8 reports the build/vet/typecheck result, not a `make check` result."""

    def setUp(self):
        self.s8 = step(read(SKILL), 8)

    def test_reports_the_build_vet_typecheck_result(self):
        self.assertTrue(has(r"\bbuild\b", self.s8), self.s8)
        self.assertTrue(has(r"\bvet\b", self.s8), self.s8)
        self.assertTrue(has(r"typecheck", self.s8), self.s8)

    def test_reports_no_make_check_result(self):
        self.assertFalse(has(r"make check", self.s8), self.s8)


class DescriptionAndReadmeTest(unittest.TestCase):  # AC5
    """The front matter and the README say implement-story runs no tests."""

    def setUp(self):
        self.skill = read(SKILL)
        self.readme = read(README)

    def row(self, skill):
        rows = [l for l in self.readme.splitlines() if l.startswith(f"| `/dprocess:{skill}`")]
        self.assertEqual(len(rows), 1, f"expected one {skill} row in README.md")
        return rows[0]

    def paragraph(self):
        """The README paragraph about the implement-story run (the one that mentions the hand-over)."""
        paras = [p for p in self.readme.split("\n\n") if p.startswith("`implement-story` checks")]
        self.assertEqual(len(paras), 1, "expected one implement-story paragraph in README.md")
        return paras[0]

    def test_front_matter_says_no_tests(self):
        self.assertTrue(has(r"no tests|does not run tests|runs no tests", front_matter(self.skill)),
                        front_matter(self.skill))

    def test_readme_row_says_no_tests(self):
        self.assertTrue(has(r"no tests|does not run tests|runs no tests", self.row("implement-story")),
                        self.row("implement-story"))

    def test_readme_paragraph_says_no_tests(self):
        self.assertTrue(has(r"no tests|does not run tests|runs no tests", self.paragraph()), self.paragraph())

    def test_readme_drops_test_failures_do_not_stop_the_hand_over(self):
        self.assertFalse(has(r"test failures do not stop", self.readme), self.paragraph())


class ClaudeMdTest(unittest.TestCase):  # AC6
    """CLAUDE.md "Skills": implement-story runs no tests, and `make check` is outside the plugin.

    Scoped to the Skills section on purpose: line 7 ("Run `make check` before every commit") is the
    repository's own pre-commit rule for contributors and stays untouched.
    """

    def setUp(self):
        self.skills = section(read(CLAUDE_MD), "Skills")

    def test_says_implement_story_runs_no_tests(self):
        self.assertTrue(has(r"no tests|does not run tests|runs no tests", self.skills), self.skills)

    def test_says_make_check_is_outside_the_plugin(self):
        self.assertTrue(has(r"make check.{0,120}outside the plugin|outside the plugin.{0,120}make check",
                            self.skills), self.skills)


class VersionTest(unittest.TestCase):  # AC7
    def test_version_at_least_0_10_7(self):
        # The story says "from 0.10.5 to 0.10.6", which is stale: story 129 landed first, so the
        # manifest is already at 0.10.6 and this story bumps to 0.10.7. The test uses >= so later
        # stories' bumps keep it green (the same reason test_story129's version test does).
        v = tuple(int(x) for x in json.loads(read(PLUGIN_JSON))["version"].split("."))
        self.assertGreaterEqual(v, (0, 10, 7))


class GuardTest(unittest.TestCase):  # guards: must stay as they are
    def test_test_story_still_runs_make_check(self):
        # /dprocess:test-story is NOT changed by this story.
        self.assertTrue(has(r"make check", read(TEST_STORY)), "test-story no longer mentions make check")

    def test_dev_still_runs_gen_api_guard(self):
        self.assertIn("make gen-api", step(read(SKILL), 4))

    def test_step_numbers_unchanged_guard(self):
        # has() is not multiline; the `^` anchors need re.M here (step() uses it the same way).
        text = read(SKILL)
        for n in (4, 6, 8):
            self.assertIsNotNone(re.search(rf"^{n}\. \*\*", text, re.M), f"step {n} is gone or renumbered")

    def test_plugin_json_is_valid_json_guard(self):
        self.assertIsInstance(json.loads(read(PLUGIN_JSON)), dict)

    def test_version_is_semver_guard(self):
        self.assertRegex(json.loads(read(PLUGIN_JSON))["version"], r"^\d+\.\d+\.\d+$")

    def test_no_helper_script_or_validate_call_guard(self):
        # AC8 needs no test here: test_story137.py already runs both `claude plugin validate` calls
        # and skips when the claude CLI is absent, so this file must not repeat them. This story
        # changes no helper script either, so nothing here may shell out at all.
        # (Phrased structurally rather than by searching this file's own text: a needle would match
        # its own source.)
        tree = ast.parse(read(__file__))
        self.assertEqual([n.module for n in ast.walk(tree)
                          if isinstance(n, ast.ImportFrom) and n.module], ["harness"])
        self.assertEqual({n.value.id for n in ast.walk(tree)
                          if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                          and isinstance(n.func.value, ast.Name) and n.func.value.id == "subprocess"}, set())


if __name__ == "__main__":
    unittest.main()
