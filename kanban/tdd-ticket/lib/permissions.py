"""What a headless station may do without asking.

Anything not allowed is denied, and the station halts naming it. Every rule
the orchestrator needs lives here, a test command for another kind of project
included. Never add one to a repo's .claude/settings.json for it. See ADR-0018.
"""

import os


SKILLS_DIR = "~/.claude/skills"
# The commit tool as a station is told to run it, never by its folder in the repo.
INSTALLED_COMMIT_TOOL = f"{SKILLS_DIR}/helper-skill/commit.py"
_USE_THE_TOOL = f"the commit tool, `python3 {INSTALLED_COMMIT_TOOL}`, which commits and pushes"
# Extra folders a station may read beside the project.
# /tmp is a station's scratch space: comment bodies, checkouts of older commits.
READ_DIRS = (SKILLS_DIR, "/tmp")


def added_dirs(skills=SKILLS_DIR):
    """Folders a station reads beside the project, passed as `--add-dir`.

    Installed skills sit outside the project, and a skill reads its siblings'
    files through them. A read is checked where a symlink leads, so each linked
    skill's real folder is added beside `skills`; no path-scoped Read rule
    matches there, and bare `Read` would open the whole machine. A missing
    `skills` folder adds nothing more.
    """
    folder = os.path.expanduser(skills)
    names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    links = (os.path.join(folder, n) for n in names)
    return (skills, *(os.path.realpath(p) for p in links if os.path.islink(p)))


ADDED_DIRS = (*added_dirs(SKILLS_DIR), *(folder for folder in READ_DIRS if folder != SKILLS_DIR))

def _script_rules(script):
    """The allow rules for `script`, a path starting `~`. Rules don't expand
    `~`, so it is allowed both as written and expanded."""
    return tuple(f"Bash(python3 {path}:*)" for path in (script, os.path.expanduser(script)))


ALLOWED_TOOLS = (
    # Skills and pr-ticket's fresh subagent.
    "Skill", "Agent",
    # Code in the project, and comment bodies written outside it.
    "Edit(./**)", "Write(./**)", "Edit(//tmp/**)", "Write(//tmp/**)",
    # Searching the project for files and text.
    "Glob(./**)", "Grep(./**)",
    # The glossary the user's CLAUDE.md tells every session to gloss against.
    "Read(~/.claude/glossary.md)",
    # Reading git.
    "Bash(git status:*)", "Bash(git log:*)", "Bash(git diff:*)", "Bash(git show:*)",
    "Bash(git blame:*)", "Bash(git branch:*)", "Bash(git rev-list:*)", "Bash(git rev-parse:*)",
    "Bash(git fetch:*)", "Bash(git ls-tree:*)",
    # Writing git, on the ticket branch.
    "Bash(git add:*)", "Bash(git checkout:*)",
    "Bash(git restore:*)", "Bash(git worktree:*)", "Bash(git mv:*)", "Bash(git rm:*)",
    # Committing and pushing, which only the commit tool does.
    *_script_rules(INSTALLED_COMMIT_TOOL),
    # The ticket and its PR. Only comment read/patch on `gh api`; no merge, no close.
    "Bash(gh issue view:*)", "Bash(gh issue comment:*)", "Bash(gh pr view:*)",
    "Bash(gh pr list:*)", "Bash(gh pr checks:*)", "Bash(gh pr create:*)",
    "Bash(gh pr comment:*)", "Bash(gh pr edit:*)", "Bash(gh pr ready:*)",
    "Bash(gh pr reopen:*)", "Bash(gh repo view:*)",
    "Bash(gh api -X GET repos/*/*/issues/*/comments *)",
    # The same read without -X GET, the form stations write. A body flag would post a comment, as `gh pr comment` can.
    "Bash(gh api repos/*/*/issues/*/comments*)",
    # One comment by its id, such as the decisions comment.
    "Bash(gh api -X GET repos/*/*/issues/comments/* *)",
    "Bash(gh api -X PATCH repos/*/*/issues/comments/* *)",
    # Common test runners.
    "Bash(python3 -m unittest:*)", "Bash(python3 -m pytest:*)", "Bash(pytest:*)",
    "Bash(uv run pytest:*)", "Bash(npm test:*)", "Bash(npm run test:*)", "Bash(pnpm test:*)",
    "Bash(go test:*)", "Bash(cargo test:*)", "Bash(make test:*)", "Bash(node --test:*)",
    # Type checkers.
    "Bash(npm run typecheck:*)",
    # Claude Code Mods.
    "Bash(claude plugin test:*)",
    # The CI reader, in pr-ticket and its helper-skill copy.
    *(rule for skill in ("pr-ticket", "helper-skill")
      for rule in _script_rules(f"{SKILLS_DIR}/{skill}/ci.py")),
)

_SEARCH_TOOLS = ("Glob", "Grep")
_SECRET_TOOLS = ("Read", *_SEARCH_TOOLS)
_SECRET_PATHS = (
    "~/.ssh/**", "~/.aws/**", "~/.gnupg/**", "~/.config/gh/**",
    "./.env", "./.env.*", "./**/.env", "./**/.env.*",
)
_SECRET_REASON = "nothing; secret locations are off limits"

# Deny wins over allow, so these keep plain commits and pushes away from
# stations and secret locations off limits. Each deny rule maps to the allowed
# form a station uses instead, which `guidance` hands to every session.
DISALLOWED_TOOLS = {
    "Bash(git commit:*)": _USE_THE_TOOL,
    "Bash(git push:*)": _USE_THE_TOOL,
    "Bash(git push --force:*)": "the commit tool; a rejected push is a halt",
    "Bash(git push -f:*)": "the commit tool; a rejected push is a halt",
    "Bash(git push --force-with-lease:*)": "the commit tool; a rejected push is a halt",
    "Bash(git push --delete:*)": "nothing; leave remote branches alone",
    "AskUserQuestion": "a halt block, since nobody reads the session",
    # Deletes go through `git rm`, which a commit records and the PR shows.
    "Bash(rm:*)": "`git rm`",
    **{f"{tool}({path})": _SECRET_REASON for path in _SECRET_PATHS for tool in _SECRET_TOOLS},
}


def parse_rule(rule):
    """A rule's tool name and bracketed body, such as `("Bash", "git status:*")`
    for `Bash(git status:*)`. The body is None for a rule that names a tool
    alone, such as `Skill`."""
    name, bracket, body = rule.partition("(")
    return name, body[:-1] if bracket else None


def rule_folder(body):
    """The folder a path rule's body covers: `.` for `./**`, the project,
    and the absolute `/tmp` for `//tmp/**`."""
    return body.removesuffix("/**").replace("//", "/", 1)


def _folder_label(body):
    folder = rule_folder(body)
    return "the project" if folder == "." else folder


def _deny_label(name, body):
    if body is None:
        return name
    return rule_folder(body) if body.endswith("/**") else body.removesuffix(":*")


def guidance(allowed=ALLOWED_TOOLS, disallowed=DISALLOWED_TOOLS, added=READ_DIRS):
    """The text a Claude station session gets before its prompt, telling it
    what it may run.

    `allowed` is a sequence of allow rules, `disallowed` a mapping of deny
    rule to the allowed form to use instead (both spelled as `claude
    --allowedTools` spells them), and `added` a sequence of extra readable
    folders outside the project. The text names, each once:

    - every tool an allow rule names by name alone, such as `Skill`, and every
      scoped search tool such as `Glob` and `Grep` with its folder;
    - every Bash command prefix, as the command a station types, such as
      `git status` for `Bash(git status:*)`;
    - the project, every folder in `added`, and every file an allow rule lets
      a station read;
    - every folder a Write or Edit rule lets a station change, the project
      for `./**` and the absolute folder for a `//` body, such as `/tmp`;
    - every command, tool or location a deny rule blocks, such as `rm` for
      `Bash(rm:*)` or `~/.ssh` for `Read(~/.ssh/**)`, beside the allowed form
      from `disallowed`.

    It also says, whatever the lists hold, to run every command from the
    project root, never to `cd` into a subfolder, never to use `git -C`, to
    read files with Read, find files with Glob, search text with Grep, and to
    edit files with the Edit tool, never with an inline script. It says to run
    a skill's script through the skills folder, never through the folder a
    skill links to. It says that when a call is denied, the station reaches
    the same end with another tool on these lists, and halts with Point
    `tool denied` and the denied command as Evidence only when no allowed tool
    can finish the task.

    Reads nothing but its arguments, so a rule or folder edited in its inputs
    shows up in the next call.

    Raises ValueError naming the rule when a deny rule's allowed form is
    empty.
    """
    tools, commands, reads, folders = [], [], [], {}
    for rule in allowed:
        name, body = parse_rule(rule)
        if body is None:
            tools.append(name)
        elif name == "Bash":
            commands.append(body.removesuffix(":*"))
        elif name == "Read":
            reads.append(body)
        elif name in _SEARCH_TOOLS:
            tools.append(f"{name}, in {_folder_label(body)}")
        else:
            folders.setdefault(_folder_label(body), []).append(name)

    lines = [
        "Nobody can approve a request in this session. Use only what is listed here.",
        "Run every command from the project root, one command per call. Never `cd` into a subfolder.",
        "Read files with Read, find files with Glob, and search text with Grep, not with shell commands.",
        "Never point git at a folder with `-C`; run git from the project root.",
        "Never pass an inline script to an interpreter through the shell; edit files with the Edit tool.",
        f"Run a skill's script, such as `ci.py`, as `python3 {SKILLS_DIR}/<skill>/<script>`, "
        "never through the folder a skill links to.",
        "When a call is denied, reach the same end with another tool on these lists. Halt with Point "
        "`tool denied` and the denied command as Evidence only when no allowed tool can finish the task.",
    ]

    def section(title, items):
        if items:
            lines.extend(["", title, *(f"- {item}" for item in dict.fromkeys(items))])

    section("Tools you may use:", tools)
    section("Bash commands you may run, with any arguments after them. A `*` stands for any text:",
            [f"`{command}`" for command in commands])
    section("Files and folders you may read:", ["the project", *added, *reads])
    section("Folders you may change:",
            [f"{folder}, with {' and '.join(dict.fromkeys(names))}" for folder, names in folders.items()])

    denied = []
    for rule, instead in disallowed.items():
        if not instead:
            raise ValueError(f"deny rule {rule} has no allowed form")
        name, body = parse_rule(rule)
        denied.append(f"`{_deny_label(name, body)}`: use {instead}")
    section("Denied, each with what to use instead:", denied)
    return "\n".join(lines)
