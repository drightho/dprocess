---
name: implement-story
description: Implement a story whose design is done. Use when the user says "implement story 80", "work on story #80" or "do story 80" (or /implement-story 80). Runs only on stories in the design state, the state /dprocess:design-story leaves them in. Switches to the story's design branch (scratch/story80-design), renames it to scratch/story80, moves the story to implementation, and runs two subagents, a dev who writes the implementation without seeing the tests and a tester who wrote them and answers the dev's questions. Runs no tests, only build, vet and typecheck. When the code is committed the story moves to ready_for_testing.
argument-hint: <story-id or name>
---

# Implement a DProcess story

`/dprocess:design-story` leaves a story in `design`, with its tests committed on a scratch branch. This skill
implements the story against those tests, **without letting the implementer see them**: the dev works only from the
story, and the tester, who knows the tests, answers the dev's questions about the requirements. You (the parent)
orchestrate and relay.

| Role | Agent | Effort | Does |
|------|-------|--------|------|
| **Dev** | `dprocess:fresh-eyes` (no long-term memory) | `medium` | Writes the implementation in a separate worktree from which the test files are removed; commits; moves the story to `ready_for_testing` |
| **Tester** | `general-purpose`, no `model` override (same configuration as you) | `medium` | Wrote the tests; answers the dev's questions from the story and the tests, in words, without showing test code |

Both can reach the DProcess server through the helper below. The story id comes from the user's message (or
`$ARGUMENTS`); if they gave a name, find it with `$DP find`.

## The helper

The files of this skill live in `${CLAUDE_SKILL_DIR}`. If the path below still shows a literal
`${CLAUDE_SKILL_DIR}`, use the folder holding this `SKILL.md`. Give both subagents this exact command line.

```sh
DP="python3 ${CLAUDE_SKILL_DIR}/scripts/dpstory.py"
$DP find "landing"                          # find a story by name
$DP show 80                                 # detail and preflight (read it fully)
$DP move 80 implementation --reason "..."   # the server enforces the rules and explains refusals
$DP comment 80 "text"                      # record a decision on the story
$DP comments 80                             # the story's comments oldest first
$DP comments 80 --heading "Review findings" # the latest comment with that heading, body verbatim
$DP history 80
```

The server is `DPROCESS_URL`, else the one saved by `/dprocess:init`, else `http://127.0.0.1:8080`. If it is
unreachable, tell the user (suggest `/dprocess:init`) and stop. Never start a server of your own and never edit
the database file. Never move a story backwards, cancel it, or skip a state.

## Steps

1. **Preflight.** Run `$DP show ID` and read it all. Only a story in `design` can be implemented. Any other state:
   stop and say what to do instead (`draft` needs `/dprocess:review-story`, `review` needs `/dprocess:design-story`,
   later states are already past this step). A `BLOCK` line (for example the epic is not `ready`) also stops you;
   never move the epic yourself. Unfinished dependencies do not stop the work but the story cannot finish until
   they do; mention that to the user.
2. **Branch.** `git status` must be clean (otherwise stop and ask) and `git fetch` done. Then recognise whether
   this is a resume: run `$DP history ID` and look at the latest transition into design (the newest row with
   `to_state = design`). When its `from_state` is `testing` or `pr_review`, the story came back from testing or
   from the pull request review: this is a **resume**, recognised without asking the user. When the latest
   transition into design comes from `review`, `implementation` or `ready_for_testing` it is not a resume — stop
   as below even when a stale `scratch/storyID` exists.
   - **Resume** (back from `testing` or `pr_review`): continue on `scratch/storyID`, the branch the design branch
     was renamed to; do not rename anything. When `scratch/storyID-design` exists next to it, the situation is
     ambiguous: stop and ask, do not resume. The branch is local or on `origin`; when only `origin` has it:
     ```sh
     git switch -c scratch/storyID --track origin/scratch/storyID
     ```
     When both exist, the local branch is used; when it is behind `origin`, fast-forward it
     (`git merge --ff-only origin/scratch/storyID`); when the two have diverged, stop and ask. Then
     `$DP move ID implementation --reason "Implementation resumed on branch scratch/storyID"`.
   - **First pass** (the latest transition into design is not from `testing` or `pr_review`): the design branch is
     `scratch/storyID-design` (for story 80: `scratch/story80-design`), local or on `origin`. If neither exists, stop:
     the story has not been through `/dprocess:design-story`. If `scratch/storyID` already exists, stop and ask.
     Then:
     ```sh
     git switch scratch/storyID-design            # or: git switch -c scratch/storyID-design --track origin/scratch/storyID-design
     git branch -m scratch/storyID-design scratch/storyID
     ```
     Write down the files the design branch adds: `git diff --name-only master...HEAD` (call them the **test files**).
     A remote branch of the old name is left alone; do not push anything. Then
     `$DP move ID implementation --reason "Implementation started on branch scratch/storyID"`.
3. **Hide the tests from the dev.** Create a worktree on a temporary branch — from the current tip of
   `scratch/storyID`, so on a resume the dev sees the earlier implementation and any test-story fixes — and remove
   the test files there:
   ```sh
   WT=$(mktemp -d)/dev
   git worktree add -b scratch/storyID-dev "$WT" scratch/storyID
   git -C "$WT" rm -q -r -- <the test files>
   git -C "$WT" commit -q -m "Hide the design tests from the dev"        # remember this commit as HIDE
   ```
   On the first pass the test files are the ones the design branch adds (step 2). On a **resume** the branch also
   holds the implementation, so the test files are the test files in `git diff --name-only
   master...scratch/storyID`: `*_test.go`, `*.test.ts`, `*.test.tsx` and files under `web/src/test/`. Remove only
   the ones that exist on the branch (a test file deleted on the branch is tolerated: there is simply nothing to
   remove); implementation files are never hidden. Read the latest `New tests` comment too
   (`$DP comments ID --heading "New tests"`) and pass it to the tester role (step 4) with its test names and
   commands; when there is none, the diff alone decides which files to hide and nothing stops. A test the comment
   names but the branch does not have is reported as a warning.
   The dev works **only** in `$WT`. It is a separate checkout, so the test files are not on its disk; the dev may
   not read the main checkout, other branches, `git show`, `git log -p` or any other way to see them. The tester's tests live in the main checkout.
4. **Start the roles** with the Agent tool (they cannot message each other; you relay):
   - **Tester** (`general-purpose`, `effort: "medium"`, no `model` override): you wrote the tests for this story on this
     branch in the main checkout (read them again). On a resume, also give it the latest `New tests` comment from
     step 3 with the test names and commands. Answer the dev's questions about the requirements from the story
     and your tests, **in prose**: what behavior, status code, name or edge case is expected. Never paste or quote test
     code or give file and line positions of assertions. If you do not know, say so. You change no files.
   - **Dev** (`subagent_type: "dprocess:fresh-eyes"`, `effort: "medium"`): implement the story in `$WT` on branch
     `scratch/storyID-dev`. Read the story (`$DP show ID`), `CLAUDE.md`, `README.md` and the code you need. On a
     resume the dev also gets the findings of the latest return to design — relay them, and only the latest
     return's: earlier findings stay in the description as context. After `testing`: the last `## Test failures`
     section of the description. After `pr_review`: the latest story comment whose first line is `Review findings`
     (`$DP comments ID --heading "Review findings"`) plus the review on the open PR (`gh pr view <url> --comments`).
     A story that comes back to design should always carry findings; when none can be found, stop and ask the user
     for them — do not continue without them. You do
     not have the tests and must not look for them (see step 3). Follow the repository conventions; for API changes
     update `api/openapi.yaml` and run `make gen-api`; schema changes are new numbered migrations. Do not add features
     beyond the story. This skill runs no tests. Before committing, verify without them: `go build ./...` and
     `go vet ./...`, plus `cd web && npm run typecheck` when the change touches `web/`, and `make gen-api` when
     `api/openapi.yaml` changed (a generation step, commit the generated types). Do not write the story's tests. If
     anything in the story is unclear, **stop
     and send me the question** instead of guessing. When done, commit in `$WT` (clear message, attribution trailer
     from the session instructions) and report what you built and what you assumed.
5. **Questions.** A question from the dev goes to the tester (relay it; relay the answer back, verbatim apart from
   removing any test code that slipped in). If the tester cannot answer, or the two disagree, **ask the user**
   (AskUserQuestion) with the question and the options as the roles put them, and relay the answer. If the user cannot
   settle it, stop with the story in `implementation` and report the open points. Record decisions that matter on the story as a comment
   (`$DP comment ID "..."`) so the testing stage sees them.
6. **Check the dev's commit.** Let HIDE be the hide commit. In the main checkout:
   - `git diff --name-only HIDE scratch/storyID-dev` must not list any test file; if it does, send the dev back.
   - Bring the commits over: `git switch scratch/storyID` (already there) and `git cherry-pick HIDE..scratch/storyID-dev`.
   - Remove the temporary worktree and branch: `git worktree remove "$WT"` and `git branch -D scratch/storyID-dev`.
   - Check it, running the same commands as the dev did, **again** after the cherry-pick (the design tests are back on
     the branch at that point, so `go vet ./...` also type-checks them): `go build ./...` and `go vet ./...`, plus
     `cd web && npm run typecheck` when the change touches `web/`. A failure goes back to the dev (recreate the
     worktree if needed). A `go vet` failure caused by a mismatch between the implementation and a test's signature
     counts as a build failure; relay it to the dev as a prose description of the compile error, never with test code
     and no file or line positions, because the dev must not see the tests.
7. **Hand over.** Tell the dev to run `$DP move ID ready_for_testing --reason "Implemented on scratch/storyID; commit <sha>"`.
   If the server refuses, report its message and leave the story in `implementation`.
8. **Report** briefly: the branch and commits, what the dev built and assumed, the questions asked (and who answered,
   including the ones you put to the user), the result of the build, vet and typecheck (with the errors if any), and
   the story's new state. Say that the branch is local and nothing was pushed, that this skill runs no tests, and that
   testing, the pull request and the merge are separate steps.
