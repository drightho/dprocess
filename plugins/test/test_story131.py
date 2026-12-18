"""Story 131: test-story's tester runs only the story's new tests.

Two halves:

* CommentsCommandTest runs the new `comments` command of dptest.py against the real test server
  (the five cases the story names: no comments, comments without the heading, one match, several
  matches — latest is printed — and an unknown story). Test data is made through the REST API
  with the harness factories, never through the helper under test.
* The rest are text pins over test-story's SKILL.md, README.md and plugin.json (AC3-AC9), loose
  case-insensitive regexes on key phrases, in the style of test_story129.py. Wording is free.

The `comments` subcommand and the new SKILL.md wording do not exist yet: today every feature
test fails on an assertion about the missing feature (argparse rejects the unknown `comments`
subcommand with exit 2; the old wording is still there). Tests named *_guard pass before the
feature exists on purpose. AC2's "`make plugin-test` passes" is the repository's own check and
is not pinned here — this file contributes to it.

No CLAUDE.md pin: AC8 is conditional and CLAUDE.md does not name test-story behaviour (decision
8); test_story130.py's ClaudeMdTest pins its current phrases.

Settled details the pins encode:
* a comment "has the heading" H when its FIRST line, with leading `#` characters and whitespace
  removed and trailing whitespace stripped, equals H exactly, case-sensitively (decision 1, the
  same rule #133 settled for dpstory.py);
* `comments ID --heading H` prints the latest matching comment's body VERBATIM; "latest" is the
  last in the server's oldest-first (ORDER BY id) list (decision 2);
* when no comment has the heading, the helper prints exactly one fixed line naming the heading —
  NO_HEADING below — and exits 0 (decision 3);
* `comments ID` without --heading prints all comments oldest first, each under the header
  `#ID author (created_at):`, or the fixed line NO_COMMENTS when there are none (decision 4);
* an unknown story gives the server's message through the ApiError plumbing (decision 5).
"""
import ast
import json
import os
import re
import unittest

from harness import ROOT, ServerCase, _api, make_epic, make_project, make_story

SKILL = os.path.join(ROOT, "plugins", "dprocess", "skills", "test-story", "SKILL.md")
README = os.path.join(ROOT, "README.md")
PLUGIN_JSON = os.path.join(ROOT, "plugins", "dprocess", ".claude-plugin", "plugin.json")
DPTEST = os.path.join(ROOT, "plugins", "dprocess", "skills", "test-story", "scripts", "dptest.py")

HEADING = "New tests"
# Decision 3: the fixed message when no comment has the heading — the same string every time so
# a skill can detect it; the heading asked for is substituted into the quotes.
NO_HEADING = 'no comment with heading "New tests"'
# Decision 4: the fixed message when the story has no comments at all.
NO_COMMENTS = "no comments"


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


def helper_block(text):
    """The ```sh block that maps DP= to this skill's script (the helper block)."""
    for m in re.finditer(r"```sh\n(.*?)```", text, re.S):
        if re.search(r'^DP="python3', m.group(1), re.M):
            return m.group(1)
    raise AssertionError("no helper block (the ```sh block mapping DP=...)")


def has(pattern, text):
    return re.search(pattern, text, re.I | re.S) is not None


def story_in(state="ready_for_testing"):
    """A fresh project/epic/story in `state`; the epic is ready so the story can move there."""
    epic = make_epic(make_project()["id"], state="ready")
    return make_story(epic["id"], state=state)


def post_comment(sid, body, author="plugin-test"):
    """Post a comment through the REST API (never through the helper under test)."""
    return _api("POST", f"/stories/{sid}/comments", {"author": author, "body": body})


def listed_comments(sid):
    """The story's comments as the API lists them (oldest first) — the list the helper reads."""
    return _api("GET", f"/stories/{sid}/comments")


class CommentsCommandTest(ServerCase):  # AC2
    """The five cases the story names, against the real test server.

    The subcommand does not exist yet, so today every call exits 2 with argparse's usage on
    stderr; each test's first assertion carries a message naming the missing feature.
    """

    def comments(self, *args):
        """Run `dptest.py comments ...`; it must succeed (exit 0, no traceback). Returns stdout."""
        r = self.run_helper(DPTEST, "comments", *args)
        self.assertEqual(r.returncode, 0,
                         f"story 131: `dptest.py comments {' '.join(args)}` must exit 0, but the "
                         f"new `comments` command is missing or broken (exit {r.returncode}):\n"
                         f"{r.stderr}")
        self.assertNotIn("Traceback", r.stderr, f"story 131: no traceback allowed:\n{r.stderr}")
        return r.stdout

    def test_no_comments(self):
        sid = str(story_in()["id"])
        self.assertEqual(listed_comments(sid), [], "fixture: the story must have no comments")
        self.assertEqual(self.comments(sid).strip(), NO_COMMENTS,
                         f"story 131: a story without comments must print the fixed message "
                         f"{NO_COMMENTS!r}")
        self.assertEqual(self.comments(sid, "--heading", HEADING).strip(), NO_HEADING,
                         f"story 131: no comment has the heading either, so the fixed message is "
                         f"required: {NO_HEADING!r}")

    def test_comments_without_the_heading(self):
        sid = str(story_in()["id"])
        post_comment(sid, "hello, unrelated")
        post_comment(sid, "## Notes\nnothing about tests here")
        self.assertEqual(self.comments(sid, "--heading", HEADING).strip(), NO_HEADING,
                         f"story 131: none of the comments has the heading {HEADING!r}, so the "
                         f"fixed message is required: {NO_HEADING!r}")
        # The fixed message names the heading that was asked for.
        self.assertEqual(self.comments(sid, "--heading", "Design notes").strip(),
                         'no comment with heading "Design notes"',
                         "story 131: the fixed message names the heading it looked for")

    def test_one_match(self):
        sid = str(story_in()["id"])
        post_comment(sid, "hello, unrelated")
        body = f"# {HEADING}\n\nCommands:\n- go test ./... -run TestFoo"
        post_comment(sid, body)
        self.assertEqual(self.comments(sid, "--heading", HEADING).rstrip("\n"), body,
                         "story 131: the one matching comment's body must be printed verbatim, "
                         "without decoration")

    def test_several_matches_latest_is_printed(self):
        sid = str(story_in()["id"])
        post_comment(sid, "hello, unrelated", author="alice")
        older = f"{HEADING}\n\nCommands:\n- go test ./... -run TestOld"
        post_comment(sid, older, author="bob")  # a match: the bare heading
        post_comment(sid, "#New tests\n\nno space after the hashes", author="alice")  # a match
        post_comment(sid, f"{HEADING}: x\n\nnear miss: a suffix after the heading")
        post_comment(sid, "# new tests\n\nnear miss: lower case")
        post_comment(sid, f"{HEADING} and more\n\nnear miss: extra words on the first line")
        latest = f"## {HEADING}\n\nCommands:\n- npx vitest run src/x.test.tsx"
        post_comment(sid, latest, author="bob")
        out = self.comments(sid, "--heading", HEADING)
        self.assertEqual(out.rstrip("\n"), latest,
                         "story 131: with several matching comments the latest one is printed, "
                         "verbatim (the latest is authoritative)")
        self.assertNotIn(older, out,
                         "story 131: the older matching comment must not be printed")

    def test_unknown_story(self):
        for args in (("999999999",), ("999999999", "--heading", HEADING)):
            with self.subTest(args=args):
                r = self.run_helper(DPTEST, "comments", *args)
                self.assertEqual(r.returncode, 1,
                                 f"story 131: an unknown story must give the server's message "
                                 f"(exit 1), not argparse's usage (exit {r.returncode}):\n"
                                 f"{r.stdout}{r.stderr}")
                self.assertRegex(r.stderr, r"^DProcess answered 404: .+",
                                 "story 131: the server's 404 message goes to stderr")
                self.assertEqual(r.stdout, "",
                                 "story 131: nothing on stdout for an unknown story")
                self.assertNotIn("Traceback", r.stderr,
                                 f"story 131: no traceback:\n{r.stderr}")

    def test_lists_all_comments_oldest_first(self):
        # Decision 4: `comments ID` without --heading lists every comment oldest first, each
        # under its own header; the bodies stay recognisable.
        sid = str(story_in()["id"])
        bodies = [("first comment body", "alice"), ("second comment body", "bob"),
                  ("## Notes\n\na multi-line body", "carol")]
        for body, author in bodies:
            post_comment(sid, body, author=author)
        listed = listed_comments(sid)
        self.assertEqual([c["body"] for c in listed], [b for b, _ in bodies],
                         "fixture: the API lists the comments oldest first")
        out = self.comments(sid)
        positions = []
        for c in listed:
            header = rf"(?m)^#{c['id']} {re.escape(c['author'])} \({re.escape(c['created_at'])}\):$"
            self.assertRegex(out, header,
                             f"story 131: comment #{c['id']} needs the header "
                             f"`#{c['id']} {c['author']} ({c['created_at']}):`")
            m = re.search(rf"(?m)^#{c['id']} {re.escape(c['author'])} \(", out)
            positions.append(m.start())
            self.assertIn(c["body"], out,
                          f"story 131: the body of comment #{c['id']} must be in the output")
        self.assertEqual(positions, sorted(positions),
                         "story 131: the comments must be listed oldest first")


class HelperBlockTest(unittest.TestCase):  # AC3
    def setUp(self):
        self.block = helper_block(read(SKILL))

    def test_helper_block_lists_the_comments_command(self):
        self.assertRegex(self.block, r"(?m)^\$DP comments\b",
                         "story 131: the helper block must list the new `comments` command "
                         "(`$DP comments ID ...`)")

    def test_helper_block_shows_the_heading_option(self):
        # test_story137.py checks that every option shown in the helper block is a real argparse
        # option of the subcommand, so the implementation needs `--heading` as a real option.
        self.assertIn("--heading", self.block,
                      'story 131: the helper block must show the heading option, e.g. '
                      '`$DP comments ID --heading "New tests"`')


class TesterInstructionsTest(unittest.TestCase):  # AC3
    def setUp(self):
        self.text = read(SKILL)
        self.s3 = step(self.text, 3)  # the tester's instructions
        self.s4 = step(self.text, 4)  # the fix loop

    def test_reads_the_latest_new_tests_comment(self):
        self.assertTrue(has(r"latest|most recent", self.s3),
                        f"story 131: the tester must read the latest `New tests` comment:\n{self.s3}")
        self.assertTrue(has(r"New tests", self.s3), self.s3)
        self.assertTrue(has(r"\$DP comments\b|\bcomments command\b|`comments`", self.s3), self.s3)

    def test_runs_exactly_the_commands_of_the_commands_section(self):
        self.assertTrue(has(r"Commands", self.s3), self.s3)
        self.assertTrue(has(r"exact(ly)?\b.{0,40}commands?|commands?.{0,40}exact(ly)?", self.s3),
                        self.s3)

    def test_first_run_and_every_fix_loop_round(self):
        self.assertTrue(has(r"first run|every .{0,40}round|each .{0,40}round", self.text),
                        "story 131: the tester runs the commands in the first run and in every "
                        f"fix-loop round:\n{self.s4}")
        self.assertTrue(has(r"same commands|re-?run|run them again|again", self.s4), self.s4)

    def test_nothing_else_is_run(self):
        self.assertTrue(has(r"nothing (?:else|but)|only (?:these|those|the|its|your) .{0,30}"
                            r"(?:tests|commands)|not .{0,20}anything else", self.s3),
                        f"story 131: the tester runs only the comment's commands (and the "
                        f"openapi.yaml exception), nothing else:\n{self.s3}")


class OpenApiExceptionTest(unittest.TestCase):  # AC4
    def setUp(self):
        self.text = read(SKILL)

    def test_openapi_yaml_change_also_runs_make_check_api(self):
        self.assertTrue(has(r"openapi\.yaml.{0,200}make check-api"
                            r"|make check-api.{0,200}openapi\.yaml", self.text),
                        "story 131: when `git diff --name-only master...HEAD` includes "
                        "api/openapi.yaml, the tester must also run `make check-api`")
        self.assertTrue(has(r"git diff.{0,60}master\.\.\.HEAD", self.text), self.text)


class FallbackTest(unittest.TestCase):  # AC5
    def setUp(self):
        self.text = read(SKILL)

    def test_no_new_tests_comment_falls_back_to_the_branch_diff(self):
        # Decision 6 keeps the definition of "test files" loose here: #133 (still in review) owns
        # the exact list; this pin only requires the fallback to be there.
        self.assertTrue(has(r"\bno\b.{0,60}New tests|without.{0,40}New tests"
                            r"|New tests.{0,60}(?:missing|absent|does not exist|does.n't exist)",
                            self.text),
                        "story 131: the fallback must say what to do when no comment has the "
                        "`New tests` heading")
        self.assertTrue(has(r"git diff.{0,60}master\.\.\.HEAD", self.text), self.text)
        self.assertTrue(has(r"test files?|test code", self.text), self.text)
        self.assertTrue(has(r"(?:list|report|state|say).{0,80}commands?"
                            r"|commands?.{0,40}(?:it|you|the tester) (?:used|ran)", self.text),
                        self.text)

    def test_failing_commands_are_not_a_reason_for_the_fallback(self):
        self.assertTrue(has(r"compile", self.text),
                        "story 131: a `New tests` comment whose commands fail to run (for example "
                        "a compile error) is not a reason for the fallback")
        self.assertTrue(has(r"(?:not|never)\b.{0,80}(?:reason|cause).{0,60}fallback"
                            r"|fallback.{0,80}(?:not|never)\b.{0,60}(?:reason|cause)|no fallback",
                            self.text), self.text)
        self.assertTrue(has(r"fix loop|fix-loop", self.text), self.text)
        self.assertTrue(has(r"any other|like any other failure"
                            r"|reports? (?:them|it|the failure).{0,40}(?:like|as)", self.text),
                        self.text)


class NoSuiteJudgementTest(unittest.TestCase):  # AC6
    """Steps 3 and 6 drop the whole-suite judgement and the `make check` runs.

    Scoped to the two steps AC6 names on purpose: `make check-api` must stay (AC4), and a
    mention of `make check` as the full regression that runs OUTSIDE the plugin (AC7) is fair
    game, so no whole-file pin on the words.
    """

    def setUp(self):
        self.text = read(SKILL)

    def test_step3_drops_the_judgement_and_make_check(self):
        s3 = step(self.text, 3)
        self.assertFalse(has(r"judgement|judgment", s3),
                         f"story 131: step 3 must no longer tell the tester to use judgement "
                         f"about running the whole suite:\n{s3}")
        self.assertIsNone(re.search(r"make check(?![\w-])", s3),
                          f"story 131: step 3 must no longer tell the tester to run `make check`:"
                          f"\n{s3}")

    def test_step6_drops_make_check_before_the_pr(self):
        s6 = step(self.text, 6)
        self.assertIsNone(re.search(r"make check(?![\w-])", s6),
                          f"story 131: step 6 must no longer run `make check` before committing, "
                          f"pushing and opening the PR:\n{s6}")


class RegressionStatementTest(unittest.TestCase):  # AC7
    def setUp(self):
        self.text = read(SKILL)
        self.s6 = step(self.text, 6)

    def test_pr_body_and_testing_comment_name_the_commands_run_guard(self):
        # The testing comment already says "the commands run"; this pin keeps the PR body and the
        # comment in place when step 6 is rewritten. Passes before the feature exists on purpose.
        self.assertTrue(has(r"\bbody\b", self.s6), self.s6)
        self.assertTrue(has(r"\$DP comment\b", self.s6), self.s6)
        self.assertTrue(has(r"commands?", self.s6), self.s6)

    def test_full_regression_is_outside_the_plugin_and_not_part_of_this_stage(self):
        self.assertTrue(has(r"regression", self.text),
                        "story 131: the PR body and the testing-result comment must state that "
                        "full regression runs outside the plugin and is not part of this stage")
        self.assertTrue(has(r"outside the plugin", self.text), self.text)
        self.assertTrue(has(r"not part of", self.text), self.text)


class ReadmeAndDescriptionTest(unittest.TestCase):  # AC8
    """AC8: the README row and the front-matter description match the new behaviour.

    No CLAUDE.md pin on purpose (decision 8): AC8 is conditional ("CLAUDE.md ... is in step if it
    mentions the test-story behaviour") and CLAUDE.md does not name test-story behaviour or its
    helper commands; test_story130.py's ClaudeMdTest pins its current phrases.
    """

    def setUp(self):
        self.readme = read(README)
        self.skill = read(SKILL)

    def row(self):
        rows = [l for l in self.readme.splitlines() if l.startswith("| `/dprocess:test-story`")]
        self.assertEqual(len(rows), 1, "expected one /dprocess:test-story row in README.md")
        return rows[0]

    def description(self):
        # Decision 7: the front-matter description stays ONE line.
        desc = [l for l in front_matter(self.skill).splitlines() if l.startswith("description:")]
        self.assertEqual(len(desc), 1, "the front-matter description must stay on one line")
        return desc[0]

    def test_readme_row_says_only_the_new_tests_are_run(self):
        self.assertTrue(has(r"new tests", self.row()),
                        "story 131: the README row for /dprocess:test-story must match the new "
                        "behaviour: the tester runs only the story's new tests")

    def test_front_matter_description_says_only_the_new_tests_are_run(self):
        self.assertTrue(has(r"new tests", self.description()),
                        "story 131: the skill's front-matter description must match the new "
                        "behaviour: the tester runs only the story's new tests")


class VersionTest(unittest.TestCase):  # AC9
    def test_version_at_least_0_10_8(self):
        # The manifest is at 0.10.7 (story 130 landed); the story raises `version` by one patch
        # on top of whatever is current when it is implemented, so the test uses >= — the same
        # reason test_story129's and test_story130's version tests do.
        v = tuple(int(x) for x in json.loads(read(PLUGIN_JSON))["version"].split("."))
        self.assertGreaterEqual(v, (0, 10, 8),
                                "story 131: raise `version` in plugins/dprocess/.claude-plugin/"
                                "plugin.json to at least 0.10.8")


class DocstringTest(unittest.TestCase):
    """Scope: the new command also belongs in the helper's usage docstring."""

    def test_usage_docstring_lists_the_comments_command(self):
        # The bare word "comments" already occurs in the docstring ("Moves and comments are
        # recorded..."); the pin is on a usage line in the docstring's `dptest.py <cmd> ...` form.
        doc = ast.get_docstring(ast.parse(read(DPTEST))) or ""
        self.assertRegex(doc, r"(?m)^\s*dptest\.py comments\b",
                         "story 131: the new `comments` command belongs in dptest.py's usage "
                         "docstring too (a `dptest.py comments ...` line)")


if __name__ == "__main__":
    unittest.main()