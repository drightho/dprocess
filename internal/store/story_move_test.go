package store

import (
	"errors"
	"path/filepath"
	"testing"
	"time"
)

func moveFixture(t *testing.T) (*Store, *Story) {
	t.Helper()
	s, err := Open(filepath.Join(t.TempDir(), "move.db"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { s.Close() })
	s.CreateProject("P", "")
	s.CreateEpic(1, "E1", "")
	s.CreateEpic(1, "E2", "")
	st, err := s.CreateStory(1, NewStory{Name: "s"})
	if err != nil {
		t.Fatal(err)
	}
	return s, st
}

func historyRows(t *testing.T, s *Store, id int64) int {
	t.Helper()
	var n int
	if err := s.DB.QueryRow(`SELECT count(*) FROM state_history WHERE entity_type='story' AND entity_id=?`, id).Scan(&n); err != nil {
		t.Fatal(err)
	}
	return n
}

func TestMoveStoryWritesMoveAndHistoryTogether(t *testing.T) {
	s, st := moveFixture(t)
	time.Sleep(10 * time.Millisecond)
	var seen MoveContext
	got, err := s.MoveStory(st.ID, 2, "ann", func(c MoveContext) (bool, error) { seen = c; return false, nil })
	if err != nil {
		t.Fatal(err)
	}
	if seen.StoryState != "draft" || seen.StoryEpicID != 1 || seen.StoryProjectID != 1 ||
		seen.TargetEpicID != 2 || seen.TargetProjectID != 1 || seen.TargetEpicState != "draft" {
		t.Errorf("policy context: %+v", seen)
	}
	if got.EpicID != 2 || got.UpdatedAt == st.UpdatedAt {
		t.Errorf("story: %+v", got)
	}
	var from, to, reason, actor string
	err = s.DB.QueryRow(`SELECT from_state, to_state, reason, actor FROM state_history WHERE entity_type='story' AND entity_id=?`, st.ID).
		Scan(&from, &to, &reason, &actor)
	if err != nil || from != "draft" || to != "draft" || reason != "moved from epic 1 to epic 2" || actor != "ann" {
		t.Errorf("history: %q %q %q %q %v", from, to, reason, actor, err)
	}
}

// A move that fails or is a no-op writes nothing: the story row and the
// history stay as they were. (The policy runs before any write and the
// UPDATE and the INSERT share one transaction, so a failure after the
// UPDATE cannot be forced from a test without a fault-injection hook.)
func TestMoveStoryFailureWritesNothing(t *testing.T) {
	s, st := moveFixture(t)
	boom := errors.New("policy veto")
	cases := []struct {
		name   string
		epic   int64
		policy func(MoveContext) (bool, error)
		want   error // nil = no error expected (no-op)
	}{
		{"policy error", 2, func(MoveContext) (bool, error) { return false, boom }, boom},
		{"missing target epic", 999, func(MoveContext) (bool, error) { return false, nil }, ErrNotFound},
		{"noop", 2, func(MoveContext) (bool, error) { return true, nil }, nil},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			hist := historyRows(t, s, st.ID)
			got, err := s.MoveStory(st.ID, c.epic, "ann", c.policy)
			if c.want == nil && err != nil || c.want != nil && !errors.Is(err, c.want) {
				t.Fatalf("err = %v, want %v", err, c.want)
			}
			if c.want == nil && (got == nil || got.EpicID != 1) {
				t.Errorf("no-op returned %+v", got)
			}
			after, _ := s.GetStory(st.ID)
			if after.EpicID != 1 || after.UpdatedAt != st.UpdatedAt || after.State != "draft" {
				t.Errorf("story changed: %+v", after)
			}
			if n := historyRows(t, s, st.ID); n != hist {
				t.Errorf("history rows %d, was %d", n, hist)
			}
		})
	}
	if _, err := s.MoveStory(999, 2, "", func(MoveContext) (bool, error) { return false, nil }); !errors.Is(err, ErrNotFound) {
		t.Errorf("missing story: %v", err)
	}
}
