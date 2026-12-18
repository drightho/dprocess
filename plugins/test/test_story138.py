"""Story 138: dpreview.py, dpdesign.py and dplifecycle.py against the real test server.

Each helper runs as `python3 -I <script>` (harness.run_helper). Test data is made through the
REST API with the harness factories (and harness._api for what they lack), never through the
helpers under test. The only stub is the dependency cycle in dplifecycle `plan`, which the API refuses.
"""
import argparse
import contextlib
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import unittest
from unittest import mock

from harness import SKILLS, ServerCase, _api, make_epic, make_project, make_story

DPREVIEW = os.path.join(SKILLS, "review-story", "scripts", "dpreview.py")
DPDESIGN = os.path.join(SKILLS, "design-story", "scripts", "dpdesign.py")
DPLIFECYCLE = os.path.join(SKILLS, "complete-story-lifecycle", "scripts", "dplifecycle.py")


def dead_url():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"


def story_in(state, epic_state="ready", **fields):
    """A fresh project/epic/story; returns (story, epic) as the API last gave them.

    An epic that is finished or cancelled takes no new stories, so it is moved there after the stories are made.
    """
    late = epic_state in ("finished", "cancelled")
    epic = make_epic(make_project()["id"], state="ready" if late else epic_state)
    story = make_story(epic["id"], state=state, **fields)
    if epic_state == "finished" and state != "finished":
        make_story(epic["id"], state="finished")  # an epic finishes only with a finished story
    if late:
        epic = _api("POST", f"/epics/{epic['id']}/transition", {"to": epic_state, "actor": "plugin-test"})
    return story, epic


def depend(story, dep):
    _api("PUT", f"/stories/{story['id']}/dependencies/{dep['id']}")


class Common:
    """Behaviour shared by all three helpers. NOT_FOUND is the stderr prefix of an unknown id."""
    SCRIPT = None
    NOT_FOUND = None
    UNKNOWN_CMD = ("show", "999999999")  # a command that reads story 999999999

    def helper(self, *args, **kw):
        return self.run_helper(self.SCRIPT, *args, **kw)

    def ok(self, *args, **kw):
        r = self.helper(*args, **kw)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def write(self, text):
        path = os.path.join(self.tmp, "in.txt")
        with open(path, "w") as f:
            f.write(text)
        return "@" + path

    def test_find(self):
        story, _ = story_in("draft")
        suffix = story["name"].split()[-1]
        out = self.ok("find", story["name"].upper())  # names start with a capital: upper() always differs
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertIn(f"#{story['id']}", out)
        self.assertIn(story["name"], out)
        self.assertEqual(self.ok("find", "zz-no-such-story-" + suffix).strip(), "no story matches")

    def test_unknown_story(self):
        r = self.helper(*self.UNKNOWN_CMD)
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, self.NOT_FOUND + r".+")
        self.assertEqual(r.stdout, "")

    def test_unreachable_server(self):
        url = dead_url()
        r = self.helper(*self.UNKNOWN_CMD, url=url)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stderr.startswith(f"Cannot reach the DProcess server at {url}"), r.stderr)


class Editing(Common):
    """dpreview and dpdesign: the shared template."""
    NOT_FOUND = r"^The server refused \(404\): "
    MOVE = None          # the move command
    MOVE_STATE = None    # the state it moves from
    TO_STATE = None
    FIELDS = ()          # (flag, api field, value) the script's update accepts

    def test_show(self):
        story, epic = story_in("draft", "review", description="the desc", acceptance_criteria="the ac",
                               assignee="alice", estimate_loc=120)
        _api("PUT", f"/stories/{story['id']}/tags/t1")
        dep = make_story(epic["id"])
        user = make_story(epic["id"])
        depend(story, dep)
        depend(user, story)
        out = self.ok("show", str(story["id"]))
        self.assertIn(f"Story #{story['id']}: {story['name']}  [draft]", out)
        self.assertIn(f"Epic #{epic['id']}: {epic['name']}  [review]", out)
        self.assertIn("Assignee: alice   Estimate: 120 lines", out)
        self.assertIn("Tags: t1", out)
        self.assertIn("Description:\nthe desc", out)
        self.assertIn("Acceptance criteria:\nthe ac", out)
        self.assertIn(f"Depends on: #{dep['id']} {dep['name']} [draft]", out)
        self.assertIn(f"Required by: #{user['id']} {user['name']} [draft]", out)

    def test_show_empty(self):
        story, _ = story_in("draft", "review")
        out = self.ok("show", str(story["id"]))
        self.assertIn("Assignee: -   Estimate: - lines", out)
        self.assertIn("Tags: -", out)
        self.assertIn("Description:\n(empty)", out)
        self.assertIn("Depends on: -", out)
        self.assertIn("Required by: -", out)

    def test_update_each_field(self):
        for flag, key, value in self.FIELDS:
            with self.subTest(flag):
                story, _ = story_in("draft", "review")
                sid = str(story["id"])
                out = self.ok("update", sid, flag, str(value))
                self.assertTrue(out.startswith(f"Updated story #{sid}: {key}\n"), out)
                self.assertIn(f"Story #{sid}: ", out)  # followed by the show output
                self.assertEqual(_api("GET", f"/stories/{sid}")[key], value)

    def test_update_several_fields_in_one_run(self):
        story, _ = story_in("draft", "review")
        sid = str(story["id"])
        out = self.ok("update", sid, "--description", "d", "--acceptance-criteria", "a", "--estimate-loc", "5")
        self.assertTrue(out.startswith(f"Updated story #{sid}: description, acceptance_criteria, estimate_loc\n"), out)

    def test_update_from_file_strips_trailing_newline(self):
        story, _ = story_in("draft", "review")
        sid = str(story["id"])
        self.ok("update", sid, "--description", self.write("line one\nline two\n\n"))
        self.assertEqual(_api("GET", f"/stories/{sid}")["description"], "line one\nline two")

    def test_update_server_refusal(self):
        story, _ = story_in("draft", "review")
        r = self.helper("update", str(story["id"]), "--estimate-loc=-1")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.strip(), "The server refused (422): estimate_loc must not be negative")
        self.assertEqual(r.stdout, "")

    def test_update_nothing(self):
        story, _ = story_in("draft", "review")
        r = self.helper("update", str(story["id"]))
        self.assertEqual(r.returncode, 1)
        self.assertIn("Nothing to update: give at least one field.", r.stderr)

    def test_move(self):
        story, _ = story_in(self.MOVE_STATE)
        sid = str(story["id"])
        self.assertEqual(self.ok(self.MOVE, sid, "--reason", "because").strip(), f"Story #{sid} is now {self.TO_STATE}")
        row = _api("GET", f"/stories/{sid}/history")[-1]
        self.assertEqual((row["from_state"], row["to_state"], row["reason"], row["actor"]),
                         (self.MOVE_STATE, self.TO_STATE, "because", "plugin-test"))
        self.assertEqual(_api("GET", f"/stories/{sid}")["state"], self.TO_STATE)

    def test_move_guard(self):
        for state in ("draft", "review", "design", "finished", "cancelled"):
            if state == self.MOVE_STATE:
                continue
            with self.subTest(state):
                story, _ = story_in(state)
                r = self.helper(self.MOVE, str(story["id"]))
                self.assertEqual(r.returncode, 1)
                self.assertIn(f"Story #{story['id']} is {state}, not {self.MOVE_STATE}: this skill only moves", r.stderr)
                self.assertEqual(_api("GET", f"/stories/{story['id']}")["state"], state)

    def test_move_refused_by_epic(self):
        story, _ = story_in(self.MOVE_STATE, self.MOVE_STATE)  # the epic is in the same state as the story
        r = self.helper(self.MOVE, str(story["id"]))
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, r"^The server refused \(409\): .+")
        self.assertEqual(r.stdout, "")
        self.assertEqual(_api("GET", f"/stories/{story['id']}")["state"], self.MOVE_STATE)

    def move_with_env(self, env=None, strip_actor=False):
        story, _ = story_in(self.MOVE_STATE)
        if strip_actor:  # no DPROCESS_ACTOR at all
            e = {"PATH": os.environ.get("PATH", os.defpath), "DPROCESS_URL": self.url, "HOME": self.tmp}
            p = subprocess.run([sys.executable, "-I", self.SCRIPT, self.MOVE, str(story["id"])], env=e, cwd=self.tmp,
                               capture_output=True, text=True, stdin=subprocess.DEVNULL)
            self.assertEqual(p.returncode, 0, p.stderr)
        else:
            self.ok(self.MOVE, str(story["id"]), env=env)
        return _api("GET", f"/stories/{story['id']}/history")[-1]

    def test_actor_from_env(self):
        self.assertEqual(self.move_with_env({"DPROCESS_ACTOR": "someone"})["actor"], "someone")

    def test_actor_defaults_to_claude(self):
        self.assertEqual(self.move_with_env(strip_actor=True)["actor"], "claude")


class DpreviewTest(Editing, ServerCase):
    SCRIPT = DPREVIEW
    MOVE, MOVE_STATE, TO_STATE = "move-to-review", "draft", "review"
    FIELDS = (("--name", "name", "Renamed story"), ("--description", "description", "new description"),
              ("--acceptance-criteria", "acceptance_criteria", "new criteria"),
              ("--assignee", "assignee", "bob"), ("--estimate-loc", "estimate_loc", 42))

    def test_show_warning(self):
        story, _ = story_in("draft", "review", estimate_loc=401)
        self.assertIn("\nWarning: estimate_exceeds_400_loc", self.ok("show", str(story["id"])))
        small, _ = story_in("draft", "review", estimate_loc=100)
        self.assertNotIn("Warning:", self.ok("show", str(small["id"])))

    def test_update_guard_not_draft(self):
        for state in ("review", "design", "finished", "cancelled"):
            with self.subTest(state):
                story, _ = story_in(state)
                r = self.helper("update", str(story["id"]), "--description", "x")
                self.assertEqual(r.returncode, 1)
                self.assertIn(f"Story #{story['id']} is {state}, not draft: this skill only changes draft stories.", r.stderr)

    def test_move_guard_message(self):
        story, _ = story_in("review")
        r = self.helper("move-to-review", str(story["id"]))
        self.assertIn("not draft: this skill only moves draft stories to review.", r.stderr)

    def test_move_without_reason(self):
        story, _ = story_in("draft")
        self.ok("move-to-review", str(story["id"]))
        self.assertEqual(_api("GET", f"/stories/{story['id']}/history")[-1]["reason"], "")

    def test_no_comment_command(self):
        r = self.helper("comment", "1", "x")
        self.assertEqual(r.returncode, 2)  # argparse: invalid choice


class DpdesignTest(Editing, ServerCase):
    SCRIPT = DPDESIGN
    MOVE, MOVE_STATE, TO_STATE = "move-to-design", "review", "design"
    FIELDS = (("--description", "description", "new description"),
              ("--acceptance-criteria", "acceptance_criteria", "new criteria"),
              ("--estimate-loc", "estimate_loc", 42))

    def test_show_has_no_warning_line(self):
        story, _ = story_in("draft", "review", estimate_loc=401)
        self.assertNotIn("Warning:", self.ok("show", str(story["id"])))

    def test_update_read_only_guard(self):
        for state in ("finished", "cancelled"):
            with self.subTest(state):
                story, _ = story_in(state)
                r = self.helper("update", str(story["id"]), "--description", "x")
                self.assertEqual(r.returncode, 1)
                self.assertIn(f"Story #{story['id']} is {state}: finished and cancelled stories are read-only.", r.stderr)

    def test_update_allowed_before_finished(self):
        story, _ = story_in("design")
        self.ok("update", str(story["id"]), "--description", "still editable")
        self.assertEqual(_api("GET", f"/stories/{story['id']}")["description"], "still editable")

    def test_move_guard_message(self):
        story, _ = story_in("draft")
        r = self.helper("move-to-design", str(story["id"]))
        self.assertIn("not review: this skill only moves a story from review.", r.stderr)

    def test_move_default_reason(self):
        story, _ = story_in("review")
        self.ok("move-to-design", str(story["id"]))
        row = _api("GET", f"/stories/{story['id']}/history")[-1]
        self.assertEqual((row["to_state"], row["reason"], row["actor"]), ("design", "Design agreed", "plugin-test"))

    def test_comment(self):
        story, _ = story_in("review")
        sid = str(story["id"])
        self.assertEqual(self.ok("comment", sid, "a question").strip(), f"Comment added to story #{sid}")
        c = _api("GET", f"/stories/{sid}/comments")[-1]
        self.assertEqual((c["body"], c["author"]), ("a question", "plugin-test"))

    def test_comment_from_file(self):
        story, _ = story_in("review")
        sid = str(story["id"])
        self.assertEqual(self.ok("comment", sid, self.write("decision:\n  yes\n")).strip(), f"Comment added to story #{sid}")
        self.assertEqual(_api("GET", f"/stories/{sid}/comments")[-1]["body"], "decision:\n  yes")  # the server trims it too

    def test_comment_actor(self):
        story, _ = story_in("review")
        sid = str(story["id"])
        self.ok("comment", sid, "x", env={"DPROCESS_ACTOR": "someone"})
        self.assertEqual(_api("GET", f"/stories/{sid}/comments")[-1]["author"], "someone")
        e = {"PATH": os.environ.get("PATH", os.defpath), "DPROCESS_URL": self.url, "HOME": self.tmp}
        p = subprocess.run([sys.executable, "-I", self.SCRIPT, "comment", sid, "y"], env=e, cwd=self.tmp,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(_api("GET", f"/stories/{sid}/comments")[-1]["author"], "claude")


class DplifecycleTest(Common, ServerCase):
    SCRIPT = DPLIFECYCLE
    NOT_FOUND = r"^DProcess answered 404: "
    UNKNOWN_CMD = ("next", "999999999")

    # (story state, epic state, verdict, text in the detail / NEXT line)
    TABLE = [
        ("draft", "draft", "STOP", "until the epic is in review or ready"),
        ("draft", "review", "RUN", "review-story"),
        ("draft", "ready", "RUN", "review-story"),
        ("review", "review", "STOP", "is review, not ready"),
        ("review", "ready", "RUN", "design-story"),
        ("design", "ready", "RUN", "implement-story"),
        ("ready_for_testing", "ready", "RUN", "test-story"),
        ("pr_review", "ready", "RUN", "review-pr"),
        ("implementation", "ready", "STOP", "a skill run may be in progress"),
        ("testing", "ready", "STOP", "a skill run may be in progress"),
        ("finished", "ready", "DONE", "the story is finished"),
        ("finished", "finished", "DONE", "the story is finished"),
        *[("cancelled", e, "DONE", "the story is cancelled") for e in ("draft", "review", "ready", "finished", "cancelled")],
    ]
    LEAVES = {"draft": "review", "review": "design", "design": "ready_for_testing",
              "ready_for_testing": "pr_review", "pr_review": "finished"}

    def story_with_pr(self, state, epic_state, pr):
        story, epic = story_in(state, epic_state)
        if pr:
            _api("POST", f"/stories/{story['id']}/pull-requests", {"github_url": "https://github.com/o/r/pull/1"})
        return story, epic

    def test_next_table(self):
        rows = self.TABLE + [("pr_review", "ready", "STOP", "without a pull request link")]
        for i, (state, epic_state, verdict, text) in enumerate(rows):
            has_pr = state == "pr_review" and verdict == "RUN"
            with self.subTest(state=state, epic=epic_state, pr=has_pr):
                story, epic = self.story_with_pr(state, epic_state, has_pr)
                sid = str(story["id"])
                out = self.ok("next", sid)
                last = out.splitlines()[-1]
                self.assertIn(f"Story #{sid}: {story['name']}  [{state}]   Epic #{epic['id']} {epic['name']} [{epic_state}]", out)
                if verdict == "RUN":
                    self.assertEqual(last, f"NEXT: /dprocess:{text}  (normally leaves the story in {self.LEAVES[state]})")
                elif verdict == "DONE":
                    self.assertEqual(last, f"DONE: {text}; nothing to do")
                else:
                    self.assertTrue(last.startswith("STOP: "), last)
                    self.assertIn(text, last)
                data = json.loads(self.ok("next", sid, "--json"))
                self.assertEqual(data["id"], story["id"])
                self.assertEqual(data["state"], state)
                self.assertEqual(data["epic"], {"id": epic["id"], "state": epic_state})
                self.assertEqual(data["verdict"], verdict)
                self.assertIn(text, data["detail"])

    def test_next_review_stop_names_epic(self):
        story, epic = story_in("review", "review")
        self.assertIn(f"STOP: epic #{epic['id']} is review, not ready", self.ok("next", str(story["id"])))

    def test_next_shows_pull_requests_and_dependencies(self):
        story, epic = self.story_with_pr("pr_review", "ready", True)
        dep = make_story(epic["id"], state="finished")
        depend(story, dep)
        out = self.ok("next", str(story["id"]))
        self.assertIn("Pull requests: https://github.com/o/r/pull/1", out)
        self.assertIn(f"Depends on: #{dep['id']} [finished]", out)
        plain, _ = story_in("draft", "review")
        out = self.ok("next", str(plain["id"]))
        self.assertIn("Pull requests: none", out)
        self.assertIn("Depends on: nothing", out)

    def test_plan_dependency_order(self):
        epic = make_epic(make_project()["id"], state="ready")
        a, b, c = (make_story(epic["id"]) for _ in range(3))
        depend(c, b)
        depend(b, a)
        out = self.ok("plan", str(c["id"]), str(b["id"]), str(a["id"]))
        rows = out.splitlines()
        self.assertEqual([r.split()[0] for r in rows], [f"#{a['id']}", f"#{b['id']}", f"#{c['id']}"])
        self.assertIn(f"waits for #{a['id']}", rows[1])
        self.assertIn(f"waits for #{b['id']}", rows[2])
        self.assertNotIn("not listed", out)

    def test_plan_pulls_in_unlisted_dependency(self):
        epic = make_epic(make_project()["id"], state="ready")
        dep, story = make_story(epic["id"]), make_story(epic["id"])
        depend(story, dep)
        rows = self.ok("plan", str(story["id"])).splitlines()
        self.assertEqual(len(rows), 2, rows)
        self.assertTrue(rows[0].startswith(f"#{dep['id']}"), rows)
        self.assertTrue(rows[0].endswith("(not listed: a dependency)"), rows)
        self.assertTrue(rows[1].startswith(f"#{story['id']}"), rows)
        self.assertNotIn("not listed", rows[1])

    def test_plan_finished_dependency_is_not_listed(self):
        epic = make_epic(make_project()["id"], state="ready")
        dep, story = make_story(epic["id"]), make_story(epic["id"])
        depend(story, dep)
        _api("POST", f"/stories/{dep['id']}/transition", {"to": "review", "actor": "t"})
        for to in ("design", "implementation", "ready_for_testing", "testing", "pr_review", "finished"):
            _api("POST", f"/stories/{dep['id']}/transition", {"to": to, "actor": "t"})
        rows = self.ok("plan", str(story["id"])).splitlines()
        self.assertEqual(len(rows), 1, rows)
        self.assertTrue(rows[0].startswith(f"#{story['id']}"), rows)
        self.assertIn("waits for -", rows[0])
        self.assertNotIn(dep["name"], rows[0])

    def test_plan_cancelled_dependency_blocks(self):
        epic = make_epic(make_project()["id"], state="ready")
        dep, story = make_story(epic["id"]), make_story(epic["id"])
        depend(story, dep)
        _api("POST", f"/stories/{dep['id']}/transition", {"to": "cancelled", "actor": "t"})
        r = self.helper("plan", str(story["id"]))
        self.assertEqual(r.returncode, 3)
        self.assertTrue(r.stdout.startswith(f"BLOCKED: #{story['id']} depends on #{dep['id']} {dep['name']}"), r.stdout)

    def test_plan_all_done(self):
        finished, _ = story_in("finished")
        cancelled, _ = story_in("cancelled")
        out = self.ok("plan", str(finished["id"]), str(cancelled["id"]))
        self.assertEqual(out.strip(), "DONE: every listed story is already finished or cancelled")

    def test_plan_cycle_stubbed(self):
        env = dict(os.environ, DPROCESS_URL=self.url)
        with mock.patch.dict(os.environ, env):
            spec = importlib.util.spec_from_file_location("dplifecycle_under_test", DPLIFECYCLE)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        stories = {1: {"id": 1, "name": "one", "state": "draft", "depends_on": [{"id": 2, "name": "two", "state": "draft"}]},
                   2: {"id": 2, "name": "two", "state": "draft", "depends_on": [{"id": 1, "name": "one", "state": "draft"}]}}
        out = io.StringIO()
        with mock.patch.object(mod, "call", side_effect=lambda path: stories[int(path.rsplit("/", 1)[1])]), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
            mod.cmd_plan(argparse.Namespace(ids=[1]))
        self.assertEqual(cm.exception.code, 2)
        self.assertTrue(any(l.startswith("CYCLE: circular dependency #1 -> #2 -> #1") for l in out.getvalue().splitlines()),
                        out.getvalue())

    def test_history(self):
        story, _ = story_in("review")
        _api("POST", f"/stories/{story['id']}/transition", {"to": "design", "actor": "someone", "reason": "back"})
        lines = self.ok("history", str(story["id"])).splitlines()
        self.assertEqual(len(lines), 2)  # draft -> review (the factory), review -> design
        self.assertRegex(lines[0], r"draft -> review\s+plugin-test: ")
        self.assertRegex(lines[-1], r"review -> design\s+someone: back$")

    def test_only_reads(self):
        story, _ = story_in("draft", "review")
        before = _api("GET", f"/stories/{story['id']}/history")
        for cmd in (("next", str(story["id"])), ("plan", str(story["id"])), ("history", str(story["id"]))):
            self.ok(*cmd)
        self.assertEqual(_api("GET", f"/stories/{story['id']}/history"), before)


if __name__ == "__main__":
    unittest.main()
