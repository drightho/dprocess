"""Story 135: tests for init/scripts/dpinit.py against the real test server (plus an HTTP stand-in).

Harness contract these tests rely on (ServerCase in harness.py):
- setUp creates self.tmp but nothing inside it: the config directory is not pre-created.
  self.config is <tmp>/config/dprocess/config.json.
- run_helper(url=, config=, xdg=, home=): None unsets DPROCESS_URL / DPROCESS_CONFIG /
  XDG_CONFIG_HOME; the defaults point into self.tmp. It does not require `home` to exist.
"""
import http.server
import json
import os
import socket
import threading
import unittest

from harness import DPINIT, ServerCase

DEFAULT = "http://127.0.0.1:8080"


def dead_url():
    """An address where nothing listens."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"


class StandIn:
    """Answers every GET with a fixed status and body."""

    def __init__(self, status, body):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                data = body.encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.httpd = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class DpinitTest(ServerCase):
    def init(self, *args, **kw):
        return self.run_helper(DPINIT, *args, **kw)

    def stand_in(self, status, body):
        s = StandIn(status, body)
        self.addCleanup(s.close)
        return s.url

    def saved(self):
        with open(self.config) as f:
            return json.load(f)

    def assert_no_traceback(self, r):
        self.assertNotIn("Traceback", r.stderr)

    # AC 5
    def test_show_ok(self):
        r = self.init("show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"DProcess server: {self.url}", r.stdout)
        self.assertIn("DPROCESS_URL", r.stdout)
        self.assertIn("OK", r.stdout)

    def test_check_ok_changes_no_file(self):
        def tree():
            return sorted(os.path.join(d, n) for d, ds, fs in os.walk(self.tmp) for n in ds + fs)

        before = tree()
        r = self.init("check", self.url, url=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("OK", r.stdout)
        self.assertFalse(os.path.exists(self.config))
        self.assertEqual(tree(), before)

    def test_set_saves(self):
        r = self.init("set", self.url, url=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.saved(), {"url": self.url})

    # AC 6
    def test_set_normalises(self):
        for suffix in ("/", "/api/v1", "/api/v1/"):
            with self.subTest(suffix=suffix):
                r = self.init("set", self.url + suffix, url=None)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(self.saved(), {"url": self.url})
                os.remove(self.config)

    def test_set_prints_precedence_note(self):
        r = self.init("set", self.url)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("DPROCESS_URL", r.stdout)
        self.assertIn("precedence", r.stdout)
        r = self.init("set", self.url, url=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("precedence", r.stdout)

    # AC 7
    def test_nothing_listens(self):
        dead = dead_url()
        r = self.init("show", url=dead)
        self.assertEqual(r.returncode, 1)
        self.assertIn("PROBLEM", r.stdout)
        r = self.init("check", dead)
        self.assertEqual(r.returncode, 1)
        self.assertIn("PROBLEM: cannot reach", r.stdout)
        r = self.init("set", dead)
        self.assertEqual(r.returncode, 1)
        self.assertIn("PROBLEM", r.stdout)
        self.assertIn("Not saved.", r.stdout)
        self.assertFalse(os.path.exists(self.config))

    # AC 8
    def test_unhealthy_stand_ins(self):
        for name, (status, body) in {"http500": (500, "boom"), "wrong body": (200, '{"status":"down"}')}.items():
            with self.subTest(name):
                u = self.stand_in(status, body)
                r = self.init("check", u)
                self.assertEqual(r.returncode, 1)
                self.assertIn("PROBLEM", r.stdout)
                r = self.init("set", u)
                self.assertEqual(r.returncode, 1)
                self.assertIn("Not saved.", r.stdout)
                self.assertFalse(os.path.exists(self.config))

    # AC 9
    def test_bare_host_port_rejected(self):
        bare = self.url.removeprefix("http://")
        for cmd in ("check", "set"):
            with self.subTest(cmd):
                r = self.init(cmd, bare)
                self.assertEqual(r.returncode, 1)
                self.assertIn("is not a server URL", r.stdout + r.stderr)
                self.assertFalse(os.path.exists(self.config))

    def test_usage_errors(self):
        for args in (("bogus",), ("check",), ("set",)):
            with self.subTest(args=args):
                self.assertEqual(self.init(*args).returncode, 2)

    # AC 10
    def test_env_beats_saved(self):
        u = self.stand_in(200, '{"status":"ok"}')
        os.makedirs(os.path.dirname(self.config))
        with open(self.config, "w") as f:
            json.dump({"url": u}, f)
        r = self.init("show")
        self.assertIn(f"DProcess server: {self.url}", r.stdout)
        self.assertIn("DPROCESS_URL", r.stdout)

    def test_saved_beats_default(self):
        self.assertEqual(self.init("set", self.url, url=None).returncode, 0)
        r = self.init("show", url=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"DProcess server: {self.url}", r.stdout)
        self.assertIn(self.config, r.stdout)

    def test_default(self):
        r = self.init("show", url=None)  # exit code not asserted: 127.0.0.1:8080 may or may not answer
        self.assertIn(f"DProcess server: {DEFAULT}", r.stdout)
        self.assertIn("from: the built-in default", r.stdout)

    # AC 11
    def test_dprocess_config_decides(self):
        # Intent: DPROCESS_CONFIG beats XDG_CONFIG_HOME, which is set (to a path under tmp) by default.
        xdg = os.path.join(self.tmp, "xdgdir")
        other = os.path.join(self.tmp, "elsewhere", "c.json")
        self.assertEqual(self.init("set", self.url, url=None, config=other, xdg=xdg).returncode, 0)
        self.assertFalse(os.path.exists(xdg))
        with open(other) as f:
            self.assertEqual(json.load(f), {"url": self.url})
        self.assertFalse(os.path.exists(self.config))
        r = self.init("show", url=None, config=other)
        self.assertIn(f"DProcess server: {self.url}", r.stdout)
        self.assertIn(other, r.stdout)

    def test_xdg_config_home(self):
        xdg = os.path.join(self.tmp, "xdgdir")
        home = os.path.join(self.tmp, "homedir")
        want = os.path.join(xdg, "dprocess", "config.json")
        r = self.init("set", self.url, url=None, config=None, xdg=xdg, home=home)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(want) as f:
            self.assertEqual(json.load(f), {"url": self.url})
        self.assertFalse(os.path.exists(os.path.join(home, ".config")))
        r = self.init("show", url=None, config=None, xdg=xdg, home=home)
        self.assertIn(want, r.stdout)

    def test_home_config(self):
        home = os.path.join(self.tmp, "homedir")
        want = os.path.join(home, ".config", "dprocess", "config.json")
        r = self.init("set", self.url, url=None, config=None, xdg=None, home=home)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(want) as f:
            self.assertEqual(json.load(f), {"url": self.url})
        r = self.init("show", url=None, config=None, xdg=None, home=home)
        self.assertIn(want, r.stdout)

    # AC 12
    def test_corrupt_config_falls_back(self):
        os.makedirs(os.path.dirname(self.config))
        for name, content in {"invalid json": "{nope", "empty": "", "array": "[1, 2]",
                              "string": '"http://x"', "no url": '{"other": 1}'}.items():
            with self.subTest(name):
                with open(self.config, "w") as f:
                    f.write(content)
                r = self.init("show", url=None)
                self.assert_no_traceback(r)
                self.assertIn(f"DProcess server: {DEFAULT}", r.stdout)
                self.assertIn("from: the built-in default", r.stdout)


if __name__ == "__main__":
    unittest.main()
