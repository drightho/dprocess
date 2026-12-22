# DProcess

DProcess tracks the activities of a software development process. Software requirements are organized in three levels:

- **Project** - top-level container of requirements.
- **Epic** - a group of related stories. States: `draft`, `review`, `ready`, `finished`, `cancelled`.
- **Story** - a deliverable, verifiable piece of software, estimated at no more than 400 lines of code. States: `draft`, `review`, `design`, `implementation`, `ready_for_testing`, `testing`, `pr_review`, `finished`, `cancelled`. A story may only depend on stories in the same project.

GitHub issues are tracked as a separate concept: DProcess stores references to issues (URL, repo, number), optionally linked to a story. By default it does not call GitHub; an optional sync (see below) can cache the status of linked issues and pull requests, and import the open, unassigned issues of a project's linked repository as references.

## Architecture

- Single Go binary: REST API under `/api/v1`, with the built web UI embedded and served by the same process.
- In-process database: SQLite (pure-Go `modernc.org/sqlite`, no cgo), persisted on disk in WAL mode.
- No authentication in v1 (intended for a single user or trusted network).

## Requirements

- Go 1.22 or newer (developed with Go 1.26)
- Node.js and npm (to build the web UI; not needed for Go-only work)

## Running

```sh
make build && ./dprocess     # builds the web UI, embeds it, builds the server
# or, without the UI build step:
make run                     # go run ./cmd/dprocess
```

Open http://127.0.0.1:8080/ for the web UI. Without `make web` the server still runs, but `/` answers with a "UI has not been built" message; the API works either way.

| Setting  | Flag     | Environment      | Default           |
|----------|----------|------------------|-------------------|
| Database | `--db`   | `DPROCESS_DB`    | `./dprocess.db`   |
| Listen   | `--addr` | `DPROCESS_ADDR`  | `127.0.0.1:8080`  |
| GitHub status sync | `--github-sync`, `--github-sync-interval` | `DPROCESS_GITHUB_SYNC=1`, `DPROCESS_GITHUB_TOKEN` | off, 15m |

**GitHub status sync (optional, off by default).** With `--github-sync`, or after `PUT /api/v1/github-sync` with `{"enabled": true}` while the server runs (and `{"enabled": false}` to stop it again; the setting is kept in memory only, so after a restart the flag and environment decide, and the token and interval are never taken from the API), the server reads (GET) the title and open/closed/merged state of every linked issue and pull request and caches it; `remote_status` on issues and pull requests shows it (the UI shows an open/closed/merged/unknown badge beside each link while the sync is on), and `GET /api/v1/github-sync` reports whether the sync runs and how the last run went. `DPROCESS_GITHUB_TOKEN` is optional (public repositories work without one, at GitHub's low anonymous rate limit). A missing, invalid or rate-limited token never fails the server: the run stops, `last_error` says why, and status stays `unknown`. Status older than 24 hours, or for an item GitHub no longer shows, is `unknown` too. The sync's only write to GitHub is assigning imported issues to the token owner (see below); the status refresh and the list requests are GET only.

**Importing GitHub issues (the same run).** Every sync run first imports issues, then refreshes the status, so a reference the import creates already carries its `remote_status` after that run. The import needs all three: the sync is on, `DPROCESS_GITHUB_TOKEN` is set, and a project is linked to a repository through `github_repo_url`; without a token, or for a project with no linked repository, it does nothing and that is not an error. For every linked repository it lists (one list per run however many projects link it, all pages followed) that repository's **open issues that have no assignee** - closed issues, assigned issues and pull requests (GitHub marks those list entries with a `pull_request` key) are not imported - and creates an issue reference in **every project linked to that repository** that does not have it yet. A created reference carries `github_repo` `owner/repo` and `github_url` `https://github.com/{owner}/{repo}/issues/{number}` in canonical lower-case, both built from the project's linked repository and the issue number (not from GitHub's `html_url`, so a renamed or transferred repository cannot put a reference under another name), the issue number, GitHub's title, an empty `kind` and no story; no story or epic is created. At most **20 references are created per sync run**, counted across all projects (one GitHub issue created in two projects counts twice), taking repositories in order of their lowest linked project id and, within a repository, in the order GitHub returns them: created, oldest first; reaching the cap is silent and the rest follows on later runs. A reference that already exists in a project is never changed by the import, and an issue that later gets closed or assigned on GitHub is left in DProcess untouched - while its issue is still open and unassigned, a reference you delete by hand is created again by a later run; once the issue is assigned (see below) it is no longer listed, so a deleted reference stays gone until the issue is un-assigned on GitHub. A linked repository that cannot be listed (not found, forbidden, issues disabled) is reported in `last_error` naming the project and `owner/repo`, the import continues with the other repositories and the status refresh still runs; as in the status sync, a rejected token or a rate limit ends the whole run and shows in `last_error`. Turning the sync off or stopping the server cancels an import in flight.

**Assigning imported issues to the token owner.** After a repository's issues have been listed, the sync assigns each listed issue (open, unassigned) to the owner of `DPROCESS_GITHUB_TOKEN`, so it is not listed and imported again. An issue is assigned once **every project that links its repository has the reference** (created in this run or already there, whoever made it - a reference you added by hand to an open, unassigned issue is assigned too); if one project's insert failed or the 20-reference cap stopped before all projects got it, the issue is left alone and tried again on a later run. One request per issue: `POST /repos/{owner}/{repo}/issues/{number}/assignees` with `{"assignees": [login]}`, which adds the owner without touching other assignees. The owner's login comes from `GET /user`, looked up on the first run that has an issue to assign and kept while the sync runs (a failed lookup is not kept and is asked again on the next run, at most once per run); the token is sent only to the configured GitHub API host. Only personal access tokens (classic or fine-grained) are supported; a GitHub App installation token cannot be resolved by `GET /user`. The token needs push access to the repository (a fine-grained token needs the "Issues: write" permission); GitHub may answer success and still ignore the assignee, which DProcess treats as a failed assignment. At most **20 assignment requests are sent per sync run**, counted across all repositories (failed requests count, the lookup does not); reaching it is silent, creating references still goes on up to its own cap of 20, and the remaining issues are assigned on later runs - so are issues whose assignment failed and issues referenced before assigning existed. A rejected token or a rate limit (including a 403 with a `Retry-After` header) on the lookup or an assignment ends the run like any other; any other failure is reported in `last_error` as `github assign: project N owner/repo#M: ...` (N the lowest linked project id) or `github assign: cannot determine the token owner: ...`, the first error of the run is kept, and the other issues and the status refresh still run.

The database path is relative to the directory the server is started from. WAL mode also creates `-wal` and `-shm` files next to it. `make clean` removes the binary and database files.

## API

```sh
curl -s localhost:8080/api/v1/health
curl -s -X POST  localhost:8080/api/v1/projects -d '{"name":"Demo","description":"first project"}'
curl -s          localhost:8080/api/v1/projects
curl -s          localhost:8080/api/v1/projects/1
curl -s -X PATCH localhost:8080/api/v1/projects/1 -d '{"name":"Renamed"}'
curl -s -X PATCH localhost:8080/api/v1/projects/1 -d '{"github_repo_url":"https://github.com/acme/widgets"}'   # link a repo; "" clears it
curl -s -X DELETE localhost:8080/api/v1/projects/1

# epics
curl -s -X POST localhost:8080/api/v1/projects/1/epics -d '{"name":"Login"}'
curl -s          localhost:8080/api/v1/projects/1/epics?state=draft
curl -s          localhost:8080/api/v1/epics/1          # includes allowed_transitions
curl -s -X PATCH localhost:8080/api/v1/epics/1 -d '{"description":"..."}'
curl -s -X POST  localhost:8080/api/v1/epics/1/transition -d '{"to":"review","reason":"ready","actor":"ann"}'
curl -s          localhost:8080/api/v1/epics/1/history
curl -s -X DELETE localhost:8080/api/v1/epics/1         # 409 while it has stories

# stories
curl -s -X POST localhost:8080/api/v1/epics/1/stories -d '{"name":"Login form","acceptance_criteria":"...","estimate_loc":150,"assignee":"bob"}'
curl -s          localhost:8080/api/v1/epics/1/stories
curl -s          'localhost:8080/api/v1/projects/1/stories?state=draft&epic=1&assignee=bob'
curl -s          localhost:8080/api/v1/stories/1        # includes warnings and allowed_transitions
curl -s -X PATCH localhost:8080/api/v1/stories/1 -d '{"estimate_loc":null}'   # null clears the estimate
curl -s -X POST  localhost:8080/api/v1/stories/1/transition -d '{"to":"review"}'
curl -s          localhost:8080/api/v1/stories/1/history
curl -s -X DELETE localhost:8080/api/v1/stories/1

# dependencies: story 1 depends on story 2
curl -s -X PUT    localhost:8080/api/v1/stories/1/dependencies/2   # idempotent; returns the story with depends_on/dependents
curl -s -X DELETE localhost:8080/api/v1/stories/1/dependencies/2   # 404 if the dependency does not exist

# tags and comments (the same routes exist under /epics/{id}/...)
curl -s -X PUT    localhost:8080/api/v1/stories/1/tags/backend      # idempotent; tags are lower-cased
curl -s -X DELETE localhost:8080/api/v1/stories/1/tags/backend      # 404 if not tagged
curl -s          'localhost:8080/api/v1/projects/1/stories?tag=backend'   # epics support ?tag= too
curl -s -X POST  localhost:8080/api/v1/stories/1/comments -d '{"body":"Needs a design review","author":"ann"}'
curl -s          localhost:8080/api/v1/stories/1/comments

# GitHub pull requests linked to a story
curl -s -X POST   localhost:8080/api/v1/stories/1/pull-requests -d '{"github_url":"https://github.com/acme/widgets/pull/57"}'
curl -s           localhost:8080/api/v1/stories/1/pull-requests        # also listed in GET /stories/1 as pull_requests
curl -s -X DELETE localhost:8080/api/v1/stories/1/pull-requests/1

# GitHub issue references (GitHub is contacted only when the optional sync is on)
curl -s -X POST  localhost:8080/api/v1/projects/1/issues -d '{"github_url":"https://github.com/acme/widgets/issues/42","title":"Crash on save","kind":"bug","story_id":1}'
curl -s          'localhost:8080/api/v1/projects/1/issues?story=1'
curl -s -X PATCH localhost:8080/api/v1/issues/1 -d '{"story_id":null}'   # unlink from the story
curl -s -X DELETE localhost:8080/api/v1/issues/1
```

Tags match `^[a-z0-9][a-z0-9._:-]{0,49}$` after trimming and lower-casing (422 otherwise). Comments cannot be edited or deleted.

A project can optionally be linked to a GitHub repository with `github_repo_url` (on `POST /projects` and `PATCH /projects/{id}`; every project response carries it, `""` when unset). Only `https://github.com/{owner}/{repo}` is accepted (the host `github.com` is matched case-insensitively here and in issue and pull request links; surrounding whitespace, one trailing slash and one trailing `.git` are stripped; stored canonical and lower-case; anything else, such as another host, `http`, a query string or an extra path like `/tree/main`, is 422 and changes nothing). PATCH with `""` or whitespace clears the link, `null` or an absent field leaves it unchanged. Several projects may link the same repository. Issues and pull requests carry a `warnings` array: it contains `repo_mismatch` when the project has a linked repository and the item belongs to another one. This is only a warning (creating or updating the item still succeeds), it is computed on every read, and no GitHub API call is made for it.

In the web UI the story description and acceptance criteria, the epic description on the epic page and the project description on the project page render Markdown (CommonMark plus tables, read-only task lists, `~~strikethrough~~` and bare URLs as links). Raw HTML is shown as literal text, images are not loaded (their alt text and URL are shown), and only absolute `http`, `https` and `mailto` targets become links. List previews, search results, comments and the edit forms show the raw text.

In the web UI the project page has a "GitHub repository" form (text field and Save; an empty value clears the link; the server's message is shown when it refuses a value) and a link to the repository. Issues and pull requests whose `warnings` contain `repo_mismatch` show an "other repo" badge beside their link on the story page and on the project's issues page.

Pull request links accept only URLs of the form `https://github.com/{owner}/{repo}/pull/{number}` (same strict rules as issues: optional trailing slash, no query string, fragment or extra path such as `/files`; issue URLs are rejected, 422). The URL is stored in canonical lower-case form; linking the same pull request twice to a story returns 409. The list is part of the story record, so it is frozen with it: adding or removing a link on a `finished` or `cancelled` story returns 409. Deleting a story deletes its links.

Issues accept only URLs of the form `https://github.com/{owner}/{repo}/issues/{number}` (optional trailing slash; no query string or fragment; pull request URLs are rejected) with 422 otherwise. The URL is stored in canonical lower-case form and cannot be changed afterwards (delete and recreate instead). Referencing the same issue twice in a project returns 409. A `story_id` must belong to the same project as the issue (422). Deleting a story unlinks its issues; deleting a project that still has issues returns 409.

`GET /stories/{id}`, the dependency `PUT` and the tag `PUT` return `depends_on`, `dependents` and linked `issues` lists (dependency entries have id, epic_id, name, state). A dependency must connect two different stories of the same project (422 otherwise) and must not create a cycle, direct or transitive (409).

An `estimate_loc` above 400 is accepted, and the story response then carries `"warnings": ["estimate_exceeds_400_loc"]`. `POST /stories/{id}/move` with `{"epic_id": N, "actor": "optional"}` moves a story to another epic of the same project (422 for another project, a missing, null or non-positive `epic_id`) and returns the full story as `GET /stories/{id}` does (dependencies, issues and pull requests included, plus `warnings` and `allowed_transitions`). The story's state and everything else stay as they are; one `state_history` row is written with the same `from_state` and `to_state` and the reason `moved from epic <old> to epic <new>`. Moving a story to its current epic is a no-op (200, no history row, even for a finished or cancelled story). Otherwise a `finished` or `cancelled` story cannot move (409), a `finished` or `cancelled` target epic refuses it (409), and the target epic's state must allow the story's state (409): a `draft` story accepts `draft`, `review` and `ready` epics, a story in `review` accepts `review` and `ready`, and a story in `design`, `implementation`, `ready_for_testing`, `testing` or `pr_review` accepts `ready` only. Deleting a story that other stories depend on returns 409.

An epic's or story's state cannot be changed with PATCH, only through `transition`. An illegal transition returns 409 and an unknown state returns 422.

**Epic rules:** an epic starts in `draft` and moves forward only: `draft` to `review` to `ready` to `finished`. It can be `cancelled` from `draft`, `review` or `ready`; `finished` and `cancelled` are final. Two rules involve its stories:

- To finish, every story must be `finished` or `cancelled` and at least one must be `finished` (409 otherwise; the message names the blocking stories).
- Cancelling an epic cancels all of its stories that are not already `finished` or `cancelled`, in the same transaction. Each cancelled story gets a history entry with the reason `epic N cancelled: ...`. Finished stories stay finished.
- A `finished` or `cancelled` epic accepts no new stories (409), and no story can be moved into it (409).

**Story rules:** a story starts in `draft` and normally moves forward: `draft`, `review`, `design`, `implementation`, `ready_for_testing`, `testing`, `pr_review`, `finished`. It can also step back from `implementation` to `design`, from `ready_for_testing` to `implementation` or `design`, from `testing` to `implementation` or `design`, and from `pr_review` to `design` (the pull request review failed). It can be `cancelled` from any state except `finished`; `finished` and `cancelled` are final. Two rules involve other records (both answer 409 with an explanatory message):

- A story can move to `review` only while its epic is `review` or `ready`, and to `design` only while its epic is `ready`. (Because an epic can leave `ready` only by finishing or being cancelled, which needs or forces its stories to be final, this also covers `implementation`, `ready_for_testing`, `testing` and `pr_review`.) Cancelling is never gated.
- A story can move to `finished` only when every story it depends on is `finished`. A cancelled dependency does not count; remove the dependency or cancel the story instead.

**Finished and cancelled stories are frozen.** They cannot be modified (409):

- Editing a story's fields (`PATCH`) is rejected.
- Adding a dependency to such a story, or removing one from it, is rejected. A live story may still depend on a finished or cancelled story, and a live story may always drop a dependency, including one on a cancelled story.
- A `finished` story cannot be deleted. A `cancelled` story can be (unless other stories still depend on it).
- Tags, comments and GitHub issue links are not part of the freeze and stay open on finished and cancelled stories.

Errors are returned as `application/problem+json` documents (`title`, `status`, `detail`):

| Status | Meaning                                                       |
|--------|---------------------------------------------------------------|
| 400    | Malformed JSON or unknown fields                              |
| 404    | Resource not found                                            |
| 409    | Conflict (e.g. deleting a project that still has epics)       |
| 422    | Validation failure (e.g. empty name)                          |

## Development

```sh
make test       # Go: go vet + go test
make web-test   # web: typecheck + vitest
make plugin-test # plugin helper scripts: python3 -m unittest discover -s plugins/test (needs Go and Python 3.12+)
make check      # everything (including plugin-test), plus a check that the generated API types match the spec
make dev-web    # Vite dev server with hot reload; proxies /api to a server on 127.0.0.1:8080
make gen-api    # regenerate web/src/api/schema.d.ts after editing api/openapi.yaml
```

For UI work, run the server in one terminal (`make run`) and `make dev-web` in another, then open the URL Vite prints.

The API is described by `api/openapi.yaml`. The web client types (`web/src/api/schema.d.ts`) are generated from it and committed; edit the spec, run `make gen-api`, and commit both.

## Claude Code plugin

DProcess ships a [Claude Code](https://code.claude.com) plugin, `dprocess`: a suite of skills for working with a DProcess project plan from Claude Code. The skills are meant to run from a clone of this repository, against a running DProcess server.

| Skill | You say | What it does |
|-------|---------|--------------|
| `/dprocess:init` | "set up dprocess" | Asks for your DProcess server's URL, checks that a server answers there and saves it; every other skill of the plugin then uses it. |
| `/dprocess:implement-story` | "implement story 80" | Only for stories in `design`. Switches to the design branch and renames it to `scratch/story80` — or, when the story came back from `testing` or `pr_review`, resumes on `scratch/story80` (no rename) and gives the dev the findings of the latest return — moves the story to `implementation`, and has a dev (who cannot see the tests) implement it while the tester who wrote the tests answers its questions; runs no tests, only build, vet and typecheck; then the story moves to `ready_for_testing`. |
| `/dprocess:test-story` | "test story 90" | Only for stories in `ready_for_testing`. Switches to `scratch/story90`, moves the story to `testing` and has a tester (fresh-eyes, low effort) run only the story's new tests (the commands in the latest `New tests` comment on the story, or the tests the branch adds when there is none). Failures go to a dev (high effort) and the tester to fix; if they cannot, the story gets the failure details and moves back to `design`. When all is green the dev commits; with no pull request yet it opens one, and with an open pull request on the branch it pushes and comments on it (no new PR, no second link); the story moves to `pr_review`. |
| `/dprocess:review-pr` | "review the PR of story 90" | Only for stories in `pr_review` that have a pull request link; a reading review of the story against the diff, no tests are run. A fresh-eyes interviewer (low effort) compares the PR with the story on the server and questions an interviewee (your configuration, high effort) about every conflict. If both approve, the finish gate is checked first: the PR is merged and the story moves to `finished` only when the gate is met (story in `pr_review`, epic `ready`, every dependency `finished`); when it is not, nothing is merged, a comment records that the PR was not merged and why, the story stays in `pr_review` and the user is told what to do and to run `/dprocess:review-pr` again; if they cannot agree, the interviewee documents the findings on the PR (the story comment starts with `Review findings`) and the story moves back to `design`, where `/dprocess:implement-story` resumes on `scratch/story80` with those findings and the open pull request stays open for `/dprocess:test-story` to update. |
| `/dprocess:complete-story-lifecycle` | "complete story 90", "complete stories 90, 91 and 95" | Looks the story up and runs the stage skills in turn (`review-story`, `design-story`, `implement-story`, `test-story`, `review-pr`) until it is `finished`. Does nothing for a finished or cancelled story. With several stories it works through them one at a time, completing unfinished dependencies first (also ones you did not list), and stops before starting anything when the dependencies are circular or one is cancelled. Stops and reports when a human is needed: an epic that is not in the right state, a question only you can answer, a refused move or failed stage, a run in progress, or a story that went back to `design` more than twice. After a backward move `/dprocess:implement-story` resumes on `scratch/story80` with the findings. Running it again continues from the current state. |
| `/dprocess:review-story` | "review story 27" | Only for draft stories. An interviewee subagent (your configuration, high reasoning effort) and a fresh-eyes interviewer question each other until both are clear about the scope and requirements; the interviewee then updates the story on the server and moves it to `review`. |
| `/dprocess:design-story` | "design story 50" | Only for stories in `review`. On a scratch branch (`scratch/story50-design`) a dev (fresh-eyes), a tester and a requirements engineer acting as the customer's voice agree on the design by writing the tests first; the tester runs only its new tests, confirms they fail on an assertion about the missing feature, and records them (test names and exact commands) in a `New tests` comment on the story; the dev and the requirements engineer review them, and the story then moves to `design`. |

More skills will be added to the same plugin.

The plugin's tests are in `plugins/test/`, outside the plugin folder so they are not shipped. They use only the Python standard library: a harness builds and starts a real DProcess server (no web UI needed) once per run and runs the helper scripts against it. Run them with `make plugin-test` (needs Go and Python 3.12+); `make check` includes them.

### Install

Requirements:

- Claude Code 2.1.275 or newer.
- A running DProcess server (`make run`, which listens on `127.0.0.1:8080` by default). After installing, run `/dprocess:init` once to tell the plugin its URL; it is saved in `~/.config/dprocess/config.json` (or `$XDG_CONFIG_HOME/dprocess/config.json`). Without it the plugin uses `http://127.0.0.1:8080`, and the environment variable `DPROCESS_URL`, if set, overrides both.
- Python 3, `git`, `make`, Go and Node.js, as for the project itself, and the GitHub CLI `gh`, signed in, for pull requests.
- For the browser checks the skill runs on UI stories: `google-chrome`, `sqlite3` and Node.js 22 or newer.

Clone the repository first, then install the plugin from the local clone (the marketplace is read from the clone's `.claude-plugin/marketplace.json`, so no GitHub access from Claude Code is needed):

```sh
git clone https://github.com/drightho/dprocess.git
cd dprocess
```

Then, in a Claude Code session (use the path to your clone; `.` is the current directory):

```
/plugin marketplace add ./
/plugin install dprocess@dprocess-marketplace
```

From a shell the same is `claude plugin marketplace add ./` and `claude plugin install dprocess@dprocess-marketplace`, with `--scope user` (all your projects, the default), `--scope project` (everyone who works in a repository; collaborators still install it themselves) or `--scope local` (only you, in one repository). Then run `/reload-plugins` or start a new session; `/plugin` lists what is installed.

To try it from a clone without installing, start Claude Code with `claude --plugin-dir ./plugins/dprocess` (and `/reload-plugins` after editing the plugin). `claude plugin validate ./plugins/dprocess` checks the manifest.

Update with `git pull`, then `claude plugin marketplace update dprocess-marketplace` and `claude plugin update dprocess@dprocess-marketplace` (users stay on a plugin version until `version` in `plugins/dprocess/.claude-plugin/plugin.json` changes, so bump it when you change the plugin). Remove with `claude plugin uninstall dprocess@dprocess-marketplace`.

### Use

Open Claude Code in your clone of DProcess and say what you want, one stage at a time:

```
review story 80       # draft -> review
design story 80       # review -> design, tests written on scratch/story80-design
implement story 80    # design -> implementation -> ready_for_testing, on scratch/story80
```

`implement-story` checks that the story is in `design` and its epic `ready`, switches to `scratch/story80-design` and renames it `scratch/story80`, then runs a dev and a tester. When the story came back from `testing` or `pr_review` it resumes on `scratch/story80` instead (no rename) and gives the dev the findings of the latest return. The dev works in a separate worktree from which the test files have been removed, so it implements from the story alone; when it has a question the tester, who wrote the tests, answers it in words (never with test code), and you are asked if neither can settle it. The dev's commits are brought back onto the branch, build, vet and typecheck are run and their result reported (implement-story runs no tests), and the story moves to `ready_for_testing`. Nothing is pushed.

Status changes always go to the server configured with `/dprocess:init` (or `DPROCESS_URL`), recorded with the actor `claude` (`DPROCESS_ACTOR` changes that). Claude never starts a server of its own for this and never edits the database file.

The implement-story helper can also be used by hand:

```sh
DP="python3 plugins/dprocess/skills/implement-story/scripts/dpstory.py"
$DP find "landing"                          # look a story up by name
$DP show 80                                 # detail and preflight
$DP move 80 implementation --reason "..."   # the server enforces the workflow rules
```

## Layout

```
cmd/dprocess/            main: flags, wiring, graceful shutdown
api/                     openapi.yaml and the Go package that embeds it
web/                     React + TypeScript + Vite app (src/), embed.go embeds the built dist/
internal/store/          SQLite access, embedded migrations (migrations/*.sql)
internal/service/        business rules (state transitions)
internal/workflow/       epic and story state machines
internal/api/            HTTP handlers, JSON and error helpers, UI/SPA serving
plugins/dprocess/        the Claude Code plugin (skills/ and their scripts)
.claude-plugin/          marketplace.json: makes this repository an installable plugin marketplace
```

## License

MIT, see [LICENSE](LICENSE).
