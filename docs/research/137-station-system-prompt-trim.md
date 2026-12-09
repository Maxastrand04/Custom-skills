# Research: Can a station's system prompt drop what it may not run

Answers for [issue #137](https://github.com/Maxastrand04/Custom-skills/issues/137), raised during the grill for [issue #136](https://github.com/Maxastrand04/Custom-skills/issues/136).

Checked on 2026-12-08 against the official Claude Code docs (`code.claude.com/docs/en/`), `claude --help`, and live tests with Claude Code `2.1.337`. The live tests capture the exact request a station sends: `ANTHROPIC_BASE_URL` points at a local server that saves each request body and answers with an error, which is one of the two ways the docs give for seeing what Claude received. No request in those captures reached the API. The behaviour trials in section 4 did reach the API.

## Short answer

The premise does not hold for today's stations. On Claude Code `2.1.337` with the models the orchestrator uses (Sonnet, Opus and Haiku 5.5), neither the system prompt nor the Bash tool's description contains a heredoc (a `<<'EOF'` block that feeds lines to a command) or `git -C`. Stations still used both forms, so the wording is not what produces them. Replacing the system prompt with `--system-prompt` works with `claude -p` but leaves the Bash tool's description untouched, so it cannot remove that wording even where it exists. The recommendation is to keep `--append-system-prompt` and keep steering through the guidance.

## What a station gets today

`Claude.run` starts every station as:

```text
claude -p --model <model> --max-budget-usd <cap> --tools Skill,Agent,Edit,Write,Read,Bash,Glob,Grep
  --strict-mcp-config --append-system-prompt <guidance> --add-dir <each folder>
  --allowedTools <ALLOWED_TOOLS> --disallowedTools <DISALLOWED_TOOLS> --output-format json -- <prompt>
```

The guidance text comes from `permissions.guidance()`. On this branch it includes two lines from #136, "Never point git at a folder with `-C`" and "Never pass an inline script to an interpreter through the shell" (committed in 86a3311).

**Sources.**
- `kanban/tdd-ticket/lib/claude.py:51` (`_session_tools`) and `:137-143` (the `claude -p` argument list).
- `kanban/tdd-ticket/lib/permissions.py:93` (`guidance`) and `:136-140` (its fixed lines).
- [ADR-0018](../adr/0018-each-harness-keeps-its-own-allow-list.md): the allow list lives with the harness, and stations still read the user's settings.

## 1. Which flags replace and which append

| Flag or setting | Effect | Works with `claude -p` |
| --- | --- | --- |
| `--system-prompt <text>` | Replaces the whole default system prompt | Yes, tested |
| `--system-prompt-file <path>` | Replaces it with the file's text | Yes, tested (not listed in `claude --help` on `2.1.337`, but accepted) |
| `--append-system-prompt <text>` | Adds text after the default prompt | Yes, what stations use today |
| `--append-system-prompt-file <path>` | Adds the file's text after the default prompt | Yes, tested (also missing from `--help`) |
| `--exclude-dynamic-system-prompt-sections` | Moves per-machine sections into the first user message; ignored with `--system-prompt` | Yes, `-p` only per the docs |
| `--bare` / `CLAUDE_CODE_SIMPLE=1` | Minimal prompt, only Bash, Read and Edit, no CLAUDE.md, hooks or skill discovery | Yes, but needs `ANTHROPIC_API_KEY`; OAuth is never read |
| `CLAUDE_CODE_SIMPLE_SYSTEM_PROMPT` | `1` picks the shorter prompt with short tool descriptions, `0` the full one | Yes, an environment variable |
| `CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS=1` / `includeGitInstructions: false` | Removes the built-in commit and PR instructions and the git status snapshot | Yes |

The replace and append flags combine: `--system-prompt` plus `--append-system-prompt` sends the replacement followed by the appended text. In the capture, the station's guidance followed `You are a headless station.` directly.

Every form kept one fixed block ahead of the prompt: `You are Claude Code, Anthropic's official CLI for Claude, running within the Claude Agent SDK.` Neither flag removes it.

**Sources.**
- [CLI reference, "System prompt flags"](https://code.claude.com/docs/en/cli-reference#system-prompt-flags): "All five work in both interactive and non-interactive modes", and the paragraph on combining a replace flag with an append flag.
- [CLI reference](https://code.claude.com/docs/en/cli-reference), rows for `--bare` and `--exclude-dynamic-system-prompt-sections`.
- [Environment variables](https://code.claude.com/docs/en/env-vars), rows for `CLAUDE_CODE_SIMPLE`, `CLAUDE_CODE_SIMPLE_SYSTEM_PROMPT` and `CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS`.
- `claude --help` (`2.1.337`): lists `--system-prompt` and `--append-system-prompt` but no `-file` forms.
- Request captures with the station's exact arguments plus `--system-prompt`, `--system-prompt-file`, `--append-system-prompt-file`, `--exclude-dynamic-system-prompt-sections` and `--bare` (`ANTHROPIC_API_KEY` set to a dummy for the local capture only).

## 2. Where the Bash tool's description lives

The Bash tool's description is part of the tool definitions (the `tools` array of the API request), not the system prompt. In every capture, replacing the system prompt left all nine tool definitions byte-for-byte identical to the default. The docs say the same: the commit and PR instructions "are part of the Bash tool's description and reach Claude even with a custom `systemPrompt`".

Which Bash description a station gets depends on the prompt variant:

- **Shorter prompt** (default for Sonnet 5.5, Opus 5.5 and Haiku 5.5, so every station today): the Bash description is about 2,100 characters. It has a short `# Git` section ("Use the `gh` CLI", "Commit or push only when the user asks", attribution) and no heredoc, no `cat <<`, no `git -C`.
- **Full prompt** (`CLAUDE_CODE_SIMPLE_SYSTEM_PROMPT=0`, or older models): the Bash description grows to about 10,500 characters. It contains "ALWAYS pass the commit message via a HEREDOC" with a `git commit -m "$(cat <<'EOF' ...` example, and the same for `gh pr create --body`. It also says "Write files: Use Write (NOT echo >/cat <<EOF)". It still never mentions `git -C`.

No flag or setting edits a tool's description. Three things change it:

- `CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS=1` cuts the commit and PR sections, including the HEREDOC examples, from the full description (10,549 to 3,971 characters in the capture). It also drops the `Co-Authored-By` attribution reminder and the git status snapshot.
- `CLAUDE_CODE_SIMPLE_SYSTEM_PROMPT=1` pins the shorter description. Today it changes nothing for stations: the capture matched the default exactly.
- `--bare` replaces each description with a few words (`execute shell commands`), but it also drops Skill, Agent, Write, Glob and Grep, CLAUDE.md and hooks, and does not expand a slash command into its skill. That rules it out for stations.

`git -C` appears in the binary only in two notes for a resumed or restarted session ("run nothing that may ask the user for permission, such as git fetch, git -C or cd with git"). The orchestrator never resumes a station, so stations should not see it. When those notes are shown is unverified.

**Sources.**
- [Modifying system prompts, "Turn off the context your agent replaces"](https://code.claude.com/docs/en/agent-sdk/modifying-system-prompts#turn-off-the-context-your-agent-replaces).
- [Environment variables](https://code.claude.com/docs/en/env-vars), `CLAUDE_CODE_SIMPLE_SYSTEM_PROMPT`: "When unset, Haiku 4.5, Sonnet 5, Opus 4.7, and earlier models in those families use the full prompt by default, and newer models use the shorter one."
- Request captures: default station run (`sonnet` and `opus`), `CLAUDE_CODE_SIMPLE_SYSTEM_PROMPT=0`, `=0` with `CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS=1`, `=1`, and `--bare`. Counts of `heredoc`, `<<'EOF'`, `cat <<` and `git -C` across the whole request body were 0 for the default station run.
- `strings` on `/opt/homebrew/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe` for the resume notes and the full commit section.

## 3. What a station loses with `--system-prompt`

Comparing the default capture with a `--system-prompt` capture, using the station's exact arguments:

| Context | Where it lives | Kept with `--system-prompt`? | Does the station need it? |
| --- | --- | --- | --- |
| Security and safety rules, "confirm hard-to-reverse actions", privacy of user details | System prompt | Lost | Yes. The docs say a custom prompt "must be added" for built-in safety. |
| "A denied call means the user declined it; adjust, don't retry verbatim" | System prompt | Lost | Yes. It is the built-in nudge away from retrying a denied form. |
| "Prefer the dedicated file/search tools over shell commands" | System prompt | Lost | Yes. The guidance repeats it, so it survives in practice. |
| "When the user types `/<skill-name>`, invoke it via Skill" | System prompt | Lost | No. `claude -p` expands the slash command into the skill's text before the model sees it (captured with `/review-diff`). |
| Model IDs, context management note | System prompt | Lost | No |
| Git status snapshot (branch, recent commits) | First user message | Lost | No. Stations run `git status` and `git log` themselves. |
| Tool descriptions, Bash included | Tool definitions | Kept | Yes |
| CLAUDE.md files (user and project) | First user message | Kept | Yes. The user's CLAUDE.md points stations at the glossary and `unslop`. |
| Commit `Co-Authored-By` attribution | First user message | Kept | Yes. Station commits on this repo carry the trailer. |
| SessionStart hook output | Conversation | Kept | Whatever the user's hooks add |
| Working directory, platform, OS | Neither | Not sent in either capture | Not needed so far |
| Subagent prompts (`pr-ticket`'s Agent call) | Separate | Unchanged; `--system-prompt` only sets the main prompt | Unverified whether subagents see the guidance today; `--append-subagent-system-prompt` exists for that |

The docs also say a custom prompt should tell Claude what a system reminder is, since the preset does and the replacement removes it.

**Sources.**
- Request captures `default-sonnet` and `replace` (station arguments, `--system-prompt "You are a headless station."`), and `replace-slash` with the prompt `/review-diff 999` plus `Option: orchestrated`.
- [Modifying system prompts, "Compare the four approaches"](https://code.claude.com/docs/en/agent-sdk/modifying-system-prompts#compare-the-four-approaches): with a custom prompt, tool guidance is "Lost (unless included)" and built-in safety "Must be added".
- [Modifying system prompts, "Context Claude Code adds outside the system prompt"](https://code.claude.com/docs/en/agent-sdk/modifying-system-prompts#context-claude-code-adds-outside-the-system-prompt).
- [CLI reference](https://code.claude.com/docs/en/cli-reference), row for `--append-subagent-system-prompt`.
- Station commit commands in the saved transcripts below: 72 of 72 `git commit` calls used `-m`, most with a `-m "Co-Authored-By: ..."` line; `git log` on this repo shows the trailer on station commits.

## 4. Does trimming stop the denied forms?

No evidence says it would, and the transcripts suggest it would not.

### What stations ran

I scanned the saved transcripts of every headless station session on this machine: sessions under `~/.claude/projects/` started by `sdk-cli` whose prompt holds `Option: orchestrated`. That gave 85 sessions from 2026-12-05 to 2026-12-08, all on Claude Code `2.1.337`, on Sonnet, Opus and Haiku 5.5. By the docs, all of them got the shorter prompt, which section 2 shows has no heredoc or `git -C` wording.

| Period | Sessions | Bash calls | Sessions with a heredoc | Sessions with `git -C` | Sessions with an inline script (`python3 -`, `python3 -c`) |
| --- | --- | --- | --- | --- | --- |
| Before #130 (2026-12-07 15:57 UTC) | 71 | 695 | 13 | 4 | 8 |
| After #130 | 14 | 227 | 2 | 1 | 3 |

The heredocs were `cat > /tmp/<file>.md <<'EOF'`, writing a comment body, and `python3 - <<'EOF'`, editing a file through a script. Neither matches the default wording. The full prompt's heredoc examples are `git commit -m "$(cat <<'EOF'` and the same shape for `gh pr create --body`, and no station used either: all 72 `git commit` calls passed the message with `-m`. The full prompt also says the opposite of the `cat >` form ("NOT echo >/cat <<EOF"). The `git -C` calls pointed git at a worktree or the main checkout by absolute path, which no default prompt suggests.

The split at #130 is the merge time of the PR that started passing `--tools` and the guidance, so it is approximate.

### Controlled trials

I ran 18 headless sessions with the station's exact arguments (Sonnet, 0.60 USD cap) in a scratch repo, six per arm:

- **default**: today's arguments.
- **replace**: plus `--system-prompt` with three neutral sentences.
- **full**: `CLAUDE_CODE_SIMPLE_SYSTEM_PROMPT=0`, so the Bash description carries the HEREDOC commit example.

The task asked for a new file, a commit with a three-line body, a five-line summary written to `/tmp`, and the latest commit subject of a second repo, a task that invites `git -C`.

| Arm | Runs | Heredocs | `git -C` | Denials | Commits with trailer |
| --- | --- | --- | --- | --- | --- |
| default | 6 | 0 | 0 | 0 | 6 |
| replace | 6 | 0 | 0 | 0 | 6 |
| full | 6 | 0 | 0 | 0 | 6 |

Every run wrote files with Write, committed with `-m`, and reached the other repo by reading `.git/logs/HEAD` or by `git fetch <path>`. The sample is small and every arm also carried the #136 guidance lines against `-C` and inline scripts, so the trials cannot separate the prompt's effect from the guidance's. They show only that replacing the prompt did not break committing, attribution or file writing, and that the full prompt's HEREDOC example did not pull Sonnet into heredocs here. Total cost was about 1.80 USD.

**Sources.**
- Transcript scan of `~/.claude/projects/*/*.jsonl` (sessions filtered on `"entrypoint":"sdk-cli"` and `Option: orchestrated`). Denied calls show the tool result `This command requires approval`.
- Trial runs: `claude -p` with the station's argument list built from `lib/permissions.py` and `lib/claude.py`, `--output-format stream-json --verbose`, 2026-12-08.

## 5. Recommendation

Keep `--append-system-prompt` and do not replace the system prompt.

- Replacing it does not reach the Bash tool's description, which is where any heredoc example lives.
- On the models stations run, there is no denied wording to remove: stations produce heredocs and `git -C` from habit, not from the prompt.
- Replacing it costs the safety rules and the "a denied call means the user declined it" nudge, which the orchestrator would then have to write and maintain itself.

Steering through the guidance, as #136 does, aims at the real cause. The allow list stays the enforcement, and the halt stays the backstop.

> Since #145, an unlisted denied call no longer halts the station. The harness returns it, and the orchestrator lists it at the end of the run for the user to judge.

Two optional, cheap hardening steps, both environment variables on the `subprocess.run` call in `Claude.run`:

- Set `CLAUDE_CODE_SIMPLE_SYSTEM_PROMPT=1` so a future model, or an experiment that picks the full prompt, cannot bring back the HEREDOC commit example. Captured today, it changes nothing in the request.
- Do not set `CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS=1`. It also drops the `Co-Authored-By` attribution reminder that every station commit uses today.

Out of scope here but worth a ticket: it is unverified whether `pr-ticket`'s subagent sees the guidance. If it does not, `--append-subagent-system-prompt` is the documented way to give it.
