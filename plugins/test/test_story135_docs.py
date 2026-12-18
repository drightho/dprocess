"""Story 135: Makefile, docs and layout of the plugin test suite."""
import os
import re
import shutil
import subprocess
import unittest

from harness import ROOT


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class MakefileTest(unittest.TestCase):
    def test_phony_lists_plugin_test(self):
        phony = re.search(r"^\.PHONY:(.*)$", read("Makefile"), re.M).group(1).split()
        self.assertIn("plugin-test", phony)

    def test_check_depends_on_plugin_test(self):
        m = re.search(r"^check:(.*)$", read("Makefile"), re.M)
        self.assertIn("plugin-test", m.group(1).split())

    def test_plugin_test_target_runs_discover(self):
        m = re.search(r"^plugin-test:[^\n]*\n((?:\t[^\n]*\n?)+)", read("Makefile"), re.M)
        self.assertIsNotNone(m, "no plugin-test target")
        self.assertIn("unittest discover -s plugins/test", m.group(1))


class DocsTest(unittest.TestCase):
    def section(self, text, heading):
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
        self.assertIsNotNone(level, f"no section {heading!r}")
        return "\n".join(body)

    def test_readme_development_lists_target(self):
        self.assertIn("make plugin-test", self.section(read("README.md"), "Development"))

    def test_readme_plugin_section_points_at_tests(self):
        s = self.section(read("README.md"), "Claude Code plugin")
        self.assertIn("plugins/test", s)
        self.assertIn("make plugin-test", s)

    def test_claude_md_skills_requires_tests(self):
        s = self.section(read("CLAUDE.md"), "Skills")
        self.assertIn("plugins/test", s)
        self.assertRegex(s, r"(?i)helper")
        self.assertRegex(s, r"(?i)\btests?\b")


class LayoutTest(unittest.TestCase):
    def test_tests_outside_plugin_folder(self):
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "plugins", "test", "harness.py")))
        self.assertFalse(os.path.exists(os.path.join(ROOT, "plugins", "dprocess", "test")))

    def test_harness_stops_server_at_exit(self):
        self.assertIn("atexit", read("plugins", "test", "harness.py"))

    @unittest.skipUnless(shutil.which("claude"), "claude CLI not installed")
    def test_plugin_validates(self):
        for target in ("./plugins/dprocess", "."):
            with self.subTest(target):
                r = subprocess.run(["claude", "plugin", "validate", target], cwd=ROOT,
                                   capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
