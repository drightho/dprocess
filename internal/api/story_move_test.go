package api

import (
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"testing"
	"time"
)

// moveEnv: project 1 ("P") and project 2 ("Q"). Epic 1 is the ready source
// epic of P; epic 2 is a draft epic of Q. More epics are made with newEpic.
type moveEnv struct {
	t    *testing.T
	base string
	call caller
}

var storyStatePath = []string{"review", "design", "implementation", "ready_for_testing", "testing", "pr_review"}

func newMoveEnv(t *testing.T) *moveEnv {
	t.Helper()
	srv, st := newTestServer(t)
	st.CreateProject("P", "")
	st.CreateProject("Q", "")
	api := srv.URL + "/api/v1"
	e := &moveEnv{t: t, base: api, call: func(method, path, body string) (int, map[string]any) {
		resp, m := do(t, method, api+path, body)
		return resp.StatusCode, m
	}}
	if e.newEpic(1, "ready") != "1" || e.newEpic(2, "draft") != "2" {
		t.Fatal("unexpected epic ids")
	}
	return e
}

// newEpic creates an epic in the project and drives it to state.
func (e *moveEnv) newEpic(project int, state string) string {
	e.t.Helper()
	code, m := e.call("POST", fmt.Sprintf("/projects/%d/epics", project), `{"name":"E"}`)
	if code != 201 {
		e.t.Fatalf("create epic: %d %v", code, m)
	}
	id := fmt.Sprint(int64(m["id"].(float64)))
	switch state {
	case "draft":
	case "review":
		toState(e.t, e.call, id, "review", 200)
	case "ready":
		readyEpic(e.t, e.call, id)
	case "cancelled":
		toState(e.t, e.call, id, "cancelled", 200)
	case "finished":
		readyEpic(e.t, e.call, id)
		_, s := e.call("POST", "/epics/"+id+"/stories", `{"name":"done"}`)
		finishStory(e.t, e.call, fmt.Sprint(int64(s["id"].(float64))))
		toState(e.t, e.call, id, "finished", 200)
	default:
		e.t.Fatalf("bad epic state %s", state)
	}
	return id
}

// newStory creates a story in epic (which must allow the state) and moves it to state.
func (e *moveEnv) newStory(epic, state string) string {
	e.t.Helper()
	code, m := e.call("POST", "/epics/"+epic+"/stories", `{"name":"S","description":"d","acceptance_criteria":"ac","estimate_loc":50,"assignee":"zed"}`)
	if code != 201 {
		e.t.Fatalf("create story: %d %v", code, m)
	}
	id := fmt.Sprint(int64(m["id"].(float64)))
	switch state {
	case "draft":
	case "cancelled":
		storyTo(e.t, e.call, id, "cancelled", 200)
	case "finished":
		finishStory(e.t, e.call, id)
	default:
		for _, s := range storyStatePath {
			storyTo(e.t, e.call, id, s, 200)
			if s == state {
				return id
			}
		}
		e.t.Fatalf("bad story state %s", state)
	}
	return id
}

// raw sends a request and returns status, content type and decoded JSON.
func (e *moveEnv) raw(method, path, body string) (int, string, map[string]any) {
	e.t.Helper()
	req, _ := http.NewRequest(method, e.base+path, strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		e.t.Fatal(err)
	}
	defer resp.Body.Close()
	var m map[string]any
	json.NewDecoder(resp.Body).Decode(&m)
	return resp.StatusCode, resp.Header.Get("Content-Type"), m
}

func (e *moveEnv) history(story string) []any {
	e.t.Helper()
	h, err := httpGetJSONArray(e.base + "/stories/" + story + "/history")
	if err != nil {
		e.t.Fatal(err)
	}
	return h
}

// snapshot is the story as served, for "nothing changed" comparisons.
func (e *moveEnv) snapshot(story string) (map[string]any, int) {
	e.t.Helper()
	code, m := e.call("GET", "/stories/"+story, "")
	if code != 200 {
		e.t.Fatalf("get story: %d", code)
	}
	return m, len(e.history(story))
}

func (e *moveEnv) wantUnchanged(story string, before map[string]any, histLen int) {
	e.t.Helper()
	after, n := e.snapshot(story)
	if n != histLen {
		e.t.Errorf("history rows: %d, was %d", n, histLen)
	}
	b1, _ := json.Marshal(before)
	b2, _ := json.Marshal(after)
	if string(b1) != string(b2) {
		e.t.Errorf("story changed:\nbefore %s\nafter  %s", b1, b2)
	}
}

func wantProblem(t *testing.T, code int, ctype string, m map[string]any, want int) {
	t.Helper()
	if code != want {
		t.Fatalf("status %d, want %d (%v)", code, want, m)
	}
	if !strings.HasPrefix(ctype, "application/problem+json") {
		t.Errorf("content type %q", ctype)
	}
	if s, _ := m["title"].(string); s == "" {
		t.Errorf("missing title: %v", m)
	}
	if s, _ := m["detail"].(string); s == "" {
		t.Errorf("missing detail: %v", m)
	}
	if m["status"] != float64(want) {
		t.Errorf("problem status %v, want %d", m["status"], want)
	}
}

// AC 1 and 2.
func TestMoveStorySuccess(t *testing.T) {
	e := newMoveEnv(t)
	target := e.newEpic(1, "ready")
	id := e.newStory("1", "design")
	ok := func(what string, want int, method, path, body string) {
		t.Helper()
		if code, m := e.call(method, path, body); code != want {
			t.Fatalf("setup %s: %d, want %d (%v)", what, code, want, m)
		}
	}
	ok("tag", 200, "PUT", "/stories/"+id+"/tags/keep", "")
	ok("comment", 201, "POST", "/stories/"+id+"/comments", `{"body":"hello"}`)
	ok("pull request", 201, "POST", "/stories/"+id+"/pull-requests", `{"github_url":"https://github.com/acme/widgets/pull/42"}`)
	ok("issue", 201, "POST", "/projects/1/issues", `{"github_url":"https://github.com/acme/widgets/issues/9","story_id":`+id+`}`)
	dep := e.newStory("1", "draft")
	ok("dependency", 200, "PUT", "/stories/"+id+"/dependencies/"+dep, "")

	before, hist := e.snapshot(id)
	if tags, _ := before["tags"].([]any); len(tags) != 1 {
		t.Fatalf("setup: tags %v", before["tags"])
	}
	if deps, _ := before["depends_on"].([]any); len(deps) != 1 {
		t.Fatalf("setup: depends_on %v", before["depends_on"])
	}
	time.Sleep(10 * time.Millisecond)
	code, _, m := e.raw("POST", "/stories/"+id+"/move", `{"epic_id":`+target+`,"actor":"ann"}`)
	if code != 200 {
		t.Fatalf("move: %d %v", code, m)
	}
	if m["epic_id"] != float64(mustNum(target)) {
		t.Errorf("epic_id %v, want %s", m["epic_id"], target)
	}
	if m["updated_at"] == before["updated_at"] {
		t.Errorf("updated_at unchanged: %v", m["updated_at"])
	}
	if m["state"] != "design" {
		t.Errorf("state %v, want design", m["state"])
	}
	if tags, _ := m["tags"].([]any); len(tags) != 1 || tags[0] != "keep" {
		t.Errorf("tags: %v", m["tags"])
	}
	if deps, _ := m["depends_on"].([]any); len(deps) != 1 {
		t.Errorf("depends_on: %v", m["depends_on"])
	}
	if _, ok := m["warnings"]; !ok {
		t.Errorf("no warnings in view: %v", m)
	}
	if at, _ := m["allowed_transitions"].([]any); len(at) == 0 {
		t.Errorf("no allowed_transitions: %v", m)
	}
	// Everything but epic_id and updated_at is unchanged.
	for k, v := range before {
		if k == "epic_id" || k == "updated_at" {
			continue
		}
		b1, _ := json.Marshal(v)
		b2, _ := json.Marshal(m[k])
		if string(b1) != string(b2) {
			t.Errorf("field %s changed: %s -> %s", k, b1, b2)
		}
	}
	_, got := e.call("GET", "/stories/"+id, "")
	if got["epic_id"] != float64(mustNum(target)) {
		t.Errorf("GET epic_id %v", got["epic_id"])
	}
	if c, _ := httpGetJSONArray(e.base + "/stories/" + id + "/comments"); len(c) != 1 {
		t.Errorf("comments: %v", c)
	}
	if p, _ := httpGetJSONArray(e.base + "/stories/" + id + "/pull-requests"); len(p) != 1 {
		t.Errorf("pull requests: %v", p)
	}
	_, issue := e.call("GET", "/issues/1", "")
	if issue["story_id"] != float64(mustNum(id)) {
		t.Errorf("issue link: %v", issue)
	}

	// Exactly one history row, in the history endpoint.
	h := e.history(id)
	if len(h) != hist+1 {
		t.Fatalf("history rows %d, want %d", len(h), hist+1)
	}
	row := h[len(h)-1].(map[string]any)
	if row["from_state"] != "design" || row["to_state"] != "design" ||
		row["reason"] != "moved from epic 1 to epic "+target || row["actor"] != "ann" {
		t.Errorf("history row: %v", row)
	}
}

func TestMoveStoryWithoutActorHasEmptyActor(t *testing.T) {
	e := newMoveEnv(t)
	target := e.newEpic(1, "draft")
	id := e.newStory("1", "draft")
	if code, m := e.call("POST", "/stories/"+id+"/move", `{"epic_id":`+target+`}`); code != 200 {
		t.Fatalf("%d %v", code, m)
	}
	h := e.history(id)
	row := h[len(h)-1].(map[string]any)
	if row["actor"] != "" || row["from_state"] != "draft" || row["to_state"] != "draft" {
		t.Errorf("row: %v", row)
	}
	// A second move records the new origin.
	if code, _ := e.call("POST", "/stories/"+id+"/move", `{"epic_id":1,"actor":" Ann "}`); code != 200 {
		t.Fatal("move back")
	}
	h = e.history(id)
	row = h[len(h)-1].(map[string]any)
	if row["reason"] != "moved from epic "+target+" to epic 1" || row["actor"] != " Ann " {
		t.Errorf("row: %v", row)
	}
}

// AC 3.
func TestMoveStoryBadPathID(t *testing.T) {
	e := newMoveEnv(t)
	for _, id := range []string{"abc", "0", "-1", "1.5"} {
		for _, body := range []string{`{"epic_id":1}`, `not json`, `{"epic_id":0}`} {
			code, ct, m := e.raw("POST", "/stories/"+id+"/move", body)
			wantProblem(t, code, ct, m, 404)
		}
	}
}

// AC 4 and 5, with 14.
func TestMoveStoryBodyValidation(t *testing.T) {
	e := newMoveEnv(t)
	target := e.newEpic(1, "ready")
	id := e.newStory("1", "draft")
	before, hist := e.snapshot(id)
	for _, c := range []struct {
		name, body string
		want       int
	}{
		{"not json", `not json`, 400},
		{"empty body", ``, 400},
		{"array", `[1]`, 400},
		{"unknown field", `{"epic_id":` + target + `,"bogus":1}`, 400},
		{"reason field", `{"epic_id":` + target + `,"reason":"x"}`, 400},
		{"string epic_id", `{"epic_id":"` + target + `"}`, 400},
		{"float epic_id", `{"epic_id":1.5}`, 400},
		{"bool epic_id", `{"epic_id":true}`, 400},
		{"numeric actor", `{"epic_id":` + target + `,"actor":5}`, 400},
		{"missing epic_id", `{}`, 422},
		{"only actor", `{"actor":"a"}`, 422},
		{"null epic_id", `{"epic_id":null}`, 422},
		{"null body", `null`, 422},
		{"zero", `{"epic_id":0}`, 422},
		{"negative", `{"epic_id":-1}`, 422},
	} {
		t.Run(c.name, func(t *testing.T) {
			code, ct, m := e.raw("POST", "/stories/"+id+"/move", c.body)
			wantProblem(t, code, ct, m, c.want)
		})
	}
	e.wantUnchanged(id, before, hist)
}

// AC 6 and 7, with the check order between them and with 5.
func TestMoveStoryNotFound(t *testing.T) {
	e := newMoveEnv(t)
	id := e.newStory("1", "draft")
	code, ct, m := e.raw("POST", "/stories/999/move", `{"epic_id":1}`)
	wantProblem(t, code, ct, m, 404)
	// The story is looked up before the target epic.
	code, ct, m = e.raw("POST", "/stories/999/move", `{"epic_id":999}`)
	wantProblem(t, code, ct, m, 404)
	if d, _ := m["detail"].(string); !strings.Contains(strings.ToLower(d), "story") {
		t.Errorf("detail should name the story: %q", d)
	}
	// Body validation (422) comes before the story lookup (404).
	code, ct, m = e.raw("POST", "/stories/999/move", `{"epic_id":0}`)
	wantProblem(t, code, ct, m, 422)
	before, hist := e.snapshot(id)
	code, ct, m = e.raw("POST", "/stories/"+id+"/move", `{"epic_id":999}`)
	wantProblem(t, code, ct, m, 404)
	if d, _ := m["detail"].(string); !strings.Contains(strings.ToLower(d), "epic") {
		t.Errorf("detail should name the epic: %q", d)
	}
	e.wantUnchanged(id, before, hist)
}

// AC 8, and that it beats the later rules.
func TestMoveStoryCrossProject(t *testing.T) {
	e := newMoveEnv(t)
	id := e.newStory("1", "draft")
	finishedQ := e.newEpic(2, "cancelled") // other project and closed
	frozen := e.newStory("1", "cancelled")
	for _, c := range []struct{ story, epic string }{
		{id, "2"},
		{id, finishedQ}, // also closed: 422 wins over 409
		{frozen, "2"},   // also frozen: 422 wins over 409
		{frozen, finishedQ},
	} {
		before, hist := e.snapshot(c.story)
		code, ct, m := e.raw("POST", "/stories/"+c.story+"/move", `{"epic_id":`+c.epic+`}`)
		wantProblem(t, code, ct, m, 422)
		e.wantUnchanged(c.story, before, hist)
	}
}

// AC 9.
func TestMoveStoryToCurrentEpicIsNoop(t *testing.T) {
	e := newMoveEnv(t)
	for _, state := range []string{"draft", "design", "finished", "cancelled"} {
		t.Run(state, func(t *testing.T) {
			id := e.newStory("1", state)
			before, hist := e.snapshot(id)
			time.Sleep(10 * time.Millisecond)
			code, m := e.call("POST", "/stories/"+id+"/move", `{"epic_id":1,"actor":"ann"}`)
			if code != 200 {
				t.Fatalf("%d %v", code, m)
			}
			if m["epic_id"] != float64(1) || m["updated_at"] != before["updated_at"] || m["state"] != state {
				t.Errorf("view changed: %v", m)
			}
			if _, ok := m["allowed_transitions"]; !ok {
				t.Errorf("no allowed_transitions: %v", m)
			}
			e.wantUnchanged(id, before, hist)
		})
	}
}

// AC 10.
func TestMoveFrozenStoryToOtherEpicConflicts(t *testing.T) {
	e := newMoveEnv(t)
	target := e.newEpic(1, "ready")
	closed := e.newEpic(1, "cancelled")
	for _, state := range []string{"finished", "cancelled"} {
		id := e.newStory("1", state)
		for _, epic := range []string{target, closed} { // a frozen story wins over a closed target
			before, hist := e.snapshot(id)
			code, ct, m := e.raw("POST", "/stories/"+id+"/move", `{"epic_id":`+epic+`}`)
			wantProblem(t, code, ct, m, 409)
			e.wantUnchanged(id, before, hist)
		}
	}
}

// AC 11.
func TestMoveToClosedEpicConflicts(t *testing.T) {
	e := newMoveEnv(t)
	for _, storyState := range []string{"draft", "design"} {
		id := e.newStory("1", storyState)
		for _, state := range []string{"finished", "cancelled"} {
			epic := e.newEpic(1, state)
			before, hist := e.snapshot(id)
			code, ct, m := e.raw("POST", "/stories/"+id+"/move", `{"epic_id":`+epic+`}`)
			wantProblem(t, code, ct, m, 409)
			e.wantUnchanged(id, before, hist)
		}
	}
}

// AC 12.
func TestMoveStoryEpicStateGate(t *testing.T) {
	e := newMoveEnv(t)
	epics := map[string]string{}
	for _, s := range []string{"draft", "review", "ready"} {
		epics[s] = e.newEpic(1, s)
	}
	allowed := map[string][]string{
		"draft":             {"draft", "review", "ready"},
		"review":            {"review", "ready"},
		"design":            {"ready"},
		"implementation":    {"ready"},
		"ready_for_testing": {"ready"},
		"testing":           {"ready"},
		"pr_review":         {"ready"},
	}
	for _, state := range []string{"draft", "review", "design", "implementation", "ready_for_testing", "testing", "pr_review"} {
		for _, epicState := range []string{"draft", "review", "ready"} {
			ok := false
			for _, a := range allowed[state] {
				ok = ok || a == epicState
			}
			t.Run(state+"->"+epicState+"-epic", func(t *testing.T) {
				id := e.newStory("1", state)
				before, hist := e.snapshot(id)
				code, ct, m := e.raw("POST", "/stories/"+id+"/move", `{"epic_id":`+epics[epicState]+`}`)
				if ok {
					if code != 200 || m["epic_id"] != float64(mustNum(epics[epicState])) {
						t.Fatalf("want move, got %d %v", code, m)
					}
					return
				}
				wantProblem(t, code, ct, m, 409)
				e.wantUnchanged(id, before, hist)
			})
		}
	}
}

// AC 15: the request schema takes exactly epic_id and actor.
func TestMoveStoryAcceptsOnlyEpicIDAndActor(t *testing.T) {
	e := newMoveEnv(t)
	target := e.newEpic(1, "draft")
	id := e.newStory("1", "draft")
	for _, f := range []string{"state", "name", "reason", "project_id", "to"} {
		code, _ := e.call("POST", "/stories/"+id+"/move", `{"epic_id":`+target+`,"`+f+`":"x"}`)
		if code != 400 {
			t.Errorf("field %s: %d, want 400", f, code)
		}
	}
	if code, m := e.call("POST", "/stories/"+id+"/move", `{"epic_id":`+target+`,"actor":"a"}`); code != 200 {
		t.Fatalf("%d %v", code, m)
	}
}

func mustNum(s string) int64 {
	var n int64
	fmt.Sscan(s, &n)
	return n
}
