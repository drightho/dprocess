"""Story 129: design-story's tester runs the new tests, confirms they fail, and records them.

Text pins over plugins/dprocess/skills/design-story/SKILL.md, plugin.json and README.md.
Wording is free: the checks are loose, case-insensitive regexes on key phrases.
Tests named *_guard pass before the feature exists on purpose.
No server is started.
"""
import json
import os
import re
import unittest

from harness import ROOT

SKILL = os.path.join(ROOT, "plugins", "dprocess", "skills", "design-story", "SKILL.md")
PLUGIN_JSON = os.path.join(ROOT, "plugins", "dprocess", ".claude-plugin", "plugin.json")
README = os.path.join(ROOT, "README.md")
DPDESIGN = os.path.join(ROOT, "plugins", "dprocess", "skills", "design-story", "scripts", "dpdesign.py")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def step(text, n):
    """Text of numbered step n: from its '<n>. **' line to the next numbered step."""
    m = re.search(rf"^{n}\. \*\*.*?(?=^\d+\. \*\*|\Z)", text, re.M | re.S)
    assert m, f"no step {n}"
    return m.group(0)


def tester_prompt(text):
    m = re.search(r"^\s*- \*\*Tester\*\*.*?(?=^\s*Ask each|^\d+\. \*\*)", text, re.M | re.S)
    assert m, "no Tester bullet in step 3"
    return m.group(0)


def has(pattern, text):
    return re.search(pattern, text, re.I | re.S) is not None


class TesterPromptTest(unittest.TestCase):  # AC1
    def setUp(self):
        self.t = tester_prompt(step(read(SKILL), 3))

    def test_commits_on_scratch_branch_then_runs_only_its_tests(self):
        self.assertTrue(has(r"commit.{0,200}(scratch )?branch|(scratch )?branch.{0,200}commit", self.t), self.t)
        self.assertTrue(has(r"only (the |its |your )?(new )?tests (it|you) (wrote|added)|run only", self.t), self.t)

    def test_confirms_each_builds_and_fails_on_assertion(self):
        self.assertTrue(has(r"build|compile|typecheck", self.t))
        self.assertTrue(has(r"assertion", self.t))
        self.assertTrue(has(r"each|every", self.t))

    def test_tells_tester_to_post_the_comment(self):
        self.assertIn("$DP comment", self.t)
        self.assertIn("New tests", self.t)


class StepSevenTest(unittest.TestCase):  # AC2
    def setUp(self):
        self.text = read(SKILL)
        self.s7 = step(self.text, 7)

    def test_parent_no_longer_runs_tests(self):
        self.assertFalse(has(r"run the tests yourself", self.text))

    def test_bad_failures_go_back_to_tester_before_review(self):
        s = self.s7
        for kind in (r"compile", r"missing fixture", r"unrelated"):
            self.assertTrue(has(kind, s), f"step 7 does not mention {kind!r}")
        self.assertTrue(has(r"back to the tester|send (them|it) back to the tester", s), s)
        review = s.find("git diff master...HEAD")
        self.assertGreater(review, 0)
        self.assertLess(re.search(r"compile", s, re.I).start(), review)


class CommentTest(unittest.TestCase):  # AC3
    def setUp(self):
        self.text = read(SKILL)
        s7 = step(self.text, 7)
        # the posting instruction: after the agreement of all three, before step 8
        self.after = s7[s7.find("all three"):] if "all three" in s7 else ""

    def test_comment_posted_after_agreement_before_step_8(self):
        self.assertIn("$DP comment", self.after)
        self.assertIn("New tests", self.after)

    def test_first_line_is_exactly_new_tests(self):
        self.assertIsNotNone(re.search(r"^\s*#*\s*New tests\s*$", self.text, re.M),
                             "no line that is exactly `New tests` (a leading # is allowed)")

    def test_tests_section_format(self):
        self.assertTrue(has(r"^\s*#*\s*\**Tests\**:?\s*$", self.text) or has(r"`Tests` section", self.text))
        self.assertTrue(has(r"Go test function.{0,40}package", self.text))
        self.assertTrue(has(r"vitest file.{0,40}test name", self.text))

    def test_commands_section_format(self):
        self.assertTrue(has(r"^\s*#*\s*\**Commands\**:?\s*$", self.text) or has(r"`Commands` section", self.text))
        self.assertTrue(has(r"exact commands?.{0,80}only (those|these|the new) tests", self.text))

    def test_latest_comment_is_authoritative(self):
        self.assertTrue(has(r"latest.{0,40}New tests.{0,80}authoritative|authoritative.{0,80}latest", self.text))
        self.assertTrue(has(r"tests change|change.{0,20}afterwards|new comment", self.text))


class GuardRuleTest(unittest.TestCase):  # AC4
    def setUp(self):
        self.text = read(SKILL)

    def test_passes_now_guard_is_defined(self):
        self.assertIn("passes now (guard)", self.text)

    def test_reviewers_confirm_guards(self):
        s7 = step(self.text, 7)
        self.assertTrue(has(r"guard", s7), "step 7 does not mention guards")
        self.assertTrue(has(r"confirm", s7))

    def test_other_tests_must_fail_on_assertion(self):
        self.assertTrue(has(r"(every|all) (other|remaining) .{0,40}test.{0,100}fail", self.text))


class ReportTest(unittest.TestCase):  # AC5
    def test_step_9_reports_commands_and_failure_result(self):
        s9 = step(read(SKILL), 9)
        self.assertTrue(has(r"commands", s9), s9)
        self.assertTrue(has(r"fail", s9), s9)


class NoRegressionRunTest(unittest.TestCase):  # AC6, guards
    def test_no_make_check_guard(self):
        self.assertNotIn("make check", read(SKILL))

    def test_no_existing_suite_guard(self):
        self.assertFalse(has(r"existing (test )?suite|existing tests|regression", read(SKILL)))


class VersionAndDocsTest(unittest.TestCase):  # AC7
    def test_version_at_least_0_10_6(self):
        # The implementer sets exactly 0.10.6; the test uses >= so later stories' bumps keep it green.
        v = tuple(int(x) for x in json.loads(read(PLUGIN_JSON))["version"].split("."))
        self.assertGreaterEqual(v, (0, 10, 6))

    def test_readme_row_says_tester_runs_and_records_new_tests(self):
        rows = [l for l in read(README).splitlines() if l.startswith("| `/dprocess:design-story`")]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertTrue(has(r"tester", row))
        self.assertTrue(has(r"\bruns?\b", row))
        self.assertTrue(has(r"record|comment", row))
        self.assertTrue(has(r"new tests", row))


class UnchangedGuardTest(unittest.TestCase):  # guards: must stay as they are
    def test_helper_still_has_comment_guard(self):
        self.assertIn("comment", read(DPDESIGN))
        self.assertIn('$DP comment 50', read(SKILL))

    def test_step_8_move_to_design_guard(self):
        self.assertIn("move-to-design", step(read(SKILL), 8))

    def test_version_is_semver_guard(self):
        self.assertRegex(json.loads(read(PLUGIN_JSON))["version"], r"^\d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()
