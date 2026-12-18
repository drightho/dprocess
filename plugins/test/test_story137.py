"""Story 137: static consistency checks over the plugin's files (plugins/dprocess/).

The checks are pure functions of text/paths so that the self-tests (class SelfTests) can prove
they detect violations on synthetic input. No DProcess server is started; the only request sent
anywhere is dpinit's read-only health check to 127.0.0.1:8080 in the default URL cases.
"""
import ast
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
PLUGIN = os.path.join(REPO, "plugins", "dprocess")
SKILLS = os.path.join(PLUGIN, "skills")
DEFAULT = "http://127.0.0.1:8080"
DEAD = "http://127.0.0.1:9"

# skill folder -> its helper script
SCRIPTS = {"implement-story": "dpstory.py", "test-story": "dptest.py", "review-pr": "dprpreview.py",
           "design-story": "dpdesign.py", "review-story": "dpreview.py",
           "complete-story-lifecycle": "dplifecycle.py", "init": "dpinit.py"}


def script_path(skill):
    return os.path.join(SKILLS, skill, "scripts", SCRIPTS[skill])


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def skill_md(skill):
    return os.path.join(SKILLS, skill, "SKILL.md")


# ---- 1/2: commands and options ------------------------------------------------------------

def parse_invocations(text):
    """-> (mapping {'DP'|'INIT': script file}, [(line, var, cmd, [options])])."""
    mapping = {m.group(1): m.group(2) for m in re.finditer(
        r'^(DP|INIT)="python3 \$\{CLAUDE_SKILL_DIR\}/scripts/(\w+\.py)"', text, re.M)}
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        for m in re.finditer(r"\$(DP|INIT)[ \t]+([a-z][a-z0-9-]*)", line):
            rest = line[m.end():]
            rest = re.split(r"`|#|\$(?:DP|INIT)\b", rest)[0]
            rest = re.sub(r'"[^"]*"?|\'[^\']*\'?', " ", rest)
            found.append((n, m.group(1), m.group(2), re.findall(r"(?<![\w-])(--[a-z][\w-]*)", rest)))
    return mapping, found


def check_invocations(skill, text, help_fn, init_cmds):
    """help_fn(script, cmd) -> (exit code, help text); init_cmds: dpinit's commands."""
    mapping, found = parse_invocations(text)
    problems = []
    for n, var, cmd, opts in found:
        script = mapping.get(var)
        if script is None:
            problems.append(f"{skill}:{n}: ${var} {cmd}: no {var}= line maps it to a script")
        elif var == "INIT":
            if cmd not in init_cmds:
                problems.append(f"{skill}:{n}: $INIT {cmd}: not a dpinit command ({sorted(init_cmds)})")
            for o in opts:
                problems.append(f"{skill}:{n}: $INIT {cmd} {o}: dpinit takes no options")
        else:
            rc, out = help_fn(script, cmd)
            if rc != 0:
                problems.append(f"{skill}:{n}: $DP {cmd}: no such command in {script} (exit {rc})")
                continue
            for o in opts:
                if not re.search(r"(?<![\w-])" + re.escape(o) + r"(?![\w-])", out):
                    problems.append(f"{skill}:{n}: $DP {cmd} {o}: option not in `{cmd} --help` of {script}")
    return problems


_help_cache = {}


def real_help(script, cmd):
    key = (script, cmd)
    if key not in _help_cache:
        skill = next(k for k, v in SCRIPTS.items() if v == script)
        r = subprocess.run([sys.executable, "-I", "-B", script_path(skill), cmd, "--help"],
                           capture_output=True, text=True, timeout=30)
        _help_cache[key] = (r.returncode, r.stdout + r.stderr)
    return _help_cache[key]


def dpinit_commands():
    doc = ast.get_docstring(ast.parse(read(script_path("init")))) or ""
    return set(re.findall(r"dpinit\.py\s+([a-z]+)", doc))


# ---- 3/5: references ----------------------------------------------------------------------

def scan_references(label, text, kind, own, skills, scripts):
    """kind: 'skill' (SKILL.md), 'script' or 'agent'. own: the skill folder (None for the agent).
    -> ["label:line: problem"]."""
    out = []
    others = [s for s in skills if s != own]
    other_scripts = [s for s in scripts if s != SCRIPTS.get(own)]
    names = "|".join(map(re.escape, others))

    def add(n, msg):
        out.append(f"{label}:{n}: {msg}")

    for n, line in enumerate(text.splitlines(), 1):
        if others and re.search(rf"skills/(?:{names})/|(?<![\w-])(?:{names})/scripts/|\.\./(?:{names})/", line):
            add(n, "path into another skill's folder")
        if kind in ("skill", "agent"):
            for s in other_scripts if kind == "skill" else scripts:
                if re.search(rf"(?<![\w.-]){re.escape(s)}\b", line):
                    add(n, f"names the script {s}")
        if "../" in line:
            add(n, "relative path climbing out (../)")
        if "plugins/" in line:
            add(n, "path into this repository (plugins/)")
        for m in re.finditer(r"\$\{CLAUDE_(SKILL_DIR|PLUGIN_ROOT)\}((?:/[^\s\"'`)]*)?)", line):
            base = f"skills/{own}" if m.group(1) == "SKILL_DIR" else ""
            if posixpath.normpath(posixpath.join(base, m.group(2).lstrip("/"))).startswith(".."):
                add(n, f"{m.group(0)} resolves outside the plugin")
    if kind == "script":
        stems = {s[:-3] for s in scripts}
        for node in ast.walk(ast.parse(text)):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for mod in mods:
                if mod.split(".")[0] in stems:
                    add(node.lineno, f"imports another skill's module {mod}")
            if isinstance(node, ast.ImportFrom) and node.module == "sys" and any(a.name == "path" for a in node.names):
                add(node.lineno, "touches sys.path")
            if isinstance(node, ast.Attribute) and node.attr == "path" and \
                    isinstance(node.value, ast.Name) and node.value.id == "sys":
                add(node.lineno, "touches sys.path")
    return out


def checked_files(plugin=PLUGIN):
    """[(relative path, text, kind, own skill)] for every text file under plugin."""
    files = []
    for root, dirs, names in os.walk(plugin):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in names:
            path = os.path.join(root, name)
            try:
                text = read(path)
            except UnicodeDecodeError:
                continue
            rel = os.path.relpath(path, plugin)
            parts = rel.split(os.sep)
            own = parts[1] if parts[0] == "skills" else None
            kind = "skill" if name == "SKILL.md" else "script" if name.endswith(".py") else "agent" if parts[0] == "agents" else "other"
            files.append((rel, text, kind, own))
    return files


def missing_skill_dir_paths(skill, skill_dir, text):
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for m in re.finditer(r"\$\{CLAUDE_SKILL_DIR\}/([^\s\"'`)]+)", line):
            rel = m.group(1).rstrip(".,;:")
            if not os.path.exists(os.path.join(skill_dir, rel)):
                out.append(f"{skill}/SKILL.md:{n}: ${{CLAUDE_SKILL_DIR}}/{rel} does not exist")
    return out


# ---- 4: front matter ----------------------------------------------------------------------

def check_front_matter(label, text, expected_name):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return [f"{label}: no front matter"]
    fields = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"([\w-]+):\s*(.*)$", line)
        if m:
            fields[m.group(1)] = m.group(2).strip()
    else:
        return [f"{label}: front matter is not closed"]
    out = []
    if fields.get("name") != expected_name:
        out.append(f"{label}: name is {fields.get('name')!r}, expected {expected_name!r}")
    if not fields.get("description"):
        out.append(f"{label}: empty or missing description")
    return out


# ---- 6: stdlib only -----------------------------------------------------------------------

def non_stdlib_imports(label, source):
    out = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            mods = [node.module or ""] if node.level == 0 else ["." * node.level]
        else:
            continue
        out += [f"{label}:{node.lineno}: imports {m}" for m in mods if m.split(".")[0] not in sys.stdlib_module_names]
    return out


# ---- 2: URL precedence --------------------------------------------------------------------

def run_url(skill, env):
    """The URL the skill's script chose, in a clean environment."""
    path = script_path(skill)
    if skill == "init":
        cmd = [sys.executable, "-I", "-B", path, "show"]
    else:
        code = ("import importlib.util,sys;s=importlib.util.spec_from_file_location('h',sys.argv[1]);"
                "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);print(m.BASE)")
        cmd = [sys.executable, "-I", "-B", "-c", code, path]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60, cwd=tempfile.gettempdir())
    first = r.stdout.splitlines()[0] if r.stdout else ""
    return first[len("DProcess server: "):] if skill == "init" and first.startswith("DProcess server: ") else \
        (first if skill != "init" else f"<no URL line: {r.stdout!r} {r.stderr!r}>")


def url_cases(tmp):
    """[(case, env, expected URL)]. Each env is built from scratch under tmp."""
    n = [0]

    def env(config=None, xdg=None, home=None, url=None, **files):
        """files: where to write a config: {'at': path, 'content': text}."""
        n[0] += 1
        d = os.path.join(tmp, f"c{n[0]}")
        e = {"PATH": os.environ.get("PATH", ""), "HOME": home if home is not None else os.path.join(d, "home")}
        os.makedirs(e["HOME"], exist_ok=True)
        for k, v in (("DPROCESS_CONFIG", config), ("XDG_CONFIG_HOME", xdg), ("DPROCESS_URL", url)):
            if v is not None:
                e[k] = v
        return e

    def put(path, content):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content if isinstance(content, str) else json.dumps(content))
        return path

    def cfg(name):
        return os.path.join(tmp, name, "config.json")

    cases = [("1 nothing set", env(), DEFAULT),
             ("2 DPROCESS_URL with trailing /", env(url=DEAD + "/"), DEAD)]
    c = put(cfg("c3"), {"url": f"  {DEAD}1/ "})
    cases.append(("3 DPROCESS_CONFIG, whitespace and trailing /", env(config=c), DEAD + "1"))
    cases.append(("4 DPROCESS_URL beats config", env(config=c, url=DEAD + "2"), DEAD + "2"))
    x = os.path.join(tmp, "x5")
    put(os.path.join(x, "dprocess", "config.json"), {"url": DEAD + "3"})
    cases.append(("5 XDG_CONFIG_HOME/dprocess/config.json", env(xdg=x), DEAD + "3"))
    h = os.path.join(tmp, "h6")
    put(os.path.join(h, ".config", "dprocess", "config.json"), {"url": DEAD + "4"})
    cases.append(("6 $HOME/.config/dprocess/config.json", env(home=h), DEAD + "4"))
    cases.append(("7 DPROCESS_CONFIG beats XDG_CONFIG_HOME", env(config=c, xdg=x), DEAD + "1"))
    cases.append(("8 XDG_CONFIG_HOME set, file only under HOME", env(xdg=os.path.join(tmp, "empty8"), home=h), DEFAULT))
    cases.append(("9a DPROCESS_URL='' is unset", env(url="", config=c), DEAD + "1"))
    cases.append(("9b DPROCESS_CONFIG='' falls through to XDG", env(config="", xdg=x), DEAD + "3"))
    for i, (what, content) in enumerate([("invalid JSON", "{nope"), ("empty file", ""), ("JSON array", "[1]"),
                                          ("JSON string", '"http://x"'), ("object without url", "{}")]):
        cases.append((f"10 corrupt config: {what}", env(config=put(cfg(f"c10_{i}"), content)), DEFAULT))
    return cases


def url_failures(cases, skills, get_url):
    """get_url(skill, env) -> URL. Names every skill whose URL differs from the expected one."""
    return [f"{case}: {skill} ({SCRIPTS[skill]}): got {got!r}, expected {want!r}"
            for case, env, want in cases for skill in skills
            if (got := get_url(skill, env)) != want]


class Checks(unittest.TestCase):
    """The checks run against the real plugin."""

    def test_helper_commands_and_options_exist(self):  # AC 1, 2
        problems = []
        for skill in SCRIPTS:
            problems += check_invocations(skill, read(skill_md(skill)), real_help, dpinit_commands())
        self.assertEqual(problems, [])

    def test_every_skill_maps_its_own_script(self):
        for skill, script in SCRIPTS.items():
            with self.subTest(skill=skill):
                mapping, _ = parse_invocations(read(skill_md(skill)))
                self.assertEqual(list(mapping.values()), [script])

    def test_url_precedence_is_the_same_in_all_seven_scripts(self):  # AC 3
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(url_failures(url_cases(tmp), SCRIPTS, run_url), [])

    def test_no_references_outside_the_skill(self):  # AC 4
        skills, scripts = list(SCRIPTS), list(SCRIPTS.values())
        files = checked_files()
        self.assertGreater(len(files), 14)
        problems = []
        for rel, text, kind, own in files:
            problems += scan_references(rel, text, kind, own, skills, scripts)
        self.assertEqual(problems, [])

    def test_skill_dir_paths_exist(self):  # AC 5
        for skill in SCRIPTS:
            with self.subTest(skill=skill):
                self.assertEqual(missing_skill_dir_paths(skill, os.path.join(SKILLS, skill), read(skill_md(skill))), [])

    def test_front_matter(self):  # AC 6
        problems = []
        for skill in SCRIPTS:
            problems += check_front_matter(f"{skill}/SKILL.md", read(skill_md(skill)), skill)
        problems += check_front_matter("agents/fresh-eyes.md", read(os.path.join(PLUGIN, "agents", "fresh-eyes.md")), "fresh-eyes")
        self.assertEqual(problems, [])

    def test_plugin_and_marketplace_json(self):  # AC 7
        plugin = json.loads(read(os.path.join(PLUGIN, ".claude-plugin", "plugin.json")))
        json.loads(read(os.path.join(REPO, ".claude-plugin", "marketplace.json")))
        self.assertTrue(os.path.isfile(os.path.join(PLUGIN, plugin["icon"])), plugin["icon"])

    def test_claude_plugin_validate(self):  # AC 8
        if not shutil.which("claude"):
            self.skipTest("the claude CLI is not on the PATH")
        for target in ("./plugins/dprocess", "."):
            with self.subTest(target=target):
                r = subprocess.run(["claude", "plugin", "validate", target], cwd=REPO, capture_output=True, text=True, timeout=120)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_scripts_compile_and_use_only_the_stdlib(self):  # AC 9
        self.assertGreaterEqual(sys.version_info, (3, 12))
        for skill in SCRIPTS:
            with self.subTest(skill=skill):
                path = script_path(skill)
                compile(read(path), path, "exec")
                self.assertEqual(non_stdlib_imports(SCRIPTS[skill], read(path)), [])

    def test_this_module_never_starts_the_harness_server(self):  # AC 10
        tree = ast.parse(read(__file__))
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertNotIn("harness", imported)
        self.assertEqual(non_stdlib_imports("test_story137.py", read(__file__)), [])


class SelfTests(unittest.TestCase):
    """The checks must detect violations on synthetic input (no real file is modified)."""

    def test_unknown_command_and_option_in_a_real_skill(self):
        text = read(skill_md("implement-story"))
        self.assertEqual(check_invocations("implement-story", text, real_help, set()), [])
        bad = check_invocations("implement-story", text + "\n$DP nosuch 1\n", real_help, set())
        self.assertTrue(len(bad) == 1 and "implement-story" in bad[0] and "nosuch" in bad[0], bad)
        bad = check_invocations("implement-story", text + "\n$DP move 1 --nosuch x\n", real_help, set())
        self.assertTrue(len(bad) == 1 and all(w in bad[0] for w in ("implement-story", "move", "--nosuch")), bad)

    def test_parsing_ignores_comments_quotes_and_later_backticks(self):
        text = 'DP="python3 ${CLAUDE_SKILL_DIR}/scripts/a.py"\n$DP move 1 --reason "see --fake" # --other\nrun `$DP show 1` or --prose\n'
        mapping, found = parse_invocations(text)
        self.assertEqual(mapping, {"DP": "a.py"})
        self.assertEqual([(c, o) for _, _, c, o in found], [("move", ["--reason"]), ("show", [])])

    def test_init_commands_and_options(self):
        text = 'INIT="python3 ${CLAUDE_SKILL_DIR}/scripts/dpinit.py"\n$INIT show\n$INIT bogus\n$INIT set --x URL\n'
        bad = check_invocations("init", text, None, {"show", "set", "check"})
        self.assertEqual(len(bad), 2, bad)
        self.assertIn("bogus", bad[0])
        self.assertIn("--x", bad[1])
        self.assertEqual(dpinit_commands(), {"show", "check", "set"})
        self.assertTrue(check_invocations("s", "$DP show 1\n", None, set()))  # no DP= line

    def test_url_difference_names_helper_and_case(self):
        cases = [("case A", {"k": 1}, "u1"), ("case B", {"k": 2}, "u2")]
        fake = lambda skill, env: "wrong" if (skill, env["k"]) == ("review-pr", 2) else f"u{env['k']}"
        bad = url_failures(cases, SCRIPTS, fake)
        self.assertEqual(len(bad), 1)
        self.assertTrue(all(w in bad[0] for w in ("case B", "review-pr", "dprpreview.py")), bad)

    def test_url_cases_are_clean_and_cover_the_ten_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            cases = url_cases(tmp)
            self.assertEqual({c[0].split()[0].rstrip("ab") for c in cases}, {str(i) for i in range(1, 11)})
            allowed = {"PATH", "HOME", "DPROCESS_CONFIG", "DPROCESS_URL", "XDG_CONFIG_HOME"}
            real = {k: os.environ[k] for k in ("HOME", "XDG_CONFIG_HOME", "DPROCESS_CONFIG", "DPROCESS_URL") if os.environ.get(k)}
            for case, env, _ in cases:
                self.assertIn("PATH", env, case)
                self.assertLessEqual(set(env), allowed, case)
                for k in ("HOME", "DPROCESS_CONFIG", "XDG_CONFIG_HOME"):
                    if env.get(k):
                        self.assertTrue(os.path.abspath(env[k]).startswith(tmp + os.sep), f"{case}: {k}={env[k]}")
                for k, v in real.items():
                    self.assertNotEqual(env.get(k), v, f"{case}: real {k} carried over")

    def reference_problems(self, text, kind="skill", own="init"):
        return scan_references("f", text, kind, own, list(SCRIPTS), list(SCRIPTS.values()))

    def test_reference_violations_are_detected_with_line_numbers(self):
        for text in ("see skills/review-pr/SKILL.md", "run review-pr/scripts/x", "cd ../review-pr/", "x\n../y",
                     "plugins/dprocess/x", "python3 ${CLAUDE_SKILL_DIR}/../x.py", "${CLAUDE_PLUGIN_ROOT}/../x",
                     "${CLAUDE_SKILL_DIR}/../../../x", "ok\n$DP via dpstory.py"):
            with self.subTest(text=text):
                bad = self.reference_problems(text)
                self.assertTrue(bad and all(b.startswith("f:") for b in bad), bad)
        self.assertTrue(self.reference_problems("ok\n../x")[0].startswith("f:2:"))

    def test_reference_allowed_things_pass(self):
        ok = ("/dprocess:design-story and `/dprocess:init`\npython3 ${CLAUDE_SKILL_DIR}/scripts/dpinit.py\n"
              "${CLAUDE_PLUGIN_ROOT}/assets/icon.png\n@/tmp/d.md $TMPDIR/x ~/.config/dprocess/config.json "
              "$XDG_CONFIG_HOME/dprocess/config.json CLAUDE.md README.md git diff master...HEAD")
        self.assertEqual(self.reference_problems(ok), [])
        self.assertEqual(self.reference_problems("# like the init skill's dpstory.py (same file)\n", "script"), [])

    def test_script_import_and_sys_path_violations(self):
        for src in ("import dpstory", "from dptest import x", "import sys\nsys.path.insert(0, '.')", "import sys\nsys.path = []", "from sys import path"):
            with self.subTest(src=src):
                self.assertEqual(len(self.reference_problems(src, "script")), 1)
        self.assertEqual(self.reference_problems("import os, json\nfrom urllib.parse import urlparse", "script"), [])

    def test_agent_must_not_name_any_helper(self):
        for own_name in SCRIPTS.values():
            self.assertTrue(scan_references("a", f"use {own_name}", "agent", None, list(SCRIPTS), list(SCRIPTS.values())))
        self.assertEqual(scan_references("a", "no helpers here", "agent", None, list(SCRIPTS), list(SCRIPTS.values())), [])

    def test_checked_files_skips_pycache_and_binary(self):
        with tempfile.TemporaryDirectory() as d:
            for rel, data in (("skills/a/scripts/x.py", b"import os\n"), ("skills/a/scripts/__pycache__/x.py", b"import dpstory\n"),
                              ("assets/icon.png", b"\x89PNG\xff\xfe\x00")):
                os.makedirs(os.path.join(d, os.path.dirname(rel)), exist_ok=True)
                with open(os.path.join(d, rel), "wb") as f:
                    f.write(data)
            self.assertEqual([f[0] for f in checked_files(d)], [os.path.join("skills", "a", "scripts", "x.py")])

    def test_missing_skill_dir_path(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "scripts"))
            open(os.path.join(d, "scripts", "a.py"), "w").close()
            self.assertEqual(missing_skill_dir_paths("sk", d, "run ${CLAUDE_SKILL_DIR}/scripts/a.py."), [])
            bad = missing_skill_dir_paths("sk", d, "x\nrun ${CLAUDE_SKILL_DIR}/scripts/gone.py")
            self.assertTrue(len(bad) == 1 and bad[0].startswith("sk/SKILL.md:2:") and "scripts/gone.py" in bad[0], bad)

    def test_front_matter_violations(self):
        good = "---\nname: x\ndescription: d\n---\nbody"
        self.assertEqual(check_front_matter("f", good, "x"), [])
        for text, word in ((good, "name"), ("no front matter", "front matter"), ("---\nname: x\n---\n", "description"),
                           ("---\nname: x\ndescription:   \n---\n", "description"), ("---\nname: x\ndescription: d\n", "closed")):
            with self.subTest(text=text):
                bad = check_front_matter("f", text, "y" if text is good else "x")
                self.assertTrue(bad and word in bad[0] and "f" in bad[0], bad)

    def test_non_stdlib_import_is_named(self):
        bad = non_stdlib_imports("s.py", "import json\nimport requests\nfrom yaml.x import y\nfrom . import z")
        self.assertEqual([b.split()[-1] for b in bad], ["requests", "yaml.x", "."])
        self.assertTrue(all(b.startswith("s.py:") for b in bad))
        self.assertEqual(non_stdlib_imports("s.py", "import os\nfrom urllib.request import urlopen"), [])


if __name__ == "__main__":
    unittest.main()
