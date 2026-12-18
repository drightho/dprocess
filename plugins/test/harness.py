"""Test harness for the plugin's helper scripts (stdlib only).

One DProcess server, built from this checkout, serves the whole test run. It is
started by the first ServerCase.setUpClass that asks for it and stopped (and its
temp directory removed) at exit. Tests make their own data with make_project,
make_epic and make_story, and run helper scripts with run_helper.

Run: make plugin-test   (python3 -m unittest discover -s plugins/test)
"""
import atexit
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SKILLS = os.path.join(ROOT, "plugins", "dprocess", "skills")
DPINIT = os.path.join(SKILLS, "init", "scripts", "dpinit.py")

_UNSET = object()
_server = {"proc": None, "url": None, "tmp": None}
_scratch = []


def _cleanup():
    proc = _server["proc"]
    if proc is not None and proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    for d in [_server["tmp"], *_scratch]:
        if d:
            shutil.rmtree(d, ignore_errors=True)


atexit.register(_cleanup)


def _log(tmp):
    try:
        with open(os.path.join(tmp, "server.log"), errors="replace") as f:
            return f.read()
    except OSError:
        return "(no log)"


def server_url():
    """URL of the shared test server; builds and starts it on first use."""
    if _server["url"]:
        return _server["url"]
    tmp = _server["tmp"] = tempfile.mkdtemp(prefix="dprocess-plugin-test-")
    binary = os.path.join(tmp, "dprocess")
    build = subprocess.run(["go", "build", "-o", binary, "./cmd/dprocess"], cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if build.returncode != 0:
        raise RuntimeError("go build failed:\n" + build.stdout)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = {k: v for k, v in os.environ.items()
           if k in ("PATH", "TMPDIR", "TZ", "LANG", "LC_ALL")}
    env["HOME"] = tmp
    with open(os.path.join(tmp, "server.log"), "wb") as log:
        proc = _server["proc"] = subprocess.Popen(
            [binary, "-addr", f"127.0.0.1:{port}", "-db", os.path.join(tmp, "dprocess.db")],
            env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    deadline = time.time() + 30
    while True:
        try:
            with urllib.request.urlopen(url + "/api/v1/health", timeout=1) as r:
                if json.loads(r.read()) == {"status": "ok"}:
                    break
        except (OSError, ValueError):
            pass
        if proc.poll() is not None or time.time() > deadline:
            why = "exited" if proc.poll() is not None else "did not answer /api/v1/health in time"
            _cleanup_server_only()
            raise RuntimeError(f"test server {why}; its log:\n{_log(tmp)}")
        time.sleep(0.1)
    _server["url"] = url
    return url


def _cleanup_server_only():
    proc = _server["proc"]
    if proc is not None and proc.poll() is None:
        proc.kill()
        proc.wait()


def run_helper(script, *args, url=_UNSET, env=None, tmp=None, config=_UNSET, xdg=_UNSET, home=_UNSET):
    """Run `python3 -I script args...` in an isolated environment; returns a CompletedProcess.

    url: DPROCESS_URL (default: the test server; None unsets it).
    config: DPROCESS_CONFIG (default <tmp>/config/dprocess/config.json; None unsets it).
    xdg: XDG_CONFIG_HOME (default <tmp>/xdg; None unsets it). home: HOME (default <tmp>/home).
    env: extra variables, applied last. tmp: per-run temp directory (default: a fresh one).
    """
    if tmp is None:
        tmp = tempfile.mkdtemp(prefix="dprocess-plugin-run-")
        _scratch.append(tmp)
    e = {"PATH": os.environ.get("PATH", os.defpath), "DPROCESS_ACTOR": "plugin-test"}
    if url is _UNSET:
        url = server_url()
    if url is not None:
        e["DPROCESS_URL"] = url
    if config is _UNSET:
        config = os.path.join(tmp, "config", "dprocess", "config.json")
    if config is not None:
        e["DPROCESS_CONFIG"] = config
    if xdg is _UNSET:
        xdg = os.path.join(tmp, "xdg")
    if xdg is not None:
        e["XDG_CONFIG_HOME"] = xdg
    e["HOME"] = os.path.join(tmp, "home") if home is _UNSET else home
    e.update(env or {})
    return subprocess.run([sys.executable, "-I", script, *args], env=e, cwd=tmp,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)


class ServerCase(unittest.TestCase):
    """Base class: cls.url is the test server; self.tmp / self.config are per test."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.url = server_url()

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(prefix="dprocess-plugin-case-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.config = os.path.join(self.tmp, "config", "dprocess", "config.json")

    def run_helper(self, script, *args, **kw):
        kw.setdefault("tmp", self.tmp)
        return run_helper(script, *args, **kw)


def _api(method, path, body=None):
    req = urllib.request.Request(server_url() + "/api/v1" + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {path} -> HTTP {e.code}: {e.read().decode(errors='replace')}") from None


def _unique(name):
    return f"{name} {uuid.uuid4().hex[:8]}"


_EPIC_PATH = ["draft", "review", "ready", "finished"]
_STORY_PATH = ["draft", "review", "design", "implementation", "ready_for_testing",
               "testing", "pr_review", "finished"]


_PLURAL = {"epic": "epics", "story": "stories"}


def _move(kind, item, state, path):
    """Move item (API JSON) to state through the API; returns the item as the API last gave it."""
    if state == item["state"]:
        return item
    if state != "cancelled":
        if state not in path:
            raise ValueError(f"unknown {kind} state {state!r}")
        steps = path[path.index(item["state"]) + 1: path.index(state) + 1]
    else:
        steps = ["cancelled"]
    for to in steps:
        item = _api("POST", f"/{_PLURAL[kind]}/{item['id']}/transition", {"to": to, "actor": "plugin-test"})
    return item


def make_project(name="Project", **fields):
    """Create a project; the name gets a unique suffix."""
    return _api("POST", "/projects", {"name": _unique(name), **fields})


def make_epic(project_id, name="Epic", state="draft", **fields):
    """Create an epic and move it to state; the name gets a unique suffix."""
    epic = _api("POST", f"/projects/{project_id}/epics", {"name": _unique(name), **fields})
    return _move("epic", epic, state, _EPIC_PATH)


def make_story(epic_id, name="Story", state="draft", **fields):
    """Create a story and move it to state (states from design on need a ready epic)."""
    story = _api("POST", f"/epics/{epic_id}/stories", {"name": _unique(name), **fields})
    return _move("story", story, state, _STORY_PATH)
