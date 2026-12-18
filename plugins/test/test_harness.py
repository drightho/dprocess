"""Story 135: the harness itself (server start, factories). Part of AC 1 and AC 4."""
import json
import unittest
import urllib.request

import harness
from harness import ServerCase


def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read())


class HarnessTest(ServerCase):
    def test_server_answers_health(self):
        self.assertEqual(get(harness.server_url() + "/api/v1/health"), {"status": "ok"})
        self.assertEqual(self.url, harness.server_url())

    def test_factories_link_items(self):
        p = harness.make_project("proj")
        e = harness.make_epic(p["id"], "epic")
        s = harness.make_story(e["id"], "story")
        self.assertEqual(get(f"{self.url}/api/v1/epics/{e['id']}")["project_id"], p["id"])
        self.assertEqual(get(f"{self.url}/api/v1/stories/{s['id']}")["epic_id"], e["id"])

    def test_names_are_unique(self):
        e = harness.make_epic(harness.make_project("p")["id"], "e")
        a, b = harness.make_story(e["id"], "same"), harness.make_story(e["id"], "same")
        self.assertNotEqual(a["id"], b["id"])
        self.assertNotEqual(a["name"], b["name"])
        self.assertIn("same", a["name"])
        self.assertNotEqual(harness.make_project("same")["name"], harness.make_project("same")["name"])

    def test_signatures_and_fields(self):
        p = harness.make_project(name="p")
        e = harness.make_epic(project_id=p["id"], name="e", state="ready")
        s = harness.make_story(epic_id=e["id"], name="s", state="draft", description="d")
        self.assertEqual(get(f"{self.url}/api/v1/epics/{e['id']}")["state"], "ready")
        self.assertEqual(get(f"{self.url}/api/v1/stories/{s['id']}")["description"], "d")

    def test_story_in_requested_state(self):
        e = harness.make_epic(harness.make_project("p")["id"], "e", state="ready")
        for state in ("draft", "review", "design"):
            with self.subTest(state):
                s = harness.make_story(e["id"], "s", state=state)
                self.assertEqual(get(f"{self.url}/api/v1/stories/{s['id']}")["state"], state)


if __name__ == "__main__":
    unittest.main()
