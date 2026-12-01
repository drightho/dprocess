package service

import (
	"errors"
	"testing"

	"github.com/dright/dprocess/internal/store"
)

// mv builds a move context: the story is in project 1, epic 10, in state st;
// the target epic is epic 20 in state epic, of project proj.
func mv(st, epic string, proj, targetID int64) store.MoveContext {
	return store.MoveContext{
		StoryState: st, StoryEpicID: 10, StoryProjectID: 1,
		TargetEpicID: targetID, TargetProjectID: proj, TargetEpicState: epic,
	}
}

// The gate (rule 10): allowed target epic states per story state.
func TestStoryMoveGate(t *testing.T) {
	allowed := map[string][]string{
		"draft":             {"draft", "review", "ready"},
		"review":            {"review", "ready"},
		"design":            {"ready"},
		"implementation":    {"ready"},
		"ready_for_testing": {"ready"},
		"testing":           {"ready"},
		"pr_review":         {"ready"},
	}
	for story, ok := range allowed {
		for _, epic := range []string{"draft", "review", "ready"} {
			want := error(ErrTransitionBlocked)
			for _, a := range ok {
				if a == epic {
					want = nil
				}
			}
			noop, err := StoryMoveCheck(mv(story, epic, 1, 20))
			if noop || want == nil && err != nil || want != nil && !errors.Is(err, want) {
				t.Errorf("story %s -> epic %s: noop=%v err=%v, want %v", story, epic, noop, err, want)
			}
		}
	}
}

// The order of the checks (rules 6-10): the first failing rule decides.
func TestStoryMoveCheckOrder(t *testing.T) {
	cases := []struct {
		name string
		c    store.MoveContext
		noop bool
		want error // nil = allowed
	}{
		{"plain move", mv("draft", "draft", 1, 20), false, nil},
		{"cross project", mv("draft", "ready", 2, 20), false, store.ErrCrossProject},
		{"cross project beats closed epic", mv("draft", "finished", 2, 20), false, store.ErrCrossProject},
		{"cross project beats frozen story", mv("finished", "ready", 2, 20), false, store.ErrCrossProject},
		{"cross project beats frozen story and closed epic", mv("cancelled", "cancelled", 2, 20), false, store.ErrCrossProject},
		{"cross project beats gate", mv("design", "draft", 2, 20), false, store.ErrCrossProject},
		{"cross project beats same epic", mv("draft", "ready", 2, 10), false, store.ErrCrossProject},
		{"same epic", mv("design", "ready", 1, 10), true, nil},
		{"same epic, finished story", mv("finished", "ready", 1, 10), true, nil},
		{"same epic, cancelled story", mv("cancelled", "finished", 1, 10), true, nil},
		{"same epic beats gate", mv("design", "draft", 1, 10), true, nil},
		{"frozen story", mv("finished", "ready", 1, 20), false, store.ErrStoryLocked},
		{"cancelled story", mv("cancelled", "draft", 1, 20), false, store.ErrStoryLocked},
		{"frozen story beats closed epic", mv("finished", "finished", 1, 20), false, store.ErrStoryLocked},
		{"cancelled story beats closed epic", mv("cancelled", "cancelled", 1, 20), false, store.ErrStoryLocked},
		{"closed epic finished", mv("draft", "finished", 1, 20), false, store.ErrEpicClosed},
		{"closed epic cancelled", mv("draft", "cancelled", 1, 20), false, store.ErrEpicClosed},
		{"closed epic beats gate", mv("design", "finished", 1, 20), false, store.ErrEpicClosed},
		{"gate", mv("design", "review", 1, 20), false, ErrTransitionBlocked},
		{"gate review story, draft epic", mv("review", "draft", 1, 20), false, ErrTransitionBlocked},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			noop, err := StoryMoveCheck(c.c)
			if noop != c.noop {
				t.Errorf("noop = %v, want %v", noop, c.noop)
			}
			if c.want == nil {
				if err != nil {
					t.Errorf("unexpected error: %v", err)
				}
				return
			}
			if !errors.Is(err, c.want) {
				t.Fatalf("err = %v, want %v", err, c.want)
			}
			// Exactly the first failing rule: none of the other sentinels.
			for _, other := range []error{store.ErrCrossProject, store.ErrStoryLocked, store.ErrEpicClosed, ErrTransitionBlocked} {
				if other != c.want && errors.Is(err, other) {
					t.Errorf("err also matches %v", other)
				}
			}
		})
	}
}
