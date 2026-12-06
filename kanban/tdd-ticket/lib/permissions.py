"""What a headless station may do without asking.

Anything not allowed is denied, and the station halts naming it. Every rule
the orchestrator needs lives here, a test command for another kind of project
included. Never add one to a repo's .claude/settings.json for it. See ADR-0018.
"""

# Folders a station reads beside the project, passed as `--add-dir`, `~` as
# written. Installed skills sit outside it, and a skill reads its siblings'
# files through them. No path-scoped Read rule matches there, so a folder it is.
ADDED_DIRS = ("~/.claude/skills",)

ALLOWED_TOOLS = (
    # Skills and pr-ticket's fresh subagent.
    "Skill", "Agent",
    # Code in the project, and comment bodies written outside it.
    "Edit(./**)", "Write(./**)", "Edit(//tmp/**)", "Write(//tmp/**)",
    # Reading git.
    "Bash(git status:*)", "Bash(git log:*)", "Bash(git diff:*)", "Bash(git show:*)",
    "Bash(git blame:*)", "Bash(git branch:*)", "Bash(git rev-list:*)", "Bash(git rev-parse:*)",
    "Bash(git fetch:*)",
    # Writing git, on the ticket branch.
    "Bash(git add:*)", "Bash(git commit:*)", "Bash(git push:*)", "Bash(git checkout:*)",
    "Bash(git restore:*)", "Bash(git worktree:*)", "Bash(git mv:*)", "Bash(git rm:*)",
    # The ticket and its PR. Only comment read/patch on `gh api`; no merge, no close.
    "Bash(gh issue view:*)", "Bash(gh issue comment:*)", "Bash(gh pr view:*)",
    "Bash(gh pr list:*)", "Bash(gh pr checks:*)", "Bash(gh pr create:*)",
    "Bash(gh pr comment:*)", "Bash(gh pr edit:*)", "Bash(gh pr ready:*)",
    "Bash(gh pr reopen:*)", "Bash(gh repo view:*)",
    "Bash(gh api -X GET repos/*/*/issues/*/comments *)",
    "Bash(gh api -X PATCH repos/*/*/issues/comments/* *)",
    # Common test runners.
    "Bash(python3 -m unittest:*)", "Bash(python3 -m pytest:*)", "Bash(pytest:*)",
    "Bash(uv run pytest:*)", "Bash(npm test:*)", "Bash(npm run test:*)", "Bash(pnpm test:*)",
    "Bash(go test:*)", "Bash(cargo test:*)", "Bash(make test:*)",
    # Claude Code Mods.
    "Bash(claude plugin test:*)",
)

# Deny wins over allow, so these cut the dangerous forms out of `git push:*`.
DISALLOWED_TOOLS = (
    "Bash(git push --force:*)", "Bash(git push -f:*)",
    "Bash(git push --force-with-lease:*)", "Bash(git push --delete:*)",
    "AskUserQuestion",
    # Deletes go through `git rm`, which a commit records and the PR shows.
    "Bash(rm:*)",
)
