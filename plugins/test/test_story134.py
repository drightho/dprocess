"""Story 134: design-story and review-story helpers get their own `find`.

NOTE: meant to move onto the plugin test harness of story 135 (plugins/test) when it lands.

Run: python3 -m unittest discover plugins/test
Starts a real DProcess server (built from this checkout) on a temp SQLite file.
"""
import ast
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PLUGIN = os.path.join(ROOT, "plugins", "dprocess")
SKILLS = os.path.join(PLUGIN, "skills")
DPSTORY = os.path.join(SKILLS, "implement-story", "scripts", "dpstory.py")
DPDESIGN = os.path.join(SKILLS, "design-story", "scripts", "dpdesign.py")
DPREVIEW = os.path.join(SKILLS, "review-story", "scripts", "dpreview.py")
DPINIT = os.path.join(SKILLS, "init", "scripts", "dpinit.py")
DESIGN_MD = os.path.join(SKILLS, "design-story", "SKILL.md")
REVIEW_MD = os.path.join(SKILLS, "review-story", "SKILL.md")
PLUGIN_JSON = os.path.join(PLUGIN, ".claude-plugin", "plugin.json")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def docstring(path):
    return ast.get_docstring(ast.parse(read(path))) or ""


class ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="dp134-")
        binary = os.path.join(cls.tmp, "dprocess")
        subprocess.run(["go", "build", "-o", binary, "./cmd/dprocess"], cwd=ROOT, check=True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        cls.url = f"http://127.0.0.1:{port}"
        env = {k: v for k, v in os.environ.items() if k != "DPROCESS_GITHUB_SYNC"}
        cls.server = subprocess.Popen(
            [binary, "-db", os.path.join(cls.tmp, "x.db"), "-addr", f"127.0.0.1:{port}"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 20
        while True:
            try:
                urllib.request.urlopen(cls.url + "/api/v1/health", timeout=1).read()
                break
            except OSError:
                if time.time() > deadline or cls.server.poll() is not None:
                    cls.tearDownClass()
                    raise RuntimeError("server did not start")
                time.sleep(0.1)
        cls.seed()

    @classmethod
    def tearDownClass(cls):
        srv = getattr(cls, "server", None)
        if srv and srv.poll() is None:
            srv.terminate()
            try:
                srv.wait(10)
            except subprocess.TimeoutExpired:
                srv.kill()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def post(cls, path, body):
        req = urllib.request.Request(cls.url + "/api/v1" + path, data=json.dumps(body).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req, timeout=10).read())

    @classmethod
    def seed(cls):
        for pname, epics in {"Alpha Project": {"Login epic": ["Fix LOGIN bug", "login page", "Export report"]},
                             "Beta Project": {"Billing": ["Invoice Login link", "Refund flow"]}}.items():
            p = cls.post("/projects", {"name": pname})
            for ename, stories in epics.items():
                e = cls.post(f"/projects/{p['id']}/epics", {"name": ename})
                for sname in stories:
                    cls.post(f"/epics/{e['id']}/stories", {"name": sname})

    def run_script(self, script, *args):
        env = {k: v for k, v in os.environ.items() if k not in ("DPROCESS_CONFIG", "XDG_CONFIG_HOME")}
        env["DPROCESS_URL"] = self.url
        r = subprocess.run([sys.executable, script, *args], capture_output=True, text=True, env=env, timeout=60)
        return r.returncode, r.stdout, r.stderr


class FindTests(ServerCase):
    def check(self, script, text):
        want = self.run_script(DPSTORY, "find", text)
        self.assertEqual(want[0], 0)
        got = self.run_script(script, "find", text)
        self.assertEqual(got, want)
        self.assertEqual(got[2], "")
        return got[1]

    def each(self, text):
        return [self.check(DPDESIGN, text), self.check(DPREVIEW, text)]

    def test_several_matches_any_case(self):
        for text in ("login", "LOGIN", "LoGiN"):
            for out in self.each(text):
                self.assertEqual(len(out.strip().splitlines()), 3, out)
                self.assertRegex(out, r"#\d+\s+\w+\s+Fix LOGIN bug   \(epic: Login epic \[\w+\], project: Alpha Project\)")

    def test_empty_text_lists_all(self):
        for out in self.each(""):
            self.assertEqual(len(out.strip().splitlines()), 5, out)

    def test_no_match(self):
        for out in self.each("zzz-nothing"):
            self.assertEqual(out, "no story matches\n")


class DocstringTests(unittest.TestCase):
    def test_usage_lists_find(self):
        for path in (DPDESIGN, DPREVIEW):
            self.assertRegex(docstring(path), r"find TEXT", path)

    def test_help_lists_find(self):
        for path in (DPDESIGN, DPREVIEW):
            r = subprocess.run([sys.executable, path, "--help"], capture_output=True, text=True)
            self.assertIn("find TEXT", r.stdout)

    def test_dpreview_precedence_wording(self):
        d = docstring(DPREVIEW)
        self.assertNotIn("implement-story", d)
        self.assertIn("same precedence as the other dprocess helpers", d)

    def test_dpinit_does_not_single_out_dpstory(self):
        d = docstring(DPINIT)
        self.assertNotIn("dpstory", d)
        self.assertRegex(d, r"(?i)every .*helper")


class SkillMdTests(unittest.TestCase):
    HELPERS = {"implement-story": "dpstory.py", "test-story": "dptest.py", "review-pr": "dprpreview.py",
               "design-story": "dpdesign.py", "review-story": "dpreview.py",
               "complete-story-lifecycle": "dplifecycle.py", "init": "dpinit.py"}

    def test_find_in_helper_block_and_step_1(self):
        for path in (DESIGN_MD, REVIEW_MD):
            text = read(path)
            self.assertNotIn("dpstory.py", text, path)
            self.assertRegex(text, r'(?m)^\$DP find "', path)  # helper block
            prose = re.sub(r"```.*?```", "", text, flags=re.S)
            self.assertRegex(prose, r"\$DP find", path)  # step 1 uses it
            self.assertRegex(prose, r"(?is)ask the user if several stories match", path)

    def test_no_skill_names_another_skills_helper(self):
        for skill, own in self.HELPERS.items():
            text = read(os.path.join(SKILLS, skill, "SKILL.md"))
            for other in self.HELPERS.values():
                if other != own:
                    self.assertNotIn(other, text, f"{skill}/SKILL.md names {other}")

    def test_no_cross_skill_paths(self):
        bad = []
        for dirpath, dirs, files in os.walk(PLUGIN):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for fn in files:
                if not fn.endswith((".md", ".py", ".json")):
                    continue
                path = os.path.join(dirpath, fn)
                rel = os.path.relpath(path, SKILLS)
                own = rel.split(os.sep)[0] if not rel.startswith("..") else None
                for m in re.finditer(r"\.\./([a-z][a-z-]*)/|skills/([a-z][a-z-]*)/", read(path)):
                    name = m.group(1) or m.group(2)
                    if name != own:
                        bad.append(f"{rel}: {m.group(0)}")
        self.assertEqual(bad, [])


class RepoDocTests(unittest.TestCase):
    def skills_paragraph(self):
        m = re.search(r"## Skills\n(.*?)(?:\n## |\Z)", read(os.path.join(ROOT, "CLAUDE.md")), re.S)
        return m.group(1)

    def test_claude_md_skills(self):
        p = self.skills_paragraph()
        self.assertNotIn("also used by the other skills for", p)
        self.assertNotRegex(p, r"`dpstory.py` reads the same file")
        self.assertNotIn("in both", p)
        self.assertRegex(p, r"(?i)every (skill's )?helper reads")
        self.assertRegex(p, r"(?is)config path and precedence.{0,40}in step in all")

    def test_readme_does_not_contradict(self):
        self.assertNotRegex(read(os.path.join(ROOT, "README.md")), r"(?i)dpstory\.py[^\n]*\bfind\b[^\n]*other skills|other skills[^\n]*dpstory\.py[^\n]*\bfind\b")


class PluginVersionTests(unittest.TestCase):
    @staticmethod
    def tup(v):
        return tuple(int(x) for x in v.split("."))

    def test_version_bumped(self):
        try:
            base = subprocess.run(["git", "merge-base", "HEAD", "master"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
            old = subprocess.run(["git", "show", f"{base}:plugins/dprocess/.claude-plugin/plugin.json"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        except (subprocess.CalledProcessError, OSError):
            self.skipTest("no git merge-base with master")
        new = json.loads(read(PLUGIN_JSON))["version"]
        self.assertRegex(new, r"^\d+\.\d+\.\d+$")
        if base == subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip():
            self.skipTest("HEAD is the merge-base: nothing to compare")
        self.assertGreater(self.tup(json.loads(read(PLUGIN_JSON))["version"]), self.tup(json.loads(old)["version"]))

    @unittest.skipUnless(shutil.which("claude"), "claude CLI not installed")
    def test_validate(self):
        for target in ("./plugins/dprocess", "."):
            r = subprocess.run(["claude", "plugin", "validate", target], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
