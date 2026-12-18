"""Story 132: review-pr checks the finish gate before merging, and says that no tests run.

Two halves, in the style of the existing plugin tests:

* CanFinishCommandTest runs the new `can-finish` command of dprpreview.py against the real test
  server — the six cases the story names (can finish, unfinished dependency, cancelled
  dependency, epic not ready, story not in pr_review, several unmet conditions at once) plus the
  unreachable-server behaviour the description settles. Test data is made through the REST API
  with the harness factories (and harness._api for what they lack), never through the helper
  under test. The subcommand does not exist yet, so today every call exits 2 (argparse rejects
  the unknown command); run_can_finish turns that into an assertion about the missing feature.
* The rest are text pins over review-pr's SKILL.md, README.md and plugin.json (AC4-AC9), loose
  case-insensitive regexes on key phrases, in the style of test_story129/130/131.py. Wording is
  free. Tests named *_guard pass before the feature exists on purpose.

No CLAUDE.md pin: CLAUDE.md carries no review-pr behaviour text ("stays in step" needs no change
there; test_story130.py and test_story134.py pin its current phrases). The front-matter
description is not pinned strictly — the dev updates it for consistency; only "stays one line"
is pinned, as a guard.

Fixture caveats (the server's rules, verified in internal/service/stories.go and
internal/store/dependencies.go):
* "epic not ready" cannot be isolated on a pr_review story: reaching pr_review requires the
  epic ready, and epics never leave `ready` through the API. The epic condition is therefore
  tested on a story that is also not in pr_review (a draft story in a draft epic -> BLOCK lines
  for the state AND the epic), and folded into the several-unmet-conditions case.
* Dependencies only gate the `finished` transition, so a story in pr_review CAN have an
  unfinished dependency: the dependency is created before the story moves along the path. For
  the cancelled case the dependency story is cancelled AFTER the story reached pr_review —
  cancelling does not cascade to dependents and does not remove the edge (only DeleteStory
  removes edges, and it is refused while other stories depend on the story).
* A dependency is added with PUT /stories/{id}/dependencies/{depId} (internal/api/
  dependencies.go); the depending story must not be finished or cancelled, the story it points
  at may be in any state.
"""
import ast
import json
import os
import re
import socket
import unittest

from harness import ROOT, SKILLS, ServerCase, _api, _move, _STORY_PATH, make_epic, make_project, make_story

SKILL = os.path.join(SKILLS, "review-pr", "SKILL.md")
DPRPREVIEW = os.path.join(SKILLS, "review-pr", "scripts", "dprpreview.py")
README = os.path.join(ROOT, "README.md")
PLUGIN_JSON = os.path.join(ROOT, "plugins", "dprocess", ".claude-plugin", "plugin.json")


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


def story_in(state="draft", epic_state="ready", **fields):
    """A fresh project/epic/story; returns (story, epic) as the API last gave them."""
    epic = make_epic(make_project()["id"], state=epic_state)
    return make_story(epic["id"], state=state, **fields), epic


def depend(story, dep):
    """Record that `story` depends on `dep`, through the REST API (never the helper under test)."""
    _api("PUT", f"/stories/{story['id']}/dependencies/{dep['id']}")


def story_ref(item):
    """The `#id name [state]` reference the story says can-finish lists a dependency with."""
    return f"#{item['id']} {item['name']} [{item['state']}]"


def verdict_lines(out):
    """-> (ok, block, result): the OK and BLOCK lines (marker + text) and the Result line."""
    ok, block, result = [], [], None
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("OK"):
            ok.append(s)
        elif s.startswith("BLOCK"):
            block.append(s)
        elif s.startswith("Result:"):
            result = s
    return ok, block, result


class CanFinishCommandTest(ServerCase):  # AC1, AC2, AC3
    """The six cases the story names, against the real test server.

    The subcommand does not exist yet, so today every call exits 2 with argparse's usage on
    stderr; run_can_finish turns that into an assertion about the missing feature.
    """

    def run_can_finish(self, sid, **kw):
        """Run `dprpreview.py can-finish SID`; argparse's rejection is the missing feature."""
        r = self.run_helper(DPRPREVIEW, "can-finish", sid, **kw)
        self.assertNotEqual(r.returncode, 2,
                            f"story 132: `dprpreview.py can-finish {sid}` was rejected by argparse "
                            f"(exit 2) — the new `can-finish` command does not exist yet:\n{r.stderr}")
        self.assertNotIn("Traceback", r.stderr, f"story 132: no traceback allowed:\n{r.stderr}")
        return r

    def assert_can_finish(self, sid, can):
        """Run can-finish; assert the exit code (0 when it can finish, 1 when it cannot) and
        the shape (Result line; OK lines and no BLOCK line when it can finish). Returns the
        run and the parsed (ok, block, result)."""
        r = self.run_can_finish(sid)
        self.assertEqual(r.returncode, 0 if can else 1,
                         f"story 132: can-finish must exit {0 if can else 1} when the story "
                         f"{'can' if can else 'cannot'} finish, got {r.returncode}:\n"
                         f"{r.stdout}{r.stderr}")
        ok, block, result = verdict_lines(r.stdout)
        self.assertIsNotNone(result, f"story 132: can-finish must print a `Result:` line:\n{r.stdout}")
        if can:
            self.assertTrue(ok, f"story 132: a story that can finish must print OK line(s):\n{r.stdout}")
            self.assertEqual(block, [],
                             f"story 132: no BLOCK line without an unmet condition:\n{r.stdout}")
        else:
            self.assertTrue(block, f"story 132: a blocked story must print BLOCK line(s):\n{r.stdout}")
        return r, ok, block, result

    def ok(self, *args, **kw):
        r = self.run_helper(DPRPREVIEW, *args, **kw)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_can_finish_no_dependencies(self):  # AC1
        story, _ = story_in("pr_review")
        self.assert_can_finish(str(story["id"]), can=True)

    def test_can_finish_all_dependencies_finished(self):  # AC1
        # A dependency only gates the `finished` transition, so the dependency story can be
        # finished before the link is added (the depending story must not be finished).
        epic = make_epic(make_project()["id"], state="ready")
        dep = make_story(epic["id"], state="finished")
        story = make_story(epic["id"], state="pr_review")
        depend(story, dep)
        self.assert_can_finish(str(story["id"]), can=True)

    def test_unfinished_dependency(self):  # AC2
        epic = make_epic(make_project()["id"], state="ready")
        dep = make_story(epic["id"], state="draft")
        story = make_story(epic["id"], state="pr_review")
        depend(story, dep)
        r, ok_, block, result = self.assert_can_finish(str(story["id"]), can=False)
        ref = story_ref(dep)  # `#id name [state]`, settled by the story
        self.assertTrue(any(ref in b for b in block),
                        f"story 132: the unfinished dependency must be listed as `{ref}` "
                        f"on a BLOCK line, got {block}")
        self.assertEqual(len(block), 1,
                         f"story 132: one unmet condition means one BLOCK line (the state and "
                         f"the epic are OK), got {block}")

    def test_cancelled_dependency(self):  # AC2
        epic = make_epic(make_project()["id"], state="ready")
        dep = make_story(epic["id"], state="draft")
        story = make_story(epic["id"], state="pr_review")
        depend(story, dep)
        # A cancelled dependency blocks too (the user must remove the dependency first). The
        # dependency is cancelled AFTER the story reached pr_review: cancelling does not
        # cascade to dependents and does not remove the edge.
        dep = _move("story", dep, "cancelled", _STORY_PATH)
        r, ok_, block, result = self.assert_can_finish(str(story["id"]), can=False)
        ref = story_ref(dep)  # now `#id name [cancelled]`
        self.assertTrue(any(ref in b for b in block),
                        f"story 132: the cancelled dependency must be listed as `{ref}` "
                        f"on a BLOCK line, got {block}")

    def test_story_not_in_pr_review(self):  # AC2
        story, _ = story_in("draft")  # the epic is ready: only the state condition is unmet
        r, ok_, block, result = self.assert_can_finish(str(story["id"]), can=False)
        self.assertEqual(len(block), 1,
                         f"story 132: only the state condition is unmet, so exactly one BLOCK "
                         f"line, got {block}")
        self.assertTrue(re.search(r"\bdraft\b|\bpr_review\b", block[0]),
                        f"story 132: the BLOCK line must say why (the story's state), got {block}")

    def test_epic_not_ready(self):  # AC2
        # Cannot be isolated on a pr_review story (reaching pr_review requires the epic ready,
        # and epics never leave `ready` through the API), so the story is also not in
        # pr_review: a draft story in a draft epic -> BLOCK lines for the state AND the epic.
        story, epic = story_in("draft", epic_state="draft")
        r, ok_, block, result = self.assert_can_finish(str(story["id"]), can=False)
        self.assertEqual(len(block), 2,
                         f"story 132: the state and the epic are both unmet, so two BLOCK "
                         f"lines (one per condition), got {block}")
        self.assertTrue(any("epic" in b.lower() for b in block),
                        f"story 132: one BLOCK line must name the epic condition, got {block}")

    def test_several_unmet_conditions_at_once(self):  # AC2, AC3
        # Draft story + draft epic + unfinished dependency: all three BLOCK lines in ONE run.
        epic = make_epic(make_project()["id"], state="draft")
        dep = make_story(epic["id"], state="draft")
        story = make_story(epic["id"], state="draft")
        depend(story, dep)
        r, ok_, block, result = self.assert_can_finish(str(story["id"]), can=False)
        self.assertEqual(len(block), 3,
                         f"story 132: every unmet condition must be reported in one run (state, "
                         f"epic, dependency), got {len(block)}: {block}")
        ref = story_ref(dep)
        self.assertTrue(any(ref in b for b in block),
                        f"story 132: the unfinished dependency must be listed as `{ref}` "
                        f"on a BLOCK line, got {block}")
        self.assertTrue(any("epic" in b.lower() for b in block),
                        f"story 132: one BLOCK line must name the epic condition, got {block}")

    def test_unreachable_server(self):
        # The description: an unreachable server is not given a separate exit code — it stops
        # with the helper's usual message (the same plumbing as every other command).
        url = dead_url()
        r = self.run_can_finish("1", url=url)
        self.assertEqual(r.returncode, 1,
                         f"story 132: an unreachable server stops with exit 1 (the usual "
                         f"message), got {r.returncode}:\n{r.stdout}{r.stderr}")
        self.assertTrue(r.stderr.startswith(f"Cannot reach the DProcess server at {url}"),
                        f"story 132: the usual message must go to stderr:\n{r.stderr}")

    def test_show_unchanged_guard(self):  # AC3: show and the other commands behave as before
        # test_story136.py pins `show`'s preflight byte for byte; this is the smoke test that
        # adding the subcommand does not break the old ones. Passes before the feature exists.
        story, _ = story_in("pr_review")
        out = self.ok("show", str(story["id"]))
        self.assertIn("\nPreflight:\n", out)
        self.assertIn("\nResult: ", out)


class StepSixOrderTest(unittest.TestCase):  # AC4
    def setUp(self):
        self.s6 = step(read(SKILL), 6)

    def test_step6_rechecks_the_pr_with_state_and_mergeable_only(self):
        self.assertTrue(has(r"--json\s+\"?state,mergeable(?![\w,-])", self.s6),
                        f"story 132: the step-6 re-check must request state,mergeable:\n{self.s6}")
        self.assertTrue(has(r"gh\s+pr\s+view", self.s6), self.s6)

    def test_step6_does_not_request_status_check_rollup(self):
        # Scoped to step 6 on purpose: the story keeps `gh pr checks` / statusCheckRollup
        # informational elsewhere (AC7: empty checks are normal, not a finding).
        self.assertNotIn("statusCheckRollup", self.s6,
                         "story 132: the step-6 re-check must request only state,mergeable — "
                         "no statusCheckRollup")

    def test_step6_order_is_recheck_gate_merge_comment_move(self):
        m_view = re.search(r"gh\s+pr\s+view", self.s6)
        m_gate = re.search(r"\$DP\s+can-finish", self.s6)
        self.assertIsNotNone(m_view, "story 132: step 6 must re-check the PR with `gh pr view`")
        self.assertIsNotNone(m_gate,
                             "story 132: step 6 must check the finish gate with `$DP can-finish ID`")
        self.assertLess(m_view.start(), m_gate.start(),
                        "story 132: step 6 must re-check the PR BEFORE the finish-gate check")
        tail = self.s6[m_gate.end():]
        m_merge = re.search(r"gh\s+pr\s+merge|\bmerge\b", tail, re.I)
        self.assertIsNotNone(m_merge,
                             "story 132: step 6 must merge only AFTER the finish-gate check")
        m_comment = re.search(r"\$DP\s+comment\b", tail[m_merge.end():])
        self.assertIsNotNone(m_comment,
                             "story 132: step 6 must comment on the story after the merge")
        m_move = re.search(r"\$DP\s+move\b", tail[m_comment.end():])
        self.assertIsNotNone(m_move,
                             "story 132: step 6 must move the story to finished after the comment")


class HeldBackTest(unittest.TestCase):  # AC5
    """When the finish gate is not met: nothing merged, nothing posted on the PR, the story
    stays in pr_review (not a finding, not step 7) and the work stays on the scratch branch;
    the held-back decision keys on the gate check's output, not its exit code alone; a story
    comment says what both approved and lists every unmet condition; and the report says what
    to do and to run /dprocess:review-pr again."""

    def setUp(self):
        self.s6 = step(read(SKILL), 6)
        self.s8 = step(read(SKILL), 8)

    def test_held_back_merges_nothing(self):
        # First how the skill knows the gate is not met: the held-back decision keys on the
        # gate check's output (the BLOCK/Result lines), not on its exit code alone — exit 1 also
        # means the server is unreachable, which stops the skill with the usual message.
        self.assertTrue(has(r"(?:keys?|based|decide|judg|depend)[^.]{0,120}(?:BLOCK|Result|output)"
                            r"|exit\s+code[^.]{0,100}(?:alone|only|also|not\b)", self.s6),
                        f"story 132: the held-back decision keys on the gate check's output "
                        f"(the BLOCK/Result lines), not on the exit code alone:\n{self.s6}")
        self.assertTrue(has(r"merge nothing|nothing\b.{0,40}\bmerge\b|do(?: n[o']t)?\s+(?:then\s+)?"
                            r"merge\b|not\s+merge\b(?!able)|holds?\s+(?:the\s+)?merge\s+back"
                            r"|holds?\s+back", self.s6),
                        f"story 132: when the finish gate is not met step 6 must merge nothing:\n"
                        f"{self.s6}")

    def test_held_back_posts_nothing_on_the_pr(self):
        # The negation must be tied to the PR: any use of "post" in step 6 (the story-comment
        # instruction) would satisfy a bare \bpost, so the pin requires a nothing/not-posting
        # negation near the PR.
        self.assertTrue(has(r"nothing\b[^.]{0,80}\bpost|\bpost[^.]{0,80}nothing"
                            r"|do(?:es)?\s+n[o']t\s+post[^.]{0,80}\b(?:PR|pull request)\b"
                            r"|no\b[^.]{0,40}\b(?:comment|post)\b[^.]{0,40}\b(?:PR|pull request)\b",
                            self.s6),
                        f"story 132: nothing may be posted on the PR when the gate is not met:\n"
                        f"{self.s6}")

    def test_held_back_is_not_a_finding_and_keeps_the_story_in_pr_review(self):
        # "Stay put" covers the story and the work tree: held back, the story stays in pr_review
        # and the agent stays on the scratch branch (step 6 switches back only after a merge).
        self.assertTrue(has(r"stay[^.]{0,60}scratch|scratch[^.]{0,60}branch|branch[^.]{0,60}stay",
                            self.s6),
                        f"story 132: held back, the work stays on the scratch branch:\n"
                        f"{self.s6}")
        self.assertTrue(has(r"not a finding|no finding|isn'?t a finding", self.s6),
                        f"story 132: the finish gate not met is NOT a finding (the review "
                        f"approved the PR):\n{self.s6}")
        self.assertTrue(has(r"(?:do not|don'?t|no|not)\b.{0,24}step 7|stays? in .{0,24}pr_review"
                            r"|remains? .{0,24}pr_review|left in .{0,24}pr_review|leave .{0,24}pr_review",
                            self.s6),
                        f"story 132: the story stays in pr_review — no step 7, no move to "
                        f"design:\n{self.s6}")

    def test_held_back_comments_on_the_story_with_every_unmet_condition(self):
        # "What both approved" (AC5's first comment content). A bare both...approv would also be
        # satisfied by step 6's heading "Both approve: merge.", so the past-tense forms and forms
        # tied to the comment/PR context are pinned instead.
        self.assertTrue(has(r"both\b[^.]{0,60}approv(?:ed|al)\b|approv(?:ed|al)\b[^.]{0,60}both"
                            r"|(?:comment|record|report|note|text)\b[^.]{0,100}both\b[^.]{0,60}approv"
                            r"|both\b[^.]{0,60}approv[^.]{0,100}(?:comment|record|report|\bPR\b"
                            r"|pull request|unmet|condition|merged)", self.s6),
                        f"story 132: the story comment must say what both approved:\n"
                        f"{self.s6}")
        self.assertTrue(has(r"unmet|not met|blocked|cannot finish|can(?:no|')t finish", self.s6),
                        f"story 132: the story comment must list every unmet condition:\n{self.s6}")
        self.assertTrue(has(r"\$DP\s+comment\b", self.s6),
                        f"story 132: the comment goes on the STORY with `$DP comment`:\n{self.s6}")

    def test_held_back_reports_what_to_do_and_reruns_review_pr(self):
        self.assertTrue(has(r"/dprocess:review-pr\b", self.s6),
                        f"story 132: the report must say `/dprocess:review-pr ID` has to be run "
                        f"again (the review is repeated):\n{self.s6}")
        self.assertTrue(has(r"again", self.s6), self.s6)
        self.assertTrue(has(r"complete-story-lifecycle|\bfinisht?ing?\b.{0,40}dependenc"
                            r"|remove\b.{0,40}dependenc|move\b.{0,30}epic\b.{0,30}ready"
                            r"|epic\b.{0,40}\bready\b", self.s6),
                        f"story 132: the report must say what the user has to do (finish the "
                        f"dependencies, remove a cancelled dependency, move the epic to "
                        f"ready):\n{self.s6}")

    def test_step8_lists_held_back_as_an_outcome(self):
        self.assertTrue(has(r"held[ -]?back|holds?\s+back", self.s8),
                        f"story 132: step 8 must list `held back` as an outcome:\n{self.s8}")
        self.assertTrue(has(r"merged", self.s8),
                        f"story 132: step 8 keeps the existing outcomes:\n{self.s8}")


class PrRecheckTest(unittest.TestCase):  # AC6
    """Step 6 handles the PR re-check: state not OPEN stops without merging; mergeable
    CONFLICTING goes to step 7; mergeable UNKNOWN is queried again a few times, then held
    back in pr_review."""

    def setUp(self):
        self.s6 = step(read(SKILL), 6)

    def test_pr_not_open_stops_without_merging(self):
        self.assertTrue(has(r"\bOPEN\b", self.s6),
                        f"story 132: step 6 must handle the PR `state` not OPEN:\n{self.s6}")
        self.assertTrue(has(r"stop\b|merge nothing|not\s+merge\b(?!able)|do(?: n[o']t)? merge",
                            self.s6),
                        f"story 132: a PR that is not OPEN stops the merge (the story stays in "
                        f"pr_review):\n{self.s6}")

    def test_conflicting_goes_to_step7(self):
        self.assertTrue(has(r"CONFLICTING", self.s6),
                        f"story 132: step 6 must handle `mergeable` CONFLICTING:\n{self.s6}")
        self.assertTrue(has(r"step 7", self.s6),
                        f"story 132: CONFLICTING is a finding — go to step 7:\n{self.s6}")

    def test_unknown_is_queried_again_then_held_back(self):
        self.assertTrue(has(r"UNKNOWN", self.s6),
                        f"story 132: step 6 must handle `mergeable` UNKNOWN:\n{self.s6}")
        self.assertTrue(has(r"again|a few times|short wait|wait\b|re-?quer", self.s6),
                        f"story 132: UNKNOWN is queried again a few times after a short wait:\n"
                        f"{self.s6}")
        self.assertTrue(has(r"held? back|holds? back|hold\b.{0,16}back|not\s+merge\b(?!able)"
                            r"|leave .{0,24}pr_review", self.s6),
                        f"story 132: still UNKNOWN, the merge is held back in pr_review:\n"
                        f"{self.s6}")


class NoTestsTest(unittest.TestCase):  # AC7
    """review-pr runs no tests; the interviewer's checklist drops `failing checks`; empty
    `gh pr checks` is stated not to be a finding (the repository has no CI)."""

    def setUp(self):
        self.text = read(SKILL)

    def test_skill_says_review_pr_runs_no_tests(self):
        self.assertTrue(has(r"runs? no tests?|does ?n[o']t run (?:any )?tests?|no tests? (?:are |is )?run",
                            self.text),
                        "story 132: the skill must say review-pr runs no tests")

    def test_reading_review_of_the_story_against_the_diff(self):
        # No `reads? ... diff` needle: the role table already says the interviewer "Reads the
        # story on the server, then the PR (description, diff, checks)", and that stays.
        self.assertTrue(has(r"reading review|read-?only review|reviews?\b.{0,60}\bdiff\b"
                            r"|\bdiff\b.{0,60}\breviews?\b", self.text),
                        "story 132: the skill must say it is a reading review of the story "
                        "against the diff")

    def test_interviewee_also_runs_no_tests(self):
        self.assertTrue(has(r"interviewee[^.]{0,200}(?:runs? no tests?|does ?n[o']t run|not run"
                            r"|no tests?)|(?:neither|nor)\b[^.]{0,160}interviewee"
                            r"|interviewee\b[^.]{0,160}\bneither\b", self.text),
                        "story 132: the interviewee must also run no tests")

    def test_step4_checklist_has_no_failing_checks(self):
        s4 = step(self.text, 4)
        self.assertFalse(has(r"failing checks?|checks? (?:that )?fail|failed checks?|check failures?", s4),
                         f"story 132: step 4's checklist must no longer list `failing checks`:\n{s4}")

    def test_empty_gh_pr_checks_are_not_a_finding(self):
        self.assertTrue(has(r"not a finding|isn'?t a finding|no finding|empty\b.{0,80}(?:checks?|normal)"
                            r"|(?:checks?|results?)\b.{0,80}empty\b|no CI\b|normal\b.{0,80}(?:checks?|empty)",
                            self.text),
                        "story 132: empty `gh pr checks` output must be stated not to be a "
                        "finding (the repository has no CI)")
        self.assertTrue(has(r"\bgh pr checks\b|statusCheckRollup", self.text),
                        "story 132: the checks stay mentioned (informational)")


class HelperBlockTest(unittest.TestCase):  # AC8
    def test_helper_block_lists_can_finish(self):
        block = helper_block(read(SKILL))
        self.assertRegex(block, r"(?m)^\$DP\s+can-finish\b",
                         "story 132: the helper block must list the new `can-finish` command "
                         "(`$DP can-finish ID`) — test_story137.py then checks it is a real "
                         "argparse subcommand")


class ReadmeVersionAndDocstringTest(unittest.TestCase):  # AC9
    def row(self):
        rows = [l for l in read(README).splitlines() if l.startswith("| `/dprocess:review-pr`")]
        self.assertEqual(len(rows), 1, "expected one /dprocess:review-pr row in README.md")
        return rows[0]

    def test_readme_row_says_the_finish_gate_is_checked_before_merging(self):
        self.assertTrue(has(r"finish gate|can-?finish|checks? .{0,60}\bfinish|finish gate"
                            r"|before .{0,60}\bmerg", self.row()),
                        "story 132: the README review-pr row must match the new behaviour: the "
                        "finish gate is checked before merging")

    def test_readme_row_says_held_back_when_the_gate_is_not_met(self):
        self.assertTrue(has(r"held[ -]?back|not merged|merges nothing|do(?:es)? n[o']t merge"
                            r"|leaves? .{0,30}pr_review|stays? in .{0,30}pr_review", self.row()),
                        "story 132: the README review-pr row must say the merge is held back "
                        "(story stays in pr_review) when the finish gate is not met")

    def test_version_at_least_0_10_9(self):
        # The manifest is at 0.10.8 (story 131 landed); this story bumps `version` by one
        # patch on top of the current version, so the test uses >= — the same reason
        # test_story129's, test_story130's and test_story131's version tests do.
        v = tuple(int(x) for x in json.loads(read(PLUGIN_JSON))["version"].split("."))
        self.assertGreaterEqual(v, (0, 10, 9),
                                "story 132: raise `version` in plugins/dprocess/.claude-plugin/"
                                "plugin.json to at least 0.10.9")

    def test_usage_docstring_lists_can_finish(self):
        # The pin is on a usage line in the docstring's `dprpreview.py <cmd> ...` form, as in
        # test_story131.py's DocstringTest.
        doc = ast.get_docstring(ast.parse(read(DPRPREVIEW))) or ""
        self.assertRegex(doc, r"(?m)^\s*dprpreview\.py\s+can-finish\b",
                         "story 132: the new `can-finish` command belongs in dprpreview.py's "
                         "usage docstring too (a `dprpreview.py can-finish ID ...` line)")


class FrontMatterGuardTest(unittest.TestCase):
    def test_description_stays_one_line_guard(self):
        # The dev updates the description for consistency (wording is free — no strict pin);
        # the one-line form is all that is pinned, as in test_story131.py. Passes before the
        # feature exists on purpose.
        desc = [l for l in front_matter(read(SKILL)).splitlines() if l.startswith("description:")]
        self.assertEqual(len(desc), 1, "the front-matter description must stay on one line")


if __name__ == "__main__":
    unittest.main()