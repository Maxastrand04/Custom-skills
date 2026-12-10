# kanban

The ticket workflow. Each skill leaves an artifact the next one reads, and GitHub issues hold the board.

| Skill | What it does |
|-------|--------------|
| `map-epic` | Files an `epic: (N)` issue from a one-sentence goal and slices it into `(N.M)` tickets as sub-issues. Re-run it as tickets close to turn open questions into new tickets. |
| `new-ticket` | Files a standalone ticket for work no epic covers and sets its effort level. Owns `ticket-shapes.md`, the format every ticket follows. |
| `grill-docs` | Interviews you about a plan one round at a time, with a recommended answer for each question, and keeps `CONTEXT.md`, `docs/adr/`, and `docs/pcr/` up to date as decisions settle. Claude can start it on its own, and `new-ticket`, `map-epic`, `architect-ticket`, and `brainstorming` borrow it for their interviews. Works with a ticket or without one. |
| `architect-ticket` | The red step. Settles the public interface, writes it as stubs, writes an acceptance file of failing tests, then commits and pushes once you approve. |
| `implement-ticket` | The green step. Fills in the bodies until the acceptance file passes, without touching signatures or tests. |
| `refactor-ticket` | The refactor step. Checks the tests cover the ticket, runs the full suite, cleans the code against the project's records, folds the acceptance tests into the unit tests, and closes the issue. |
| `unit-test-ticket` | The second refactor session. Folds the acceptance file into the unit tests and tidies them. |
| `review-diff` | Reviews any branch against its ticket, fixes code smells and record breaches, and leaves a review note on the PR or the issue. For branches that skipped `refactor-ticket`. |
| `pr-ticket` | Pushes a committed branch, rewrites its ticket PR from the commits and diff while CI runs, and takes every test result from CI, running none itself. It writes red and yellow items in `For the reviewer` as checkboxes and marks the PR ready only when CI is green, or the change is docs-only and CI ran nothing, and every item is ticked. Otherwise it leaves a draft for you to tick through and flip, or rerun it, and a rerun keeps your ticks. Runs in a fresh subagent, and Claude starts it on its own whenever a ticket branch needs its PR. Works without the kanban. |
| `execute-ticket` | Runs red, green, and refactor in one unattended session for a ticket labelled `effort:minor`, then hands the branch to `pr-ticket`. |
| `tdd-ticket` | Runs a `medium`, `major` or `minor` ticket's whole route from one session. It gates the ticket, opens its branch, draft PR and decisions comment, runs the architect grill with you, then starts its orchestrator, `orchestrator.py`, which runs each later station and `pr-ticket` in a headless `claude -p` session on a fixed model and checks each one against git, the commits and the ticket PR's CI. When a station hits a hard stop, it asks you in chat and restarts the orchestrator with your answer. Claude Code only, and not in the plugin. |
| `helper-skill` | Owns the commit tool the stations commit and push through, and its list of leg words. Also carries copies of the base files the stations read, so the kanban works when the base ships as a separate plugin. Nobody runs it. Edit the originals and run `scripts/sync-helper-skill.py`. |
| `amend-pcr` | Loads when a convention in `docs/pcr/` blocks the work. Ranks the ripple, gives a verdict, and amends or retires the PCR only after you approve the listed changes. The only skill that edits `docs/pcr/`. Model-invoked. |

Run `map-epic` or `new-ticket` first. They label each ticket with how much of you it needs, per `new-ticket/ticket-shapes.md`. The label then picks the route:

- `effort:medium`, `effort:major` and `effort:minor` run `tdd-ticket`. It grills the interface with you on `medium` and `major`, then runs every later station headless and asks you only at a station's hard stop. On `minor` it runs `execute-ticket` and `review-diff` with no grill. You next see the PR.
- `effort:trivial` is an ordinary session where you watch the agent and check what no test reaches.

The five stations `implement-ticket`, `refactor-ticket`, `unit-test-ticket`, `execute-ticket` and `review-diff` are user-invoked, and the orchestrator starts each one by slash command. `architect-ticket` stays model-invoked so `tdd-ticket` can invoke it in its own chat, while `tdd-ticket` itself remains user-invoked. You can still run the stations by hand, in the order `tdd-ticket` would.

## Every branch has a ticket PR

Whichever station creates a ticket's branch opens a draft PR for it straight away, and every later station writes its notes there. The ticket keeps the spec, and the PR keeps the history. `review-diff` opens the draft on branches built in an ordinary session. Spec changes go on both as dated amendment notes, once you approve them. The contract is `pr-ticket/ticket-pr.md`, which the stations read through `helper-skill`.

## Every branch ends at pr-ticket

However a branch was built, it gets one review before its PR:

- **`effort:major` or `effort:medium`** runs `refactor-ticket`, then `unit-test-ticket`, then `pr-ticket`.
- **`effort:minor` or `effort:trivial`**, and any branch built by hand, runs `review-diff`, then `pr-ticket`.

Nothing enforces the review on a hand-run route. `pr-ticket` says in the PR body whether a review note covers the branch, and flags test files left off the project's convention, such as an unfolded acceptance file. `execute-ticket` calls `pr-ticket` itself, except under `tdd-ticket`, which runs both reviews and `pr-ticket` for you.
