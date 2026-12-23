# Run Markers and Resume Hints Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix #124 for OpenCode and Claude Code. Mark where the agent's output starts and ends, and print a paddock resume command as the last line. The garbled exit banner is diagnosed, not fixed: the cause is probably in OpenCode (see `2026-12-18-repro-notes.md`).

**Architecture:** Task 1 reproduces the garbled output and checks OpenCode's API before any fix. A cloud session can't build the agent images, so the user runs that step locally from a script this plan provides. Two optional `BaseAgent` hooks carry everything agent-specific. `get_run_args()` adds arguments before a run, which Claude Code uses for `--session-id`. `get_resume_args()` names the session afterwards. A new `RunOutput` class in `src/paddock/run_output.py` owns the markers and the hint (and the printed `docker run` commands, if Task 2 is kept), so `run()` in `src/paddock/__main__.py` only calls it. Omnigent's hint is not here: it needs #125 part 1's per-run host identity, so it goes in that branch's plan. No agent-facing guidance changes before Task 1, so there was no pre-work to commit; the `e2e-testing` skill changes in Task 7, once the markers exist.

**Tech Stack:** Python 3, pytest with pytest-mock, mypy strict, Docker for the reproduction.

**Spec:** `docs/superpowers/specs/2026-12-17-agent-run-usability-design.md`. Its "#124: markers, exit output and the resume hint" section is this plan's scope, except the Omnigent bullet.

**Worktree:** `/home/user/paddock` (branch: `claude/zen-wozniak-ua8hzc`). The session may push only this branch, so the checkout itself is the isolated workspace, and there is no separate worktree.

## Global Constraints

- The markers and the hint go to stderr through the `paddock` logger at INFO, so `--quiet` silences them, as it does every other log line.
- Start marker: `▶️ paddock: <agent key> started`. End marker: `⏹️ paddock: <agent key> exited with code <n>`.
- The hint is the last thing paddock prints. It is `Resume with paddock, not the agent's own command:` on one line, then the command on the next line.
- The hint command is `paddock`, then the user's own arguments before the first `--` unchanged, then `--`, then the client's resume arguments, joined with `shlex.join`.
- No hint on a dry run, after a run with a replacement command (ADR 007), or when the hook returns `None`. Paddock's exit code is always the client's.
- Keep printing both `docker run` argument lists on a normal run unless Task 1 shows that doing so makes the fix much more complex. Then stop and ask the user before dropping them.
- Claude Code skips `--session-id`, and its hint, when the user's arguments already contain `--resume`, `-r`, `--continue`, `-c`, `--session-id`, `--from-pr` or `--teleport`, in either the `--flag value` or the `--flag=value` form.
- OpenCode gets a generated `-s <id>` only when every one of the user's arguments is a known interface flag, and returns no hint when that session doesn't exist or on any failure.
- Tests read paddock's log lines as log records, never from `capsys`: pytest's logging plugin puts handlers on the root logger, so `_setup_logging`'s `basicConfig` does nothing and log lines never reach `capsys`. A positive test uses `caplog.at_level(logging.INFO, logger="paddock")`. A `--quiet` test can't use `caplog.at_level`, which re-enables logging; it uses the `paddock_log_records` fixture Task 3 adds to `test/conftest.py`.
- `run()` builds the client's command once, with `build()`, and passes that list to `subprocess.run` (`build_groups`, flattened, only if Task 2 is kept), so every hook runs once and the printed command is the one executed.
- A cloud session can't build the bundled images: their `RUN` steps get no network. Where a step needs an image, hand it to the user as Task 1 does. Never work around the build.

## Review Focus

- A user who runs `paddock -- --resume=<id>` on Claude Code: paddock must not add a second session flag. Task 4 tests this.
- A Claude Code run that exits before the first message: no transcript exists, so there is no hint. Task 4 tests this.
- An OpenCode server that is unreachable, or answers with an unexpected body, after the client exits: no hint, no traceback, and the exit code is unchanged. Task 5 tests this.
- A user argument containing spaces or quotes before `--`, such as `--volume "/a b:/c"`, or a `--build-args-X=y`: the hint must paste back as the same arguments. Task 3 tests this.
- `--quiet`: neither markers nor hint appear. Task 3 tests this.

---

### Task 1: Reproduce the garbled output and check OpenCode's API

An investigation with no change to paddock's code. Its results decide Task 2 and Task 5. Done: see `2026-12-18-repro-notes.md`.

**Files:**
- Create: `docs/superpowers/plans/repro/capture.py` and `docs/superpowers/plans/repro/README.md` (scratch; deleted in Task 7)
- Create: `docs/superpowers/plans/2026-12-18-repro-notes.md` (scratch; deleted in Task 7)

- [ ] **Step 1: Write the capture script**

`capture.py` takes a paddock command line after `--`, runs it under Python's `pty` with the window set to 120 columns and 40 rows (`fcntl.ioctl` with `TIOCSWINSZ`), relays the user's keystrokes, and writes the raw output bytes to a file named by `--out`. When stdin isn't a terminal, it skips raw mode and the keystroke relay, so an agent can run it. A second mode, `--dump FILE`, prints every cursor-movement escape sequence in the file (`ESC [ n A`, `ESC [ n ; m H`, `ESC 7`/`ESC 8`, `ESC [ s`/`ESC [ u`, `ESC [ ? 1049 h`/`l`) with its byte offset and the text just before it. Use only the standard library, and run it with `python3 -I`.

`README.md` tells the user, in numbered steps, to:
1. build `images/opencode.Dockerfile` with `AGENT=opencode`, then copy the paired-run config block from `docs/usage/agents/opencode.rst` into the user config: top-level `image` and `agents.opencode.server.image` set to that tag, and `[agents.opencode.server.volumes]` mounting the project's parent directory at its own path;
2. run `capture.py --out create.bin -- paddock --agent=opencode` after `docker rm -f paddock-server-opencode`, quit OpenCode once it has drawn, then the same with `--out reuse.bin`, which reuses the server;
3. repeat both with paddock printing each `docker run` command one option per line, through a local patch the README gives;
4. run `capture.py --dump` on each file;
5. with the server running, fetch OpenCode's API description with `curl` from the server's published port, at `/openapi.json` (`/doc` answers with the web interface's HTML page, and `opencode serve --help` names no route), using the password `docker inspect` shows, and run `opencode --help` in the client image;
6. paste all the output back into the session.

- [ ] **Step 2: Check the script here**

Run `python3 -I docs/superpowers/plans/repro/capture.py --out "$SCRATCH/x.bin" -- bash -c 'printf "a\033[31mred\033[3Ab\n"'`, where `$SCRATCH` is the session's scratchpad directory, then the `--dump` mode on that file.
Expected: the dump lists one `ESC [ 3 A` with its offset, and doesn't list the colour sequence `ESC [ 31 m`.

- [ ] **Step 3: Try the build here, then hand over**

Try the README's step 1 build once, following `.agents/skills/e2e-testing/SKILL.md`. If it fails (a `RUN` step without network fails it), run `git status`, commit this plan file, the script and the README with the `creative-commits` skill and `uv run git commit`, push, and stop. Ask the user to follow the README locally and paste the results. Don't continue to Step 4 until they do.

- [ ] **Step 4: Record and decide**

In the notes file, record where the banner starts relative to the row where the `docker run` line began, and whether one option per line fixes it. Write one of these outcomes at the top:
- **A.** One option per line fixes it. Do Task 2 as written.
- **B.** The cause is something else that paddock can fix. Rewrite Task 2's steps for that fix, and ask the user to review them before going on.
- **C.** Only removing the argument lists fixes it. Stop and ask the user, as Global Constraints says.

Also record, from the API description: the endpoint that lists sessions; whether it filters by directory; the fields for the session ID, its directory and its update time, with their units; and any field that ties a session to the client that created it. From `opencode --help`, record whether `-s <id>` resumes a session when it follows `--server <url>`. If no endpoint lists sessions with a directory and an update time, or `-s` doesn't resume, mark Task 5 as dropped, and draft a comment for #124 saying why in the notes file, for the user to post.

If OpenCode's renderer is at fault, draft the upstream report in the notes file for the user to file.

- [ ] **Step 5: Commit**

Run `git status` to catch any related unstaged or untracked files, then use the `creative-commits` skill and `uv run git commit`.

### Task 2: Print each `docker run` command across several lines

**Proposed: drop.** Task 1 found that splitting the lines has no effect on the garble, so only readability would justify it. Awaiting the maintainer's decision; don't start until they give it. If kept, add `format_command` to the existing `RunOutput`, and ignore the `test/test_main.py` line numbers below, which have moved: find the tests by what each does.

**Files:**
- Create: `src/paddock/run_output.py`
- Modify: `src/paddock/docker/builder.py`, `src/paddock/docker/managed.py`, `src/paddock/docker/server.py`, `src/paddock/docker/environment.py`, `src/paddock/__main__.py`
- Test: `test/test_run_output.py`, `test/docker/test_builder.py`, `test/docker/test_managed.py`, `test/docker/test_environment.py`, `test/test_main.py`

**Interfaces:**
- Produces:
  - `DockerCommandBuilder.build_groups(*, command: list[str], agent_args: Sequence[str] = ()) -> list[list[str]]`. Each inner list is one line's tokens: `["docker", "run"]`, then one group per option with its value (`["--name", "c"]`, `["-v", "/a:/b:rw"]`), and last the image with the command and its arguments. `build()` keeps its signature and returns the groups concatenated.
  - `ContainerSpec.run_argv_groups() -> list[list[str]]` in `src/paddock/docker/managed.py`, grouped the same way, with `run_argv()` returning it concatenated. `LaunchResult` stores `run_argv_groups: list[list[str]] | None` in place of `run_argv`, and gains a `run_argv` property returning the groups concatenated (or `None`), so `test/docker/test_server.py` stays as it is. Update the positional `LaunchResult(...)` constructions in `test/test_main.py` to pass groups.
  - `ContainerEnvironment.flag_groups() -> list[list[str]]` in `src/paddock/docker/environment.py`, one `["-e", …]` group per variable, with `flags()` returning it concatenated.
  - `class RunOutput` with `@staticmethod format_command(groups: Sequence[Sequence[str]]) -> str`.

- [ ] **Step 1: Write the failing tests**

```python
def test_format_command_puts_each_group_on_its_own_line() -> None:
    """Each group is one line, indented after the first, and every line but the last ends with a continuation."""
    groups = [["docker", "run"], ["--rm"], ["--name", "c"], ["-v", "/a:/b:rw"], ["img", "opencode", "--server", "http://s:1"]]
    assert RunOutput.format_command(groups) == (
        "docker run \\\n  --rm \\\n  --name c \\\n  -v /a:/b:rw \\\n  img opencode --server http://s:1"
    )


def test_format_command_round_trips_through_a_shell() -> None:
    """With its line continuations removed, the text splits back into the original tokens, quoting included."""
    groups = [["docker", "run"], ["-v", "/a b:/c:rw"], ["-e", "X=it's"], ["img", "cmd"]]
    text = RunOutput.format_command(groups)
    assert shlex.split(text.replace("\\\n", " ")) == [t for g in groups for t in g]
```

In `test/docker/test_builder.py` and `test/docker/test_managed.py`, add a test each that the groups concatenate to what `build()` or `run_argv()` returns, and that the server's groups keep each `--label` and `-p` with its value.

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest test/test_run_output.py test/docker -v`
Expected: the new tests FAIL; the rest pass.

- [ ] **Step 3: Implement the groups and `RunOutput.format_command`**

Build the groups where each option is appended today, rather than splitting a flat list afterwards. Quote each token with `shlex.quote`.

- [ ] **Step 4: Print both commands with `format_command`**

Replace both `print(shlex.join(...))` calls in `src/paddock/__main__.py`. Keep them on stdout. In `run()`, call `build_groups` once, print it with `format_command`, and pass its concatenation to `subprocess.run`; don't also call `build()`. Then update the tests that read the printed command:
- `_dry_run_argv` (about line 559 of `test/test_main.py`): split with `shlex.split(out.replace("\\\n", " "))`.
- `test_dry_run_prints_a_re_runnable_command`: the same.
- The tests near lines 878 and 891 that order the server's and the client's lines with `splitlines()`: find each command by its first line, `docker run \`, instead.
- The test near line 1094 that asserts two lines: count `docker run` lines instead.
- The test near line 488 that uses `.split()`: use the same `shlex.split` form.

- [ ] **Step 5: Run the tests and checks**

Run: `uv run pytest && uv run mypy src test && uv run ruff check && uv run black --check .`
Expected: all pass.

- [ ] **Step 6: Commit**

Run `git status` to catch any related unstaged or untracked files, then use the `creative-commits` skill and `uv run git commit`.

### Task 3: Markers and the resume hint in `run()`

**Files:**
- Create: an ADR under `docs/adr/`, numbered by `phx-adr new`
- Modify: `src/paddock/run_output.py`, `src/paddock/__main__.py`, `src/paddock/cli.py`, `src/paddock/agents/__init__.py`, `src/paddock/docker/builder.py`
- Test: `test/test_run_output.py`, `test/test_main.py`, `test/test_cli.py`, `test/conftest.py`, and every test module that builds `ParsedArgs(...)` by keyword (`rg -l "ParsedArgs\(" test`), which needs `paddock_args=[]`

**Interfaces:**
- Consumes: `RunOutput` from Task 2 (or create the class here if Task 2 was replaced).
- Produces, in `src/paddock/agents/__init__.py`:
  - `BaseAgent.get_run_args(self, agent_args: Sequence[str]) -> list[str]`, default `[]`. Called once per run without a replacement command, dry runs included, from `DockerCommandBuilder`. `agent_args` is the configured `extra_args` followed by the user's arguments after `--`.
  - `BaseAgent.get_resume_args(self, run: FinishedRun) -> list[str] | None`, default `None`. Called after a real run's client exits, never on a dry run or after a replacement command. It must return `None` rather than raise.
  - `@dataclass(frozen=True) class FinishedRun` with `agent_args: tuple[str, ...]`, `connection: ServerConnection | None`, `started_at: float` (Unix time, taken just before `subprocess.run`) and `workdir: Path`.
- Produces, in `src/paddock/cli.py`: `ParsedArgs.paddock_args: list[str]`, placed between `network` and `quiet`. It is `_split_argv`'s first return value, before `--build-args-*` entries are filtered out.
- Produces, in `src/paddock/run_output.py`, each a `@staticmethod`: `RunOutput.started(agent_key: str) -> None`, `RunOutput.exited(agent_key: str, code: int) -> None` and `RunOutput.resume_hint(paddock_args: Sequence[str], resume_args: Sequence[str]) -> None`, each logging through `logging.getLogger("paddock")` at INFO.

- [ ] **Step 1: Write the failing tests**

In `test/test_run_output.py`, with `caplog.at_level(logging.INFO, logger="paddock")`:

```python
def test_resume_hint_prints_the_paddock_command_last(caplog: pytest.LogCaptureFixture) -> None:
    """The hint is two lines: a label, then paddock's own arguments, '--' and the resume arguments."""
    # RunOutput.resume_hint(["--agent", "opencode"], ["-s", "ses_1"]) logs exactly
    # "Resume with paddock, not the agent's own command:" then "paddock --agent opencode -- -s ses_1".


def test_resume_hint_quotes_arguments_that_need_it(caplog: pytest.LogCaptureFixture) -> None:
    """A user argument with a space pastes back as one argument."""
    # paddock_args ["--volume", "/a b:/c"] → shlex.split of the second line == ["paddock", "--volume", "/a b:/c", "--", "-s", "x"].
```

In `test/test_cli.py`:

```python
def test_paddock_args_keep_build_args_and_stop_at_the_separator() -> None:
    """parse_args(["--build-args-X=y", "--image", "i", "--", "-p"]).paddock_args == ["--build-args-X=y", "--image", "i"]."""
```

Add a `paddock_log_records` fixture to `test/conftest.py`: it calls `logging.disable(logging.NOTSET)` (an earlier `--quiet` test leaves logging disabled), attaches a list-collecting handler to the `paddock` logger and sets that logger to INFO, and on teardown removes the handler, restores the level and calls `logging.disable(logging.NOTSET)`. It yields the list of records.

In `test/test_main.py`, using the file's existing registry and `subprocess.run` mocking pattern, with a stub client whose `get_resume_args` returns `["-s", "ses_1"]`. Check ordering against docker with a `subprocess.run` `side_effect` that records how many log records existed when the client's `docker run` was called (`argv[:2] == ["docker", "run"]`; other `subprocess.run` calls go through the same mock):

```python
def test_real_run_marks_the_agent_output_and_ends_with_the_hint() -> None:
    """The log records show the start marker before docker runs, the end marker with docker's exit code after it, and the hint as its last two lines."""


def test_hint_follows_the_paddock_directory_warning() -> None:
    """With project_toml allowlisted and a subprocess.run side_effect that writes a file into .paddock, ProjectDirManager's leave-in-place warning comes before the hint."""


def test_raising_resume_hook_keeps_the_exit_code() -> None:
    """A get_resume_args that raises (a third-party client, say) logs a warning, prints no hint, and docker's 3 stays 3."""


def test_replacement_command_prints_no_hint() -> None:
    """`paddock bash` runs a replacement command, so get_resume_args is never called."""


def test_dry_run_prints_no_markers_and_no_hint() -> None:
    """A dry run starts no client, so it logs neither marker and never calls get_resume_args."""


def test_quiet_run_prints_no_markers_and_no_hint() -> None:
    """--quiet silences the markers and the hint: paddock_log_records stays empty."""


def test_log_record_fixture_captures_a_normal_run() -> None:
    """The same run without --quiet leaves the start marker in paddock_log_records, so the quiet test can fail."""


def test_exit_code_is_the_clients_when_there_is_a_hint() -> None:
    """A hint never changes paddock's exit code: docker's 3 stays 3."""


def test_run_args_are_placed_before_extra_args() -> None:
    """get_run_args' result follows the command and server arguments and precedes extra_args and the user's arguments."""


def test_printed_command_is_the_one_executed() -> None:
    """With a stub whose get_run_args returns a fresh value per call, it runs once, and the printed command (continuations stripped, shlex.split) equals subprocess.run's argv."""
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest test/test_run_output.py test/test_cli.py test/test_main.py -v`
Expected: the tests expecting markers, a hint or arguments FAIL; the tests for absence (quiet, dry run, replacement command) may already pass, and existing tests pass.

- [ ] **Step 3: Write the ADR**

Use `phx:writing-adrs` to record that each client names its own run and resume arguments through the two `BaseAgent` hooks, and paddock prints the hint, rather than paddock knowing any agent's session store; and that Claude Code gets a generated `--session-id` on every run that doesn't choose a session. Scope it to `src/paddock/agents/` and `src/paddock/__main__.py`. Regenerate and check the index with the `phx-adr index` and `phx-adr check` commands from `AGENTS.md`. Stage only the ADR and `docs/adr/INDEX.md`, run `git status`, then commit with the `creative-commits` skill and `uv run git commit`, before the code, as the repo's ADR rule requires.

- [ ] **Step 4: Add the hooks, `FinishedRun` and `paddock_args`**

Hook docstrings say when each hook runs, as `prepare_run`'s does.

- [ ] **Step 5: Place `get_run_args()` in `DockerCommandBuilder`**

In `src/paddock/docker/builder.py`, the agent's part of the command becomes `[*self._agent_command(), *self._agent.get_run_args(agent_args), *agent_args]`, in the last group. A replacement command never reaches this branch, so the hook isn't called.

- [ ] **Step 6: Wire `RunOutput` into `run()`**

Inside the `with ProjectDirManager(...)` block: flush stdout, so the printed commands come before the marker when stdout is piped, then call `started`, record `started_at`, run, call `exited`, then call `get_resume_args` when the run had no replacement command. Keep the exit code and the resume arguments. After the block exits, so that any `.paddock` warning comes first, call `resume_hint` when the hook returned a list, then `sys.exit` with the client's code. Call `get_resume_args` inside `try`/`except Exception` that logs a warning and treats the result as `None`: clients come from entry points, and a third party's hook must not change the exit code.

- [ ] **Step 7: Run the tests and checks**

Run: `uv run pytest && uv run mypy src test && uv run ruff check && uv run black --check .`
Expected: all pass.

- [ ] **Step 8: Commit**

Run `git status` to catch any related unstaged or untracked files, then use the `creative-commits` skill and `uv run git commit`.

### Task 4: Claude Code's session ID and hint

**Files:**
- Modify: `src/paddock/agents/claude.py`
- Test: `test/agents/test_claude.py`, `test/test_main.py`

**Interfaces:**
- Consumes: `get_run_args`, `get_resume_args` and `FinishedRun` from Task 3.

- [ ] **Step 1: Write the failing tests**

```python
def test_run_args_pass_a_fresh_session_id() -> None:
    """get_run_args returns ["--session-id", <uuid4 string>]."""


@pytest.mark.parametrize(
    "user_args",
    [["--resume", "x"], ["--resume=x"], ["-r", "x"], ["--continue"], ["-c"], ["--session-id", "x"], ["--session-id=x"], ["--from-pr", "1"], ["--teleport", "x"]],
)
def test_run_args_add_nothing_when_the_user_chose_a_session(user_args: list[str]) -> None:
    """A session flag in either form means get_run_args returns []."""


def test_resume_args_name_the_session_once_its_transcript_exists(tmp_path: Path) -> None:
    """With ~/.claude/projects/<any dir>/<uuid>.jsonl present under the isolated $HOME, get_resume_args returns ["--resume", uuid]."""


def test_resume_args_are_none_without_a_transcript(tmp_path: Path) -> None:
    """After get_run_args([]), with no transcript saved (a run quit before the first message), get_resume_args returns None."""


def test_resume_args_are_none_when_the_user_chose_a_session() -> None:
    """After get_run_args(["--resume", "x"]), with a transcript for another UUID present, get_resume_args returns None."""
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest test/agents/test_claude.py -v`
Expected: the tests expecting arguments or a hint FAIL; the `None` and `[]` cases may already pass against the defaults.

- [ ] **Step 3: Implement both hooks in `ClaudeAgent`**

Declare `_session_id: str | None = None` on the class. Generate the ID with `uuid.uuid4()` in `get_run_args` and store it there. Match a user token against the session flags by its part before any `=`. Find the transcript with `Path.home() / ".claude" / "projects"` and a one-level glob for `f"*/{session_id}.jsonl"`, not by deriving Claude Code's directory name for the workdir. Keep the session flags in a module-level `frozenset`, with a comment naming where the list came from.

- [ ] **Step 4: Update the Claude Code tests in `test/test_main.py`**

Every test that runs the `claude` client without a session flag in its arguments, and asserts on the command's tail, now sees `--session-id <uuid>` after `claude`. These include `test_container_command`, `test_unknown_agent_settings_warn_and_run`, `test_no_agents_table_leaves_the_command_alone`, the `client = "claude", server = false` test and `test_dry_run_applies_extra_args_from_config`; run `uv run pytest test/test_main.py` to find any other. Patch `uuid.uuid4` in `paddock.agents.claude` to a fixed value in those tests, and put the flag in their expected commands.

- [ ] **Step 5: Run the tests and checks**

Run: `uv run pytest && uv run mypy src test && uv run ruff check && uv run black --check .`
Expected: all pass.

- [ ] **Step 6: Hand the real-Claude check to the user**

Add to `docs/superpowers/plans/repro/README.md` a section for the user to run locally with `images/claude.Dockerfile` built with `AGENT=claude`:
- `paddock` then `/exit` before any message: no hint.
- `paddock`, one message, then `/exit`: the hint names the session, and running it resumes the conversation.
- `paddock -- --version` and `paddock -- mcp list`: each runs, with no hint, and Claude Code doesn't reject `--session-id` before the subcommand.
- The transcript case on a Linux host as well as macOS: a transcript directory that root creates with mode 0700 is unreadable to the host user, which would hide every hint there.

If the subcommand case fails, stop and tell the user: `get_run_args` then needs to skip known subcommands too.

- [ ] **Step 7: Commit**

Run `git status` to catch any related unstaged or untracked files, then use the `creative-commits` skill and `uv run git commit`.

### Task 5: OpenCode's hint

**Awaiting the maintainer's review of this design; don't start until they approve it.** It follows Claude Code's: paddock chooses the session ID. `2026-12-18-repro-notes.md` holds the evidence.

**Files:**
- Modify: `src/paddock/agents/opencode.py`, `docs/adr/029-let-each-client-name-its-own-run-and-resume-arguments.md`
- Test: `test/agents/test_opencode.py`, `test/test_main.py`

**Interfaces:**
- Consumes: `get_run_args`, `get_resume_args` and `FinishedRun` from Task 3; `LoopbackClient` from `src/paddock/agents/http.py`.
- Produces: `@staticmethod OpenCodeServer.auth_headers(secret: str) -> dict[str, str]`, used by `is_ready` and by the hook.

- [ ] **Step 1: Write the failing tests**

Stub `LoopbackClient.request` for the `get_resume_args` tests.

```python
@pytest.mark.parametrize(
    "user_args",
    [[], ["--auto"], ["-p", "models"], ["--prompt", "say hi"], ["--prompt=say hi"]],
)
def test_run_args_pass_a_fresh_session_id(user_args: list[str]) -> None:
    """Interface flags alone give ["-s", "ses_" + 32 hex digits]; a prompt's value is never read as a subcommand."""


@pytest.mark.parametrize(
    "user_args",
    [["-s", "x"], ["--session=x"], ["-c"], ["--continue"], ["models"], ["run", "hi"], ["--auto", "models"], ["some/dir"], ["--version"], ["--unknown"], ["-p"], ["-p", "-c"]],
)
def test_run_args_add_nothing_for_any_other_argument(user_args: list[str]) -> None:
    """A session flag, a subcommand, a directory or an unknown flag gives [], since -s ahead of a subcommand fails."""


def test_resume_args_name_the_session_once_the_server_has_it() -> None:
    """A 200 from /api/session/<id> gives ["-s", id]."""


def test_resume_args_are_none_when_no_message_was_sent() -> None:
    """A 404 gives None: OpenCode creates the session at the first message."""


def test_resume_args_are_none_when_paddock_chose_no_session() -> None:
    """After get_run_args(["-c"]), get_resume_args returns None and sends no request."""


def test_resume_args_are_none_when_the_server_cannot_be_reached() -> None:
    """A PaddockEnvironmentError gives None, not an exception."""


def test_resume_args_are_none_for_an_unexpected_body() -> None:
    """A 200 that isn't JSON naming this session gives None: OpenCode answers unknown paths with 200 and HTML."""


def test_resume_args_are_none_without_a_connection() -> None:
    """An unpaired run has no server to ask."""
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest test/agents/test_opencode.py -v`
Expected: the tests expecting arguments FAIL; the `None` and `[]` cases may already pass against the defaults.

- [ ] **Step 3: Implement both hooks in `OpenCodeAgent`**

In `get_run_args`, store `f"ses_{uuid.uuid4().hex}"` on `self` and return it after `-s`, only when every token is `--auto`, `--prompt=<value>`, or `-p` or `--prompt` followed by a value that doesn't start with `-` (how OpenCode reads one that does is unchecked). Otherwise clear the stored ID and return `[]`. This is an allowlist, not Claude Code's skip list, so that a subcommand a later OpenCode adds loses the hint instead of failing the run; say so in a comment.

In `get_resume_args`, request `GET /api/session/<id>` through `connection.host_url`, with `OpenCodeServer.auth_headers` and a `LoopbackClient` built with `OpenCodeServer.READY_TIMEOUT`. Return the arguments only for a 200 whose JSON body has `data.id` equal to the stored ID.

- [ ] **Step 4: Update `test/test_main.py` and ADR 029**

Run `uv run pytest test/test_main.py`. In each OpenCode test that now sees `-s <id>`, patch `uuid.uuid4` as the Claude Code tests' `fixed_session_id` fixture does. A real-run OpenCode test also needs `LoopbackClient.request` stubbed, since the hook calls the server after the client exits. In ADR 029, name OpenCode's generated ID and its allowlist in the summary, the Decision and the Consequence about each run's printed command, correct the Context's account of OpenCode, and add to `revisit-when` OpenCode accepting `-s` ahead of a subcommand. Then run `phx-adr index` and `phx-adr check`. The ADR owes the surrogate review; the controller runs it.

- [ ] **Step 5: Run the tests and checks**

Run: `uv run pytest && uv run mypy src test && uv run ruff check && uv run black --check .`
Expected: all pass.

- [ ] **Step 6: Hand the end-to-end check to the user**

Add to `docs/superpowers/plans/repro/README.md` a section for the user, against the bundled image rebuilt at its current pin, after `docker rm -f paddock-server-opencode`:
- `paddock --agent=opencode`, one message, then quit: the last two lines are the hint, its ID matches the banner's `Continue` line, and running it resumes the session. The resumed run prints no hint, since its `-s` is the user's own.
- The same, quitting before a message: no hint.
- `paddock --agent=opencode -- models`: it runs, with no hint.

- [ ] **Step 7: Commit**

Run `git status` to catch any related unstaged or untracked files, then use the `creative-commits` skill and `uv run git commit`.

### Task 6: User docs

Start this task once Tasks 2 and 5 are decided, and done if kept. If Task 5 is dropped, say on OpenCode's page that it gets no hint, and leave out what follows about its `-s`.

**Files:**
- Modify: `README.rst`, `docs/usage/configuration.rst`, `docs/usage/docker-images.rst`, `docs/usage/agents/opencode.rst`, `docs/usage/agents/claude.rst`

- [ ] **Step 1: Document the markers and the hint**

Say what the markers look like and that `--quiet` silences them, where `docs/usage/configuration.rst` describes `--quiet` and `--dry-run`. On each agent's page, say when the hint appears and when it doesn't, including a run that quits before its first message, and an OpenCode run whose arguments, `extra_args` included, hold anything but `--auto`, `-p` or `--prompt`. Say that a run resuming a session the user named prints none. Say that paddock passes Claude Code a fresh `--session-id`, and OpenCode a fresh `-s`, on such runs, dry runs included. Add the new flags to the example commands on `docs/usage/agents/opencode.rst` and `docs/usage/agents/claude.rst`. If Task 2 changed the printed command's layout, update the examples in `docs/usage/docker-images.rst` and `docs/usage/agents/opencode.rst`, and any README text that shows it. Update `docs/usage/docker-images.rst`'s sentence that nothing appears after the `docker run` command until you press ⌃C: the start marker now appears.

- [ ] **Step 2: Build the docs**

Run: `uv run make -C docs clean && uv run make -C docs html SPHINXOPTS=-W`
Expected: build succeeds with no warnings.

- [ ] **Step 3: Commit**

Run `git status` to catch any related unstaged or untracked files, then use the `creative-commits` skill and `uv run git commit`.

### Task 7: Agent guidance, upstream report and clean-up

Start this task only once the user has reported the results of the README's checks, Task 5's included if it was kept, and of the terminal test in the notes file, or has said to go ahead without them.

**Files:**
- Modify: `.agents/skills/e2e-testing/SKILL.md`
- Delete: `docs/superpowers/plans/2026-12-18-run-markers-and-resume-hints.md`, `docs/superpowers/plans/2026-12-18-repro-notes.md`, `docs/superpowers/plans/repro/`

- [ ] **Step 1: Teach the e2e skill the markers**

In its "Asserting" section, add: the agent's output in a real run lies between the `▶️ paddock: <agent> started` and `⏹️ paddock: <agent> exited with code <n>` lines, so assert on what lies between them, and read the client's exit code from the end marker. Run the surrogate review this edit owes (a skill: rule 4 of the global CLAUDE.md) before committing.

- [ ] **Step 2: Hand over the upstream report and the caveats**

If the terminal test confirmed the hypothesis, put the notes file's OpenCode report in the PR description under "Upstream report for OpenCode", for the user to file. If the test hasn't run, include it too, with the notes file's test command and how to read each result, and say to file the report only if it confirms the cause. If it disproved the hypothesis, say so and leave the report out. Put any #124 comment drafted in the notes file in the PR description too, for the user to post. Don't post to GitHub beyond the PR.

- [ ] **Step 3: Delete the plan and the scratch files**

Run: `git rm -r docs/superpowers/plans/2026-12-18-run-markers-and-resume-hints.md docs/superpowers/plans/2026-12-18-repro-notes.md docs/superpowers/plans/repro`

- [ ] **Step 4: Commit and push**

Run `git status` to catch any related unstaged or untracked files, then use the `creative-commits` skill, `uv run git commit` and `git push`. Then open the PR into `develop`, linking #124 without closing it: the garbled banner isn't fixed, and Omnigent's hint lands with #125 part 1. If a PR for the branch is already open, update its description and mark it ready instead.

## Intentional Decisions

*(Populated during review — reviewers must not re-raise these)*

- The `e2e-testing` skill changes in Task 7, not as pre-work: before Task 3 the markers don't exist, and an executor following the skill earlier would look for lines paddock doesn't print.
- No separate worktree: the session may push only `claude/zen-wozniak-ua8hzc`.
- The design doc in `docs/superpowers/specs/` stays: it covers later branches too.
- A Claude Code dry run prints a fresh `--session-id`, and an OpenCode one a fresh `-s`, so its output differs on every run. A dry run shows what a real run would execute, and a real run needs the flag. Running the printed command twice reuses one ID; the docs say so (Task 6).
- If Task 2 is kept, the builders return grouped arguments rather than `RunOutput` guessing which docker options take a value.
- `FinishedRun.agent_args` has no consumer in this plan; it is there for Omnigent's hook in the #125 part 1 plan, which needs to know whether the user resumed a conversation.
- The ADR is written in Task 3, not as pre-work: what it records depends on Task 1's findings, which only the user can supply.

## Self-review checklist

- [ ] Every spec requirement in scope has a task.
- [ ] Every step lets the implementer write one reasonable thing.
- [ ] Names match across tasks: `RunOutput`, `FinishedRun`, `get_run_args`, `get_resume_args`, `paddock_args`, `build_groups`, `ContainerSpec.run_argv_groups`, `auth_headers`, `paddock_log_records`.
- [ ] Each Review Focus line has its test in the owning task.
- [ ] The plan header includes a `**Worktree:**` field naming the existing worktree and branch.
- [ ] The final task deletes the plan file.
- [ ] Every commit step reminds the agent to run `git status` first.
- [ ] The plan includes an Intentional Decisions section.
