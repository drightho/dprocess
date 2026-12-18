"""Story 133: implement-story resumes a story sent back to design.

Two halves, in the style of the existing plugin tests:

* CommentsCommandTest runs the new `comments` command of dpstory.py (implement-story's helper)
  against the real test server — the five cases the story names (no comments, comments without
  the heading, one match, several matches — latest is printed — and an unknown story) plus the
  oldest-first listing and the unreachable-server behaviour. The semantics are exactly the ones
  #131 settled for dptest.py's `comments` (test_story131.py): skills do not import from each
  other, so dpstory.py gets its own copy of the command. Test data is made through the REST API
  with the harness factories (and harness._api for what they lack), never through the helper
  under test. The subcommand does not exist yet, so today every call exits 2 (argparse rejects
  the unknown command); each test's first assertion carries a message naming the missing feature.
* The rest are text pins over the implement-story, test-story, review-pr and
  complete-story-lifecycle SKILL.md files, README.md and plugin.json (AC1-AC6, AC8-AC10), loose
  case-insensitive regexes on key phrases. Wording is free. Tests named *_guard pass before the
  feature exists on purpose.

No CLAUDE.md pin: AC10 is conditional ("CLAUDE.md ... if it needs a change") and the settled
decision is that CLAUDE.md needs no change here; test_story130.py's ClaudeMdTest and
test_story134.py's RepoDocTests pin its current phrases.

Hard constraints from the dev's pin analysis that these tests respect:
* step numbering is pinned by the existing tests — implement-story steps 4/6/8, test-story
  steps 3/4/6 and review-pr step 6 must not move, so the resume logic goes into EXISTING steps
  and no pin here requires a new numbered step (step-scoped pins only use numbers that stay put:
  implement-story step 6 for the kept dev-commit check, test-story step 5/6, review-pr 7/8).
* implement-story's SKILL.md must NOT contain "dptest.py" (test_story134 cross-skill rule): no
  pin here asks for it, and no needle requires a phrase test_story130 forbids there ("make
  check", "go test", "vitest", "your own quick checks", or `not\\b.{0,6}a reason to stop`). The
  resume wording is pinned in the "the diff alone decides" / "nothing stops" family instead.
* `$DP comments` is NOT pinned inside review-pr's SKILL.md: dprpreview.py has no comments
  command and it is out of scope. review-pr's step 7 edit is only about the story comment's
  first line being `Review findings` (with the PR URL), pinned in review-pr's own wording space.

Settled decisions the pins encode (from the story's Rules and the AC list):
* AC1/AC2 — resume is recognised as "the latest transition into design" (the latest
  state-history row with to_state=design) WITHOUT asking, and only when its from_state is
  `testing` or `pr_review`. Any other latest transition (from `review`, `implementation` or
  `ready_for_testing`) is not a resume: implement-story stops as today, even with a stale
  `scratch/storyID`. `scratch/storyID-design` existing next to `scratch/storyID` is ambiguous:
  stop and ask. The resume continues on `scratch/storyID` and does not rename the design branch.
* AC3 — remote-only `scratch/storyID` is switched to with
  `git switch -c scratch/storyID --track origin/scratch/storyID`; with both a local and a remote
  branch the local one is used, fast-forwarded when behind `origin`, and a diverged pair stops
  and asks.
* AC4 — on resume the dev's worktree and the HIDE commit start from the current tip of
  `scratch/storyID` (the dev sees the earlier implementation and continues from it). The removed
  files are the test files (`*_test.go`, `*.test.ts`, `*.test.tsx`, files under `web/src/test/`)
  in `git diff --name-only master...scratch/storyID`, only those that exist on the branch;
  implementation files are never hidden. The dev-commit check
  (`git diff --name-only HIDE scratch/storyID-dev` lists no test file) is kept. The latest
  `New tests` comment is read for the tester; when it is missing the diff alone decides and
  nothing stops. A test named in the comment but not on the branch is a warning.
* AC5 — the dev is given the findings of the latest return to design only: after `testing`, the
  last `## Test failures` section of the description; after `pr_review`, the latest story comment
  whose first line is `Review findings`, plus the review on the open PR (`gh pr view --comments`).
  If no findings can be found, implement-story stops and asks the user.
* AC6 — review-pr step 7 posts the story comment whose FIRST LINE is `Review findings` (with the
  PR URL); its step 8 names `/dprocess:implement-story` as the next step, which continues on
  `scratch/storyID` and is given the findings, and says the open PR stays open and test-story
  updates it. test-story step 5's report names `/dprocess:implement-story` as the next step.
  complete-story-lifecycle says implement-story resumes on `scratch/storyID`; the at-most-2-trips
  cap stays (continue after one or two, stop on the third).
* AC8/AC9 ordering — gh's authority resolves first: an open PR on the branch that the story does
  not link is linked ONCE and the open-PR path continues even if the story's linked PR is
  closed-not-merged; stop-and-ask is only when gh shows NO open PR on the branch and the linked
  PR is closed-not-merged. With an open PR: plain push (no force), `gh pr comment` with the
  testing result, same text as the story comment, no `gh pr create`, no PR-body edit, no second
  link. With no PR the first-time path (`gh pr create`, `link-pr`) is unchanged.
* AC7/AC10 — `dpstory.py comments ID [--heading TEXT]` with a docstring usage line; `version`
  >= 0.10.10 (the manifest is at 0.10.9); the four README rows match.
"""
import ast
import json
import os
import re
import socket
import unittest

from harness import ROOT, SKILLS, ServerCase, _api, make_epic, make_project, make_story

DPSTORY = os.path.join(SKILLS, "implement-story", "scripts", "dpstory.py")
IMPL_SKILL = os.path.join(SKILLS, "implement-story", "SKILL.md")
TEST_SKILL = os.path.join(SKILLS, "test-story", "SKILL.md")
REVIEW_SKILL = os.path.join(SKILLS, "review-pr", "SKILL.md")
LIFECYCLE_SKILL = os.path.join(SKILLS, "complete-story-lifecycle", "SKILL.md")
README = os.path.join(ROOT, "README.md")
PLUGIN_JSON = os.path.join(ROOT, "plugins", "dprocess", ".claude-plugin", "plugin.json")

HEADING = "New tests"
# The fixed messages #131 settled for the same command on dptest.py; dpstory.py mirrors them.
NO_HEADING = 'no comment with heading "New tests"'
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


def dead_url():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"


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


# -------------------------------------------------------------------------------------------
# AC7: the new `comments` command of dpstory.py, against the real test server.
# -------------------------------------------------------------------------------------------

class CommentsCommandTest(ServerCase):  # AC7
    """The five cases the story names, against the real test server.

    The subcommand does not exist yet, so today every call exits 2 with argparse's usage on
    stderr; each test's first assertion carries a message naming the missing feature. The
    semantics are #131's exactly (test_story131.py's CommentsCommandTest is the mirror).
    """

    def comments(self, *args):
        """Run `dpstory.py comments ...`; it must succeed (exit 0, no traceback). Returns stdout."""
        r = self.run_helper(DPSTORY, "comments", *args)
        self.assertEqual(r.returncode, 0,
                         f"story 133: `dpstory.py comments {' '.join(args)}` must exit 0, but the "
                         f"new `comments` command is missing or broken (exit {r.returncode}):\n"
                         f"{r.stderr}")
        self.assertNotIn("Traceback", r.stderr, f"story 133: no traceback allowed:\n{r.stderr}")
        return r.stdout

    def test_no_comments(self):
        sid = str(story_in()["id"])
        self.assertEqual(listed_comments(sid), [], "fixture: the story must have no comments")
        self.assertEqual(self.comments(sid).strip(), NO_COMMENTS,
                         f"story 133: a story without comments must print the fixed message "
                         f"{NO_COMMENTS!r}")
        self.assertEqual(self.comments(sid, "--heading", HEADING).strip(), NO_HEADING,
                         f"story 133: no comment has the heading either, so the fixed message is "
                         f"required: {NO_HEADING!r}")

    def test_comments_without_the_heading(self):
        sid = str(story_in()["id"])
        post_comment(sid, "hello, unrelated")
        post_comment(sid, "## Notes\nnothing about tests here")
        self.assertEqual(self.comments(sid, "--heading", HEADING).strip(), NO_HEADING,
                         f"story 133: none of the comments has the heading {HEADING!r}, so the "
                         f"fixed message is required: {NO_HEADING!r}")
        # The fixed message names the heading that was asked for.
        self.assertEqual(self.comments(sid, "--heading", "Review findings").strip(),
                         'no comment with heading "Review findings"',
                         "story 133: the fixed message names the heading it looked for")

    def test_one_match(self):
        sid = str(story_in()["id"])
        post_comment(sid, "hello, unrelated")
        body = f"# {HEADING}\n\nCommands:\n- go test ./... -run TestFoo"
        post_comment(sid, body)
        self.assertEqual(self.comments(sid, "--heading", HEADING).rstrip("\n"), body,
                         "story 133: the one matching comment's body must be printed verbatim, "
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
                         "story 133: with several matching comments the latest one is printed, "
                         "verbatim (the latest is authoritative)")
        self.assertNotIn(older, out,
                         "story 133: the older matching comment must not be printed")

    def test_unknown_story(self):
        for args in (("999999999",), ("999999999", "--heading", HEADING)):
            with self.subTest(args=args):
                r = self.run_helper(DPSTORY, "comments", *args)
                self.assertEqual(r.returncode, 1,
                                 f"story 133: an unknown story must give the server's message "
                                 f"(exit 1), not argparse's usage (exit {r.returncode}):\n"
                                 f"{r.stdout}{r.stderr}")
                self.assertRegex(r.stderr, r"^DProcess answered 404: .+",
                                 "story 133: the server's 404 message goes to stderr")
                self.assertEqual(r.stdout, "",
                                 "story 133: nothing on stdout for an unknown story")
                self.assertNotIn("Traceback", r.stderr,
                                 f"story 133: no traceback:\n{r.stderr}")

    def test_lists_all_comments_oldest_first(self):
        # `comments ID` without --heading lists every comment oldest first, each under its own
        # `#ID author (created_at):` header; the bodies stay recognisable.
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
                             f"story 133: comment #{c['id']} needs the header "
                             f"`#{c['id']} {c['author']} ({c['created_at']}):`")
            m = re.search(rf"(?m)^#{c['id']} {re.escape(c['author'])} \(", out)
            positions.append(m.start())
            self.assertIn(c["body"], out,
                          f"story 133: the body of comment #{c['id']} must be in the output")
        self.assertEqual(positions, sorted(positions),
                         "story 133: the comments must be listed oldest first")

    def test_unreachable_server(self):
        # The description settles the plumbing: an unreachable server stops with the helper's
        # usual message (the same `call()` plumbing as every other command), not a new one.
        url = dead_url()
        r = self.run_helper(DPSTORY, "comments", "1", url=url)
        self.assertEqual(r.returncode, 1,
                         f"story 133: an unreachable server must stop with exit 1 (the usual "
                         f"message) once `comments` exists, got {r.returncode} — today argparse "
                         f"rejects the unknown subcommand:\n{r.stdout}{r.stderr}")
        self.assertTrue(r.stderr.startswith(f"Cannot reach the DProcess server at {url}"),
                        f"story 133: the usual message must go to stderr:\n{r.stderr}")
        self.assertNotIn("Traceback", r.stderr, f"story 133: no traceback:\n{r.stderr}")

    def test_show_still_works_guard(self):  # AC7: adding the subcommand must not break the old ones
        # test_story136.py pins `show` byte for byte; this is the smoke test in this file. It
        # passes before the feature exists on purpose.
        sid = str(story_in()["id"])
        r = self.run_helper(DPSTORY, "show", sid)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("\nPreflight:\n", r.stdout)
        self.assertIn("\nResult: ", r.stdout)


class HelperBlockTest(unittest.TestCase):  # AC7 + test_story137 consistency
    def setUp(self):
        self.block = helper_block(read(IMPL_SKILL))

    def test_helper_block_lists_the_comments_command(self):
        self.assertRegex(self.block, r"(?m)^\$DP comments\b",
                         "story 133: the helper block must list the new `comments` command "
                         "(`$DP comments ID ...`)")

    def test_helper_block_shows_the_heading_option(self):
        # test_story137.py checks that every option shown in the helper block is a real argparse
        # option of the subcommand, so the implementation needs `--heading` as a real option.
        self.assertIn("--heading", self.block,
                      'story 133: the helper block must show the heading option, e.g. '
                      '`$DP comments ID --heading "New tests"`')

    def test_helper_block_keeps_the_existing_commands_guard(self):
        # Passes before the feature exists on purpose: adding the `comments` line must not drop
        # the commands already there (test_story137 re-checks them all against argparse).
        for cmd in ("find", "show", "move", "comment", "history"):
            self.assertRegex(self.block, rf"(?m)^\$DP {cmd}\b",
                             f"story 133 guard: the helper block must keep the existing "
                             f"`$DP {cmd}` line")


class DocstringTest(unittest.TestCase):  # AC7: scope
    def test_usage_docstring_lists_the_comments_command(self):
        # The pin is on a usage line in the docstring's `dpstory.py <cmd> ...` form, as in
        # test_story131.py's DocstringTest. The settled usage line is
        # `dpstory.py comments ID [--heading "H"]`.
        doc = ast.get_docstring(ast.parse(read(DPSTORY))) or ""
        self.assertRegex(doc, r"(?m)^\s*dpstory\.py comments\b",
                         "story 133: the new `comments` command belongs in dpstory.py's usage "
                         "docstring too (a `dpstory.py comments ID [--heading \"H\"]` line)")


# -------------------------------------------------------------------------------------------
# AC1/AC2: recognising the resume case, and stopping when it is not one.
# -------------------------------------------------------------------------------------------

class ResumeRecognitionTest(unittest.TestCase):
    def setUp(self):
        self.text = read(IMPL_SKILL)

    def test_recognised_as_the_latest_transition_into_design(self):
        # AC1: the rule is the latest state-history row with to_state=design, stated as "the
        # latest transition into design"; it is a resume only when from_state is testing or
        # pr_review (so pr_review must be named as a resume source).
        self.assertTrue(has(r"(?:latest|most recent)[^.]{0,100}(?:transition|move|entry|row|history)"
                            r"[^.]{0,60}(?:into|to)\b[^.]{0,20}design", self.text),
                        f"story 133: the resume rule must be stated as the latest transition into "
                        f"design:\n{self.text}")
        self.assertTrue(has(r"\bpr_review\b", self.text),
                        "story 133: `pr_review` must be named as a state the story can come back "
                        "from (a resume source)")

    def test_recognised_without_asking(self):
        self.assertTrue(has(r"without asking|recogni[sz]ed without|recogni[sz]es without"
                            r"|no need to ask|asks nothing|without .{0,15}asking", self.text),
                        "story 133: the resume must be recognised without asking the user")

    def test_continues_on_scratch_storyID_and_does_not_rename(self):
        # AC1: it then continues on scratch/storyID and does not rename the design branch.
        self.assertTrue(has(r"(?:continues?|works?|picks? up|resumes?)\b[^.]{0,40}(?:on|from)\b"
                            r"[^.]{0,30}scratch/storyID(?![\w-])"
                            r"|scratch/storyID(?![\w-])[^.]{0,60}(?:continues?|resumes?)", self.text),
                        "story 133: on resume the story continues on `scratch/storyID`")
        self.assertTrue(has(r"(?:does ?n[o']t|never|nothing|not|no)\b[^.]{0,60}renam", self.text),
                        "story 133: on resume the design branch is not renamed")

    def test_not_a_resume_stops_as_today(self):
        # AC2: only testing/pr_review are resumes. From review/implementation/ready_for_testing
        # it is not a resume and implement-story stops as today, even with a stale scratch/storyID.
        self.assertTrue(has(r"\bresum", self.text),
                        "story 133: the skill must introduce the resume case it is about")
        self.assertTrue(has(r"resum[^.]{0,120}stop|stop[^.]{0,120}resum|not\b[^.]{0,30}resum",
                            self.text),
                        "story 133: a non-resume (or the absence of findings) must still stop")

    def test_design_branch_next_to_scratch_storyID_stops_and_asks(self):
        # AC2: scratch/storyID-design existing next to scratch/storyID is ambiguous — stop and
        # ask, do not resume. Today's step 2 only says "If scratch/storyID already exists, stop
        # and ask"; the NEW case is the -design branch present ALONGSIDE the plain one.
        s2 = step(self.text, 2)
        self.assertTrue(has(r"scratch/storyID-design[^.]{0,120}(?:also|next to|alongside|as well)"
                            r"|(?:also|next to|alongside|as well)[^.]{0,120}scratch/storyID-design",
                            s2),
                        f"story 133: step 2 must say what happens when `scratch/storyID-design` "
                        f"also exists next to `scratch/storyID` (ambiguous):\n{s2}")
        self.assertTrue(has(r"stop\b[^.]{0,30}ask|ask the user|stop and ask", s2), s2)


# -------------------------------------------------------------------------------------------
# AC3: branch handling on resume.
# -------------------------------------------------------------------------------------------

class BranchHandlingTest(unittest.TestCase):
    def setUp(self):
        self.s2 = step(read(IMPL_SKILL), 2)

    def test_remote_only_tracks_origin(self):
        # The plain branch (not the -design one) is tracked from origin when only the remote has
        # it. Today's step 2 only shows the -design track command.
        self.assertTrue(has(r"--track origin/scratch/storyID(?![\w-])", self.s2),
                        f"story 133: a remote-only `scratch/storyID` must be switched to with "
                        f"`git switch -c scratch/storyID --track origin/scratch/storyID`:\n{self.s2}")

    def test_local_is_used_and_fast_forwarded_when_behind(self):
        self.assertTrue(has(r"fast-?forward|\bff\b|\bbehind\b|\bahead\b", self.s2),
                        f"story 133: with both a local and a remote branch the local one is used "
                        f"and fast-forwarded when it is behind origin:\n{self.s2}")

    def test_diverged_stops_and_asks(self):
        self.assertTrue(has(r"diverge|diverged|divergence", self.s2),
                        f"story 133: a diverged local/remote pair stops and asks:\n{self.s2}")
        self.assertTrue(has(r"stop\b[^.]{0,30}ask|ask the user|stop and ask", self.s2), self.s2)


# -------------------------------------------------------------------------------------------
# AC4: hiding the tests on resume.
# -------------------------------------------------------------------------------------------

class HideTestsTest(unittest.TestCase):
    def setUp(self):
        self.text = read(IMPL_SKILL)

    def test_hide_starts_from_the_tip_of_scratch_storyID(self):
        # The worktree and the HIDE commit start from the current tip of scratch/storyID, so the
        # dev sees the earlier implementation (and any test-story fix commits) and continues.
        self.assertTrue(has(r"(?:current )?\btip\b[^.]{0,60}scratch/storyID(?![\w-])"
                            r"|scratch/storyID(?![\w-])[^.]{0,60}\btip\b"
                            r"|earlier implementation|previous implementation"
                            r"|continues? from it|the implementation that is already there",
                            self.text),
                        "story 133: on resume the HIDE commit starts from the current tip of "
                        "`scratch/storyID` (the dev sees the earlier implementation)")

    def test_test_file_patterns_from_the_branch_diff(self):
        # The removed files are the test files in `git diff --name-only master...scratch/storyID`
        # matching the four patterns. Today's step 2 only has `master...HEAD` and no patterns.
        self.assertTrue(has(r"\*_test\.go", self.text),
                        "story 133: the test-file list must include `*_test.go`")
        self.assertTrue(has(r"\*\.test\.tsx?\b", self.text),
                        "story 133: the test-file list must include `*.test.ts` / `*.test.tsx`")
        self.assertTrue(has(r"web/src/test/", self.text),
                        "story 133: the test-file list must include files under `web/src/test/`")
        self.assertTrue(has(r"master\.\.\.scratch/storyID(?![\w-])", self.text),
                        "story 133: the diff that defines the test files must be "
                        "`git diff --name-only master...scratch/storyID`")

    def test_only_existing_test_files_removed_and_impl_never_hidden(self):
        self.assertTrue(has(r"(?:only )?(?:those|the files)[^.]{0,60}(?:that )?(?:exist|present)"
                            r"|exist(?:ing)?[^.]{0,60}(?:removed|hidden|take)"
                            r"|skip(?:s|ped|ping)?[^.]{0,60}(?:deleted|missing|absent)"
                            r"|deleted[^.]{0,60}(?:skip|ignore|tolerat|fine)", self.text),
                        "story 133: only the test files that EXIST on the branch are removed "
                        "(test files deleted on the branch are tolerated)")
        self.assertTrue(has(r"(?:implementation|source|code) files?[^.]{0,60}(?:never|not)\b"
                            r"[^.]{0,30}hidden|never[^.]{0,40}hidden[^.]{0,60}implementation"
                            r"|only test files[^.]{0,40}(?:are |get )?(?:removed|hidden)", self.text),
                        "story 133: implementation files are never hidden")

    def test_new_tests_comment_read_for_the_tester(self):
        self.assertTrue(has(r"New tests", self.text),
                        "story 133: the latest `New tests` comment must be read for the tester")
        self.assertTrue(has(r"\$DP comments\b|comments command|`comments`", self.text),
                        "story 133: the `New tests` comment is read with the new `comments` "
                        "command")

    def test_missing_comment_the_diff_alone_decides(self):
        # AC4: when the `New tests` comment is missing, the diff alone decides and NOTHING STOPS.
        # (Pinned in the "diff alone / nothing stops" family on purpose: test_story130 forbids
        # `not\b.{0,6}a reason to stop` in this file.)
        self.assertTrue(has(r"diff alone|the diff decides|decides? from the diff"
                            r"|diff[^.]{0,40}decides?", self.text),
                        "story 133: with no `New tests` comment the diff alone decides")
        self.assertTrue(has(r"nothing stops?|no ?thing stops? the work|does ?n[o']t stop\b"
                            r"|carry on|goes on anyway|nothing stops? the work", self.text),
                        "story 133: a missing `New tests` comment must not stop the work")

    def test_test_named_but_not_on_branch_warns(self):
        self.assertTrue(has(r"(?:named|listed|mentioned)[^.]{0,80}(?:not on|missing from|absent "
                            r"from|gone from)[^.]{0,40}branch"
                            r"|(?:not on|missing from|absent from)[^.]{0,40}branch[^.]{0,60}warn"
                            r"|warn[^.]{0,80}(?:not on|missing|absent)[^.]{0,40}branch", self.text),
                        "story 133: a test named in the comment but not on the branch is a warning")

    def test_dev_commit_check_kept_guard(self):  # AC4: the check is kept
        # test_story130 pins step 6's existence; this guard keeps its dev-commit check. Passes
        # before the feature exists on purpose.
        s6 = step(self.text, 6)
        self.assertIn("git diff --name-only HIDE scratch/storyID-dev", s6,
                      "story 133 guard: step 6 must keep the dev-commit check "
                      "`git diff --name-only HIDE scratch/storyID-dev` lists no test file")


# -------------------------------------------------------------------------------------------
# AC5: the findings the dev is given.
# -------------------------------------------------------------------------------------------

class FindingsTest(unittest.TestCase):
    def setUp(self):
        self.text = read(IMPL_SKILL)

    def test_after_testing_the_last_test_failures_section(self):
        self.assertTrue(has(r"Test failures", self.text),
                        "story 133: after `testing` the findings are the last `## Test failures` "
                        "section of the description")

    def test_after_pr_review_the_latest_review_findings_comment(self):
        self.assertTrue(has(r"Review findings", self.text),
                        "story 133: after `pr_review` the findings are the latest story comment "
                        "whose first line is `Review findings`")
        self.assertTrue(has(r"(?:latest|most recent|last)\b[^.]{0,80}findings"
                            r"|findings[^.]{0,80}(?:latest|most recent|last)"
                            r"|only the (?:latest|most recent|last)", self.text),
                        "story 133: only the findings of the LATEST return to design are given")

    def test_no_findings_stop_and_ask(self):
        self.assertTrue(has(r"(?:no|none|cannot|can ?not|fails? to|finds? no)\b[^.]{0,60}findings"
                            r"[^.]{0,80}(?:stop|ask)"
                            r"|(?:stop and ask|ask the user|ask you)\b[^.]{0,80}findings"
                            r"|findings[^.]{0,80}(?:stop and ask|ask the user|ask you)", self.text),
                        "story 133: if no findings can be found, implement-story stops and asks "
                        "the user; it does not continue without them")

    def test_reads_the_review_on_the_open_pr(self):
        self.assertTrue(has(r"gh pr view[^.]{0,40}--comments|--comments[^.]{0,40}gh pr view",
                            self.text),
                        "story 133: after `pr_review` the review on the open PR is read too "
                        "(`gh pr view --comments`)")


# -------------------------------------------------------------------------------------------
# AC6: review-pr's step 7 and step 8.
# -------------------------------------------------------------------------------------------

class ReviewPrStepSevenTest(unittest.TestCase):
    def setUp(self):
        self.s7 = step(read(REVIEW_SKILL), 7)

    def test_step7_comment_first_line_is_review_findings(self):
        # The story comment review-pr posts on the story in step 7 must have `Review findings` as
        # its FIRST LINE (the same text it posts on the PR). No `$DP comments` is pinned here:
        # dprpreview.py has no comments command and it is out of scope.
        self.assertTrue(has(r"Review findings", self.s7),
                        f"story 133: step 7's story comment must carry the heading "
                        f"`Review findings`:\n{self.s7}")
        self.assertTrue(has(r"first line|first line is|whose first line|starts? (?:with|off)"
                            r"|begins? with|top line", self.s7),
                        f"story 133: `Review findings` must be the comment's FIRST line:\n{self.s7}")

    def test_step7_comment_keeps_the_pr_url_guard(self):
        # Today's step 7 already says "(include the PR URL)". Passes before the feature exists on
        # purpose: the rewrite must keep the PR URL in the story comment.
        self.assertTrue(has(r"PR URL|pull request URL|<url>", self.s7),
                        f"story 133 guard: step 7's story comment must still include the PR URL:\n"
                        f"{self.s7}")


class ReviewPrStepEightTest(unittest.TestCase):
    def setUp(self):
        self.s8 = step(read(REVIEW_SKILL), 8)

    def test_step8_names_implement_story_as_next_step_guard(self):
        # Today's step 8 already names /dprocess:implement-story. Passes before the feature
        # exists on purpose: the rewrite must keep naming it as the next step.
        self.assertTrue(has(r"/dprocess:implement-story", self.s8),
                        f"story 133 guard: step 8 must keep naming `/dprocess:implement-story` "
                        f"as the next step:\n{self.s8}")

    def test_step8_continues_on_scratch_storyID_with_findings(self):
        # AC6: step 8's next-step sentence says implement-story continues on scratch/storyID and
        # is given the findings (it no longer says something implement-story cannot do).
        self.assertTrue(has(r"scratch/storyID(?![\w-])", self.s8),
                        f"story 133: step 8 must say implement-story continues on "
                        f"`scratch/storyID`:\n{self.s8}")
        self.assertTrue(has(r"findings", self.s8),
                        f"story 133: step 8 must say implement-story is given the findings:\n"
                        f"{self.s8}")

    def test_step8_open_pr_stays_open_and_test_story_updates_it(self):
        self.assertTrue(has(r"(?:PR|pull request)[^.]{0,80}(?:stays?|remains?|left)[^.]{0,30}open"
                            r"|open\b[^.]{0,30}(?:PR|pull request)[^.]{0,60}(?:stay|remain)"
                            r"|test-?story[^.]{0,80}updat|updat[^.]{0,40}\bPR\b|\bPR\b[^.]{0,60}updat",
                            self.s8),
                        f"story 133: step 8 must say the open PR stays open and test-story "
                        f"updates it:\n{self.s8}")


# -------------------------------------------------------------------------------------------
# AC6: test-story step 5 names the next step.
# -------------------------------------------------------------------------------------------

class TestStoryNextStepTest(unittest.TestCase):
    def test_step5_names_implement_story_as_next_step(self):
        # AC6: test-story step 5's report (today it just says "**End.**") names
        # /dprocess:implement-story as the next step. The PR-update sentence belongs to
        # review-pr's step 8, so step 5 need not carry it.
        s5 = step(read(TEST_SKILL), 5)
        self.assertTrue(has(r"/dprocess:implement-story", s5),
                        f"story 133: test-story step 5 must name `/dprocess:implement-story` as "
                        f"the next step:\n{s5}")
        self.assertTrue(has(r"next step|next\b.{0,30}(?:skill|stage)|continue|resum", s5),
                        f"story 133: step 5 must present it as the next step:\n{s5}")


# -------------------------------------------------------------------------------------------
# AC8/AC9: test-story and the existing pull request.
# -------------------------------------------------------------------------------------------

class TestStoryExistingPrTest(unittest.TestCase):
    def setUp(self):
        self.text = read(TEST_SKILL)
        self.s6 = step(self.text, 6)

    def test_gh_is_the_authority(self):
        # Settled order: gh's authority resolves first; gh wins when it disagrees with the story.
        self.assertTrue(has(r"\bgh\b[^.]{0,60}\b(?:wins?|authority)\b"
                            r"|\b(?:wins?|authority)\b[^.]{0,60}\bgh\b", self.text),
                        "story 133: `gh` must be the authority on whether the PR is open (gh wins "
                        "when it disagrees with the story)")

    def test_unlinked_open_pr_is_linked_once(self):
        # An open PR on the branch that the story does not link is linked ONCE.
        self.assertTrue(has(r"link(?:ed|s)?\b[^.]{0,60}\bonce\b|\bonce\b[^.]{0,60}\blink"
                            r"|second\b[^.]{0,40}\blink|link[^.]{0,40}\bsecond\b", self.text),
                        "story 133: an open PR on the branch the story does not link is linked "
                        "once (never twice)")

    def test_plain_push_no_force(self):
        self.assertTrue(has(r"plain push|no force|without.{0,20}forc|do(?:es)? ?n[o']t force"
                            r"|\bforce\b[^.]{0,40}(?:no|not|never)", self.s6),
                        f"story 133: with an open PR the push is plain (no force):\n{self.s6}")

    def test_gh_pr_comment_with_the_testing_result(self):
        self.assertTrue(has(r"gh pr comment", self.s6),
                        f"story 133: the testing result is posted on the PR with `gh pr comment`:"
                        f"\n{self.s6}")

    def test_same_text_as_the_story_comment(self):
        self.assertTrue(has(r"same text|same .{0,40}text|as the story comment|identical", self.s6),
                        f"story 133: the PR comment uses the same text as the story comment:\n"
                        f"{self.s6}")

    def test_no_gh_pr_create_on_the_open_pr_path(self):
        self.assertTrue(has(r"(?:no|not|never|do(?:es)? ?n[o']t)\b[^.]{0,60}gh pr create"
                            r"|gh pr create[^.]{0,60}(?:only|when|if)[^.]{0,60}(?:no|none|not"
                            r"|first[- ]time|without)", self.s6),
                        f"story 133: `gh pr create` is not run on the open-PR path:\n{self.s6}")

    def test_no_pr_body_edit(self):
        self.assertTrue(has(r"\bedit(?:s|ed|ing)?\b[^.]{0,60}(?:\bPR\b|pull request|\bbody\b)"
                            r"|(?:\bPR\b|pull request)[^.]{0,40}\bedit(?:s|ed|ing)?\b", self.s6),
                        f"story 133: the PR body is not edited on the open-PR path:\n{self.s6}")

    def test_closed_not_merged_stops_and_asks(self):
        # AC9: the story's PR for the branch closed but not merged -> stop and ask.
        self.assertTrue(has(r"closed[^.]{0,80}(?:not|never)[^.]{0,40}merged"
                            r"|not merged|closed\b[^.]{0,40}\bmerged\b", self.text),
                        "story 133: a PR that is closed but not merged must be handled")
        self.assertTrue(has(r"stop\b[^.]{0,30}ask|ask the user|stop and ask|stops? and asks?",
                            self.text),
                        "story 133: a closed-not-merged PR stops and asks the user")

    def test_no_new_pr_when_the_linked_pr_is_closed_not_merged(self):
        self.assertTrue(has(r"(?:not|never|do(?:es)? ?n[o']t)\b[^.]{0,80}(?:open|create)\b"
                            r"[^.]{0,40}(?:new\b[^.]{0,20})?(?:PR|pull request)"
                            r"|(?:no|not)\b[^.]{0,20}new\b[^.]{0,20}\b(?:PR|pull request)",
                            self.text),
                        "story 133: test-story does not open a new PR on its own")

    def test_first_time_path_unchanged_guard(self):  # AC9: the first-time path is unchanged
        # With no PR at all, `gh pr create` + `link-pr` stay. Passes before the feature exists on
        # purpose. (test_story131 also keeps step 6's `gh pr create` wording.)
        self.assertTrue(has(r"gh pr create", self.s6),
                        f"story 133 guard: step 6 must keep `gh pr create` for the first-time "
                        f"path:\n{self.s6}")
        self.assertTrue(has(r"link-pr", self.text),
                        "story 133 guard: the first-time path must keep `link-pr`")


# -------------------------------------------------------------------------------------------
# AC6: complete-story-lifecycle.
# -------------------------------------------------------------------------------------------

class LifecycleTest(unittest.TestCase):
    def setUp(self):
        self.text = read(LIFECYCLE_SKILL)

    def test_implement_story_resumes_on_scratch_storyID(self):
        self.assertTrue(has(r"(?:implement-?story|/dprocess:implement-story)[^.]{0,160}"
                            r"scratch/storyID(?![\w-])"
                            r"|scratch/storyID(?![\w-])[^.]{0,160}implement", self.text),
                        "story 133: complete-story-lifecycle must say implement-story resumes on "
                        "`scratch/storyID`")

    def test_trips_cap_unchanged_guard(self):  # AC6: the cap stays
        # Today: at most 2 trips back, continue after one, stop on the third. Passes before the
        # feature exists on purpose.
        self.assertTrue(has(r"at most 2 trips back|2 trips back", self.text),
                        "story 133 guard: the at-most-2-trips-back cap must stay")
        self.assertTrue(has(r"another pass|continue[s]? from the new state", self.text),
                        "story 133 guard: after one or two trips the run must continue")
        self.assertTrue(has(r"third\s+(?:time|trip)\b[^.]{0,40}stop"
                            r"|stop\b[^.]{0,40}third\s+(?:time|trip)", self.text),
                        "story 133 guard: the third trip back must stop")


# -------------------------------------------------------------------------------------------
# AC10: README rows and the plugin version.
# -------------------------------------------------------------------------------------------

class ReadmeTest(unittest.TestCase):
    def setUp(self):
        self.readme = read(README)

    def row(self, skill):
        rows = [l for l in self.readme.splitlines() if l.startswith(f"| `/dprocess:{skill}`")]
        self.assertEqual(len(rows), 1, f"expected one {skill} row in README.md")
        return rows[0]

    def test_readme_row_implement_story_says_resume(self):
        self.assertTrue(has(r"resum|sent[- ]back|comes? back|back to design|continues? on|picks? up",
                            self.row("implement-story")),
                        "story 133: the README implement-story row must match the new behaviour: "
                        "a story sent back to design resumes on `scratch/storyID`")

    def test_readme_row_test_story_says_existing_pr(self):
        self.assertTrue(has(r"existing|already|open\b[^.]{0,20}\bPR\b|\bPR\b[^.]{0,30}updat"
                            r"|updat[^.]{0,30}\bPR\b|gh pr comment"
                            r"|push[^.]{0,40}(?:instead|rather than|no new)",
                            self.row("test-story")),
                        "story 133: the README test-story row must match the new behaviour: an "
                        "existing open PR is pushed to and commented on, not re-created")

    def test_readme_row_review_pr_says_review_findings_next_step(self):
        self.assertTrue(has(r"Review findings|\bnext step\b|implement-?story|continues? on",
                            self.row("review-pr")),
                        "story 133: the README review-pr row must match the new behaviour: the "
                        "story comment carries `Review findings` and the next step is "
                        "implement-story continuing on the branch")

    def test_readme_row_lifecycle_says_resume(self):
        self.assertTrue(has(r"resum|continues? on\b|scratch|picks? up",
                            self.row("complete-story-lifecycle")),
                        "story 133: the README complete-story-lifecycle row must say "
                        "implement-story resumes on `scratch/storyID`")


class VersionTest(unittest.TestCase):  # AC10
    def test_version_at_least_0_10_10(self):
        # The manifest is at 0.10.9 (story 132 landed); this story makes ONE bump on top of
        # whatever is current when it lands, so the test uses >= — the same reason
        # test_story129's, test_story130's, test_story131's and test_story132's version tests do.
        v = tuple(int(x) for x in json.loads(read(PLUGIN_JSON))["version"].split("."))
        self.assertGreaterEqual(v, (0, 10, 10),
                                "story 133: raise `version` in plugins/dprocess/.claude-plugin/"
                                "plugin.json to at least 0.10.10")


class FrontMatterGuardTest(unittest.TestCase):
    def test_implement_story_description_stays_one_line_guard(self):
        # The dev updates the implement-story description for consistency (wording is free — no
        # strict pin); the one-line form is all that is pinned, as in test_story132.py. Passes
        # before the feature exists on purpose.
        desc = [l for l in front_matter(read(IMPL_SKILL)).splitlines() if l.startswith("description:")]
        self.assertEqual(len(desc), 1, "the front-matter description must stay on one line")


if __name__ == "__main__":
    unittest.main()