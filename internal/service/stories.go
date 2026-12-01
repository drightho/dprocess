package service

import (
	"fmt"
	"strconv"
	"strings"

	"github.com/dright/dprocess/internal/store"
	"github.com/dright/dprocess/internal/workflow"
)

// MaxStoryLOC is the recommended upper bound for a story's estimated size.
const MaxStoryLOC = 400

// WarnEstimateExceedsLOC is reported when a story's estimate is above MaxStoryLOC.
const WarnEstimateExceedsLOC = "estimate_exceeds_400_loc"

// StoryWarnings returns non-fatal advisories for a story. It never returns nil.
func StoryWarnings(st *store.Story) []string {
	w := []string{}
	if st.EstimateLOC != nil && *st.EstimateLOC > MaxStoryLOC {
		w = append(w, WarnEstimateExceedsLOC)
	}
	return w
}

// TransitionStory moves a story to a new state, enforcing the story rules
// (see StoryTransitionCheck) atomically with the change.
func (s *Service) TransitionStory(id int64, to, reason, actor string) (*store.Story, error) {
	policy := func(c store.StoryContext) error { return StoryTransitionCheck(to, c) }
	return s.Store.TransitionStory(id, to, reason, actor, policy)
}

// StoryTransitionCheck applies the story rules to a requested transition.
//
//   - c.From -> to must be allowed by workflow.Story.
//   - A story can move to review only while its epic is review or ready, and
//     to design (also back from implementation/testing/pr_review) only while its epic
//     is ready. The same holds for implementation, ready_for_testing, testing and pr_review, which a story
//     can only reach through design.
//   - A story can finish only when every story it depends on is finished
//     (a cancelled dependency does not count).
func StoryTransitionCheck(to string, c store.StoryContext) error {
	if err := workflow.Story.Check(c.From, to); err != nil {
		return err
	}
	switch to {
	case "review":
		if c.EpicState != "review" && c.EpicState != "ready" {
			return fmt.Errorf("%w: a story can move to review only while its epic is review or ready (epic is %s)",
				ErrTransitionBlocked, c.EpicState)
		}
	case "design", "implementation", "ready_for_testing", "testing", "pr_review", "finished":
		if c.EpicState != "ready" {
			return fmt.Errorf("%w: a story can move to %s only while its epic is ready (epic is %s)",
				ErrTransitionBlocked, to, c.EpicState)
		}
	}
	if to == "finished" {
		var open []string
		for _, d := range c.Dependencies {
			if d.State != "finished" {
				open = append(open, "#"+strconv.FormatInt(d.ID, 10)+" "+strconv.Quote(d.Name)+" ("+d.State+")")
			}
		}
		if len(open) > 0 {
			return fmt.Errorf("%w: a story can finish only when the stories it depends on are finished: %s",
				ErrTransitionBlocked, strings.Join(open, ", "))
		}
	}
	return nil
}

// MoveStory moves a story to another epic, enforcing the move rules (see
// StoryMoveCheck) atomically with the change.
func (s *Service) MoveStory(id, epicID int64, actor string) (*store.Story, error) {
	return s.Store.MoveStory(id, epicID, actor, StoryMoveCheck)
}

// StoryMoveCheck applies the story move rules; the first failing rule decides:
//
//   - the target epic must belong to the story's project (store.ErrCrossProject);
//   - moving to the story's current epic is a no-op (noop=true, even for a
//     finished or cancelled story);
//   - a finished or cancelled story cannot move (store.ErrStoryLocked);
//   - a finished or cancelled target epic accepts no stories (store.ErrEpicClosed);
//   - the target epic's state must allow the story's state: a draft story
//     accepts draft, review and ready epics, a review story review and ready,
//     and every later state ready only (wraps ErrTransitionBlocked).
func StoryMoveCheck(c store.MoveContext) (noop bool, err error) {
	if c.TargetProjectID != c.StoryProjectID {
		return false, fmt.Errorf("epic %d belongs to another project than the story: %w", c.TargetEpicID, store.ErrCrossProject)
	}
	if c.TargetEpicID == c.StoryEpicID {
		return true, nil
	}
	if c.StoryState == "finished" || c.StoryState == "cancelled" {
		return false, fmt.Errorf("story is %s: %w", c.StoryState, store.ErrStoryLocked)
	}
	if c.TargetEpicState == "finished" || c.TargetEpicState == "cancelled" {
		return false, fmt.Errorf("epic %d is %s: %w", c.TargetEpicID, c.TargetEpicState, store.ErrEpicClosed)
	}
	switch c.StoryState {
	case "draft":
		if c.TargetEpicState != "draft" && c.TargetEpicState != "review" && c.TargetEpicState != "ready" {
			return false, fmt.Errorf("%w: a draft story can move only to an epic that is draft, review or ready (epic is %s)",
				ErrTransitionBlocked, c.TargetEpicState)
		}
	case "review":
		if c.TargetEpicState != "review" && c.TargetEpicState != "ready" {
			return false, fmt.Errorf("%w: a story in review can move only to an epic that is review or ready (epic is %s)",
				ErrTransitionBlocked, c.TargetEpicState)
		}
	default:
		if c.TargetEpicState != "ready" {
			return false, fmt.Errorf("%w: a story in %s can move only to an epic that is ready (epic is %s)",
				ErrTransitionBlocked, c.StoryState, c.TargetEpicState)
		}
	}
	return false, nil
}
