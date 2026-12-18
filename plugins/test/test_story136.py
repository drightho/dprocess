"""Story 136: dpstory.py, dptest.py and dprpreview.py against the real test server.

Each helper runs as `python3 -I <script>` (harness.run_helper). Test data is made through the
REST API with the harness factories (and harness._api for what they lack), never through the
helpers under test. Three subclasses run the shared mixin, one per script.
"""
import json
import os
import socket
import subprocess
import sys
import unittest

from harness import SKILLS, ServerCase, _api, make_epic, make_project, make_story

DPSTORY = os.path.join(SKILLS, "implement-story", "scripts", "dpstory.py")
DPTEST = os.path.join(SKILLS, "test-story", "scripts", "dptest.py")
DPRPREVIEW = os.path.join(SKILLS, "review-pr", "scripts", "dprpreview.py")


NODEPS = ("OK", "no dependencies")


def dead_url():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"


def story_in(state, epic_state="ready", ac="ac", **fields):
    """A fresh project/epic/story; returns (story, epic) as the API last gave them."""
    epic = make_epic(make_project()["id"], state=epic_state)
    return make_story(epic["id"], state=state, acceptance_criteria=ac, **fields), epic


def pr(story_id, n, repo="Owner/Repo"):
    return _api("POST", f"/stories/{story_id}/pull-requests", {"github_url": f"https://github.com/{repo}/pull/{n}"})


def verdicts(out):
    """The (kind, text) lines of the Preflight block, and the Result line."""
    block = out.split("Preflight:\n", 1)[1]
    lines = block.split("\n\nResult: ")[0].splitlines()
    return [tuple(l.split(None, 1)) for l in lines], block.split("\n\nResult: ")[1].strip()


class Base:
    SCRIPT = None

    def helper(self, *args, **kw):
        return self.run_helper(self.SCRIPT, *args, **kw)

    def ok(self, *args, **kw):
        r = self.helper(*args, **kw)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def check_preflight(self, state, expected, result, epic_state="ready", ac="ac", prs=0, deps=()):
        """deps: states of dependency stories made in the same epic."""
        story, _ = story_in(state, epic_state, ac)
        refs = []
        for d in deps:
            dep = make_story(story["epic_id"], state=d, acceptance_criteria="ac")
            _api("PUT", f"/stories/{story['id']}/dependencies/{dep['id']}")
            refs.append(f"#{dep['id']} {dep['name']} [{d}]")
        for n in range(prs):
            pr(story["id"], n + 1)
        got, res = verdicts(self.ok("show", str(story["id"])))
        self.assertEqual(len(got), len(expected), got)
        for (kind, text), (k, t) in zip(got, expected):
            self.assertEqual(kind, k, got)
            self.assertIn(t, text)
            if k == "WARN" and refs:  # the unfinished dependency is named, the finished one is not
                self.assertIn(refs[-1], text)
                self.assertNotIn(refs[0], text)
        self.assertTrue(res.startswith(result), res)
        return story


class Shared(Base):
    def test_show(self):
        story, epic = story_in("draft", "review")
        out = self.ok("show", str(story["id"]))
        self.assertIn(f"Story #{story['id']}: {story['name']}  [draft]", out)
        self.assertIn(f"Epic: {epic['name']} (#{epic['id']}) [review]", out)
        self.assertIn("\nPreflight:\n", out)
        self.assertIn("\nResult: ", out)

    def test_show_json_matches_text(self):
        story, _ = story_in("review", "ready")
        data = json.loads(self.ok("show", str(story["id"]), "--json"))
        self.assertEqual(set(data), {"story", "epic", "project", "preflight"})
        self.assertEqual(data["story"]["id"], story["id"])
        self.assertEqual(data["epic"]["id"], story["epic_id"])
        self.assertEqual(data["project"]["id"], story["project_id"])
        text, _ = verdicts(self.ok("show", str(story["id"])))
        self.assertEqual([tuple(v) for v in data["preflight"]], [(k, t) for k, t in text])

    def test_move(self):
        story, _ = story_in("draft")
        out = self.ok("move", str(story["id"]), "review", "--reason", "because")
        self.assertIn(f"story #{story['id']} -> review   (next possible: ", out)
        row = _api("GET", f"/stories/{story['id']}/history")[-1]
        self.assertEqual((row["to_state"], row["reason"], row["actor"]), ("review", "because", "plugin-test"))

    def test_move_refused(self):
        story, _ = story_in("draft")
        r = self.helper("move", str(story["id"]), "implementation")
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stdout, r"^REFUSED \(409\): .+")

    def test_comment_and_actor(self):
        story, _ = story_in("draft")
        self.assertEqual(self.ok("comment", str(story["id"]), "hello").strip(), f"comment added to story #{story['id']}")
        c = _api("GET", f"/stories/{story['id']}/comments")[-1]
        self.assertEqual((c["body"], c["author"]), ("hello", "plugin-test"))

    def test_actor_defaults_to_claude(self):
        story, _ = story_in("draft")
        sid = str(story["id"])
        env = {"PATH": os.environ.get("PATH", os.defpath), "DPROCESS_URL": self.url, "HOME": self.tmp}
        for cmd in (("comment", sid, "y"), ("move", sid, "review")):  # no DPROCESS_ACTOR at all
            p = subprocess.run([sys.executable, "-I", self.SCRIPT, *cmd], env=env, cwd=self.tmp,
                               capture_output=True, text=True, stdin=subprocess.DEVNULL)
            self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(_api("GET", f"/stories/{sid}/comments")[-1]["author"], "claude")
        self.assertEqual(_api("GET", f"/stories/{sid}/history")[-1]["actor"], "claude")

    def test_history(self):
        story, _ = story_in("review")
        self.ok("move", str(story["id"]), "design", "--reason", "back")
        lines = self.ok("history", str(story["id"])).splitlines()
        self.assertEqual(len(lines), 2)  # draft -> review, review -> design
        self.assertRegex(lines[-1], r"review -> design\s+plugin-test: back$")
        self.assertRegex(lines[0], r"draft -> review\s+plugin-test: ")

    def test_find(self):
        story, _ = story_in("draft")
        suffix = story["name"].split()[-1]
        out = self.ok("find", story["name"].upper())  # the name starts with a capital: upper() always differs
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertIn(f"#{story['id']}", out)
        self.assertIn(story["name"], out)
        self.assertEqual(self.ok("find", "zz-no-such-story-" + suffix).strip(), "no story matches")

    def test_unknown_story(self):
        r = self.helper("show", "999999999")
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, r"^DProcess answered 404: .+")
        self.assertEqual(r.stdout, "")

    def test_unreachable_server(self):
        url = dead_url()
        r = self.helper("show", "1", url=url)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stderr.startswith(f"Cannot reach the DProcess server at {url}"), r.stderr)


class DpstoryTest(Shared, ServerCase):
    SCRIPT = DPSTORY

    # (story state, epic state, expected lines, result)
    TABLE = [
        ("draft", "draft", [("BLOCK", "in draft"), ("BLOCK", "epic is draft, not ready"), NODEPS], "BLOCKED"),
        ("draft", "review", [("BLOCK", "in draft"), ("BLOCK", "epic is review, not ready"), NODEPS], "BLOCKED"),
        ("draft", "ready", [("BLOCK", "in draft"), NODEPS], "BLOCKED"),
        ("review", "review", [("BLOCK", "in review"), ("BLOCK", "epic is review, not ready"), NODEPS], "BLOCKED"),
        ("review", "ready", [("BLOCK", "in review"), NODEPS], "BLOCKED"),
        ("design", "ready", [("OK", "it can move to implementation"), NODEPS], "ready."),
        *[(s, "ready", [("BLOCK", f"already in {s}"), NODEPS], "BLOCKED")
          for s in ("implementation", "ready_for_testing", "testing", "pr_review")],
        ("finished", "ready", [("BLOCK", "the story is finished")], "BLOCKED"),
        ("cancelled", "ready", [("BLOCK", "the story is cancelled")], "BLOCKED"),
    ]

    def test_preflight_table(self):
        for state, epic_state, expected, result in self.TABLE:
            with self.subTest(state=state, epic=epic_state):
                self.check_preflight(state, expected, result, epic_state)

    def test_preflight_dependencies(self):
        design = ("OK", "story is in design")
        with self.subTest("all finished"):
            self.check_preflight("design", [design, ("OK", "all dependencies are finished")], "ready.", deps=["finished"])
        with self.subTest("one unfinished"):
            self.check_preflight("design", [design, ("WARN", "dependencies that are not finished")],
                                 "can proceed", deps=["finished", "draft"])

    def test_preflight_no_acceptance_criteria(self):
        self.check_preflight("design", [("OK", "story is in design"), NODEPS,
                                        ("WARN", "no acceptance criteria")], "can proceed", ac="  ")

    def test_link_pr(self):
        story, _ = story_in("design")
        sid = str(story["id"])
        url = "https://github.com/Owner/Repo/pull/7"
        self.assertEqual(self.ok("link-pr", sid, url).strip(),
                         f"linked https://github.com/owner/repo/pull/7 to story #{sid}")
        for label, arg, status in [("issue", "https://github.com/Owner/Repo/issues/7", 422),
                                   ("host", "https://example.com/Owner/Repo/pull/8", 422),
                                   ("duplicate", url, 409)]:
            with self.subTest(label):
                r = self.helper("link-pr", sid, arg)
                self.assertEqual(r.returncode, 1)
                self.assertRegex(r.stdout, rf"^REFUSED \({status}\): .+")

    def test_link_pr_terminal(self):
        for state in ("finished", "cancelled"):
            with self.subTest(state):
                story, _ = story_in(state)
                r = self.helper("link-pr", str(story["id"]), "https://github.com/o/r/pull/1")
                self.assertEqual(r.returncode, 1)
                self.assertRegex(r.stdout, r"^REFUSED \(409\): .+")

    def epic_status(self, story):
        return self.ok("epic-status", str(story["id"]))

    def test_epic_status_open(self):
        story, epic = story_in("design")
        out = self.epic_status(story)
        self.assertIn(f"Epic #{epic['id']} {epic['name']} [ready]: 0 finished, 0 cancelled, 1 open", out)
        self.assertIn(f"open: #{story['id']} {story['name']} [design]", out)
        self.assertIn("Not ready to finish yet.", out)
        self.assertNotIn("can now be moved to finished", out)

    def test_epic_status_can_finish(self):
        done, epic = story_in("finished")
        gone = make_story(epic["id"], state="cancelled")
        out = self.epic_status(gone)
        self.assertIn("1 finished, 1 cancelled, 0 open", out)
        self.assertNotIn("open: #", out)
        self.assertIn("This epic can now be moved to finished.", out)
        self.assertNotIn("Not ready to finish yet.", out)

    def test_epic_status_epic_not_ready(self):
        story, epic = story_in("draft", "review")
        out = self.epic_status(story)
        self.assertIn(f"[review]: 0 finished, 0 cancelled, 1 open", out)
        self.assertIn(f"open: #{story['id']}", out)
        self.assertNotIn("Not ready to finish yet.", out)
        self.assertNotIn("can now be moved to finished", out)


class DptestTest(Shared, ServerCase):
    SCRIPT = DPTEST

    def test_preflight_table(self):
        pre = "only a story in ready_for_testing can be tested"
        rows = [("draft", "BLOCK", pre), ("review", "BLOCK", pre), ("design", "BLOCK", pre),
                ("implementation", "BLOCK", pre), ("ready_for_testing", "OK", "can move to testing"),
                ("testing", "BLOCK", "already in testing"), ("pr_review", "BLOCK", "past testing"),
                ("finished", "BLOCK", "nothing to test"), ("cancelled", "BLOCK", "nothing to test")]
        for state, kind, text in rows:
            with self.subTest(state):
                epic_state = "ready" if state not in ("draft", "review") else "review"  # the epic does not matter
                self.check_preflight(state, [(kind, text)], "ready." if kind == "OK" else "BLOCKED", epic_state)

    def test_preflight_no_acceptance_criteria(self):
        self.check_preflight("ready_for_testing", [("OK", "can move to testing"), ("WARN", "no acceptance criteria")],
                             "can proceed", ac="")

    def test_link_pr(self):
        story, _ = story_in("testing")
        sid = str(story["id"])
        url = "https://github.com/Owner/Repo/pull/9"
        self.assertEqual(self.ok("link-pr", sid, url).strip(), f"linked https://github.com/owner/repo/pull/9 to story #{sid}")
        for arg, status in [("https://github.com/Owner/Repo/issues/9", 422), ("https://gitlab.com/o/r/pull/9", 422), (url, 409)]:
            with self.subTest(arg):
                r = self.helper("link-pr", sid, arg)
                self.assertEqual((r.returncode, r.stdout.startswith(f"REFUSED ({status}): ")), (1, True), r.stdout)
        for state in ("finished", "cancelled"):
            with self.subTest(state):
                r = self.helper("link-pr", str(story_in(state)[0]["id"]), "https://github.com/o/r/pull/1")
                self.assertEqual(r.returncode, 1)
                self.assertTrue(r.stdout.startswith("REFUSED (409): "), r.stdout)

    def write(self, text):
        path = os.path.join(self.tmp, "in.txt")
        with open(path, "w") as f:
            f.write(text)
        return "@" + path

    def test_update_from_file_verbatim(self):
        story, _ = story_in("testing")
        sid = str(story["id"])
        out = self.ok("update", sid, "--description", self.write("line one\nline two\n"),
                      "--acceptance-criteria", "plain")
        self.assertEqual(out.strip(), f"updated story #{sid}: description, acceptance_criteria")
        got = _api("GET", f"/stories/{sid}")
        self.assertEqual((got["description"], got["acceptance_criteria"]), ("line one\nline two\n", "plain"))

    def test_update_refusals(self):
        for state in ("finished", "cancelled"):
            with self.subTest(state):
                story, _ = story_in(state)
                r = self.helper("update", str(story["id"]), "--description", "x")
                self.assertEqual(r.returncode, 1)
                self.assertIn(f"is {state}: finished and cancelled stories are read-only.", r.stderr)
        story, _ = story_in("testing")
        r = self.helper("update", str(story["id"]))
        self.assertEqual(r.returncode, 1)
        self.assertIn("Nothing to update: give at least one field.", r.stderr)

    def test_comment_from_file(self):
        story, _ = story_in("testing")
        self.ok("comment", str(story["id"]), self.write("result:\n  all green\n"))
        self.assertEqual(_api("GET", f"/stories/{story['id']}/comments")[-1]["body"], "result:\n  all green")  # the server trims it


class DprpreviewTest(Shared, ServerCase):
    SCRIPT = DPRPREVIEW

    def test_preflight_table(self):
        block = "only a story in pr_review can be reviewed here"
        nopr = ("BLOCK", "no pull request link")
        rows = [(s, [("BLOCK", block), nopr]) for s in ("draft", "review", "design", "implementation",
                                                         "ready_for_testing", "testing")]
        rows += [("pr_review", [("OK", "pull request can be reviewed"), nopr]),
                 ("finished", [("BLOCK", "nothing to review"), nopr]),
                 ("cancelled", [("BLOCK", "nothing to review"), nopr])]
        for state, expected in rows:
            with self.subTest(state):
                epic_state = "review" if state in ("draft", "review") else "ready"
                self.check_preflight(state, expected, "BLOCKED", epic_state)

    def test_preflight_pull_requests(self):
        ok = ("OK", "its pull request can be reviewed")
        with self.subTest("one"):
            self.check_preflight("pr_review", [ok], "ready.", prs=1)
        with self.subTest("two"):
            self.check_preflight("pr_review", [ok, ("WARN", "several pull requests")], "can proceed", prs=2)
        with self.subTest("three"):
            self.check_preflight("pr_review", [ok, ("WARN", "several pull requests")], "can proceed", prs=3)

    def test_preflight_no_acceptance_criteria(self):
        self.check_preflight("pr_review", [("OK", "can be reviewed"), ("WARN", "no acceptance criteria")],
                             "can proceed", prs=1, ac="")

    def test_comment_from_file(self):
        story, _ = story_in("pr_review")
        path = os.path.join(self.tmp, "c.txt")
        with open(path, "w") as f:
            f.write("findings\n\nnone\n")
        self.ok("comment", str(story["id"]), "@" + path)
        self.assertEqual(_api("GET", f"/stories/{story['id']}/comments")[-1]["body"], "findings\n\nnone")  # the server trims comments


if __name__ == "__main__":
    unittest.main()
