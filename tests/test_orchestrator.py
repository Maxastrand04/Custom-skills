"""Tests for the tdd-ticket orchestrator.

Every test runs against a throwaway world: a bare `origin` repo, a working
clone that is the current directory, and fake `gh` and `claude` commands first
on PATH. Both fakes read and log through the JSON file named by FAKE_WORLD.

The fake `gh` answers `issue view`, `pr list --head`, `pr checks`, `pr view`
and `repo view` with JSON, accepts `pr edit`, `pr ready` and the like silently,
and fails anything else. `pr checks` with no checks exits 1 with gh's "no checks
reported" message, and exits 1 when any check failed.

It also remembers what it is told to write. `pr create` needs `--head`, fails
when `origin` has no such branch or the branch holds no commit past its base,
and otherwise records an open PR, with the commit `origin/<head>` pointed at,
and prints its URL. `pr comment` and `issue comment` append to the PR's or the
issue's `comments`. A command whose first two words are listed in `fail_on`
exits 1 with `HTTP 422: Validation Failed`.

The fake `claude` takes its station from the first station name its arguments
and stdin mention, and its model from `--model`. It runs the next scripted
action for that station, or the station's normal green run: commit, push, end
with the result block. It answers plain text, or JSON with
`--output-format json`. It rejects a model listed in `rejected_models`, and an
action may add `denials` or an `api_error_status` to the JSON answer.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "kanban/tdd-ticket"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import orchestrator as orc  # noqa: E402
from lib import github  # noqa: E402
from lib.settings import SETTINGS_PATH  # noqa: E402
from test_pane import MEDIUM, MINOR, Mailbox, expected, states  # noqa: E402

N = 7
BRANCH = "7-add-widgets"
PR_URL = "https://github.com/o/r/pull/5"
REPORT = "\n".join([
    "Branch    7-add-widgets, pushed",
    "Suite     green, 3 tests",
    "Title     feat: Add widgets",
    f"PR        {PR_URL}, marked ready",
    "Review    current",
    "Reviewer  none",
])
PASS = [{"name": "tests", "state": "SUCCESS", "bucket": "pass"}]
FAIL = [{"name": "tests", "state": "FAILURE", "bucket": "fail"}]
DECISIONS_WITH_TICKS = """## Decisions

<details><summary>implement-ticket</summary>

- [x] Kept retries at 3, because the API rate-limits.

</details>
"""

SPEC_BODY = """## Goal

Widgets exist.

## Spec

### Interface

- A widget

### Behaviour

1. The user adds a widget

## Out of scope

- Gadgets

## Branch

Implement on `<this issue's number>-add-widgets`. Whoever opens the branch prepends the number.
"""

FAKE_GH = r'''
import json, os, subprocess, sys
path = os.environ["FAKE_WORLD"]
w = json.load(open(path))
argv = sys.argv[1:]
with open(w["gh_log"], "a") as log:
    log.write(json.dumps(argv) + "\n")
if w.get("gh_fail"):
    sys.stderr.write("HTTP 401: Bad credentials\n")
    sys.exit(1)

def out(obj, code=0):
    print(json.dumps(obj))
    sys.exit(code)

def flag(name):
    return argv[argv.index(name) + 1] if name in argv else None

def branch_of(target):
    if target is None:
        return subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"],
                              capture_output=True, text=True).stdout.strip()
    for head, prs in w["prs"].items():
        for pr in prs:
            if target in (str(pr["number"]), "#" + str(pr["number"]), pr["url"]):
                return head
    return target

def body_arg():
    if "--body-file" in argv:
        return open(flag("--body-file")).read()
    return flag("--body") or ""

def save():
    json.dump(w, open(path, "w"))

if " ".join(argv[:2]) in w.get("fail_on", []):
    sys.stderr.write("HTTP 422: Validation Failed\n")
    sys.exit(1)

if argv[:2] == ["pr", "create"]:
    head = flag("--head")
    if head is None:
        sys.stderr.write("could not determine the current branch\n")
        sys.exit(1)
    base = flag("--base") or "main"
    tip = subprocess.run(["git", "--git-dir", w["origin"], "rev-parse", "--verify", "-q",
                          "refs/heads/" + head], capture_output=True, text=True).stdout.strip()
    ahead = subprocess.run(["git", "--git-dir", w["origin"], "rev-list", "--count",
                            base + ".." + head], capture_output=True, text=True).stdout.strip()
    if not tip or ahead in ("", "0"):
        sys.stderr.write("pull request create failed: No commits between %s and %s\n" % (base, head))
        sys.exit(1)
    pr = {"number": 5, "state": "OPEN", "url": "https://github.com/o/r/pull/5",
          "isDraft": "--draft" in argv, "title": flag("--title"), "baseRefName": base,
          "body": body_arg(), "created_at_head": tip, "comments": []}
    w["prs"].setdefault(head, []).append(pr)
    save()
    print(pr["url"])
    sys.exit(0)

if argv[:2] == ["pr", "comment"]:
    branch = branch_of(argv[2] if len(argv) > 2 and not argv[2].startswith("-") else None)
    prs = [p for p in w["prs"].get(branch, []) if p["state"] == "OPEN"]
    if not prs:
        sys.stderr.write("no pull requests found for branch %r\n" % branch)
        sys.exit(1)
    comments = prs[0].setdefault("comments", [])
    comments.append({"id": "c%d" % len(comments), "body": body_arg()})
    save()
    print(prs[0]["url"] + "#issuecomment-1")
    sys.exit(0)

if argv[:2] == ["issue", "comment"]:
    w["issue"].setdefault("comments", []).append({"body": body_arg()})
    save()
    print("https://github.com/o/r/issues/%d#issuecomment-1" % w["issue"]["number"])
    sys.exit(0)

head2 = argv[:2]
if head2 == ["issue", "view"]:
    out(w["issue"])
if head2 == ["pr", "list"]:
    out(w["prs"].get(flag("--head"), []))
if head2 == ["repo", "view"]:
    out({"defaultBranchRef": {"name": "main"}, "nameWithOwner": "o/r"})
if head2 in (["pr", "checks"], ["pr", "view"]):
    target = argv[2] if len(argv) > 2 and not argv[2].startswith("-") else None
    branch = branch_of(target)
    subject = subprocess.run(["git", "--git-dir", w["origin"], "log", "-1", "--format=%s", branch],
                             capture_output=True, text=True).stdout.strip()
    checks = w["checks"].get(subject, w["checks"]["*"])
    if head2 == ["pr", "view"]:
        pr = (w["prs"].get(branch) or [{}])[0]
        conclusion = {"pass": "SUCCESS", "fail": "FAILURE", "skipping": "SKIPPED"}
        rollup = [{"name": c["name"], "status": "COMPLETED", "conclusion": conclusion[c["bucket"]]}
                  for c in checks]
        # A list of mergeable states answers one per call, the last one for good.
        if isinstance(pr.get("mergeable"), list):
            states = pr["mergeable"]
            pr = dict(pr, mergeable=states[0])
            if len(states) > 1:
                del states[0]
                json.dump(w, open(path, "w"))
        out(dict(pr, headRefName=branch, statusCheckRollup=rollup))
    if not checks:
        sys.stderr.write("no checks reported on the '%s' branch\n" % branch)
        sys.exit(1)
    out(checks, 1 if any(c["bucket"] == "fail" for c in checks) else 0)
if len(argv) > 1 and argv[0] in ("pr", "issue") and argv[1] in (
        "edit", "create", "close", "ready", "reopen"):
    sys.exit(0)
sys.stderr.write("fake gh: unsupported %r\n" % argv)
sys.exit(1)
'''

FAKE_CLAUDE = r'''
import json, os, select, subprocess, sys
path = os.environ["FAKE_WORLD"]
w = json.load(open(path))
argv = sys.argv[1:]
stdin = ""
if not sys.stdin.isatty() and select.select([sys.stdin], [], [], 0.2)[0]:
    stdin = sys.stdin.read()
# `--add-dir` values are skill folders, so their names would read as the station.
flags = [a for i, a in enumerate(argv) if i == 0 or argv[i - 1] != "--add-dir"]
text = "\n".join(flags) + "\n" + stdin
names = ["implement-ticket", "refactor-ticket", "unit-test-ticket",
         "execute-ticket", "review-diff", "pr-ticket"]
# The station comes from the prompt, after `--`, or stdin. The flags before it
# carry permission rules and guidance that name skill paths, such as pr-ticket's ci.py.
asked = "\n".join((argv[argv.index("--") + 1:] if "--" in argv else []) + [stdin])
found = {n: asked.find(n) for n in names if n in asked}
station = min(found, key=found.get)
model = argv[argv.index("--model") + 1] if "--model" in argv else ""
with open(w["claude_log"], "a") as log:
    log.write(json.dumps({"station": station, "model": model, "argv": argv, "prompt": text}) + "\n")

# Real `claude -p` prints this, with is_error true and exit 1, for a model it rejects.
if model in w.get("rejected_models", []):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": True,
                      "api_error_status": 404, "permission_denials": [],
                      "result": f"There's an issue with the selected model ({model}). "
                                "It may not exist or you may not have access to it."}))
    sys.exit(1)

n =w["issue"]["number"]
default_commits = {
    "implement-ticket": [f"feat: #{n} implement green"],
    "refactor-ticket": [f"refactor: #{n} refactor"],
    "unit-test-ticket": [f"test: #{n} tidy and fold"],
    "execute-ticket": [f"test: #{n} red", f"feat: #{n} green"],
    "review-diff": [],
    "pr-ticket": [],
}
calls = w["calls"].get(station, 0)
script = w["claude"].get(station, [])
action = script[calls] if calls < len(script) else {}
w["calls"][station] = calls + 1
json.dump(w, open(path, "w"))

def git(*args):
    subprocess.run(["git", *args], check=True, capture_output=True)

if action.get("checkout"):
    git("fetch", "-q", "origin")
    git("checkout", "-q", action["checkout"])
if action.get("branch"):
    git("checkout", "-q", "-b", action["branch"])
    git("commit", "-q", "--allow-empty", "-m", f"chore: #{n} start")
commits = action.get("commits", [{"subject": s} for s in default_commits[station]])
for i, c in enumerate(commits):
    files = c.get("files", {f".fake/{station}-{calls}-{i}.txt": c["subject"]})
    for name, content in files.items():
        os.makedirs(os.path.dirname(name) or ".", exist_ok=True)
        open(name, "w").write(content)
    for name in c.get("delete", []):
        git("rm", "-q", name)
    git("add", "-A")
    git("commit", "-q", "-m", c["subject"])
if (commits or action.get("branch")) and action.get("push", True):
    git("push", "-q", "origin", "HEAD")

result = action.get("result", "green")
as_json = "--output-format" in argv and argv[argv.index("--output-format") + 1] == "json"
if result == "crash":
    sys.stderr.write("fake crash\n")
    sys.exit(1)
if result == "cap":
    if as_json:
        print(json.dumps({"type": "result", "subtype": "error_max_budget_usd", "is_error": True, "result": ""}))
    else:
        print("Error: Exceeded USD budget")
    sys.exit(1)
if result == "none":
    body = "All done, nothing to report."
else:
    block = "\n".join([
        "Station   " + action.get("station", station),
        "Result    " + result,
        "Step      " + action.get("step", "Report"),
        "Commits   " + (", ".join(c["subject"] for c in commits) or "none"),
        "Point     " + action.get("point", "none"),
        "Evidence  " + action.get("evidence", "none"),
        "Guess     none",
        "Options   " + action.get("options", "none"),
    ])
    report = action.get("report", w["report"] if station == "pr-ticket" and result == "green" else "")
    body = (report + "\n\n" if report else "") + block
if as_json:
    print(json.dumps({"type": "result", "subtype": "success", "result": body,
                      "is_error": "api_error_status" in action,
                      "api_error_status": action.get("api_error_status"),
                      "permission_denials": action.get("denials", [])}))
else:
    print(body)
'''


def block(station, result="green", step="Report", point="none", evidence="none", options="none"):
    return "\n".join([
        f"Station   {station}",
        f"Result    {result}",
        f"Step      {step}",
        "Commits   none",
        f"Point     {point}",
        f"Evidence  {evidence}",
        "Guess     none",
        f"Options   {options}",
    ])


def denial(tool, **tool_input):
    """One entry of `permission_denials` as real `claude -p` prints it."""
    return {"tool_name": tool, "tool_use_id": "toolu_1", "tool_input": tool_input}


WEBFETCH = "WebFetch(https://example.com)"
CURL = "Bash(curl https://example.com)"


def webfetch():
    """A denied WebFetch, which no allow or deny rule covers. The harness names it `WEBFETCH`."""
    return denial("WebFetch", url="https://example.com")


def curl():
    """A denied `curl`, which no allow or deny rule covers. The harness names it `CURL`."""
    return denial("Bash", command="curl https://example.com")


MERGE = f"chore: #{N} merge main"
GREEN = f"feat: #{N} implement green"
HAND_MERGE = "Merge main by hand"


def advance(w, files, subject="feat: Add login (#140)", branch="main"):
    """Push one commit to `branch` on origin from a second clone."""
    other = w.dir / "other"
    if not other.exists():
        w.git("clone", "-q", str(w.origin), str(other), cwd=w.dir)
    w.git("fetch", "-q", "origin", cwd=other)
    w.git("checkout", "-q", "-B", branch, f"origin/{branch}", cwd=other)
    for name, content in files.items():
        path = other / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    w.git("add", "-A", cwd=other)
    w.git("commit", "-q", "-m", subject, cwd=other)
    w.git("push", "-q", "origin", f"HEAD:{branch}", cwd=other)
    w.git("fetch", "-q", "origin")
    return w.git("rev-parse", f"origin/{branch}")


def contains(w, commit):
    """True when origin/<BRANCH>'s history holds `commit`."""
    w.git("fetch", "-q", "origin")
    return subprocess.run(["git", "merge-base", "--is-ancestor", commit, f"origin/{BRANCH}"],
                          cwd=w.work).returncode == 0


def subjects(w):
    w.head()
    return w.git("log", "--format=%s", f"origin/{BRANCH}").splitlines()


def checks_read(w):
    return [c for c in w.gh_calls() if c[:2] == ["pr", "checks"]]


def station_model(w, station):
    return w.settings["routes"]["major"][station]["model"]


class World:
    """A bare origin, a working clone as the current directory, the fakes, and
    a copy of the shipped settings file."""

    def __init__(self, test):
        self.dir = Path(tempfile.mkdtemp())
        self.origin = self.dir / "origin.git"
        self.work = self.dir / "work"
        self.settings_path = self.dir / "settings.json"
        self.settings = json.loads(SETTINGS_PATH.read_text())
        self.save_settings()
        self.bin = bin_dir = self.dir / "bin"
        bin_dir.mkdir()
        for name, source in (("gh", FAKE_GH), ("claude", FAKE_CLAUDE)):
            exe = bin_dir / name
            exe.write_text(f"#!{sys.executable}\n{source}")
            exe.chmod(0o755)
        self.file = self.dir / "world.json"
        self.state = {
            "issue": {"number": N, "title": "feat: Add widgets", "body": SPEC_BODY, "state": "OPEN",
                      "labels": [{"name": "ticket:task"}, {"name": "effort:major"}], "comments": []},
            "prs": {BRANCH: [{"number": 5, "state": "OPEN", "url": PR_URL, "baseRefName": "main", "comments": []}]},
            "checks": {"*": PASS},
            "claude": {},
            "calls": {},
            "gh_fail": False,
            "origin": str(self.origin),
            "report": REPORT,
            "gh_log": str(self.dir / "gh.log"),
            "claude_log": str(self.dir / "claude.log"),
        }
        self.save()

        old_cwd, old_env = os.getcwd(), dict(os.environ)
        os.environ["PATH"] = f"{bin_dir}{os.pathsep}{old_env['PATH']}"
        os.environ["FAKE_WORLD"] = str(self.file)
        for key in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
            os.environ[key] = "Test"
        for key in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
            os.environ[key] = "test@example.com"

        def restore():
            os.chdir(old_cwd)
            os.environ.clear()
            os.environ.update(old_env)
        test.addCleanup(restore)

        self.git("init", "-q", "--bare", "-b", "main", str(self.origin), cwd=self.dir)
        self.git("clone", "-q", str(self.origin), str(self.work), cwd=self.dir)
        os.chdir(self.work)
        self.write({
            "README.md": "widgets\n",
            "tests/test_existing.py": "def test_x():\n    pass\n",
            "docs/adr/0001-shape.md": "# ADR-0001: Shape\n",
            "docs/pcr/0001-style.md": "# PCR-0001: Style\n",
        })
        self.commit("chore: seed")
        self.git("push", "-q", "-u", "origin", "HEAD:main")

    def save(self):
        self.file.write_text(json.dumps(self.state))

    def save_settings(self):
        self.settings_path.write_text(json.dumps(self.settings, indent=2))

    def entry(self, level, station, **changes):
        self.settings["routes"][level][station].update(changes)
        self.save_settings()

    def drop_claude(self):
        """Leave no `claude` on PATH, the fake removed and the real one out of reach."""
        (self.bin / "claude").unlink()
        os.environ["PATH"] = os.pathsep.join([str(self.bin), "/usr/bin", "/bin"])

    def run(self, level="major", resume=None):
        """`orc.run` for the ticket, reading this world's settings file."""
        return orc.run(N, BRANCH, level, resume, settings=self.settings_path)

    def set(self, **changes):
        self.state = json.loads(self.file.read_text())
        self.state.update(changes)
        self.save()

    def script(self, station, *actions):
        self.set(claude=dict(json.loads(self.file.read_text())["claude"], **{station: list(actions)}))

    def label(self, *names):
        issue = dict(self.state["issue"], labels=[{"name": n} for n in names])
        self.set(issue=issue)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.work, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, files):
        for name, content in files.items():
            path = self.work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)

    def commit(self, subject, files=None, delete=()):
        self.write(files or {f".seed/{len(self.git('log', '--oneline', '--all').splitlines())}.txt": subject})
        for name in delete:
            self.git("rm", "-q", name)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject)

    def push(self):
        self.git("push", "-q", "-u", "origin", "HEAD")

    def branch(self, *subjects, push=True):
        """Create BRANCH with its start commit plus `subjects`, pushed unless told not to."""
        self.git("checkout", "-q", "-b", BRANCH)
        self.git("commit", "-q", "--allow-empty", "-m", f"chore: #{N} start")
        for subject in subjects:
            self.commit(subject)
        if push:
            self.push()

    def red_branch(self):
        """A branch the way architect-ticket leaves it: a test file, red, pushed."""
        self.git("checkout", "-q", "-b", BRANCH)
        self.git("commit", "-q", "--allow-empty", "-m", f"chore: #{N} start")
        self.commit(f"feat: #{N} architect red", {"tests/test_widgets.py": "def test_a():\n    pass\n"})
        self.push()

    def head(self):
        self.git("fetch", "-q", "origin")
        return self.git("rev-parse", f"origin/{BRANCH}")

    def claude_calls(self):
        path = Path(self.state["claude_log"])
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def gh_calls(self):
        path = Path(self.state["gh_log"])
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def stations(self):
        return [(c["station"], c["model"]) for c in self.claude_calls()]

    def load(self):
        self.state = json.loads(self.file.read_text())
        return self.state

    def prs(self):
        return self.load()["prs"].get(BRANCH, [])

    def pr(self):
        return self.prs()[0]

    def pr_comments(self):
        return [c["body"] for c in self.pr().get("comments", [])]

    def issue_comments(self):
        return [c["body"] for c in self.load()["issue"].get("comments", [])]

    def origin_log(self, *fmt):
        return self.git("--git-dir", str(self.origin), "log", *fmt, BRANCH, cwd=self.dir).splitlines()

    def origin_has_branch(self):
        out = self.git("--git-dir", str(self.origin), "branch", "--list", BRANCH, cwd=self.dir)
        return bool(out)

    def gh_writes(self, *heads):
        return [c for c in self.gh_calls() if " ".join(c[:2]) in heads]

    def checkout_from_origin(self):
        """The branch checked out the way a station would, from origin."""
        self.git("fetch", "-q", "origin")
        self.git("checkout", "-q", BRANCH)


class GateTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def test_passes_a_labelled_spec_ticket_with_no_branch(self):
        """A labelled Spec ticket with no branch passes with its level and its Branch-section branch."""
        self.assertEqual(orc.gate("7"), orc.Gate(issue=N, level="major", branch=BRANCH, stop=None))

    def test_reads_the_level_from_the_effort_label(self):
        """The level comes from the effort label, not a fixed route."""
        self.w.label("ticket:task", "effort:minor")
        self.assertEqual(orc.gate("7").level, "minor")

    def test_accepts_a_hash_reference(self):
        """`#7` resolves to issue 7."""
        self.assertEqual(orc.gate("#7").issue, N)

    def test_accepts_an_issue_url(self):
        """An issue URL resolves to its number."""
        self.assertEqual(orc.gate("https://github.com/o/r/issues/7").issue, N)

    def test_raises_on_a_malformed_reference(self):
        """A reference in none of the three forms raises ValueError."""
        with self.assertRaises(ValueError):
            orc.gate("widgets")

    def test_uses_the_branch_the_user_named(self):
        """A named branch replaces the one in the ticket."""
        self.assertEqual(orc.gate("7", branch="7-other-name").branch, "7-other-name")

    def test_derives_the_branch_from_the_title_without_a_branch_section(self):
        """With no Branch section, the slug comes from the title."""
        body = SPEC_BODY.split("## Branch")[0]
        self.w.set(issue=dict(self.w.state["issue"], body=body, title="feat: Add blue widgets"))
        self.assertEqual(orc.gate("7").branch, "7-add-blue-widgets")

    def test_stops_a_trivial_ticket(self):
        """A trivial ticket stops with the supervised-session line."""
        self.w.label("ticket:task", "effort:trivial")
        self.assertEqual(orc.gate("7").stop,
                         "This ticket is labelled trivial because no test covers it. Run a supervised session instead.")

    def test_stops_an_unlabelled_ticket(self):
        """A ticket with no effort label stops with the label line."""
        self.w.label("ticket:task")
        self.assertEqual(orc.gate("7").stop,
                         "#7 has no effort label. Label it per ticket-shapes.md and start again.")

    def test_stops_a_question_ticket(self):
        """A ticket with a Question and no Spec stops."""
        self.w.set(issue=dict(self.w.state["issue"], body="## Question\n\nShould widgets exist?\n"))
        self.assertEqual(orc.gate("7").stop, "#7 is a question ticket. Nothing to implement.")

    def test_stops_when_the_ticket_pr_merged(self):
        """A branch whose ticket PR merged stops."""
        self.w.set(prs={BRANCH: [{"number": 3, "state": "MERGED", "url": "https://github.com/o/r/pull/3"}]})
        self.assertEqual(orc.gate("7").stop,
                         "The PR for 7-add-widgets merged as #3. More work needs a new ticket and branch.")

    def test_stops_a_branch_with_an_earlier_run(self):
        """A branch with commits after its start commit stops, naming the last leg."""
        self.w.branch(f"feat: #{N} architect red", f"feat: #{N} implement green")
        self.assertEqual(orc.gate("7").stop,
                         "#7's branch already reached green, by `implement-ticket`. "
                         "tdd-ticket doesn't resume an interrupted run.")

    def test_reports_an_architect_red_commit_as_red(self):
        """A newest `architect red` commit is reported as red, by architect-ticket."""
        self.w.branch(f"feat: #{N} architect red")
        self.assertIn("reached red, by `architect-ticket`", orc.gate("7").stop)

    def test_a_leg_two_stations_share_names_the_first_listed(self):
        """A newest `refactor` commit is put down to refactor-ticket, not execute-ticket."""
        self.w.branch(f"refactor: #{N} refactor")
        self.assertIn("by `refactor-ticket`", orc.gate("7").stop)

    def test_names_an_unknown_leg(self):
        """A newest commit with unknown leg words names an unknown leg."""
        self.w.branch("wip widgets")
        self.assertEqual(orc.gate("7").stop,
                         "#7's branch already reached an unknown leg. tdd-ticket doesn't resume an interrupted run.")

    def test_passes_a_branch_with_only_its_start_commit(self):
        """A branch holding only its start commit passes."""
        self.w.branch()
        self.assertIsNone(orc.gate("7").stop)

    def test_stops_when_gh_fails(self):
        """A failed gh call stops with a line naming gh and its stderr."""
        self.w.set(gh_fail=True)
        self.assertIn("gh", orc.gate("7").stop)

    def test_gh_failure_stop_carries_stderr(self):
        """The stop line carries gh's stderr."""
        self.w.set(gh_fail=True)
        self.assertIn("HTTP 401: Bad credentials", orc.gate("7").stop)

    def test_runs_no_model(self):
        """The gate never starts a claude session."""
        orc.gate("7")
        self.assertEqual(self.w.claude_calls(), [])

    def test_changes_nothing_on_github(self):
        """The gate makes no write call to GitHub."""
        orc.gate("7")
        writes = [c for c in self.w.gh_calls() if c[:2] != ["issue", "view"] and c[1:2] not in (["list"], ["view"])]
        self.assertEqual(writes, [])


class RunRouteTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def test_major_runs_its_stations_in_order_on_their_models(self):
        """Major runs implement, refactor, unit-test and pr-ticket, each on its own model."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        self.assertEqual(self.w.stations(), [
            ("implement-ticket", "sonnet"), ("refactor-ticket", "opus"),
            ("unit-test-ticket", "sonnet"), ("pr-ticket", "sonnet")])

    def test_medium_runs_the_same_route_as_major(self):
        """Medium runs the same stations as major."""
        self.w.red_branch()
        orc.run(N, BRANCH, "medium")
        self.assertEqual([s for s, _ in self.w.stations()],
                         ["implement-ticket", "refactor-ticket", "unit-test-ticket", "pr-ticket"])

    def test_minor_runs_setup_from_default_branch_when_branch_is_missing(self):
        """A minor run with no branch yet runs setup off origin/main, not the working branch, then finishes."""
        self.w.set(prs={})
        self.w.git("checkout", "-q", "-b", "other-work")
        self.w.write({"unrelated.txt": "stay off ticket branch\n"})
        self.w.commit("chore: unrelated local work")
        self.w.script("execute-ticket", {"checkout": BRANCH})
        outcome = orc.run(N, BRANCH, "minor")
        self.assertEqual((outcome.status, self.w.stations()), ("done", [
            ("execute-ticket", "sonnet"), ("review-diff", "opus"), ("pr-ticket", "sonnet")]))
        subjects = self.w.git("log", "--reverse", "--format=%s", f"origin/main..origin/{BRANCH}").splitlines()
        self.assertEqual(subjects, [f"chore: #{N} start", f"test: #{N} red", f"feat: #{N} green"])

    def test_minor_skips_setup_when_branch_exists(self):
        """A minor run whose branch already exists on origin does not run setup again."""
        self.w.branch()
        orc.run(N, BRANCH, "minor")
        self.assertEqual(self.w.gh_writes("pr create", "pr comment", "issue comment"), [])

    def test_minor_ends_done_when_branch_exists(self):
        """A minor run whose branch already exists on origin ends done."""
        self.w.branch()
        self.assertEqual(orc.run(N, BRANCH, "minor").status, "done")

    def test_minor_stops_when_gh_fails_before_the_branch_exists(self):
        """A failed gh call before a minor branch exists ends as stop and starts no station."""
        self.w.set(gh_fail=True)
        outcome = orc.run(N, BRANCH, "minor")
        self.assertEqual((outcome.status, "HTTP 401: Bad credentials" in outcome.point, self.w.claude_calls()),
                         ("stop", True, []))

    def test_stops_an_unknown_level(self):
        """A level other than minor, medium or major ends as stop."""
        self.assertEqual(orc.run(N, BRANCH, "huge").status, "stop")

    def test_failing_ci_fails_execute_ticket(self):
        """On the minor route, failing CI on execute-ticket's commit fails it."""
        self.w.branch()
        self.w.set(checks={"*": PASS, f"feat: #{N} green": FAIL})
        orc.run(N, BRANCH, "minor")
        self.assertEqual([s for s, _ in self.w.stations()].count("execute-ticket"), 2)

    def test_minor_runs_execute_then_review_then_pr(self):
        """Minor runs execute-ticket, review-diff and pr-ticket, each on its own model."""
        self.w.branch()
        orc.run(N, BRANCH, "minor")
        self.assertEqual(self.w.stations(), [
            ("execute-ticket", "sonnet"), ("review-diff", "opus"), ("pr-ticket", "sonnet")])

    def test_ends_done_with_the_pr_url(self):
        """A run where every station passes ends done with the ticket PR's URL."""
        self.w.red_branch()
        outcome = orc.run(N, BRANCH, "major")
        self.assertEqual((outcome.status, outcome.pr_url), ("done", PR_URL))

    def test_done_carries_pr_tickets_report_verbatim(self):
        """A done run carries pr-ticket's closing lines word for word."""
        self.w.red_branch()
        self.assertEqual(orc.run(N, BRANCH, "major").report, REPORT)

    def test_every_station_starts_with_its_slash_command(self):
        """Every station's headless session opens with that station's slash command."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        self.assertTrue(all(c["argv"][-1].startswith(f"/{c['station']} ") for c in self.w.claude_calls()))

    def test_minor_stations_start_with_their_slash_commands(self):
        """Minor-route stations, pr-ticket included, open with their slash commands."""
        self.w.branch()
        orc.run(N, BRANCH, "minor")
        self.assertTrue(all(c["argv"][-1].startswith(f"/{c['station']} ") for c in self.w.claude_calls()))

    def test_every_station_prompt_passes_ticket_and_branch(self):
        """Every station's prompt carries the ticket number and branch."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        self.assertTrue(all(f"#{N}" in c["argv"][-1] and BRANCH in c["argv"][-1] for c in self.w.claude_calls()))

    def test_no_station_prompt_mentions_the_skill_tool(self):
        """No station's prompt sends it through the Skill tool."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        self.assertFalse(any("Skill tool" in c["argv"][-1] for c in self.w.claude_calls()))

    def test_every_station_runs_orchestrated(self):
        """Every station's session gets the line `Option: orchestrated`."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        self.assertTrue(all("Option: orchestrated" in c["prompt"] for c in self.w.claude_calls()))

    def test_every_station_runs_with_a_spending_cap(self):
        """Every station's session runs with a spending cap."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        self.assertTrue(all("--max-budget-usd" in c["argv"] for c in self.w.claude_calls()))

    def test_every_station_runs_with_a_fixed_allowlist(self):
        """Every station's session gets an explicit allow list and deny list."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        self.assertTrue(all({"--allowedTools", "--disallowedTools", "Bash(git push --force:*)"}
                            <= set(c["argv"]) for c in self.w.claude_calls()))

    def test_every_station_is_denied_plain_rm(self):
        """Every station's session denies plain rm, so a delete goes through git rm."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        for call in self.w.claude_calls():
            argv = call["argv"]
            denied = argv[argv.index("--disallowedTools") + 1:]
            self.assertIn("Bash(rm:*)", denied)

    def test_every_station_can_read_installed_skills(self):
        """Every station's session adds the installed skills folder, so a skill reads its siblings' files."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        self.assertTrue(all(any(c["argv"][i:i + 2] == ["--add-dir", "~/.claude/skills"]
                                for i in range(len(c["argv"])))
                            for c in self.w.claude_calls()))

    def test_every_station_is_told_a_denied_tool_is_a_halt(self):
        """Every station's prompt names `tool denied` as the halt for a call nothing allowed can replace."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        self.assertTrue(all("tool denied" in c["prompt"] for c in self.w.claude_calls()))

    def test_every_station_is_told_to_try_another_allowed_tool(self):
        """Every station's prompt says to reach the same end with another allowed tool when a call is denied."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        for call in self.w.claude_calls():
            self.assertIn("reach the same end with another allowed tool", call["prompt"])

    def test_no_station_is_told_not_to_work_around_a_denied_call(self):
        """No station's prompt tells it not to work around a denied call."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        for call in self.w.claude_calls():
            self.assertNotIn("don't work around it", call["prompt"])

    def test_every_station_is_told_not_to_join_commands(self):
        """Every station's prompt says no `;`, `&&` or `|` joining commands."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        for call in self.w.claude_calls():
            self.assertIn("Never join commands with `;`, `&&` or `|`", call["prompt"])

    def test_every_station_is_told_one_command_per_call(self):
        """Every station's prompt says one command per Bash call."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        for call in self.w.claude_calls():
            self.assertIn("command per Bash call", call["prompt"])

    def test_every_station_is_told_to_edit_with_its_edit_tool(self):
        """Every station's prompt says to edit files with the edit tool, never a shell script or heredoc."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        for call in self.w.claude_calls():
            self.assertIn("Edit files with your edit tool, never with a shell script or heredoc", call["prompt"])

    def lines_after_the_denied_tool_rule(self):
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        for call in self.w.claude_calls():
            lines = call["prompt"].splitlines()
            denied = next(i for i, line in enumerate(lines) if "A denied tool call is a detour" in line)
            yield lines[denied + 1]

    def test_the_command_rule_sits_beside_the_denied_tool_rule(self):
        """The command rule is the line next to the denied-tool rule."""
        for beside in self.lines_after_the_denied_tool_rule():
            self.assertIn("`&&`", beside)

    def test_the_editing_rule_sits_beside_the_denied_tool_rule(self):
        """The editing rule is the line next to the denied-tool rule."""
        for beside in self.lines_after_the_denied_tool_rule():
            self.assertIn("heredoc", beside)

    def test_every_station_runs_headless(self):
        """Every station runs as a print-mode session."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        self.assertTrue(all({"-p", "--print"} & set(c["argv"]) for c in self.w.claude_calls()))

    def test_every_station_is_told_its_result_block(self):
        """Every station's prompt spells out the result block it must end with."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        self.assertTrue(all("Result    green | halt" in c["prompt"] for c in self.w.claude_calls()))

    def test_every_station_is_told_never_to_wait(self):
        """Every station's prompt tells it to halt instead of asking."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        self.assertTrue(all("Never ask and never wait" in c["prompt"] for c in self.w.claude_calls()))

    def test_posts_nothing_on_github(self):
        """The run itself makes no comment, edit or state change on GitHub."""
        self.w.red_branch()
        orc.run(N, BRANCH, "major")
        writes = [c for c in self.w.gh_calls()
                  if len(c) > 1 and c[1] in ("comment", "edit", "create", "close", "ready", "reopen")]
        self.assertEqual(writes, [])

    def test_a_station_runs_on_the_model_its_entry_names(self):
        """A station runs on the model in its settings entry."""
        self.w.red_branch()
        self.w.entry("major", "refactor-ticket", model="haiku")
        self.w.run()
        self.assertIn(("refactor-ticket", "haiku"), self.w.stations())

    def test_a_model_reaches_claude_as_written(self):
        """A full model ID reaches `claude --model` unchanged."""
        self.w.red_branch()
        self.w.entry("major", "implement-ticket", model="claude-sonnet-5-5")
        self.w.run()
        self.assertEqual(self.w.stations()[0], ("implement-ticket", "claude-sonnet-5-5"))

    def test_the_cap_comes_from_the_settings_file(self):
        """The Claude cap in the file reaches `--max-budget-usd`."""
        self.w.red_branch()
        self.w.settings["harnesses"]["claude"]["budget_usd"] = 7
        self.w.save_settings()
        self.w.run()
        argv = self.w.claude_calls()[0]["argv"]
        self.assertEqual(float(argv[argv.index("--max-budget-usd") + 1]), 7)

    def test_a_minor_station_reads_the_minor_entry(self):
        """A station on two routes runs on the entry for the run's level."""
        self.w.branch()
        self.w.entry("minor", "pr-ticket", model="haiku")
        self.w.run("minor")
        self.assertIn(("pr-ticket", "haiku"), self.w.stations())

    def test_a_station_halt_names_its_model(self):
        """A station's own halt names the model from its settings entry."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "halt", "commits": []})
        self.w.entry("major", "implement-ticket", model="haiku")
        self.assertEqual(self.w.run().model, "haiku")


class SettingsFileTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()

    def test_a_missing_file_stops_the_run(self):
        """A missing settings file ends the run as stop."""
        self.w.settings_path.unlink()
        self.assertEqual(self.w.run().status, "stop")

    def test_a_missing_file_starts_no_station(self):
        """A missing settings file stops the run before any station starts."""
        self.w.settings_path.unlink()
        self.w.run()
        self.assertEqual(self.w.claude_calls(), [])

    def test_the_stop_names_the_file(self):
        """The stop for a missing settings file names the file's path."""
        self.w.settings_path.unlink()
        self.assertIn(str(self.w.settings_path), self.w.run().point)

    def test_invalid_json_stops_the_run(self):
        """A settings file that isn't valid JSON ends the run as stop."""
        self.w.settings_path.write_text("{not json")
        self.assertEqual(self.w.run().status, "stop")

    def test_a_station_without_an_entry_stops_the_run(self):
        """A station on the route with no entry ends the run as stop."""
        del self.w.settings["routes"]["major"]["refactor-ticket"]
        self.w.save_settings()
        self.assertEqual(self.w.run().status, "stop")

    def test_a_station_without_an_entry_starts_no_station(self):
        """A missing entry stops the run before its first station, even one that has an entry."""
        del self.w.settings["routes"]["major"]["pr-ticket"]
        self.w.save_settings()
        self.w.run()
        self.assertEqual(self.w.claude_calls(), [])

    def test_the_stop_names_the_missing_station(self):
        """The stop for a missing entry names the station."""
        del self.w.settings["routes"]["major"]["refactor-ticket"]
        self.w.save_settings()
        self.assertIn("refactor-ticket", self.w.run().point)

    def test_a_level_missing_from_the_file_stops_the_run(self):
        """A level with no block under routes ends the run as stop."""
        del self.w.settings["routes"]["major"]
        self.w.save_settings()
        self.assertEqual(self.w.run().status, "stop")

    def test_an_entry_missing_its_rerun_model_names_the_key(self):
        """An entry without one of its four keys stops naming that key."""
        del self.w.settings["routes"]["major"]["implement-ticket"]["rerun_model"]
        self.w.save_settings()
        self.assertIn("rerun_model", self.w.run().point)

    def test_an_empty_model_stops_the_run(self):
        """An entry whose model is an empty string ends the run as stop."""
        self.w.entry("major", "implement-ticket", model="")
        self.assertEqual(self.w.run().status, "stop")

    def test_an_unknown_harness_names_it(self):
        """An entry naming a harness the orchestrator has no piece for stops naming it."""
        self.w.entry("major", "implement-ticket", harness="opencode")
        self.assertIn("opencode", self.w.run().point)

    def test_an_unknown_harness_starts_no_station(self):
        """An unknown harness stops the run before any station starts."""
        self.w.entry("major", "unit-test-ticket", harness="opencode")
        self.w.run()
        self.assertEqual(self.w.claude_calls(), [])

    def test_an_unknown_rerun_harness_stops_the_run(self):
        """An unknown rerun harness is checked too, before any station."""
        self.w.entry("major", "implement-ticket", rerun_harness="opencode")
        self.assertEqual(self.w.run().status, "stop")

    def test_a_harness_not_installed_stops_the_run(self):
        """A named harness whose command isn't on PATH ends the run as stop."""
        self.w.drop_claude()
        self.assertEqual(self.w.run().status, "stop")

    def test_a_harness_not_installed_is_named(self):
        """The stop for an uninstalled harness names the harness."""
        self.w.drop_claude()
        self.assertIn("claude", self.w.run().point)

    def test_a_harness_without_limits_stops_the_run(self):
        """A named harness with no block under harnesses ends the run as stop."""
        del self.w.settings["harnesses"]["claude"]
        self.w.save_settings()
        self.assertEqual(self.w.run().status, "stop")

    def test_a_zero_budget_stops_the_run(self):
        """A Claude spending cap of zero ends the run as stop."""
        self.w.settings["harnesses"]["claude"]["budget_usd"] = 0
        self.w.save_settings()
        self.assertEqual(self.w.run().status, "stop")

    def test_another_levels_broken_entry_does_not_stop_the_run(self):
        """Only the run's own level is checked, so a broken minor entry lets major run from the file."""
        self.w.entry("minor", "review-diff", harness="opencode")
        self.w.entry("major", "implement-ticket", model="haiku")
        self.w.run()
        self.assertEqual(self.w.stations()[:1], [("implement-ticket", "haiku")])


class RejectedModelTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.w.entry("major", "implement-ticket", model="no-such-model")
        self.w.set(rejected_models=["no-such-model"])

    def test_a_rejected_model_ends_the_run_as_halt(self):
        """A model Claude rejects ends the run as halt."""
        self.assertEqual(self.w.run().status, "halt")

    def test_a_rejected_model_is_not_rerun(self):
        """A rejected model halts without a rerun on the rerun model."""
        self.w.run()
        self.assertEqual(len(self.w.claude_calls()), 1)

    def test_the_halt_names_the_station(self):
        """The rejected-model halt names the station."""
        self.assertEqual(self.w.run().station, "implement-ticket")

    def test_the_halt_names_the_model(self):
        """The rejected-model halt names the rejected model for the restart."""
        self.assertEqual(self.w.run().model, "no-such-model")

    def test_the_halt_names_the_harness(self):
        """The rejected-model halt names the harness."""
        self.assertEqual(self.w.run().harness, "claude")

    def test_the_point_names_the_model(self):
        """The rejected-model halt's point names the model."""
        self.assertIn("no-such-model", self.w.run().point)

    def test_a_halt_with_no_result_block_keeps_the_starting_step(self):
        """With no result block to read, the halt names the step the station started at."""
        resume = orc.Resume(station="implement-ticket", step="4. Green loop", answers=(),
                            harness="claude", model="no-such-model")
        self.assertEqual(self.w.run(resume=resume).step, "4. Green loop")


class DeniedToolTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()

    def test_a_denied_rm_does_not_halt(self):
        """A tool denied by a deny-list rule, such as `rm`, lets the run carry on."""
        self.w.script("implement-ticket", {"denials": [denial("Bash", command="rm tests/old.py")]})
        self.assertEqual(self.w.run().status, "done")

    def test_a_denied_force_push_does_not_halt(self):
        """A force push, denied by its deny-list rule, lets the run carry on."""
        self.w.script("implement-ticket", {"denials": [denial("Bash", command="git push --force origin HEAD")]})
        self.assertEqual(self.w.run().status, "done")

    def test_an_unlisted_call_lets_the_route_finish(self):
        """A station with an unlisted denied call that finishes green lets the run end done."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.assertEqual(self.w.run().status, "done")

    def test_an_unlisted_call_lets_later_stations_start(self):
        """Every station after one with an unlisted denied call still runs."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.w.run()
        self.assertEqual([s for s, _ in self.w.stations()],
                         ["implement-ticket", "refactor-ticket", "unit-test-ticket", "pr-ticket"])

    def test_the_call_is_recorded_under_its_station(self):
        """The run's Outcome lists the unlisted call under the station that asked for it."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (WEBFETCH,)})

    def test_a_deny_list_call_never_reaches_the_outcome(self):
        """A call a deny-list rule covers is left out while an unlisted call beside it is kept."""
        self.w.script("implement-ticket", {"denials": [denial("Bash", command="rm tests/old.py"), webfetch()]})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (WEBFETCH,)})

    def test_stations_appear_in_route_order(self):
        """Stations with unlisted calls appear in the order the route runs them."""
        self.w.script("unit-test-ticket", {"denials": [curl()]})
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.assertEqual(list(self.w.run().denied), ["implement-ticket", "unit-test-ticket"])

    def test_a_retried_stations_calls_appear_once(self):
        """The same unlisted call in a failed first attempt and its retry appears once under the station."""
        self.w.script("implement-ticket", {"result": "none", "denials": [webfetch()]},
                      {"denials": [webfetch()]})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (WEBFETCH,)})

    def test_a_failed_first_attempts_calls_survive_the_retry(self):
        """Unlisted calls from a failed first attempt appear beside the retry's own."""
        self.w.script("implement-ticket", {"result": "none", "denials": [webfetch()]},
                      {"denials": [curl()]})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (WEBFETCH, CURL)})

    def test_a_station_failing_twice_keeps_its_calls(self):
        """A station that omits its result block twice ends the run as halt with its unlisted calls listed."""
        self.w.script("implement-ticket", {"result": "none", "denials": [webfetch()]}, {"result": "none"})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (WEBFETCH,)})

    def test_a_later_halt_keeps_earlier_stations_calls(self):
        """A run that halts at a later station still lists the calls of stations before it."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.w.script("refactor-ticket", {"result": "halt", "commits": [], "step": "5. Records",
                                          "point": "Amend ADR-0001?"})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (WEBFETCH,)})

    def test_a_tool_denied_halt_keeps_its_own_calls(self):
        """A station that halts on `tool denied` lists the call it couldn't work around."""
        self.w.script("implement-ticket", {"result": "halt", "commits": [], "point": "tool denied",
                                           "evidence": "curl https://example.com", "denials": [curl()]})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (CURL,)})

    def test_a_restart_lists_only_its_own_calls(self):
        """A restarted run lists the calls of its own stations, none from the run before it."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.w.script("refactor-ticket", {"result": "halt", "commits": [], "step": "5. Records",
                                          "point": "Amend ADR-0001?"})
        self.w.script("unit-test-ticket", {"denials": [curl()]})
        halted = self.w.run()
        resumed = self.w.run(resume=orc.Resume(station="refactor-ticket", step=halted.step,
                                               answers=("keep it",), harness=halted.harness,
                                               model=halted.model))
        self.assertEqual(resumed.denied, {"unit-test-ticket": (CURL,)})

    def test_the_call_is_never_posted_to_github(self):
        """The unlisted call reaches the Outcome but no `gh` call carries it."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        outcome = self.w.run()
        posted = [c for c in self.w.gh_calls() if any("example.com" in str(arg) for arg in c)]
        self.assertEqual((outcome.denied, posted), ({"implement-ticket": (WEBFETCH,)}, []))


class ArchitectCommitTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def test_stops_when_the_branch_has_no_architect_commit(self):
        """A major branch without its architect red commit ends as stop."""
        self.w.branch()
        self.assertEqual(orc.run(N, BRANCH, "major").status, "stop")

    def test_starts_no_station_without_an_architect_commit(self):
        """A missing architect commit stops the run before any station starts."""
        self.w.branch()
        orc.run(N, BRANCH, "major")
        self.assertEqual(self.w.claude_calls(), [])

    def test_stops_when_the_architect_commit_is_not_pushed(self):
        """An architect commit only on the local branch ends as stop."""
        self.w.branch()
        self.w.commit(f"feat: #{N} architect red")
        self.assertEqual(orc.run(N, BRANCH, "major").status, "stop")

    def test_stop_gives_a_line_to_print(self):
        """The stop carries a one-line point."""
        self.w.branch()
        point = orc.run(N, BRANCH, "major").point
        self.assertTrue(point and "\n" not in point)

    def test_minor_needs_no_architect_commit(self):
        """Minor starts with only the start commit."""
        self.w.branch()
        self.assertEqual(orc.run(N, BRANCH, "minor").status, "done")


class HardStopTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.w.script("refactor-ticket", {"result": "halt", "commits": [], "step": "5. Records",
                                          "point": "Amend ADR-0001?", "evidence": "the helper crosses it",
                                          "options": "amend, keep"})
        self.outcome = orc.run(N, BRANCH, "major")

    def test_ends_as_halt(self):
        """A station's halt ends the run as halt."""
        self.assertEqual(self.outcome.status, "halt")

    def test_carries_the_station_and_step(self):
        """The halt names the station and the step it stopped at."""
        self.assertEqual((self.outcome.station, self.outcome.step), ("refactor-ticket", "5. Records"))

    def test_carries_point_evidence_and_options(self):
        """The halt carries the station's point, evidence and options."""
        self.assertEqual((self.outcome.point, self.outcome.evidence, self.outcome.options),
                         ("Amend ADR-0001?", "the helper crosses it", "amend, keep"))

    def test_a_station_halt_names_its_harness(self):
        """A station's own halt names the harness it ran in."""
        self.assertEqual(self.outcome.harness, "claude")

    def test_restarts_on_the_stations_own_model(self):
        """A hard stop restarts on the station's own model."""
        self.assertEqual(self.outcome.model, "opus")

    def test_starts_no_later_station(self):
        """No station after the halted one starts."""
        self.assertEqual([s for s, _ in self.w.stations()], ["implement-ticket", "refactor-ticket"])

    def test_does_not_retry_the_station(self):
        """A hard stop is never retried."""
        self.assertEqual([s for s, _ in self.w.stations()].count("refactor-ticket"), 1)


FOLD_STEP = "1. Pin the work and check the handoff"
BROKEN = ("tests/test_widgets.py::test_count", "check: lint")
CODE_BREAK = {"result": "halt", "commits": [], "step": FOLD_STEP,
              "point": "code break", "evidence": ", ".join(BROKEN)}
FIX = {"commits": [{"subject": f"fix: #{N} code break"}], "step": "Code break"}
NO_FIX = {"commits": [], "step": "Code break"}


def code_break_world(test, refactor=(FIX,), fold=(CODE_BREAK,)):
    """A red branch whose unit-test-ticket is scripted to halt on a code break."""
    w = World(test)
    w.red_branch()
    w.script("refactor-ticket", {}, *refactor)
    w.script("unit-test-ticket", *fold)
    return w


def calls(w, station):
    return [c for c in w.claude_calls() if c["station"] == station]


def nth(w, station, index):
    """The station's call at `index`, or an empty call when it never ran that often."""
    found = calls(w, station)
    return found[index] if index < len(found) else {"prompt": "", "model": ""}


class BounceRouteTests(unittest.TestCase):
    def setUp(self):
        self.w = code_break_world(self)
        self.outcome = self.w.run()

    def test_a_code_break_reruns_refactor_then_test_fold(self):
        """A unit-test-ticket code break runs refactor again, then unit-test again, then the rest of the route."""
        self.assertEqual([s for s, _ in self.w.stations()],
                         ["implement-ticket", "refactor-ticket", "unit-test-ticket",
                          "refactor-ticket", "unit-test-ticket", "pr-ticket"])

    def test_a_fixed_bounce_ends_done(self):
        """A route whose bounce fixes the break ends done."""
        self.assertEqual(self.outcome.status, "done")

    def test_the_bounce_prompt_carries_a_code_break_block(self):
        """The bounced refactor's prompt carries a Code break block."""
        self.assertIn("## Code break", nth(self.w, "refactor-ticket", 1)["prompt"])

    def test_the_bounce_prompt_names_every_failing_test(self):
        """The bounced refactor's prompt names every test and check unit-test-ticket reported."""
        prompt = nth(self.w, "refactor-ticket", 1)["prompt"]
        self.assertEqual([b for b in BROKEN if b not in prompt], [])

    def test_a_test_name_with_a_comma_stays_whole(self):
        """A failing test whose name holds a comma reaches the bounce prompt on one line, uncut."""
        w = code_break_world(self, fold=(dict(CODE_BREAK, evidence="widgets > adds 1, 2"),))
        w.run()
        lines = nth(w, "refactor-ticket", 1)["prompt"].splitlines()
        self.assertIn("widgets > adds 1, 2", [line.strip(" -`") for line in lines])

    def test_test_fold_reruns_from_the_top(self):
        """unit-test-ticket's rerun after a bounce starts with no Resume block."""
        prompt = nth(self.w, "unit-test-ticket", 1)["prompt"]
        self.assertEqual((bool(prompt), "## Resume" in prompt), (True, False))


class BounceModelTests(unittest.TestCase):
    def test_the_bounce_runs_on_refactors_settings_model(self):
        """The bounced refactor runs on refactor-ticket's settings model."""
        w = code_break_world(self)
        w.entry("major", "refactor-ticket", model="refactor-model")
        w.run()
        self.assertEqual(nth(w, "refactor-ticket", 1)["model"], "refactor-model")

    def test_a_bounce_without_its_commit_reruns_on_the_rerun_model(self):
        """A bounce that makes no code break commit fails validation and reruns on the rerun model."""
        w = code_break_world(self, refactor=(NO_FIX, NO_FIX))
        w.entry("major", "refactor-ticket", rerun_model="rerun-model")
        w.run()
        self.assertEqual(nth(w, "refactor-ticket", 2)["model"], "rerun-model")

    def test_a_rerun_bounce_keeps_the_test_list_and_gets_no_resume_block(self):
        """A bounce rerun after a session with no result block gets the Code break block again."""
        w = code_break_world(self, refactor=({"result": "none", "commits": []}, FIX))
        w.run()
        prompt = nth(w, "refactor-ticket", 2)["prompt"]
        self.assertEqual(("## Code break" in prompt, "## Resume" in prompt), (True, False))


class BounceWithoutFixTests(unittest.TestCase):
    def setUp(self):
        self.w = code_break_world(self, refactor=(NO_FIX, NO_FIX))
        self.outcome = self.w.run()

    def test_ends_as_a_refactor_halt(self):
        """A bounce that twice makes no code break commit ends the run as a halt at refactor-ticket."""
        self.assertEqual((self.outcome.status, self.outcome.station), ("halt", "refactor-ticket"))

    def test_the_route_stops_at_the_bounce(self):
        """After a bounce that fixed nothing, the route stops at refactor without running unit-test again."""
        self.assertEqual([s for s, _ in self.w.stations()],
                         ["implement-ticket", "refactor-ticket", "unit-test-ticket",
                          "refactor-ticket", "refactor-ticket"])


class BounceEscalationTests(unittest.TestCase):
    def setUp(self):
        self.w = code_break_world(self, refactor=({
            "result": "halt", "commits": [], "step": "Code break",
            "point": "the fix needs an interface change", "evidence": "count() would take a limit"},))
        self.outcome = self.w.run()

    def test_a_bounce_halt_names_refactor(self):
        """A bounced refactor that halts ends the run as a halt at refactor-ticket."""
        self.assertEqual((self.outcome.status, self.outcome.station), ("halt", "refactor-ticket"))

    def test_a_bounce_halt_carries_its_point(self):
        """The halt carries the bounced refactor's own point."""
        self.assertEqual(self.outcome.point, "the fix needs an interface change")


class UnnamedBounceHaltTests(unittest.TestCase):
    """A bounce halt whose session named no step restarts at `Code break`."""

    def test_a_bounce_failing_twice_without_a_block_restarts_at_code_break(self):
        """Two bounce sessions with no result block halt at step `Code break`."""
        no_block = {"result": "none", "commits": []}
        w = code_break_world(self, refactor=(no_block, no_block))
        self.assertEqual(w.run().step, "Code break")

    def test_a_rejected_bounce_model_restarts_at_code_break(self):
        """A harness halt on the bounce names step `Code break`."""
        w = code_break_world(self, refactor=({"commits": [], "api_error_status": 404},))
        self.assertEqual(w.run().step, "Code break")

    def test_a_bounce_commit_without_checks_restarts_at_code_break(self):
        """A bounce whose commit has no CI checks halts at step `Code break`."""
        w = code_break_world(self)
        w.set(checks={"*": PASS, f"fix: #{N} code break": []})
        self.assertEqual(w.run().step, "Code break")


class SecondCodeBreakTests(unittest.TestCase):
    def setUp(self):
        self.w = code_break_world(self, fold=(CODE_BREAK, CODE_BREAK))
        self.outcome = self.w.run()

    def test_bounces_only_once(self):
        """A second code break in the same run starts refactor no third time."""
        self.assertEqual(len(calls(self.w, "refactor-ticket")), 2)

    def test_goes_to_the_user(self):
        """The code break from unit-test-ticket's rerun ends the run as its halt."""
        self.assertEqual((len(calls(self.w, "unit-test-ticket")), self.outcome.station),
                         (2, "unit-test-ticket"))


class CodeBreakMarkerTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.commit(f"refactor: #{N} refactor")

    def resume_fold(self):
        return self.w.run(resume=orc.Resume(station="unit-test-ticket", step=FOLD_STEP, answers=("go on",),
                                            harness="claude", model="opus"))

    def test_a_marker_on_the_branch_spends_the_bounce(self):
        """A restart whose branch already holds a code break commit sends a code break to the user."""
        self.w.commit(f"fix: #{N} code break")
        self.w.push()
        self.w.script("unit-test-ticket", CODE_BREAK)
        outcome = self.resume_fold()
        self.assertEqual((outcome.station, calls(self.w, "refactor-ticket")), ("unit-test-ticket", []))

    def test_a_marker_from_the_base_branch_spends_nothing(self):
        """A code break commit a base merge brought in leaves the bounce unspent."""
        self.w.push()
        advance(self.w, {"base.txt": "base\n"}, subject=f"fix: #{N} code break")
        self.w.git("merge", "-q", "--no-edit", "origin/main")
        self.w.push()
        self.w.script("unit-test-ticket", CODE_BREAK)
        self.w.script("refactor-ticket", FIX)
        self.resume_fold()
        self.assertEqual(len(calls(self.w, "refactor-ticket")), 1)

    def test_another_issues_marker_spends_nothing(self):
        """A code break commit naming another issue leaves the bounce unspent."""
        self.w.commit("fix: #8 code break")
        self.w.push()
        self.w.script("unit-test-ticket", CODE_BREAK)
        self.w.script("refactor-ticket", FIX)
        self.resume_fold()
        self.assertEqual(len(calls(self.w, "refactor-ticket")), 1)

    def test_a_failed_base_lookup_sends_the_code_break_to_the_user(self):
        """When `gh` can't name the PR's base, the bounce counts as spent."""
        self.w.push()
        self.w.script("unit-test-ticket", CODE_BREAK)
        self.w.set(fail_on=["pr list"])
        outcome = self.resume_fold()
        self.assertEqual((outcome.status, outcome.station, calls(self.w, "refactor-ticket")),
                         ("halt", "unit-test-ticket", []))

    def test_an_unreadable_history_sends_the_code_break_to_the_user(self):
        """When git can't list the commits past the base, the bounce counts as spent."""
        self.w.push()
        self.w.script("unit-test-ticket", CODE_BREAK)
        self.w.set(prs={BRANCH: [{"number": 5, "state": "OPEN", "url": PR_URL, "baseRefName": "gone"}]})
        outcome = self.resume_fold()
        self.assertEqual((outcome.status, outcome.station, calls(self.w, "refactor-ticket")),
                         ("halt", "unit-test-ticket", []))

    def test_a_restart_at_the_code_break_step_needs_the_marker(self):
        """A refactor restarted at its Code break step fails validation without a code break commit."""
        self.w.push()
        self.w.script("refactor-ticket", NO_FIX, NO_FIX)
        outcome = self.w.run(resume=orc.Resume(station="refactor-ticket", step="Code break",
                                               answers=("keep count() as it is",),
                                               harness="claude", model="opus"))
        self.assertEqual((outcome.status, outcome.station), ("halt", "refactor-ticket"))


class OtherFoldHaltTests(unittest.TestCase):
    def test_another_point_goes_to_the_user(self):
        """A unit-test-ticket halt with any other Point ends the run as its halt, with no bounce."""
        w = code_break_world(self, fold=(dict(CODE_BREAK, point="the acceptance file is missing"),))
        outcome = w.run()
        self.assertEqual((len(calls(w, "refactor-ticket")), outcome.status, outcome.station),
                         (1, "halt", "unit-test-ticket"))

    def test_a_code_break_naming_no_tests_goes_to_the_user(self):
        """A code break whose Evidence is `none` ends the run as unit-test-ticket's halt, with no bounce."""
        w = code_break_world(self, fold=(dict(CODE_BREAK, evidence="none"),))
        outcome = w.run()
        self.assertEqual((len(calls(w, "refactor-ticket")), outcome.status, outcome.station),
                         (1, "halt", "unit-test-ticket"))


class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()

    def resume(self, model="opus", harness="claude"):
        return self.w.run(resume=orc.Resume(
            station="refactor-ticket", step="5. Records", answers=("keep the helper", "drop the cache"),
            harness=harness, model=model))

    def test_later_stations_read_the_file(self):
        """Stations after the resumed one run on their settings entries."""
        self.w.entry("major", "unit-test-ticket", model="claude-haiku-5-5")
        self.resume()
        self.assertEqual(self.w.stations()[1], ("unit-test-ticket", "claude-haiku-5-5"))

    def test_a_failed_resumed_station_reruns_on_its_rerun_model(self):
        """A resumed station that fails validation reruns on its entry's rerun model."""
        self.w.entry("major", "refactor-ticket", rerun_model="claude-opus-5-5")
        self.w.script("refactor-ticket", {"result": "none"})
        self.resume(model="haiku")
        self.assertEqual(self.w.stations()[1], ("refactor-ticket", "claude-opus-5-5"))

    def test_an_unknown_resume_harness_stops_the_run(self):
        """A restart naming a harness with no piece ends the run as stop."""
        self.assertEqual(self.resume(harness="opencode").status, "stop")

    def test_an_unknown_resume_harness_starts_no_station(self):
        """A restart naming a harness with no piece starts no station."""
        self.resume(harness="opencode")
        self.assertEqual(self.w.claude_calls(), [])

    def test_a_resume_still_checks_the_file(self):
        """A restart with a broken settings file ends as stop before any station."""
        del self.w.settings["routes"]["major"]["pr-ticket"]
        self.w.save_settings()
        self.assertEqual((self.resume().status, self.w.claude_calls()), ("stop", []))

    def test_skips_the_stations_before_the_resumed_one(self):
        """A resumed run starts at the resumed station."""
        self.resume()
        self.assertEqual([s for s, _ in self.w.stations()],
                         ["refactor-ticket", "unit-test-ticket", "pr-ticket"])

    def test_tells_the_station_its_step(self):
        """The resumed station's prompt names the step to continue from."""
        self.resume()
        self.assertIn("5. Records", self.w.claude_calls()[0]["prompt"])

    def test_passes_every_answer_oldest_first(self):
        """The resumed station's prompt carries every answer, oldest first."""
        self.resume()
        prompt = self.w.claude_calls()[0]["prompt"]
        self.assertLess(prompt.index("keep the helper"), prompt.index("drop the cache"))

    def test_runs_on_the_resume_model(self):
        """The resumed station runs on the model the resume names."""
        self.resume(model="sonnet")
        self.assertEqual(self.w.stations()[0], ("refactor-ticket", "sonnet"))

    def test_later_stations_keep_their_own_models(self):
        """Stations after the resumed one run on their own models."""
        self.resume(model="sonnet")
        self.assertEqual(self.w.stations()[1:], [("unit-test-ticket", "sonnet"), ("pr-ticket", "sonnet")])

    def test_later_stations_get_no_answers(self):
        """The answers go only to the resumed station."""
        self.resume()
        self.assertNotIn("keep the helper", self.w.claude_calls()[1]["prompt"])

    def test_ends_done_when_the_rest_passes(self):
        """A resumed run that passes the rest of the route ends done."""
        self.assertEqual(self.resume().status, "done")

    def test_needs_no_architect_commit_on_top(self):
        """A resumed run starts on a branch past its architect commit."""
        self.assertNotEqual(self.resume().status, "stop")

    def test_resumed_station_retry_is_credited_from_the_resumed_start(self):
        """A resumed station's retry is credited with what its first attempt pushed in the resumed run."""
        self.w.script("refactor-ticket", {"result": "none"}, {"commits": []})
        self.assertEqual(self.resume().status, "done")

    def test_resumed_run_uses_acceptance(self):
        """A resumed run judges the resumed station by the acceptance command."""
        outcome = orc.run(N, BRANCH, "major", orc.Resume(
            station="refactor-ticket", step="5. Records", answers=("keep it",),
            harness="claude", model="opus"),
            acceptance="exit 1")
        self.assertEqual((outcome.status, outcome.station), ("halt", "refactor-ticket"))


class RetryTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()

    def test_retries_a_sonnet_station_on_opus(self):
        """A sonnet station that fails validation reruns once on opus."""
        self.w.script("implement-ticket", {"result": "none"})
        orc.run(N, BRANCH, "major")
        self.assertEqual(self.w.stations()[:2], [("implement-ticket", "sonnet"), ("implement-ticket", "opus")])

    def test_retries_an_opus_station_on_opus(self):
        """An opus station that fails validation reruns once on opus."""
        self.w.script("refactor-ticket", {"result": "none"})
        orc.run(N, BRANCH, "major")
        self.assertEqual(self.w.stations()[1:3], [("refactor-ticket", "opus"), ("refactor-ticket", "opus")])

    def test_a_failed_station_reruns_on_its_rerun_model(self):
        """A station that fails validation reruns on the rerun model its entry names."""
        self.w.entry("major", "implement-ticket", rerun_model="haiku")
        self.w.script("implement-ticket", {"result": "none"})
        self.w.run()
        self.assertEqual(self.w.stations()[1], ("implement-ticket", "haiku"))

    def test_a_second_failure_names_the_rerun_model(self):
        """The halt after two failures names the rerun model as the restart model."""
        self.w.entry("major", "implement-ticket", rerun_model="haiku")
        self.w.script("implement-ticket", {"result": "none"}, {"result": "none"})
        self.assertEqual(self.w.run().model, "haiku")

    def test_a_second_failure_names_the_rerun_harness(self):
        """The halt after two failures names the rerun harness."""
        self.w.script("implement-ticket", {"result": "none"}, {"result": "none"})
        self.assertEqual(self.w.run().harness, "claude")

    def test_retry_starts_at_the_step_the_block_named(self):
        """The retry's prompt names the step the failed run's block named."""
        self.w.script("implement-ticket", {"step": "4. Green loop", "commits": [{"subject": "wip"}]})
        orc.run(N, BRANCH, "major")
        self.assertIn("4. Green loop", self.w.claude_calls()[1]["prompt"])

    def test_carries_on_when_the_retry_passes(self):
        """A retry that passes lets the route carry on to done."""
        self.w.script("implement-ticket", {"result": "none"})
        self.assertEqual(orc.run(N, BRANCH, "major").status, "done")

    def test_second_failure_ends_as_halt(self):
        """A station that fails validation twice ends the run as halt."""
        self.w.script("implement-ticket", {"result": "none"}, {"result": "none"})
        self.assertEqual(orc.run(N, BRANCH, "major").status, "halt")

    def test_second_failure_restarts_on_opus(self):
        """After two failed validations, the restart model is opus."""
        self.w.script("implement-ticket", {"result": "none"}, {"result": "none"})
        self.assertEqual(orc.run(N, BRANCH, "major").model, "opus")

    def test_second_failure_names_the_station(self):
        """The halt after two failures names the failing station."""
        self.w.script("implement-ticket", {"result": "none"}, {"result": "none"})
        self.assertEqual(orc.run(N, BRANCH, "major").station, "implement-ticket")

    def test_second_failure_runs_no_third_time(self):
        """A station runs at most twice for failed validations."""
        self.w.script("implement-ticket", {"result": "none"}, {"result": "none"})
        orc.run(N, BRANCH, "major")
        self.assertEqual(len(self.w.claude_calls()), 2)

    def test_missing_result_block_fails_validation(self):
        """A session with no result block counts as a failed validation."""
        self.w.script("implement-ticket", {"result": "none"})
        orc.run(N, BRANCH, "major")
        self.assertEqual([s for s, _ in self.w.stations()].count("implement-ticket"), 2)

    def test_crash_fails_validation(self):
        """A session that crashes counts as a failed validation."""
        self.w.script("implement-ticket", {"result": "crash", "commits": []})
        orc.run(N, BRANCH, "major")
        self.assertEqual([s for s, _ in self.w.stations()].count("implement-ticket"), 2)

    def test_spent_cap_fails_validation(self):
        """A session that spends its cap counts as a failed validation."""
        self.w.script("implement-ticket", {"result": "cap", "commits": []})
        orc.run(N, BRANCH, "major")
        self.assertEqual([s for s, _ in self.w.stations()].count("implement-ticket"), 2)

    def test_failing_ci_fails_validation(self):
        """A failing CI check after a station counts as a failed validation."""
        self.w.set(checks={"*": PASS, f"feat: #{N} implement green": FAIL})
        self.w.script("implement-ticket", {}, {"commits": [{"subject": f"fix: #{N} implement green"}]})
        orc.run(N, BRANCH, "major")
        self.assertEqual([s for s, _ in self.w.stations()].count("implement-ticket"), 2)

    def test_retry_with_no_commits_is_credited_with_the_first_attempts(self):
        """A retry that commits nothing passes when the first attempt pushed the required commits."""
        self.w.script("implement-ticket", {"result": "none"}, {"commits": []})
        self.assertEqual(orc.run(N, BRANCH, "major").status, "done")

    def test_retry_is_validated_from_where_the_station_started(self):
        """The retry's validation still judges the commits the first attempt pushed."""
        self.w.script("implement-ticket", {"commits": [{"subject": "wip"}]}, {})
        outcome = orc.run(N, BRANCH, "major")
        self.assertIn("commit 'wip'", outcome.evidence)

    def test_next_station_retry_is_credited_from_its_own_start(self):
        """A later station's retry is credited from that station's start, not an earlier station's."""
        self.w.script("refactor-ticket", {"result": "none"}, {"commits": []})
        self.assertEqual(orc.run(N, BRANCH, "major").status, "done")

    def test_failing_acceptance_retries_on_opus(self):
        """A failing acceptance command reruns implement-ticket once on opus."""
        orc.run(N, BRANCH, "major", acceptance="exit 1")
        self.assertEqual(self.w.stations()[:2], [("implement-ticket", "sonnet"), ("implement-ticket", "opus")])

    def test_failing_acceptance_twice_names_the_exit_code(self):
        """Two failing acceptance runs halt with evidence naming the exit code."""
        outcome = orc.run(N, BRANCH, "major", acceptance="exit 5")
        self.assertIn("acceptance command exited 5", outcome.evidence)


class AcceptanceCommandRunTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()

    def count(self, station):
        return [s for s, _ in self.w.stations()].count(station)

    def test_implement_passes_on_acceptance_despite_failing_ci(self):
        """implement-ticket passes when the acceptance command passes, even with CI failing on stale tests."""
        self.w.set(checks={"*": PASS, f"feat: #{N} implement green": FAIL})
        orc.run(N, BRANCH, "major", acceptance="exit 0")
        self.assertEqual(self.count("implement-ticket"), 1)

    def test_refactor_passes_on_acceptance_despite_failing_ci(self):
        """refactor-ticket passes when the acceptance command passes, even with CI failing."""
        self.w.set(checks={"*": PASS, f"refactor: #{N} refactor": FAIL})
        orc.run(N, BRANCH, "major", acceptance="exit 0")
        self.assertEqual(self.count("refactor-ticket"), 1)

    def test_stale_suite_run_ends_done(self):
        """A run whose CI fails until unit-test-ticket's commit ends done."""
        self.w.set(checks={"*": PASS, f"feat: #{N} implement green": FAIL, f"refactor: #{N} refactor": FAIL})
        self.assertEqual(orc.run(N, BRANCH, "major", acceptance="exit 0").status, "done")

    def test_no_checks_does_not_halt_implement(self):
        """A head commit with no checks doesn't halt implement-ticket when it has an acceptance command."""
        self.w.set(checks={"*": PASS, f"feat: #{N} implement green": []})
        self.assertEqual(orc.run(N, BRANCH, "major", acceptance="exit 0").status, "done")

    def test_unit_test_ticket_reads_ci(self):
        """unit-test-ticket is judged by CI, so failing checks on its commit fail it."""
        self.w.set(checks={"*": PASS, f"test: #{N} tidy and fold": FAIL})
        orc.run(N, BRANCH, "major", acceptance="exit 0")
        self.assertEqual(self.count("unit-test-ticket"), 2)

    def test_unit_test_ticket_halts_on_no_checks(self):
        """unit-test-ticket's head commit with no checks halts the run."""
        self.w.set(checks={"*": PASS, f"test: #{N} tidy and fold": []})
        outcome = orc.run(N, BRANCH, "major", acceptance="exit 0")
        self.assertEqual((outcome.status, outcome.station), ("halt", "unit-test-ticket"))


class NoChecksTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.w.set(checks={"*": PASS, f"feat: #{N} implement green": []})
        self.outcome = orc.run(N, BRANCH, "major")

    def test_ends_as_halt(self):
        """A head commit with no CI checks ends the run as halt."""
        self.assertEqual((self.outcome.status, self.outcome.station), ("halt", "implement-ticket"))

    def test_never_retries(self):
        """A head commit with no CI checks is never retried."""
        self.assertEqual(len(self.w.claude_calls()), 1)


class ConflictingPrTests(unittest.TestCase):
    NO_CHECKS = "the ticket PR's head commit has no CI checks"
    CONFLICT = "the ticket PR conflicts with main"

    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.w.set(checks={"*": PASS, f"feat: #{N} implement green": []})
        self.slept = 0
        for name, fake in (("sleep", self.sleep), ("monotonic", lambda: self.slept)):
            patcher = mock.patch.object(time, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def sleep(self, seconds):
        self.slept += seconds

    def run_with(self, mergeable):
        self.w.set(prs={BRANCH: [{"number": 5, "state": "OPEN", "url": PR_URL,
                                  "baseRefName": "main", "mergeable": mergeable}]})
        return orc.run(N, BRANCH, "major")

    def reads(self):
        return [c for c in self.w.gh_calls() if c[:2] == ["pr", "view"] and "mergeable" in c[-1]]

    def test_reads_mergeable_before_halting(self):
        """A CI-judged head commit with no checks makes the run read the PR's mergeable state."""
        self.run_with("MERGEABLE")
        self.assertEqual(len(self.reads()), 1)

    def test_conflicting_halts_on_the_conflict_without_retry(self):
        """A CONFLICTING PR halts with the conflict point after one station run."""
        outcome = self.run_with("CONFLICTING")
        self.assertEqual((outcome.status, outcome.point, len(self.w.claude_calls())),
                         ("halt", self.CONFLICT, 1))

    def test_other_state_keeps_the_no_checks_point(self):
        """Any other mergeable state halts with the no-checks point, once read."""
        outcome = self.run_with("MERGEABLE")
        self.assertEqual((outcome.point, len(self.reads())), (self.NO_CHECKS, 1))

    def test_unknown_is_read_again(self):
        """An UNKNOWN mergeable state is read again before deciding."""
        self.assertEqual(self.run_with(["UNKNOWN", "UNKNOWN", "CONFLICTING"]).point, self.CONFLICT)

    def test_unknown_gives_up_after_one_minute(self):
        """A state still UNKNOWN after one minute halts with the no-checks point."""
        outcome = self.run_with("UNKNOWN")
        self.assertEqual((outcome.point, self.slept), (self.NO_CHECKS, 60))

    def test_conflicting_fetches_base_before_computing_paths(self):
        """A conflicting PR fetches its base before computing conflicting paths."""
        with mock.patch.object(github, "git", wraps=github.git) as git:
            self.run_with("CONFLICTING")
        commands = [call.args for call in git.call_args_list]
        fetch = ("fetch", "origin", "main")
        merge = ("merge-tree", "--write-tree", "--name-only", "--no-messages",
                 "origin/main", BRANCH)
        self.assertLess(commands.index(fetch), commands.index(merge))

    def test_conflict_evidence_lists_paths_without_tree_id(self):
        """A merge-tree conflict supplies one path per evidence line without the tree ID."""
        files = {"README.md": "base version\n", "tests/test_existing.py": "base version\n"}
        self.w.commit(f"feat: #{N} architect red", {path: "branch version\n" for path in files})
        self.w.push()
        real_gh, moved = github.gh, []

        def main_moves_during_ci(*args):
            # Main moves while CI runs, after the run's own merge found nothing to merge.
            if args[:2] == ("pr", "checks") and not moved:
                moved.append(True)
                self.w.git("checkout", "main")
                self.w.commit("chore: base changes", files)
                self.w.push()
                self.w.git("checkout", BRANCH)
            return real_gh(*args)

        with mock.patch.object(github, "gh", side_effect=main_moves_during_ci):
            outcome = self.run_with("CONFLICTING")
        self.assertEqual((outcome.point, outcome.evidence),
                         (self.CONFLICT, "README.md\ntests/test_existing.py"))

    def run_with_a_failed_base_fetch(self):
        """The outcome of a conflicting run whose base fetch fails, the mocked git,
        and whether the failing fetch was reached."""
        real_git = github.git

        def fail_fetch(*args):
            if args == ("fetch", "origin", "main"):
                return subprocess.CompletedProcess(args, 128, "", "fetch failed")
            return real_git(*args)

        with mock.patch.object(github, "git", side_effect=fail_fetch) as git:
            outcome = self.run_with("CONFLICTING")
        return outcome, git, mock.call("fetch", "origin", "main") in git.call_args_list

    def test_failed_base_fetch_keeps_empty_conflict_evidence(self):
        """A failed base fetch retains the conflict point with empty evidence."""
        outcome, _, fetched = self.run_with_a_failed_base_fetch()
        self.assertEqual((fetched, outcome.point, outcome.evidence), (True, self.CONFLICT, ""))

    def test_failed_base_fetch_computes_no_paths(self):
        """A failed base fetch computes no conflicting paths."""
        _, git, fetched = self.run_with_a_failed_base_fetch()
        self.assertEqual((fetched, any(call.args[0] == "merge-tree" for call in git.call_args_list)),
                         (True, False))

    def test_other_merge_tree_exits_keep_empty_conflict_evidence(self):
        """Every merge-tree exit except one retains the conflict point with empty evidence."""
        real_git = github.git
        for code in (0, 2, 128):
            with self.subTest(code=code):
                self.w.git("commit", "--allow-empty", "-m", f"feat: #{N} architect red")
                self.w.push()
                def merge_result(*args):
                    if args[0] == "merge-tree":
                        return subprocess.CompletedProcess(args, code, "tree-id\nREADME.md\n", "")
                    return real_git(*args)

                with mock.patch.object(github, "git", side_effect=merge_result) as git:
                    outcome = self.run_with("CONFLICTING")
                inspected = any(call.args[0] == "merge-tree" for call in git.call_args_list)
                self.assertEqual((inspected, outcome.point, outcome.evidence), (True, self.CONFLICT, ""))

    def test_conflict_inspection_leaves_local_state_untouched(self):
        """Conflict inspection preserves working files, index contents and local branch tips."""
        real_git = github.git
        snapshots = []

        def snapshot():
            return (self.w.git("status", "--porcelain"), self.w.git("write-tree"),
                    self.w.git("symbolic-ref", "HEAD"),
                    self.w.git("for-each-ref", "--format=%(refname) %(objectname)", "refs/heads"),
                    {str(path.relative_to(self.w.work)): path.read_bytes()
                     for path in self.w.work.rglob("*")
                     if path.is_file() and ".git" not in path.relative_to(self.w.work).parts})

        def inspect(*args):
            if args == ("fetch", "origin", "main"):
                self.w.write({"staged.txt": "staged\n"})
                self.w.git("add", "staged.txt")
                self.w.write({"staged.txt": "unstaged\n", "untracked.txt": "untracked\n"})
                snapshots.append(snapshot())
            result = real_git(*args)
            if args[0] == "merge-tree":
                snapshots.append(snapshot())
            return result

        with mock.patch.object(github, "git", side_effect=inspect):
            self.run_with("CONFLICTING")
        # One snapshot before the inspection and one after, both the same.
        self.assertEqual(snapshots, snapshots[:1] * 2)


class MinorHaltTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.branch()

    def test_execute_halt_ends_not_minor(self):
        """Any execute-ticket halt ends the run as not minor."""
        self.w.script("execute-ticket", {"result": "halt", "commits": [], "step": "The qualifying check",
                                         "point": "a Behaviour line no test reaches",
                                         "evidence": "Behaviour 3"})
        self.assertEqual(orc.run(N, BRANCH, "minor").status, "not minor")

    def test_not_minor_carries_point_and_evidence(self):
        """Not minor carries the halt's point and evidence."""
        self.w.script("execute-ticket", {"result": "halt", "commits": [], "point": "needs an ADR",
                                         "evidence": "a new module"})
        outcome = orc.run(N, BRANCH, "minor")
        self.assertEqual((outcome.point, outcome.evidence), ("needs an ADR", "a new module"))

    def test_not_minor_starts_no_later_station(self):
        """Not minor runs nothing after execute-ticket."""
        self.w.script("execute-ticket", {"result": "halt", "commits": [], "point": "needs an ADR"})
        orc.run(N, BRANCH, "minor")
        self.assertEqual([s for s, _ in self.w.stations()], ["execute-ticket"])

    def test_execute_tool_denied_is_a_halt(self):
        """An execute-ticket halt on a denied tool ends as halt, not as not minor."""
        self.w.script("execute-ticket", {"result": "halt", "commits": [], "point": "tool denied",
                                         "evidence": "printf ... > /tmp/body.md"})
        outcome = orc.run(N, BRANCH, "minor")
        self.assertEqual((outcome.status, outcome.station), ("halt", "execute-ticket"))

    def test_execute_failing_validation_twice_is_a_halt(self):
        """Two failed validations on execute-ticket end as halt, not as not minor."""
        self.w.script("execute-ticket", {"result": "none"}, {"result": "none"})
        self.assertEqual(orc.run(N, BRANCH, "minor").status, "halt")

    def test_review_diff_halt_is_a_halt(self):
        """A review-diff halt ends as halt, not as not minor."""
        self.w.script("review-diff", {"result": "halt", "commits": [], "point": "amend ADR-0001?"})
        self.assertEqual(orc.run(N, BRANCH, "minor").status, "halt")


class PrTicketTests(unittest.TestCase):
    def test_pr_ticket_halt_is_a_halt(self):
        """A pr-ticket halt ends the run as halt naming pr-ticket."""
        w = World(self)
        w.red_branch()
        w.script("pr-ticket", {"result": "halt", "commits": [], "step": "1. Pin the work",
                               "point": "the suite is red"})
        outcome = orc.run(N, BRANCH, "major")
        self.assertEqual((outcome.status, outcome.station), ("halt", "pr-ticket"))


class ValidateTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.before = self.w.head()

    def check(self, station, *subjects, files=None, delete=(), push=True, result=None, acceptance=None,
              bounce=False):
        for subject in subjects:
            self.w.commit(subject, files, delete)
        if push:
            self.w.push()
        return orc.validate(station, N, BRANCH, self.before, block(station) if result is None else result,
                            acceptance, bounce=bounce)

    def test_a_bounce_without_the_marker_fails(self):
        """A bounce with no code break commit fails validation."""
        self.assertIn("no commit for 'code break'", self.check("refactor-ticket", bounce=True).failures)

    def test_a_bounce_with_the_marker_passes(self):
        """A bounce with its code break commit passes validation."""
        self.assertEqual(self.check("refactor-ticket", f"fix: #{N} code break", bounce=True).failures, ())

    def test_a_bounce_for_another_station_raises(self):
        """A bounce for any station but refactor-ticket is a ValueError."""
        with self.assertRaises(ValueError):
            self.check("unit-test-ticket", f"test: #{N} tidy and fold", bounce=True)

    def test_passes_a_clean_station(self):
        """A station with its block, commits, green CI and no record change passes."""
        self.assertEqual(self.check("implement-ticket", f"feat: #{N} implement green"),
                         orc.Validation(failures=(), no_checks=False))

    def test_passes_a_fenced_block(self):
        """A result block inside a code fence still counts."""
        fenced = "Done.\n\n```\n" + block("implement-ticket") + "\n```"
        self.assertEqual(self.check("implement-ticket", f"feat: #{N} implement green", result=fenced).failures, ())

    def test_fails_without_a_result_block(self):
        """A result with no block fails."""
        self.assertTrue(self.check("implement-ticket", f"feat: #{N} implement green", result="Done.").failures)

    def test_fails_on_an_empty_result(self):
        """An empty result, from a crash or a spent cap, fails."""
        self.assertTrue(self.check("implement-ticket", f"feat: #{N} implement green", result="").failures)

    def test_fails_a_block_for_another_station(self):
        """A block naming a different station fails."""
        result = block("refactor-ticket")
        self.assertTrue(self.check("implement-ticket", f"feat: #{N} implement green", result=result).failures)

    def test_fails_a_block_with_another_result(self):
        """A block whose Result is neither green nor halt fails."""
        result = block("implement-ticket", result="maybe")
        self.assertTrue(self.check("implement-ticket", f"feat: #{N} implement green", result=result).failures)

    def test_halt_block_skips_the_later_checks(self):
        """A well-formed halt block passes even with no commit and red CI."""
        self.w.set(checks={"*": FAIL})
        self.assertEqual(self.check("implement-ticket", result=block("implement-ticket", result="halt")),
                         orc.Validation(failures=(), no_checks=False))

    def test_fails_without_the_required_commit(self):
        """A station missing its required commit fails."""
        self.assertTrue(self.check("implement-ticket").failures)

    def test_fails_a_commit_with_a_foreign_subject(self):
        """A commit outside the station's leg words fails."""
        self.assertTrue(self.check("implement-ticket", f"feat: #{N} implement green", "wip").failures)

    def test_fails_another_stations_leg_words(self):
        """A commit with another station's leg words fails."""
        self.assertTrue(self.check("implement-ticket", f"feat: #{N} implement green",
                                   f"refactor: #{N} refactor").failures)

    def test_fails_a_commit_for_another_issue(self):
        """A commit naming another issue fails."""
        self.assertTrue(self.check("implement-ticket", f"feat: #{N} implement green",
                                   "feat: #8 implement green").failures)

    def test_passes_refactor_with_its_optional_commits(self):
        """refactor-ticket may add a regression commit beside its refactor commit."""
        self.assertEqual(self.check("refactor-ticket", f"fix: #{N} regression",
                                    f"refactor: #{N} refactor").failures, ())

    def test_passes_refactor_with_no_commit(self):
        """A refactor that changed nothing, and so committed nothing, passes."""
        self.assertEqual(self.check("refactor-ticket").failures, ())

    def test_fails_execute_writing_start(self):
        """execute-ticket may not write `start`, since the orchestrator opens the branch."""
        self.assertTrue(self.check("execute-ticket", f"chore: #{N} start", f"test: #{N} red",
                                   f"feat: #{N} green").failures)

    def test_passes_execute_with_red_and_green(self):
        """execute-ticket passes with its red and green commits."""
        self.assertEqual(self.check("execute-ticket", f"test: #{N} red", f"feat: #{N} green").failures, ())

    def test_fails_execute_without_green(self):
        """execute-ticket fails without its green commit."""
        self.assertTrue(self.check("execute-ticket", f"test: #{N} red").failures)

    def test_passes_review_diff_with_no_commit(self):
        """review-diff with nothing to fix passes with no commit."""
        self.assertEqual(self.check("review-diff").failures, ())

    def test_fails_an_unpushed_commit(self):
        """A required commit only on the local branch fails."""
        self.assertTrue(self.check("implement-ticket", f"feat: #{N} implement green", push=False).failures)

    def test_fails_a_failing_check(self):
        """A failing CI check fails, naming the check, when there is no acceptance command."""
        self.w.set(checks={"*": FAIL})
        self.assertEqual(self.check("implement-ticket", f"feat: #{N} implement green").failures,
                         ("CI check tests ended failure",))

    def test_fails_without_an_open_ticket_pr(self):
        """With no open ticket PR there is no CI to read, so the station fails."""
        self.w.set(prs={})
        self.assertEqual(self.check("implement-ticket", f"feat: #{N} implement green").failures,
                         (f"no open ticket PR for {BRANCH}",))

    def test_implement_passes_with_failing_ci(self):
        """implement-ticket with a passing command passes while CI fails."""
        self.w.set(checks={"*": FAIL})
        self.assertEqual(self.check("implement-ticket", f"feat: #{N} implement green", acceptance="exit 0"),
                         orc.Validation(failures=(), no_checks=False))

    def test_refactor_passes_with_failing_ci(self):
        """refactor-ticket with a passing command passes while CI fails."""
        self.w.set(checks={"*": FAIL})
        self.assertEqual(self.check("refactor-ticket", f"refactor: #{N} refactor", acceptance="exit 0").failures, ())

    def test_acceptance_check_leaves_no_checks_false(self):
        """A head commit with no checks leaves no_checks False for an acceptance-judged station."""
        self.w.set(checks={"*": []})
        self.assertFalse(self.check("implement-ticket", f"feat: #{N} implement green",
                                    acceptance="exit 0").no_checks)

    def test_unit_test_ticket_reads_ci_with_acceptance(self):
        """unit-test-ticket reads CI even when given an acceptance command."""
        self.w.set(checks={"*": FAIL})
        self.assertEqual(self.check("unit-test-ticket", f"test: #{N} tidy and fold", acceptance="exit 0").failures,
                         ("CI check tests ended failure",))

    def test_nonzero_exit_fails_with_its_code(self):
        """A non-zero exit fails with a line naming the exit code."""
        self.assertEqual(self.check("implement-ticket", f"feat: #{N} implement green", acceptance="exit 3").failures,
                         ("acceptance command exited 3",))

    def test_runs_in_the_project_root(self):
        """The command runs in the current directory, the project root."""
        marker = self.w.dir / "ran.txt"
        self.check("implement-ticket", f"feat: #{N} implement green", acceptance=f"pwd -P > '{marker}'")
        self.assertEqual(marker.exists() and marker.read_text().strip(), str(self.w.work.resolve()))

    def test_runs_through_the_shell(self):
        """The command is a shell line, so `&&` chains work."""
        self.assertEqual(self.check("implement-ticket", f"feat: #{N} implement green",
                                    acceptance="true && exit 4").failures,
                         ("acceptance command exited 4",))

    def test_dirty_tree_fails(self):
        """A tracked file changed in the project root fails the acceptance check."""
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        self.w.write({"README.md": "changed\n"})
        self.assertEqual(self.check("implement-ticket", acceptance="exit 0").failures,
                         ("uncommitted changes in the project root",))

    def test_dirty_tree_skips_the_command(self):
        """A dirty project root fails without running the command."""
        marker = self.w.dir / "ran.txt"
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        self.w.write({"README.md": "changed\n"})
        self.check("implement-ticket", acceptance=f"touch '{marker}'")
        self.assertFalse(marker.exists())

    def test_untracked_file_does_not_fail(self):
        """An untracked file in the project root doesn't count as a change."""
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        self.w.write({".pytest_cache/leftover": "x\n"})
        self.assertEqual(self.check("implement-ticket", acceptance="exit 0").failures, ())

    def test_head_behind_origin_fails(self):
        """A HEAD that differs from origin/<branch> fails the acceptance check."""
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        self.w.git("checkout", "-q", "--detach", "HEAD~1")
        self.assertIn(f"HEAD is not origin/{BRANCH}",
                      self.check("implement-ticket", push=False, acceptance="exit 0").failures)

    def test_head_mismatch_skips_the_command(self):
        """A HEAD that differs from origin/<branch> fails without running the command."""
        marker = self.w.dir / "ran.txt"
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        self.w.git("checkout", "-q", "--detach", "HEAD~1")
        self.check("implement-ticket", push=False, acceptance=f"touch '{marker}'")
        self.assertFalse(marker.exists())

    def test_command_past_the_timeout_fails(self):
        """A command still running after ACCEPTANCE_TIMEOUT_SECONDS fails."""
        with mock.patch.object(orc, "ACCEPTANCE_TIMEOUT_SECONDS", 1):
            failures = self.check("implement-ticket", f"feat: #{N} implement green", acceptance="sleep 10").failures
        self.assertEqual(failures, ("acceptance command still running after 0 minutes",))

    def test_timeout_kills_the_processes_the_command_started(self):
        """A timed-out command's child processes die with it."""
        marker = self.w.dir / "ran.txt"
        with mock.patch.object(orc, "ACCEPTANCE_TIMEOUT_SECONDS", 1):
            self.check("implement-ticket", f"feat: #{N} implement green",
                       acceptance=f"(sleep 3; touch '{marker}') & wait")
        time.sleep(3)
        self.assertFalse(marker.exists())

    def test_fails_a_check_pending_past_the_timeout(self):
        """A CI check still pending after the timeout fails."""
        self.w.set(checks={"*": [{"name": "tests", "state": "PENDING", "bucket": "pending"}]})
        with mock.patch.object(github, "CI_TIMEOUT_SECONDS", 0), mock.patch.object(github, "CI_POLL_SECONDS", 0):
            failures = self.check("implement-ticket", f"feat: #{N} implement green").failures
        self.assertIn("CI still pending after 0 minutes", failures)

    def test_passes_a_skipped_check(self):
        """A skipped CI check doesn't fail."""
        self.w.set(checks={"*": PASS + [{"name": "deploy", "state": "SKIPPED", "bucket": "skipping"}]})
        self.assertEqual(self.check("implement-ticket", f"feat: #{N} implement green").failures, ())

    def test_flags_no_checks(self):
        """A head commit with no checks sets no_checks."""
        self.w.set(checks={"*": []})
        self.assertTrue(self.check("implement-ticket", f"feat: #{N} implement green").no_checks)

    def test_no_checks_adds_no_failure(self):
        """A head commit with no checks adds no failure line."""
        self.w.set(checks={"*": []})
        self.assertEqual(self.check("implement-ticket", f"feat: #{N} implement green").failures, ())

    def test_fails_a_changed_adr(self):
        """A station that edits an ADR fails."""
        self.assertTrue(self.check("implement-ticket", f"feat: #{N} implement green",
                                   files={"docs/adr/0001-shape.md": "# ADR-0001: Other\n"}).failures)

    def test_fails_a_new_pcr(self):
        """A station that adds a PCR fails."""
        self.assertTrue(self.check("refactor-ticket", f"refactor: #{N} refactor",
                                   files={"docs/pcr/0002-new.md": "# PCR-0002: New\n"}).failures)

    def test_passes_a_found_adr_from_refactor(self):
        """refactor-ticket may add a found ADR."""
        found = {"docs/adr/0002-found.md": "# ADR-0002: Found\n\n**Status:** found\n"}
        self.assertEqual(self.check("refactor-ticket", f"refactor: #{N} refactor", files=found).failures, ())

    def test_fails_a_found_adr_from_implement(self):
        """implement-ticket may not add even a found ADR."""
        found = {"docs/adr/0002-found.md": "# ADR-0002: Found\n\n**Status:** found\n"}
        self.assertTrue(self.check("implement-ticket", f"feat: #{N} implement green", files=found).failures)

    def test_fails_a_new_adr_that_is_not_found(self):
        """A new ADR without the found status fails, even from refactor-ticket."""
        adr = {"docs/adr/0002-new.md": "# ADR-0002: New\n"}
        self.assertTrue(self.check("refactor-ticket", f"refactor: #{N} refactor", files=adr).failures)

    def test_fails_a_deleted_base_test_file(self):
        """Deleting a test file that exists on the default branch fails."""
        self.assertTrue(self.check("unit-test-ticket", f"test: #{N} tidy and fold",
                                   delete=("tests/test_existing.py",)).failures)

    def test_passes_deleting_a_branch_added_test_file(self):
        """Deleting a test file the branch added passes."""
        self.assertEqual(self.check("unit-test-ticket", f"test: #{N} tidy and fold",
                                    delete=("tests/test_widgets.py",)).failures, ())

    def test_raises_for_an_unknown_station(self):
        """An unlisted station raises ValueError."""
        with self.assertRaises(ValueError):
            orc.validate("architect-ticket", N, BRANCH, self.before, block("architect-ticket"))


class SetupBranchTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.set(prs={})

    def test_returns_none_on_a_fresh_ticket(self):
        """Setup on a fresh ticket reports success with None."""
        self.assertIsNone(orc.setup(N, BRANCH))

    def test_pushes_the_branch_to_origin(self):
        """Setup creates the ticket branch on origin."""
        orc.setup(N, BRANCH)
        self.assertTrue(self.w.origin_has_branch())

    def test_branch_holds_only_the_start_commit(self):
        """The new branch carries exactly one commit, `chore: #<N> start`, past the default branch."""
        orc.setup(N, BRANCH)
        subjects = self.w.git("--git-dir", str(self.w.origin), "log", "--format=%s",
                              f"main..{BRANCH}", cwd=self.w.dir).splitlines()
        self.assertEqual(subjects, [f"chore: #{N} start"])

    def test_start_commit_is_empty(self):
        """The start commit changes no file."""
        orc.setup(N, BRANCH)
        tree = self.w.git("--git-dir", str(self.w.origin), "rev-parse", f"{BRANCH}^{{tree}}", cwd=self.w.dir)
        base = self.w.git("--git-dir", str(self.w.origin), "rev-parse", "main^{tree}", cwd=self.w.dir)
        self.assertEqual(tree, base)

    def test_start_commit_sits_on_the_default_branch(self):
        """The start commit's parent is the default branch's tip."""
        orc.setup(N, BRANCH)
        parent = self.w.git("--git-dir", str(self.w.origin), "rev-parse", f"{BRANCH}^", cwd=self.w.dir)
        main = self.w.git("--git-dir", str(self.w.origin), "rev-parse", "main", cwd=self.w.dir)
        self.assertEqual(parent, main)

    def test_start_commit_body_names_the_issue(self):
        """The start commit's body carries `Issue: #<N>`."""
        orc.setup(N, BRANCH)
        self.assertIn(f"Issue: #{N}", self.w.origin_log("-1", "--format=%b"))

    def test_adds_the_start_commit_to_a_branch_lacking_one(self):
        """A branch already on origin without its start commit gets one on top."""
        self.w.git("checkout", "-q", "-b", BRANCH)
        self.w.commit("wip widgets")
        self.w.push()
        self.w.git("checkout", "-q", "main")
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.origin_log("-2", "--format=%s"), [f"chore: #{N} start", "wip widgets"])

    def test_a_branch_deleted_on_origin_starts_again(self):
        """A branch deleted on origin counts as missing, despite the clone's stale ref."""
        self.w.branch("wip widgets")
        self.w.git("checkout", "-q", "main")
        self.w.git("--git-dir", str(self.w.origin), "branch", "-q", "-D", BRANCH, cwd=self.w.dir)
        orc.setup(N, BRANCH)
        self.assertTrue(self.w.origin_has_branch())

    def test_leaves_the_local_branch_alone(self):
        """Setup leaves the user's checkout on the branch it was on."""
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.git("rev-parse", "--abbrev-ref", "HEAD"), "main")

    def test_creates_no_local_ticket_branch(self):
        """Setup creates no local branch for the ticket."""
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.git("branch", "--list", BRANCH), "")

    def test_leaves_the_working_tree_alone(self):
        """Setup leaves a dirty working tree exactly as it found it."""
        (self.w.work / "README.md").write_text("half-edited\n")
        orc.setup(N, BRANCH)
        self.assertEqual((self.w.work / "README.md").read_text(), "half-edited\n")

    def test_starts_no_station(self):
        """Setup never starts a model session."""
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.claude_calls(), [])


class SetupPrTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.set(prs={})
        orc.setup(N, BRANCH)

    def test_opens_one_pr(self):
        """Setup opens exactly one PR for the branch."""
        self.assertEqual(len(self.w.prs()), 1)

    def test_pr_is_a_draft(self):
        """The ticket PR opens as a draft."""
        self.assertTrue(self.w.pr()["isDraft"])

    def test_pr_targets_the_default_branch(self):
        """The ticket PR's base is the default branch."""
        self.assertEqual(self.w.pr()["baseRefName"], "main")

    def test_pr_takes_the_issue_title(self):
        """The ticket PR carries the issue's title."""
        self.assertEqual(self.w.pr()["title"], "feat: Add widgets")

    def test_pr_body_closes_the_issue(self):
        """The ticket PR's body carries `Closes #<N>`."""
        self.assertIn(f"Closes #{N}", self.w.pr()["body"])

    def test_pr_body_is_the_draft_body(self):
        """The ticket PR's body opens with the draft note from ticket-pr.md."""
        self.assertTrue(self.w.pr()["body"].startswith("> *Draft. Development history for this ticket"))

    def test_issue_links_the_ticket_pr(self):
        """The issue gets one `Ticket PR: <URL>` comment."""
        self.assertEqual(self.w.issue_comments(), [f"Ticket PR: {PR_URL}"])


class DecisionsCommentTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.set(prs={})
        orc.setup(N, BRANCH)

    def test_pr_carries_the_decisions_comment(self):
        """The ticket PR carries a comment whose body is exactly `## Decisions`."""
        self.assertIn("## Decisions", self.w.pr_comments())

    def test_decisions_comment_is_header_only(self):
        """The decisions comment holds only its heading, with no folds."""
        decisions = [b for b in self.w.pr_comments() if b.startswith("## Decisions")]
        self.assertEqual([b.strip() for b in decisions], ["## Decisions"])

    def test_pr_carries_one_comment(self):
        """On a fresh ticket the decisions comment is the PR's only comment."""
        self.assertEqual(len(self.w.pr_comments()), 1)


class SetupOrderTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.set(prs={})
        orc.setup(N, BRANCH)

    def test_start_commit_lands_before_the_pr(self):
        """origin's branch already held the start commit when the PR was created."""
        start = self.w.git("--git-dir", str(self.w.origin), "rev-parse", BRANCH, cwd=self.w.dir)
        self.assertEqual(self.w.pr()["created_at_head"], start)

    def test_decisions_comment_follows_the_pr(self):
        """The decisions comment is posted after the PR is created."""
        heads = [" ".join(c[:2]) for c in self.w.gh_writes("pr create", "pr comment")]
        self.assertEqual(heads, ["pr create", "pr comment"])


class SetupRetryTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.set(prs={})

    def test_second_setup_returns_none(self):
        """Setup on an already set-up ticket reports success."""
        orc.setup(N, BRANCH)
        self.assertIsNone(orc.setup(N, BRANCH))

    def test_retry_adds_no_start_commit(self):
        """A second setup leaves the branch's single start commit as it was."""
        orc.setup(N, BRANCH)
        before = self.w.origin_log("--format=%H")
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.origin_log("--format=%H"), before)

    def test_retry_opens_no_second_pr(self):
        """A second setup creates no second PR."""
        orc.setup(N, BRANCH)
        orc.setup(N, BRANCH)
        self.assertEqual(len(self.w.gh_writes("pr create")), 1)

    def test_retry_posts_no_second_decisions_comment(self):
        """A second setup leaves exactly one decisions comment."""
        orc.setup(N, BRANCH)
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.pr_comments(), ["## Decisions"])

    def test_retry_posts_no_second_link(self):
        """A second setup leaves exactly one `Ticket PR:` comment on the issue."""
        orc.setup(N, BRANCH)
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.issue_comments(), [f"Ticket PR: {PR_URL}"])

    def test_retry_keeps_recorded_decisions_and_ticks(self):
        """A decisions comment with folds and ticks survives a retry unchanged."""
        orc.setup(N, BRANCH)
        state = self.w.load()
        state["prs"][BRANCH][0]["comments"][0]["body"] = DECISIONS_WITH_TICKS
        self.w.set(prs=state["prs"])
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.pr_comments(), [DECISIONS_WITH_TICKS])

    def test_reuses_a_pushed_start_commit_when_the_pr_failed(self):
        """After the PR step failed, a retry opens the PR on the start commit already pushed."""
        self.w.set(fail_on=["pr create"])
        orc.setup(N, BRANCH)
        pushed = self.w.origin_log("--format=%H")
        self.w.set(fail_on=[])
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.origin_log("--format=%H"), pushed)

    def test_finishes_the_pr_after_an_earlier_failure(self):
        """After the PR step failed, a retry opens the PR."""
        self.w.set(fail_on=["pr create"])
        orc.setup(N, BRANCH)
        self.w.set(fail_on=[])
        orc.setup(N, BRANCH)
        self.assertEqual(len(self.w.prs()), 1)

    def test_posts_the_decisions_comment_after_an_earlier_failure(self):
        """After the decisions comment failed, a retry posts exactly one."""
        self.w.set(fail_on=["pr comment"])
        orc.setup(N, BRANCH)
        self.w.set(fail_on=[])
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.pr_comments(), ["## Decisions"])

    def test_counts_a_decisions_comment_by_its_first_line(self):
        """A comment a station posted, first line `## Decisions`, counts as the decisions comment."""
        self.w.set(fail_on=["pr comment"])
        orc.setup(N, BRANCH)
        state = self.w.load()
        state["prs"][BRANCH][0]["comments"] = [{"id": "c0", "body": DECISIONS_WITH_TICKS}]
        self.w.set(prs=state["prs"], fail_on=[])
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.pr_comments(), [DECISIONS_WITH_TICKS])

    def test_reuses_an_open_pr_opened_by_hand(self):
        """An open PR made outside setup is reused, not duplicated."""
        self.w.branch()
        self.w.git("checkout", "-q", "main")
        self.w.set(prs={BRANCH: [{"number": 5, "state": "OPEN", "url": PR_URL, "comments": []}]})
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.gh_writes("pr create"), [])

    def test_gate_passes_after_setup(self):
        """A set-up ticket still passes the gate, so a rerun of tdd-ticket gets to setup again."""
        orc.setup(N, BRANCH)
        self.assertIsNone(orc.gate(str(N)).stop)


class SetupFailureTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.set(prs={})

    def test_names_the_failed_gh_command(self):
        """A failed `gh pr create` returns a line naming that command."""
        self.w.set(fail_on=["pr create"])
        self.assertTrue(orc.setup(N, BRANCH).startswith("gh pr create failed:"))

    def test_carries_the_error(self):
        """The failure line carries the first line of the command's stderr."""
        self.w.set(fail_on=["pr create"])
        self.assertIn("HTTP 422: Validation Failed", orc.setup(N, BRANCH))

    def test_failure_is_one_line(self):
        """The failure line is a single line."""
        self.w.set(fail_on=["pr create"])
        self.assertNotIn("\n", orc.setup(N, BRANCH).strip())

    def test_does_nothing_after_the_failure(self):
        """A failed PR step posts no decisions comment and no issue link."""
        self.w.set(fail_on=["pr create"])
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.gh_writes("pr comment", "issue comment"), [])

    def test_names_a_failed_comment(self):
        """A failed decisions comment returns a line naming `gh pr comment`."""
        self.w.set(fail_on=["pr comment"])
        self.assertTrue(orc.setup(N, BRANCH).startswith("gh pr comment failed:"))

    def test_reports_an_unreachable_origin(self):
        """An unreachable origin returns a line carrying git's error."""
        self.w.git("remote", "set-url", "origin", str(self.w.dir / "missing.git"))
        self.assertIn("does not appear to be a git repository", orc.setup(N, BRANCH))

    def test_unreachable_origin_opens_no_pr(self):
        """An unreachable origin stops setup before any PR is created."""
        self.w.git("remote", "set-url", "origin", str(self.w.dir / "missing.git"))
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.gh_writes("pr create"), [])

    def test_failure_starts_no_station(self):
        """A failed setup starts no model session."""
        self.w.set(fail_on=["pr create"])
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.claude_calls(), [])


class SetupRouteTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.set(prs={})
        orc.setup(N, BRANCH)
        self.w.checkout_from_origin()

    def test_minor_route_runs_on_a_set_up_branch(self):
        """The minor route reaches done on a branch setup opened."""
        self.assertEqual(self.w.run("minor").status, "done")

    def test_major_route_runs_on_a_set_up_branch(self):
        """The major route reaches done once the architect commit sits on a set-up branch."""
        self.w.commit(f"feat: #{N} architect red", {"tests/test_widgets.py": "def test_a():\n    pass\n"})
        self.w.push()
        self.assertEqual(self.w.run("major").status, "done")

    def test_run_leaves_the_decisions_comment_header_only(self):
        """A run whose stations record nothing leaves the decisions comment header-only."""
        self.w.run("minor")
        self.assertEqual(self.w.pr_comments(), ["## Decisions"])


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = orc.main(list(argv))
        return code, out.getvalue()

    def line(self, output, name):
        return next((l.split(None, 1)[1] for l in output.splitlines() if l.split(None, 1)[:1] == [name]), None)

    def test_gate_pass_prints_level_and_branch(self):
        """A passing gate prints the level and branch."""
        self.assertEqual(self.main("gate", "7"), (0, f"major {BRANCH}\n"))

    def test_gate_takes_a_named_branch(self):
        """`--branch` names the branch."""
        self.assertEqual(self.main("gate", "7", "--branch", "7-other"), (0, "major 7-other\n"))

    def test_gate_stop_prints_the_line_and_returns_1(self):
        """A stopping gate prints its line and returns 1."""
        self.w.label("ticket:task")
        self.assertEqual(self.main("gate", "7"),
                         (1, "#7 has no effort label. Label it per ticket-shapes.md and start again.\n"))

    def test_run_done_returns_0(self):
        """A done run returns 0."""
        self.w.red_branch()
        self.assertEqual(self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0")[0], 0)

    def test_run_done_prints_status_and_pr(self):
        """A done run prints its status and PR URL."""
        self.w.red_branch()
        _, out = self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0")
        self.assertEqual((self.line(out, "Status"), self.line(out, "PR")), ("done", PR_URL))

    def test_run_done_prints_the_report(self):
        """A done run prints pr-ticket's report verbatim."""
        self.w.red_branch()
        self.assertIn(REPORT, self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0")[1])

    def denied_lines(self, out):
        return [l for l in out.splitlines() if l.startswith("Denied")]

    def test_a_done_run_prints_a_denied_line(self):
        """A done run prints each unlisted call as a `Denied` line naming its station."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        _, out = self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0")
        self.assertIn(f"Denied    implement-ticket: {WEBFETCH}", out.splitlines())

    def test_a_done_run_with_unlisted_calls_returns_0(self):
        """A done run with unlisted calls still returns 0."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.assertEqual(self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0")[0], 0)

    def test_each_unlisted_call_gets_its_own_denied_line(self):
        """Two unlisted calls under one station print as two `Denied` lines, in order."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"denials": [webfetch(), curl()]})
        _, out = self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0")
        self.assertEqual(self.denied_lines(out),
                         [f"Denied    implement-ticket: {WEBFETCH}", f"Denied    implement-ticket: {CURL}"])

    def test_denied_lines_come_before_the_report(self):
        """`Denied` lines sit among the fields, before pr-ticket's report."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        _, out = self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0")
        lines = out.splitlines()
        self.assertLess(lines.index(f"Denied    implement-ticket: {WEBFETCH}"),
                        lines.index(REPORT.splitlines()[0]))

    def test_a_halted_run_prints_its_denied_lines(self):
        """A run that halts still prints the `Denied` lines of the stations that ran."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.w.script("refactor-ticket", {"result": "halt", "commits": [], "point": "Amend ADR-0001?"})
        _, out = self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0")
        self.assertIn(f"Denied    implement-ticket: {WEBFETCH}", out.splitlines())

    def test_a_run_without_unlisted_calls_prints_no_denied_line(self):
        """A run without unlisted calls prints no `Denied` line."""
        self.w.red_branch()
        _, out = self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0")
        self.assertEqual(self.denied_lines(out), [])

    def test_run_halt_returns_3(self):
        """A halted run returns 3."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "halt", "commits": [], "step": "4. Green loop",
                                           "point": "the stub can't express it"})
        self.assertEqual(self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0")[0], 3)

    def test_run_halt_prints_what_a_restart_needs(self):
        """A halted run prints the station, step and model a restart needs."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "halt", "commits": [], "step": "4. Green loop",
                                           "point": "the stub can't express it"})
        _, out = self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0")
        self.assertEqual([self.line(out, k) for k in ("Status", "Station", "Step", "Point", "Model")],
                         ["halt", "implement-ticket", "4. Green loop", "the stub can't express it", "sonnet"])

    def test_the_command_line_prints_the_harness(self):
        """A halted run prints a `Harness` line."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "halt", "commits": []})
        _, out = self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0")
        self.assertEqual(self.line(out, "Harness"), "claude")

    def test_resume_takes_harness_and_model(self):
        """`--resume <station> <step> <harness> <model>` restarts the station on that model."""
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0",
                  "--resume", "refactor-ticket", "5. Records", "claude", "haiku")
        self.assertEqual(self.w.stations()[:1], [("refactor-ticket", "haiku")])

    def test_resume_takes_a_model_with_spaces(self):
        """A model name with spaces passes through as one argument."""
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0",
                  "--resume", "refactor-ticket", "5. Records", "claude", "Some Model (High)")
        self.assertEqual(self.w.stations()[:1], [("refactor-ticket", "Some Model (High)")])

    def test_resume_without_a_harness_returns_2(self):
        """`--resume <station> <step> <model>` returns 2 and starts nothing."""
        self.w.red_branch()
        code, _ = self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0",
                            "--resume", "refactor-ticket", "5. Records", "opus")
        self.assertEqual((code, self.w.claude_calls()), (2, []))

    def test_resume_with_an_empty_harness_returns_2(self):
        """`--resume` with an empty harness returns 2 and starts nothing."""
        self.w.red_branch()
        code, _ = self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0",
                            "--resume", "refactor-ticket", "5. Records", "", "opus")
        self.assertEqual((code, self.w.claude_calls()), (2, []))

    def test_an_unknown_resume_harness_returns_1(self):
        """A `--resume` harness with no piece ends as stop, exit 1."""
        self.w.red_branch()
        code, _ = self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0",
                            "--resume", "refactor-ticket", "5. Records", "opencode", "x")
        self.assertEqual(code, 1)

    def test_run_not_minor_returns_4(self):
        """A not-minor run returns 4."""
        self.w.branch()
        self.w.script("execute-ticket", {"result": "halt", "commits": [], "point": "needs an ADR"})
        self.assertEqual(self.main("run", "7", BRANCH, "minor")[0], 4)

    def test_run_stop_returns_1(self):
        """A run that can't start returns 1."""
        self.w.branch()
        self.assertEqual(self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0")[0], 1)

    def test_answer_without_resume_returns_2(self):
        """`--answer` without `--resume` returns 2."""
        self.w.red_branch()
        self.assertEqual(self.main("run", "7", BRANCH, "major", "--answer", "yes")[0], 2)

    def test_answer_without_resume_starts_nothing(self):
        """`--answer` without `--resume` starts no station."""
        self.w.red_branch()
        self.main("run", "7", BRANCH, "major", "--answer", "yes")
        self.assertEqual(self.w.claude_calls(), [])

    def test_resume_with_a_station_off_the_route_returns_2(self):
        """`--resume` naming a station the level doesn't run returns 2 and starts nothing."""
        self.w.red_branch()
        code, _ = self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0", "--resume", "execute-ticket", "1. Red", "claude", "sonnet")
        self.assertEqual((code, self.w.claude_calls()), (2, []))

    def test_resume_with_an_empty_model_returns_2(self):
        """`--resume` with an empty model returns 2 and starts nothing."""
        self.w.red_branch()
        code, _ = self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0", "--resume", "refactor-ticket", "5. Records", "claude", "")
        self.assertEqual((code, self.w.claude_calls()), (2, []))

    def test_resume_starts_the_named_station_on_its_model(self):
        """`--resume` with repeated `--answer` restarts the named station on the named model."""
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0",
                  "--resume", "refactor-ticket", "5. Records", "claude", "opus",
                  "--answer", "keep the helper", "--answer", "drop the cache")
        first = self.w.claude_calls()[0]
        self.assertEqual((first["station"], first["model"]), ("refactor-ticket", "opus"))

    def test_resume_orders_the_answers_oldest_first(self):
        """The answers reach the prompt in the order given."""
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0",
                  "--resume", "refactor-ticket", "5. Records", "claude", "opus",
                  "--answer", "keep the helper", "--answer", "drop the cache")
        prompt = self.w.claude_calls()[0]["prompt"]
        self.assertLess(prompt.index("keep the helper"), prompt.index("drop the cache"))

    def test_major_without_acceptance_returns_2_and_starts_nothing(self):
        """A major run without `--acceptance` returns 2 and starts no station."""
        self.w.red_branch()
        code, _ = self.main("run", "7", BRANCH, "major")
        self.assertEqual((code, self.w.claude_calls()), (2, []))

    def test_medium_without_acceptance_returns_2(self):
        """A medium run without `--acceptance` returns 2."""
        self.w.red_branch()
        self.assertEqual(self.main("run", "7", BRANCH, "medium")[0], 2)

    def test_missing_acceptance_prints_usage(self):
        """A major run without `--acceptance` prints usage to stderr."""
        self.w.red_branch()
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            orc.main(["run", "7", BRANCH, "major"])
        self.assertIn("--acceptance <command>", err.getvalue())

    def test_empty_acceptance_returns_2(self):
        """An empty `--acceptance` command returns 2."""
        self.w.red_branch()
        self.assertEqual(self.main("run", "7", BRANCH, "major", "--acceptance", "")[0], 2)

    def test_blank_acceptance_returns_2(self):
        """A whitespace-only `--acceptance` command returns 2 and starts nothing."""
        self.w.red_branch()
        code, _ = self.main("run", "7", BRANCH, "major", "--acceptance", "   ")
        self.assertEqual((code, self.w.claude_calls()), (2, []))

    def test_minor_with_acceptance_returns_2_and_starts_nothing(self):
        """A minor run given `--acceptance` returns 2 and starts no station."""
        self.w.branch()
        code, _ = self.main("run", "7", BRANCH, "minor", "--acceptance", "exit 0")
        self.assertEqual((code, self.w.claude_calls()), (2, []))

    def test_repeated_acceptance_returns_2(self):
        """`--acceptance` given twice returns 2."""
        self.w.red_branch()
        self.assertEqual(self.main("run", "7", BRANCH, "major",
                                   "--acceptance", "exit 0", "--acceptance", "exit 0")[0], 2)

    def test_acceptance_reaches_validation(self):
        """The `--acceptance` command judges implement-ticket, so a failing one halts the run."""
        self.w.red_branch()
        self.assertEqual(self.main("run", "7", BRANCH, "major", "--acceptance", "exit 1")[0], 3)

    def test_acceptance_may_follow_resume(self):
        """`--acceptance` after `--resume` and `--answer` is accepted."""
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        code, _ = self.main("run", "7", BRANCH, "major", "--resume", "refactor-ticket", "5. Records", "claude",
                            "opus", "--answer", "keep it", "--acceptance", "exit 0")
        self.assertEqual(code, 0)

    def test_acceptance_without_a_command_returns_2(self):
        """`--acceptance` as the last argument returns 2."""
        self.assertEqual(self.main("run", "7", BRANCH, "major", "--acceptance")[0], 2)

    def test_run_with_a_non_numeric_issue_returns_2(self):
        """`run` with an issue that isn't a number returns 2."""
        self.assertEqual(self.main("run", "widgets", BRANCH, "major")[0], 2)

    def test_unknown_subcommand_returns_2(self):
        """A subcommand other than gate, setup or run returns 2."""
        self.assertEqual(self.main("walk")[0], 2)

    def test_setup_prints_nothing_on_success(self):
        """A successful `setup` prints nothing, on an exit of 0."""
        self.w.set(prs={})
        self.assertEqual(self.main("setup", str(N), BRANCH), (0, ""))

    def test_setup_returns_1_on_failure(self):
        """`setup` returns 1 when setup fails."""
        self.w.set(prs={}, fail_on=["pr create"])
        self.assertEqual(self.main("setup", str(N), BRANCH)[0], 1)

    def test_setup_prints_the_failure_line(self):
        """A failed `setup` prints the line setup returned."""
        self.w.set(prs={}, fail_on=["pr create"])
        self.assertTrue(self.main("setup", str(N), BRANCH)[1].startswith("gh pr create failed:"))

    def test_setup_with_a_non_numeric_issue_returns_2(self):
        """`setup` with an issue that isn't a number returns 2."""
        self.assertEqual(self.main("setup", "widgets", BRANCH)[0], 2)

    def test_setup_without_a_branch_returns_2(self):
        """`setup` missing its branch returns 2."""
        self.assertEqual(self.main("setup", str(N))[0], 2)



class CleanMergeRunTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.base = advance(self.w, {"src/login.py": "login\n"})
        self.outcome = self.w.run()

    def test_the_run_ends_done(self):
        """A base branch that moved before the first station is merged and the run ends done."""
        self.assertEqual((self.outcome.status, contains(self.w, self.base)), ("done", True))

    def test_the_ticket_branch_holds_the_base_commit(self):
        """The base branch's new commit ends up in the ticket branch's history."""
        self.assertTrue(contains(self.w, self.base))

    def test_one_merge_commit_carries_the_chore_subject(self):
        """The base is merged once, with the subject `chore: #<N> merge <base>`."""
        self.assertEqual(subjects(self.w).count(MERGE), 1)

    def test_the_merge_follows_the_first_station(self):
        """The merge commit's first parent is the first station's own commit."""
        log = self.w.git("log", "--format=%s|%P", f"origin/{BRANCH}").splitlines()
        parents = [line.split("|")[1].split() for line in log if line.startswith(MERGE + "|")]
        first = self.w.git("log", "-1", "--format=%s", parents[0][0]) if parents else ""
        self.assertEqual(first, GREEN)

    def test_no_station_is_retried(self):
        """Commits the merge brought in never fail a station, so each runs once."""
        self.assertEqual(([s for s, _ in self.w.stations()], MERGE in subjects(self.w)),
                         (["implement-ticket", "refactor-ticket", "unit-test-ticket", "pr-ticket"], True))


class BaseRecordRunTests(unittest.TestCase):
    def test_a_record_added_on_the_base_does_not_halt_the_run(self):
        """An ADR that landed on the base branch never counts as a station's record change."""
        w = World(self)
        w.red_branch()
        base = advance(w, {"docs/adr/0002-login.md": "# ADR-0002: Login\n"})
        self.assertEqual((w.run().status, contains(w, base)), ("done", True))


class ValidateMergeTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.before = self.w.head()

    def station(self, subject=GREEN, files=None):
        """The station's own commit, pushed. Returns origin's new head."""
        self.w.commit(subject, files)
        self.w.push()
        return self.w.head()

    def validate(self, station="implement-ticket", acceptance=None):
        return orc.validate(station, N, BRANCH, self.before, block(station), acceptance)

    def test_ci_is_read_on_the_merge_commit(self):
        """A CI failure on the merge commit fails the station."""
        self.w.set(checks={"*": PASS, MERGE: FAIL})
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.assertIn("CI check tests ended failure", self.validate().failures)

    def test_a_merge_commit_without_checks_sets_no_checks(self):
        """A merge commit with no CI checks reports no_checks, as any head commit does."""
        self.w.set(checks={"*": PASS, MERGE: []})
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.assertTrue(self.validate().no_checks)

    def test_acceptance_runs_on_the_merged_code(self):
        """The acceptance command runs on the merge commit, so it sees the base's files."""
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.assertEqual(self.validate(acceptance="test -f src/login.py").failures, ())

    def test_nothing_new_on_the_base_makes_no_commit(self):
        """A base branch with nothing new leaves the ticket branch where the station left it."""
        head = self.station()
        self.validate()
        self.assertEqual(self.w.head(), head)

    def test_nothing_new_on_the_base_passes(self):
        """A base branch with nothing new passes a clean station as before."""
        self.station()
        self.assertEqual(self.validate(), orc.Validation(failures=(), no_checks=False))

    def test_failing_own_checks_merge_nothing(self):
        """A station that fails its own checks gets no merge on its branch."""
        head = self.station("feat: something unrelated")
        advance(self.w, {"src/login.py": "login\n"})
        self.validate()
        self.assertEqual(self.w.head(), head)

    def test_failing_own_checks_read_no_ci(self):
        """A station that fails its own checks never waits on CI."""
        self.station("feat: something unrelated")
        self.validate()
        self.assertEqual(checks_read(self.w), [])

    def test_a_conflict_names_the_base_and_its_commit(self):
        """A conflicting merge is a merge halt naming the base and its short commit."""
        self.station(files={"README.md": "station\n"})
        advance(self.w, {"README.md": "base\n"})
        short = self.w.git("rev-parse", "--short", "origin/main")
        self.assertEqual(self.validate().merge_point,
                         f"the ticket branch conflicts with main at {short}")

    def test_a_conflict_lists_every_conflicting_file(self):
        """A merge halt's evidence lists each conflicting path on its own line."""
        self.station(files={"README.md": "station\n", "src/a.py": "station\n"})
        advance(self.w, {"README.md": "base\n", "src/a.py": "base\n", "src/b.py": "clean\n"})
        self.assertEqual(sorted(self.validate().merge_evidence.splitlines()), ["README.md", "src/a.py"])

    def test_a_conflict_has_no_failure_lines(self):
        """A merge halt carries no failure lines and no no_checks."""
        self.station(files={"README.md": "station\n"})
        advance(self.w, {"README.md": "base\n"})
        v = self.validate()
        self.assertEqual((bool(v.merge_point), v.failures, v.no_checks), (True, (), False))

    def test_a_conflict_leaves_origin_untouched(self):
        """A conflicting merge pushes nothing."""
        head = self.station(files={"README.md": "station\n"})
        advance(self.w, {"README.md": "base\n"})
        v = self.validate()
        self.assertEqual((bool(v.merge_point), self.w.head()), (True, head))

    def test_a_conflict_leaves_the_checkout_at_the_station_head(self):
        """A conflicting merge is aborted, so HEAD stays the station's commit."""
        head = self.station(files={"README.md": "station\n"})
        advance(self.w, {"README.md": "base\n"})
        v = self.validate()
        self.assertEqual((bool(v.merge_point), self.w.git("rev-parse", "HEAD")), (True, head))

    def test_a_conflict_leaves_no_merge_in_progress(self):
        """A conflicting merge is aborted, leaving a clean checkout."""
        self.station(files={"README.md": "station\n"})
        advance(self.w, {"README.md": "base\n"})
        v = self.validate()
        self.assertEqual((bool(v.merge_point), self.w.git("status", "--porcelain")), (True, ""))

    def test_a_conflict_reads_no_ci(self):
        """A merge halt skips the CI check."""
        self.station(files={"README.md": "station\n"})
        advance(self.w, {"README.md": "base\n"})
        self.validate()
        self.assertEqual(checks_read(self.w), [])

    def test_uncommitted_changes_halt_before_a_merge(self):
        """Tracked changes in the checkout are a merge halt when the base moved."""
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.w.write({"README.md": "edited\n"})
        self.assertEqual(self.validate().merge_point, "uncommitted changes in the project root")

    def test_uncommitted_changes_merge_nothing(self):
        """Tracked changes in the checkout leave the ticket branch unmerged."""
        head = self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.w.write({"README.md": "edited\n"})
        v = self.validate()
        self.assertEqual((v.merge_point, self.w.head()), ("uncommitted changes in the project root", head))

    def test_uncommitted_changes_with_nothing_to_merge_are_no_merge_halt(self):
        """With nothing new on the base, a dirty checkout fails acceptance as before."""
        self.station()
        self.w.write({"README.md": "edited\n"})
        v = self.validate(acceptance="exit 0")
        self.assertEqual((v.merge_point, v.failures), ("", ("uncommitted changes in the project root",)))

    def test_a_checkout_off_origin_halts_before_a_merge(self):
        """A HEAD that isn't origin/<branch> is a merge halt when the base moved."""
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.w.git("checkout", "-q", "--detach", "HEAD~1")
        self.assertEqual(self.validate().merge_point, f"HEAD is not origin/{BRANCH}")

    def test_merges_the_prs_base_branch(self):
        """The base is the ticket PR's base branch, not main."""
        self.w.git("push", "-q", "origin", "main:refs/heads/stack")
        self.w.set(prs={BRANCH: [{"number": 5, "state": "OPEN", "url": PR_URL, "baseRefName": "stack"}]})
        self.station()
        stack = advance(self.w, {"stack.txt": "stack\n"}, subject="feat: Stack", branch="stack")
        self.validate()
        self.assertTrue(contains(self.w, stack))

    def test_leaves_main_out_when_the_pr_targets_another_branch(self):
        """A PR based on another branch never gets main's new commits."""
        self.w.git("push", "-q", "origin", "main:refs/heads/stack")
        self.w.set(prs={BRANCH: [{"number": 5, "state": "OPEN", "url": PR_URL, "baseRefName": "stack"}]})
        self.station()
        main = advance(self.w, {"src/login.py": "login\n"})
        stack = advance(self.w, {"stack.txt": "stack\n"}, subject="feat: Stack", branch="stack")
        self.validate()
        self.assertEqual((contains(self.w, stack), contains(self.w, main)), (True, False))

    def test_the_merge_subject_names_the_prs_base(self):
        """The merge commit's subject names the base it merged."""
        self.w.git("push", "-q", "origin", "main:refs/heads/stack")
        self.w.set(prs={BRANCH: [{"number": 5, "state": "OPEN", "url": PR_URL, "baseRefName": "stack"}]})
        self.station()
        advance(self.w, {"stack.txt": "stack\n"}, subject="feat: Stack", branch="stack")
        self.validate()
        self.assertEqual(subjects(self.w)[0], f"chore: #{N} merge stack")

    def test_merges_the_default_branch_without_an_open_pr(self):
        """With no open ticket PR, the repo's default branch is merged."""
        self.w.set(prs={})
        self.station()
        main = advance(self.w, {"src/login.py": "login\n"})
        self.validate()
        self.assertTrue(contains(self.w, main))

    def test_a_hand_merge_brings_in_no_foreign_subjects(self):
        """Base commits a hand merge brought in are not judged as the station's commits."""
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.w.git("merge", "-q", "-m", HAND_MERGE, "origin/main")
        self.w.push()
        self.assertEqual(self.validate().failures, ())

    def test_a_hand_merge_brings_in_no_record_change(self):
        """A record a hand merge brought in is not the station's record change."""
        self.station()
        advance(self.w, {"docs/adr/0002-login.md": "# ADR-0002: Login\n"})
        self.w.git("merge", "-q", "-m", HAND_MERGE, "origin/main")
        self.w.push()
        self.assertEqual(self.validate().failures, ())

    def test_a_retry_after_a_merge_is_judged_on_its_own_commits(self):
        """A station retried after the orchestrator merged is not failed by the merge."""
        self.w.set(checks={"*": PASS, MERGE: FAIL})
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.validate()
        self.w.git("pull", "-q", "--ff-only", "origin", BRANCH)
        self.station()
        self.assertEqual((MERGE in subjects(self.w), self.validate().failures), (True, ()))

    def test_checks_that_appear_late_on_a_merge_commit_pass(self):
        """A just-pushed merge commit whose checks show up on a later read passes."""
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        reads = [[], PASS]
        with mock.patch.object(github, "finished_checks", side_effect=lambda pr: reads.pop(0) if reads else PASS), \
                mock.patch.object(time, "sleep"):
            self.assertEqual(self.validate(), orc.Validation(failures=(), no_checks=False))

    def test_a_failed_pr_lookup_fails_the_merge(self):
        """A failed `gh` call while finding the base fails the check instead of guessing main."""
        self.station()
        self.w.set(gh_fail=True)
        self.assertEqual(orc.merge_base("unit-test-ticket", N, BRANCH).failures,
                         ("gh pr list failed: HTTP 401: Bad credentials",))

    def test_a_merge_that_fails_without_a_conflict_is_a_merge_halt(self):
        """A merge git refuses for a reason other than a conflict halts naming the base."""
        self.station()
        advance(self.w, {"notes.txt": "base\n"})
        self.w.write({"notes.txt": "untracked\n"})
        self.assertEqual(self.validate().merge_point, "git merge of main failed")

    def test_a_found_adr_edited_after_it_was_added_passes(self):
        """A found ADR a record writer adds and then edits counts as added."""
        found = "# ADR-0002: Found\n\n**Status:** found\n"
        self.station(f"refactor: #{N} refactor", {"docs/adr/0002-found.md": found})
        self.station(f"refactor: #{N} regression", {"docs/adr/0002-found.md": found + "\nEdited.\n"})
        self.assertEqual(self.validate("refactor-ticket").failures, ())

    def test_merge_base_rejects_an_unknown_station(self):
        """merge_base raises ValueError for a station validate has no checks for."""
        with self.assertRaises(ValueError):
            orc.merge_base("pr-ticket", N, BRANCH)


class ConflictRunTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.w.script("implement-ticket", {"commits": [{"subject": GREEN, "files": {"README.md": "station\n"}}]})
        self.base = advance(self.w, {"README.md": "base\n"})
        self.outcome = self.w.run()

    def test_halts_at_step_merge(self):
        """A conflicting merge ends the run as a halt at the station's step `merge`."""
        self.assertEqual((self.outcome.status, self.outcome.station, self.outcome.step),
                         ("halt", "implement-ticket", "merge"))

    def test_the_point_names_the_base_commit(self):
        """The halt's point names the base branch and its short commit."""
        short = self.w.git("rev-parse", "--short", self.base)
        self.assertEqual(self.outcome.point, f"the ticket branch conflicts with main at {short}")

    def test_the_evidence_lists_the_conflicting_file(self):
        """The halt's evidence is the conflicting path."""
        self.assertEqual(self.outcome.evidence, "README.md")

    def test_is_not_retried(self):
        """A merge halt never reruns the station."""
        self.assertEqual(len(self.w.claude_calls()), 1)

    def test_names_the_stations_harness_and_model(self):
        """A merge halt names the harness and model the station ran on."""
        self.assertEqual((self.outcome.harness, self.outcome.model),
                         ("claude", station_model(self.w, "implement-ticket")))


class ResumeAtMergeTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.w.commit(GREEN, {"README.md": "station\n"})
        self.w.push()
        advance(self.w, {"README.md": "base\n"})
        # The user resolves the conflict by hand and pushes.
        subprocess.run(["git", "merge", "-q", "origin/main"], cwd=self.w.work, capture_output=True)
        self.w.write({"README.md": "resolved\n"})
        self.w.git("add", "-A")
        self.w.git("commit", "-q", "-m", HAND_MERGE)
        self.w.push()

    def resume(self, model="opus", acceptance=None):
        return orc.run(N, BRANCH, "major",
                       orc.Resume(station="implement-ticket", step="merge", answers=(),
                                  harness="claude", model=model),
                       acceptance, settings=self.w.settings_path)

    def test_ends_done(self):
        """A restart after a resolved conflict carries the rest of the route through to done."""
        outcome = self.resume()
        self.assertEqual((outcome.status, self.w.stations()[0][0]), ("done", "refactor-ticket"))

    def test_starts_no_session_for_the_halted_station(self):
        """A restart at step `merge` never reruns the station that halted."""
        self.resume()
        self.assertNotIn("implement-ticket", [s for s, _ in self.w.stations()])

    def test_carries_on_with_the_next_station(self):
        """A restart at step `merge` runs the rest of the route in order."""
        self.resume()
        self.assertEqual([s for s, _ in self.w.stations()],
                         ["refactor-ticket", "unit-test-ticket", "pr-ticket"])

    def test_failing_ci_halts_at_merge(self):
        """CI failing on the resolution ends the restart as a halt at step `merge`."""
        self.w.set(checks={"*": PASS, HAND_MERGE: FAIL})
        outcome = self.resume()
        self.assertEqual((outcome.status, outcome.station, outcome.step), ("halt", "implement-ticket", "merge"))

    def test_failing_ci_starts_no_session(self):
        """CI failing on the resolution never starts a station."""
        self.w.set(checks={"*": PASS, HAND_MERGE: FAIL})
        self.resume()
        self.assertEqual(self.w.claude_calls(), [])

    def test_failing_ci_halt_names_the_resume_runner(self):
        """A failed restart at step `merge` names the restart's harness and model."""
        self.w.set(checks={"*": PASS, HAND_MERGE: FAIL})
        outcome = self.resume(model="haiku")
        self.assertEqual((outcome.harness, outcome.model), ("claude", "haiku"))

    def test_merges_a_base_that_moved_again(self):
        """A base that moved again since the resolution is merged on restart."""
        main = advance(self.w, {"src/login.py": "login\n"})
        self.resume()
        self.assertTrue(contains(self.w, main))

    def test_a_new_conflict_halts_again_at_merge(self):
        """A base that moved again into a conflict halts the restart at step `merge`."""
        advance(self.w, {"README.md": "base again\n"})
        outcome = self.resume()
        self.assertEqual((outcome.status, outcome.step), ("halt", "merge"))

    def test_an_acceptance_station_is_judged_by_acceptance(self):
        """A restart at implement-ticket's step `merge` runs the acceptance command, not CI."""
        self.w.set(checks={"*": PASS, HAND_MERGE: FAIL})
        outcome = self.resume(acceptance="exit 0")
        self.assertEqual((outcome.status, self.w.stations()[0][0]), ("done", "refactor-ticket"))


SNAPSHOT = r'''
import json, os, sys
inbox = os.environ.get("TICKET_PANE_INBOX")
text = open(inbox).read() if inbox and os.path.exists(inbox) else None
with open(os.environ["PANE_SNAPSHOTS"], "a") as log:
    log.write(json.dumps(text) + "\n")
real = os.environ["REAL_FAKE_CLAUDE"]
os.execv(sys.executable, [sys.executable, real, *sys.argv[1:]])
'''


class PaneUpdateTests(unittest.TestCase):
    """What the pane would read at each station start, and after the run.

    The fake `claude` is wrapped so each station start copies the mailbox as it
    stands then.
    """

    def setUp(self):
        self.w = World(self)
        self.box = Mailbox(self)
        real = self.w.bin / "fake-claude.py"
        (self.w.bin / "claude").rename(real)
        wrapper = self.w.bin / "claude"
        wrapper.write_text(f"#!{sys.executable}\n{SNAPSHOT}")
        wrapper.chmod(0o755)
        self.log = self.w.dir / "snapshots.log"
        os.environ["PANE_SNAPSHOTS"] = str(self.log)
        os.environ["REAL_FAKE_CLAUDE"] = str(real)

    def snapshots(self):
        """The mailbox at each station session's start, oldest first, parsed; None where it was empty."""
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [json.loads(text) if text else None for text in map(json.loads, lines)]

    def test_the_first_update_on_major_shows_architect_done_and_implement_running(self):
        """When implement-ticket starts on major, the pane holds architect done and implement running."""
        self.w.red_branch()
        self.w.run()
        self.assertEqual(states(self.snapshots()[0]), expected(MEDIUM, 1))

    def test_the_first_update_on_medium_shows_architect_done_and_implement_running(self):
        """Medium sends the same first update as major."""
        self.w.red_branch()
        self.w.run("medium")
        self.assertEqual(states(self.snapshots()[0]), expected(MEDIUM, 1))

    def test_the_first_update_on_minor_shows_execute_running(self):
        """When execute-ticket starts on minor, it is the first station and running."""
        self.w.branch()
        self.w.run("minor")
        self.assertEqual(states(self.snapshots()[0]), expected(MINOR, 0))

    def test_the_running_station_starts_its_timer_during_the_run(self):
        """The first running station's start time falls inside the run."""
        self.w.red_branch()
        before = time.time() * 1000
        self.w.run()
        after = time.time() * 1000
        since = self.snapshots()[0]["stations"][1]["since"]
        self.assertTrue(before - 1 <= since <= after + 1, since)

    def test_an_accepted_station_shows_done_and_the_next_running(self):
        """When refactor-ticket starts, implement-ticket is done and refactor running."""
        self.w.red_branch()
        self.w.run()
        self.assertEqual(states(self.snapshots()[1]), expected(MEDIUM, 2))

    def test_the_next_station_gets_a_new_start_time(self):
        """Each accepted station's successor starts its own timer, no earlier than the last one's."""
        self.w.red_branch()
        self.w.run()
        first, second = self.snapshots()[:2]
        self.assertGreaterEqual(second["stations"][2]["since"], first["stations"][1]["since"])

    def test_every_station_on_the_route_gets_its_running_update(self):
        """Each station session starts with that station running."""
        self.w.red_branch()
        self.w.run()
        running = [next(s["name"] for s in snap["stations"] if s["state"] == "running") for snap in self.snapshots()]
        self.assertEqual(running, MEDIUM[1:])

    def test_a_finished_run_leaves_every_station_done(self):
        """After pr-ticket reports, the last update has every station done."""
        self.w.red_branch()
        self.w.run()
        self.assertEqual(states(self.box.read()), [(name, "done") for name in MEDIUM])

    def test_a_station_halt_leaves_that_station_halted(self):
        """A station's own halt leaves it halted in the last update."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "halt", "commits": []})
        self.w.run()
        self.assertEqual(states(self.box.read()), expected(MEDIUM, 1, "halted"))

    def test_a_halted_station_carries_no_start_time(self):
        """The halted station in the last update has no `since`."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "halt", "commits": []})
        self.w.run()
        self.assertNotIn("since", self.box.read()["stations"][1])

    def test_a_second_failed_validation_leaves_the_station_halted(self):
        """A station that fails validation twice is halted in the last update."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "none"}, {"result": "none"})
        self.w.run()
        self.assertEqual(states(self.box.read()), expected(MEDIUM, 1, "halted"))

    def test_not_minor_leaves_execute_halted(self):
        """An execute-ticket halt that ends the run as not minor leaves it halted."""
        self.w.branch()
        self.w.script("execute-ticket", {"result": "halt", "commits": [], "point": "needs an ADR"})
        self.w.run("minor")
        self.assertEqual(states(self.box.read()), expected(MINOR, 0, "halted"))

    def test_a_resumed_run_shows_earlier_stations_done_and_the_resumed_one_running(self):
        """A restart at refactor-ticket first sends architect and implement done, refactor running."""
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        self.w.run(resume=orc.Resume(station="refactor-ticket", step="5. Records", answers=("keep it",),
                                     harness="claude", model="opus"))
        self.assertEqual(states(self.snapshots()[0]), expected(MEDIUM, 2))

    def test_a_resumed_run_gives_the_resumed_station_a_new_start_time(self):
        """The resumed station's start time falls inside the restarted run."""
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        before = time.time() * 1000
        self.w.run(resume=orc.Resume(station="refactor-ticket", step="5. Records", answers=(),
                                     harness="claude", model="opus"))
        since = self.snapshots()[0]["stations"][2]["since"]
        self.assertGreaterEqual(since, before - 1)

    def test_a_rerun_keeps_the_station_start_time(self):
        """A rerun after a failed validation sends nothing, so the running station keeps its start time."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "none"}, {})
        self.w.run()
        first, rerun = self.snapshots()[:2]
        self.assertEqual(rerun["stations"][1]["since"], first["stations"][1]["since"])

    def halted_then(self):
        """A run that halts at implement-ticket, leaving its update in the mailbox."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "halt", "commits": []})
        self.w.run()
        return self.box.read()

    def test_a_stop_before_the_first_station_leaves_the_last_update(self):
        """A restart that stops on an unknown harness sends nothing over the earlier halt."""
        self.halted_then()
        self.w.run(resume=orc.Resume(station="implement-ticket", step="4. Green loop", answers=(),
                                     harness="nope", model="opus"))
        self.assertEqual(states(self.box.read()), expected(MEDIUM, 1, "halted"))

    def test_a_settings_stop_leaves_the_last_update(self):
        """A run that stops on a broken settings file sends nothing over the earlier halt."""
        self.halted_then()
        self.w.settings_path.write_text("{")
        self.w.run()
        self.assertEqual(states(self.box.read()), expected(MEDIUM, 1, "halted"))


class AgyStationTests(unittest.TestCase):
    def setUp(self):
        from test_agy import CURL, MODEL, AgyWorld  # test_agy imports this module

        self.curl, self.model = CURL, MODEL
        self.w = AgyWorld(self)
        self.w.red_branch()

    def test_a_route_with_an_agy_station_finishes(self):
        """A green `agy` station passes the same validation, and the route ends done."""
        self.w.use_agy()
        self.assertEqual((self.w.run().status, len(self.w.agy_calls())), ("done", 1))

    def run_unknown_model(self):
        self.w.use_agy("unit-test-ticket", harness="agy", model="Gemini 9 (Low)")
        return self.w.run()

    def test_an_unknown_agy_model_is_named_in_the_stop(self):
        """The stop's point names the model."""
        self.assertIn("Gemini 9 (Low)", self.run_unknown_model().point)

    def test_an_unknown_agy_model_stops_before_any_station(self):
        """The run stops with no session started."""
        self.assertEqual((self.run_unknown_model().status, self.w.stations()), ("stop", []))

    def test_a_failed_claude_station_reruns_on_agy(self):
        """A Claude station that fails validation reruns on the `agy` model its entry names."""
        self.w.use_agy(rerun_harness="agy", rerun_model=self.model)
        self.w.script("implement-ticket", {"result": "none"})
        self.w.run()
        self.assertEqual([c["model"] for c in self.w.agy_calls()], [self.model])

    def test_an_agy_station_without_a_result_block_reruns(self):
        """An `agy` station whose final message has no result block fails validation."""
        self.w.use_agy()
        self.w.script("implement-ticket", {"result": "none"})
        self.w.run()
        self.assertEqual(self.w.stations()[:2],
                         [("implement-ticket", self.model), ("implement-ticket", "opus")])

    def test_an_agy_station_past_its_cap_reruns(self):
        """An `agy` station that hits its time cap fails validation."""
        self.w.use_agy(minutes=0.02)
        self.w.script_agy("implement-ticket", {"seconds": 30})
        self.w.run()
        self.assertEqual((len(self.w.agy_calls()), self.w.stations()[0]), (1, ("implement-ticket", "opus")))

    def run_denied_call(self):
        self.w.use_agy()
        self.w.script_agy("implement-ticket", {"asks": [["command", self.curl]]})
        return self.w.run()

    def test_an_agy_station_with_a_denied_call_finishes_the_run(self):
        """A denied call doesn't stop the route."""
        self.assertEqual(self.run_denied_call().status, "done")

    def test_an_agy_denied_call_is_listed_at_the_end(self):
        """The run lists the denied call under its station."""
        self.assertIn(self.curl, " ".join(self.run_denied_call().denied.get("implement-ticket", ())))


if __name__ == "__main__":
    unittest.main()
