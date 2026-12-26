# Omnigent shared config and resume hint Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every Omnigent client shares one setup config, keeps its own Omnigent host, has `omni` on its `PATH`, and ends with a paddock resume hint (#125 part 1, and the Omnigent half of #124).

**Architecture:** `prepare_run` mounts one shared host directory as `OMNIGENT_CONFIG_HOME` beside the run directory, and gives the run a host identity kept in a file beside that run directory. `get_server_env` passes the identity as `OMNIGENT_HOST_ID` and `OMNIGENT_HOST_NAME`, which Omnigent reads before `config.yaml` and never writes back. `get_resume_args` finds the run's conversation on the server by that host ID and the run's start time. No agent-facing documentation was committed as pre-work: ADR 030 is Task 2's first step, because it records the decision Task 2 builds.

**Tech Stack:** Python 3.12+, pytest, Docker, Omnigent 0.26.0 (the pin in `images/omnigent-claude.Dockerfile`).

**Spec:** `docs/superpowers/specs/2026-12-17-agent-run-usability-design.md`, sections "#125 part 1" and "#124: output markers and a resume hint". ADR 029 holds the hint's rules.

**Worktree:** `/home/user/paddock` (branch: `claude/zen-wozniak-ua8hzc`, restarted from `develop` at `7f42295`). A cloud session's one checkout; no separate worktree.

## Global Constraints

- Omnigent facts below were probed on 2026-12-26 against omnigent 0.26.0 with `docs/superpowers/plans/omnigent-probe/`. Re-run the probe, not memory, if the pin has moved.
- Set `OMNIGENT_HOST_ID` and `OMNIGENT_HOST_NAME` together or not at all: Omnigent refuses to start with one alone.
- A host ID is 32 lower-case hex characters (`uuid.uuid4().hex`).
- Add no dependency. paddock has no YAML parser, so `config.yaml` is read with a regular expression.
- Implementation code is classes (`.agents/rules/project.md`); tests are flat functions with one-line docstrings.
- Never send a message to a Claude Code started here, and never run a signed-in `claude` with a prompt: either calls a model.
- This container cannot build paddock's images. Image and container behaviour is checked by CI's `image` job and by the user's local checks (Task 5).
- Commit with `uv run git commit` in the `phx:creative-commits` style, and push after each commit.

## Review Focus

1. Only one identity variable set: the client must get both or neither, on a dry run too. Test in Task 2.
2. A run directory from before this change holds `config.yaml` with a `host_id`: the run must keep that ID, quoted or dashed, and an unreadable file must give a new ID, never an error. Test in Task 2.
3. The identity file is corrupt or half-written: the run rebuilds it and starts. Test in Task 2.
4. The server lists another run's conversation, an older one on this host, or two new ones on this host: no hint. Test in Task 3.
5. The server is gone, refuses the login or answers the wrong shape when the client exits: no hint, and paddock's exit code is the client's. Test in Task 3.

## File Map

- `images/omnigent-claude.Dockerfile`, `.github/scripts/smoke-test.sh`: the `omni` link and its check.
- `src/paddock/agents/omnigent/rundirs.py`: `HostIdentity`, `RunDirectories.identity`.
- `src/paddock/agents/omnigent/api.py`: session routes.
- `src/paddock/agents/omnigent/account.py`: a login that never repairs the account.
- `src/paddock/agents/omnigent/__init__.py`: mounts, environment, resume hook.
- `src/paddock/__main__.py`: the dry-run notice.
- `test/agents/omnigent_fake.py`, `test/agents/test_omnigent*.py`, `test/test_main.py`.
- `docs/adr/`, `docs/usage/agents/omnigent.rst`, `docs/usage/configuration.rst`, `README.rst`, the spec.

---

### Task 1: `omni` on the `PATH`

**Files:**
- Modify: `images/omnigent-claude.Dockerfile`, `.github/scripts/smoke-test.sh`

- [ ] **Step 1: Add the check.** In the `omnigent-claude` case of `.github/scripts/smoke-test.sh`, after the `omnigent --version` check, add the same check for `omni`: `check_output "omnigent ${omnigent_version}" env OMNIGENT_NO_UPDATE_CHECK=1 timeout 60 omni --version`. Both names run `omnigent.cli:main`, so `omni --version` prints `omnigent <version>`. Add `omni` to the `none` case's loop over commands that must be absent.
- [ ] **Step 2: Add the link.** In the `RUN` that installs Omnigent, add `&& ln -s /opt/omnigent/bin/omni /usr/local/bin/omni` after the `omnigent` link.
- [ ] **Step 3: Verify.** Run `shellcheck .github/scripts/smoke-test.sh && bash -n .github/scripts/smoke-test.sh`. Expected: exit 0. The image itself is built and smoke-tested by CI's `image` job once the branch has a pull request.
- [ ] **Step 4: Commit.** Run `git status` to catch any related unstaged or untracked files, then use the `creative-commits` skill. `docs/superpowers/plans/` must be on the branch by now: commit it here if it is still untracked.

### Task 2: A shared config and a host identity for each run directory

**Files:**
- Create: `docs/adr/030-….md` (through `phx:writing-adrs`)
- Modify: `src/paddock/agents/omnigent/rundirs.py`, `src/paddock/agents/omnigent/__init__.py`, `src/paddock/__main__.py`
- Test: `test/agents/test_omnigent_rundirs.py`, `test/agents/test_omnigent.py`, `test/test_main.py`

**Interfaces:**
- Produces, in `rundirs.py`:
  - `@dataclass(frozen=True) class HostIdentity` with `host_id: str` and `name: str`.
  - `RunDirectories.identity(run_dir: Path) -> HostIdentity`, a static method.
  - `RunDirectories.shared_config() -> Path`.
- Produces, in `omnigent/__init__.py`:
  - `OMNIGENT_CONFIG_HOME = "/root/.omnigent-config"`, the shared directory's container path.
  - `OmnigentClaudeAgent._identity: HostIdentity | None`, set by `prepare_run`, read by `get_server_env` and by Task 3.

- [ ] **Step 1: Write ADR 030 with `phx:writing-adrs`.** It amends ADR 027 and does not supersede it. The decision:
  - Every Omnigent client mounts one host directory, `<state dir>/config`, at `OMNIGENT_CONFIG_HOME`. It holds what `omnigent setup` writes: `config.yaml`, `secrets.json` and a few smaller files. Each run still mounts its own run directory at `/root/.omnigent`, with its token, as ADR 027 requires.
  - paddock sets `OMNIGENT_HOST_ID` and `OMNIGENT_HOST_NAME` on every client, from a file beside the run directory. Without them every client would read one `host_id` from the shared `config.yaml` and register as one host.
  - A run directory that already holds `config.yaml` with a `host_id` keeps that ID, because the server cannot delete a host (ADR 027). Nothing else is taken from the old file.
  - `OMNIGENT_DISABLE_KEYRING=1` on every client, so secrets always go to the shared `secrets.json`. The spec gives the reasons against a keyring backend.
  - A conversation may be resumed from any run directory, so `prepare_run` does not see the agent arguments. This settles the gap ADR 029 left open. Evidence to record, with its limit: in the probe, a client with host B's identity attached to a conversation host A had created, and the server still listed the conversation under host A. That conversation held no messages; Task 5's local check covers one that does.
  - Options to weigh: sharing the whole `~/.omnigent` (ADR 027 rejected it); copying `config.yaml` into each run directory (setup in one run would not reach the others); a shared config without the identity variables (every client one host); passing the agent arguments to `prepare_run` to pick the original run directory (not needed, by the evidence above).
  - Omnigent's resume hint, which ADR 029 leaves to this branch: Task 3's rules, in particular that a new conversation is found by the run's host ID and a creation time not before the run's start, that one `/clear` replaced is left out, and that anything but exactly one match prints no hint. The spec's earlier wording, "the latest one updated after the client started", is replaced by this.
  - Known limits: every client can read and write the shared `secrets.json`; Omnigent rewrites `config.yaml` through a fixed temporary name, and writes it while a client runs as well as during setup, so two clients writing at once can lose a change; the creation time is the server's clock and the start time the host's, so a Docker Desktop VM whose clock has drifted can cost a hint.
  Scope: `src/paddock/agents/omnigent/`. Run the skill's own review and cutting passes, then `phx-adr index` and `phx-adr check` as the skill directs.

- [ ] **Step 2: Write the failing identity tests** in `test/agents/test_omnigent_rundirs.py`:
  - `test_identity_is_created_once_and_read_back`: two calls on `runs/1` return the same `HostIdentity`; `host_id` matches `[0-9a-f]{32}`; `name == "paddock-1"`; the file `runs/1.host.json` exists with mode `0o600` and is not inside `runs/1`.
  - `test_identity_differs_between_run_directories`: `runs/1` and `runs/2` get different `host_id`s.
  - `test_identity_keeps_the_host_id_of_an_existing_config`, parametrised over a plain, a quoted, a dashed and a `host_`-prefixed UUID in `runs/1/config.yaml` (`host:\n  host_id: <value>\n  name: old\n`): `host_id` is the UUID as 32 lower-case hex characters, and `name == "paddock-1"`.
  - `test_identity_ignores_a_config_it_cannot_read`, parametrised over an empty file, `host: {}`, a `host_id` that is not a UUID, a top-level `host_id:` outside the `host:` block, invalid UTF-8 bytes, and `config.yaml` as a directory (a read failure that also fails under root): a new ID, no error.
  - `test_identity_rebuilds_a_corrupt_file`, parametrised over `"{"`, `"[]"` and `{"host_id": "zz", "name": "x"}`: a valid identity, and the file now holds it.
  - `test_identity_file_wins_over_the_config`: with both present, the file's ID is returned.
  - `test_identity_name_follows_the_directory_not_the_file`: a file holding a valid ID and `"name": "other"` gives `name == "paddock-1"` and the same ID.
- [ ] **Step 3: Run them.** `uv run pytest test/agents/test_omnigent_rundirs.py -q`. Expected: the new tests fail with `AttributeError`, or the module fails to import `HostIdentity`.
- [ ] **Step 4: Implement `HostIdentity` and `RunDirectories.identity`.** The file is `run_dir.with_name(f"{run_dir.name}.host.json")`, written with `HostState.write_private` as `{"host_id": …, "name": …}`: beside the directory, like the lock, so a client cannot change it. The name is always `f"paddock-{run_dir.name}"`: a `name` read from the file is ignored, and the file is rewritten when its name differs. A host ID is kept from the file or the old config when, after dropping dashes and one leading `host_`, which Omnigent's own reader also accepts, it is 32 hex characters; it is stored and returned in that bare lower-case form. Read the old `config.yaml` with a regular expression that finds `host_id` only inside the `host:` block; document in the method why there is no YAML parser. A `config.yaml` that cannot be read at all (`OSError`, as for a root-owned `0600` file under rootful Docker, or `UnicodeDecodeError`) gives a new ID like one that does not parse.
- [ ] **Step 5: Write the failing client tests** in `test/agents/test_omnigent.py`, using the existing fake server and `is_mounted` stub. Existing tests assert the old shape and need updating with them: `test_client_env_points_claude_at_the_volume_and_stops_update_checks` (the exact environment), `test_prepare_run_mounts_a_run_directory_holding_the_token` (the exact mounts), and every test that unpacks `prepare_run`'s result as one mount (`rg -n '\) = .*prepare_run' test/agents/test_omnigent.py` finds them). The password test must scan the shared config directory too. The mounted-check is never asked about the shared directory: `test_the_mounted_check_is_asked_about_the_path_that_is_mounted` and `test_the_default_mounted_check_asks_docker` keep their assertions on what was asked.
  - `test_prepare_run_names_the_identity_file_beside_a_symlinked_run_directory`: with `runs/1` a symbolic link, the identity file is `runs/1.host.json` and the name `paddock-1`.
  - `test_prepare_run_mounts_the_shared_config`: the returned mounts hold `<state>/config` at `/root/.omnigent-config`, `rw`, after the run directory; the directory exists with mode `0o700`.
  - `test_two_prepared_clients_share_the_config_and_differ_in_identity`: two agents prepared against one state directory, the first still holding its lock: same config mount, different run directories, different `OMNIGENT_HOST_ID`.
  - `test_server_env_names_both_identity_variables_after_prepare`: `OMNIGENT_HOST_ID` and `OMNIGENT_HOST_NAME` are both present and equal the run directory's identity.
  - `test_server_env_names_no_identity_before_prepare`: neither variable is present; `OMNIGENT_CONFIG_HOME == "/root/.omnigent-config"` and `OMNIGENT_DISABLE_KEYRING == "1"` are.
- [ ] **Step 6: Implement.** Add `RunDirectories.shared_config() -> Path`, which creates `<state dir>/config` with mode `0o700` and returns it, so the shared directory is kept beside the run directories as the spec asks. `_prepare` takes the run directory, stores `self._identity = RunDirectories.identity(directory)` and returns both mounts. Pass `identity` the path `take()` returned, before `.resolve()`: where `runs/1` is a symbolic link, the file is still `runs/1.host.json` and the host `paddock-1`. The mounts keep using the resolved paths, the shared directory's included. `get_server_env` adds `OMNIGENT_CONFIG_HOME` and `OMNIGENT_DISABLE_KEYRING` always, and the two identity variables only when `self._identity` is set. Update the class and method docstrings, which say the run directory holds "the token file and nothing else of paddock's".
- [ ] **Step 7: Update the dry-run notice** in `src/paddock/__main__.py` to `"Dry run: skipped the client's run preparation; its mounts and per-run environment are not shown"`, and the test in `test/test_main.py` that asserts the old text.
- [ ] **Step 8: Verify.** `uv run pytest -q && uv run mypy src test && uv run ruff check && uv run black --check .`. Expected: all pass, and `uv run pytest --collect-only -q` counts more than 920 tests.
- [ ] **Step 9: Commit.** Run `git status` to catch any related unstaged or untracked files, then use the `creative-commits` skill.

### Task 3: Omnigent's resume hint

**Files:**
- Modify: `src/paddock/agents/omnigent/api.py`, `src/paddock/agents/omnigent/account.py`, `src/paddock/agents/omnigent/__init__.py`, `test/agents/omnigent_fake.py`
- Test: `test/agents/test_omnigent_api.py`, `test/agents/test_omnigent_account.py`, `test/agents/test_omnigent.py`

**Interfaces:**
- Consumes: `OmnigentClaudeAgent._identity` (Task 2); `FinishedRun` and `BaseAgent.get_resume_args` (ADR 029).
- Produces, in `api.py`:
  - `@dataclass(frozen=True) class Session` with `id: str`, `host_id: str | None`, `created_at: int` and `cleared: bool`, true when the row's `labels` hold an `omnigent.claude_native.bridge_id` ending in `-cleared`. A row without `labels` is not cleared.
  - `OmnigentApi.list_sessions(token: str) -> list[Session]`: `GET /v1/sessions?limit=1000&order=desc&sort_by=created_at`.
  - `OmnigentApi.get_session(token: str, session_id: str) -> Session | None`: `GET /v1/sessions/<id>?include_items=false&include_liveness=false&include_live_status=false&include_usage=false`, with the ID quoted by `urllib.parse.quote(session_id, safe="")` as `reset_password` quotes its path segment; `None` on 404. Without `include_items=false` the server sends the whole transcript.
- Produces, in `account.py`:
  - `OmnigentAccount.login_with_stored_password() -> Login | None`: the existing private `_login_with_stored_password` made public, its one caller updated. It logs in with the password in `account.json` only, never through the admin, and returns `None` when the server refuses it or no password is stored. Add a keyword `issue_refresh: bool = True`; `get_resume_args` passes `False`, since its token is used once.

Probed reply shapes, omnigent 0.26.0: the list is `{"object": "list", "data": [{"id": "6a2a…27", "host_id": "28ca…ec", "created_at": 1798320629, …}], "has_more": false}`; IDs are 32 hex characters with no prefix; an unknown ID answers 404. A conversation exists from the moment the client starts, before any message, and Omnigent prints its own `Resume with: omnigent claude --server <url> --resume <id>` line on exit.

The rules, which Step 5 implements:

- Read only the arguments before the first bare `--`: Omnigent hands the rest to Claude Code and strips a `--resume` there.
- A resume flag is `--resume`, `-r` or `--session`. Its value is the text after `=` in `--resume=<value>` and `--session=<value>`, or else the next argument when that does not start with `-`. The `=` form never takes the next argument. An empty value is no value. An argument that starts `-r` and is longer (`-r<id>` or `-r=<id>`, which click reads as attached text) is a resume flag without a value.
- No resume flag: list the sessions and keep those with `host_id == self._identity.host_id` and `created_at >= int(run.started_at)`, less any that `/clear` replaced. Exactly one gives `["--resume", <id>]`; none or several give `None`.
- `/clear` inside Claude Code starts a new conversation on the same host and marks the old one: its `labels["omnigent.claude_native.bridge_id"]` ends in `-cleared` (probed on 0.26.0; Omnigent's own resume line then names the new one). A session so marked is one `/clear` replaced. If Omnigent renames the label, two sessions match and the hint is lost, never wrong.
- Exactly one resume flag, with a value: `get_session` on it. A session gives `["--resume", <the session's id>]`, so a resumed run prints the hint again; 404 gives `None`.
- A resume flag without a value (Omnigent's picker), or more than one resume flag: `None`.
- `self._identity is None`, no connection, a refused login, or any `PaddockEnvironmentError` or `OSError`: `None`.
- Build the `OmnigentAccount` again from `run.connection` and the state directory, as `_prepare` does; the agent stores nothing between the hooks but `_identity`.
- The token is a fresh login, since the run's own token may have expired, through `OmnigentAccount.login_with_stored_password()`. Never `OmnigentAccount.login()`: on a refusal that goes through the admin and resets the shared account's password, which signs out every running client, and a hint is not worth that.

- [ ] **Step 1: Give the fake its session routes.** `OmnigentFake` gains `sessions: list[dict[str, Any]]` and answers `GET /v1/sessions` (the probed list shape, newest first) and `GET /v1/sessions/<id>` (the row, or 404), each 401 without a valid token. It strips the query string before any lookup, so `failures`, `replies`, `paths()` and each recorded request's `path` all use the bare path, and records the query under a key of its own, `query`. Extend its module docstring to name the 0.26.0 routes.
- [ ] **Step 2: Write the failing API tests** in `test/agents/test_omnigent_api.py`: `test_list_sessions_returns_each_row`, `test_list_sessions_asks_for_the_newest_thousand` (the recorded query is `limit=1000&order=desc&sort_by=created_at`), `test_get_session_asks_for_no_transcript_and_quotes_the_id` (an ID of `a/b` reaches the fake as one quoted segment, with `include_items=false`), `test_list_sessions_accepts_a_row_without_a_host` (`host_id` null), `test_list_sessions_marks_a_cleared_row`, `test_list_sessions_refuses_a_reply_of_the_wrong_shape`, `test_get_session_returns_the_row`, `test_get_session_returns_none_for_an_unknown_id`. Follow the existing tests' pattern for wrong shapes and statuses.
- [ ] **Step 3: Write the failing account tests** in `test/agents/test_omnigent_account.py`: `test_login_with_stored_password_returns_a_login`, `test_login_with_stored_password_returns_none_without_a_password_file`, and `test_login_with_stored_password_never_repairs_a_refused_login` (a password changed on the fake gives `None`, with `resets == []` and `invites_minted` unchanged). And `test_login_with_stored_password_can_skip_the_refresh_grant`: `issue_refresh=False` gives `refresh_token is None` and leaves the fake's `refresh_grants` unchanged.
- [ ] **Step 4: Write the failing hook tests** in `test/agents/test_omnigent.py`, each preparing the agent against the fake and passing a `FinishedRun`:
  - `test_resume_args_name_the_run_s_new_session`: one row with this host and `created_at == int(started_at)` gives `["--resume", id]`.
  - `test_resume_args_ignore_other_hosts_and_older_sessions`: rows from another host, with no host, and from this host before `started_at`, give `None`.
  - `test_resume_args_name_nothing_when_two_sessions_match`.
  - `test_resume_args_name_the_session_that_replaced_a_cleared_one`: two new rows on this host, the older with a `bridge_id` label ending `-cleared`, give the newer one.
  - `test_resume_args_repeat_a_session_the_user_named`, parametrised over `["--resume", id]`, `["--resume=" + id]`, `["-r", id]` and `["--session", id]`.
  - `test_resume_args_name_nothing_for_an_unknown_named_session`.
  - `test_resume_args_name_nothing_for_the_picker_or_two_flags`, parametrised over `["--resume"]`, `["-r", "--verbose"]`, `["-r" + a]`, `["-r=" + a]`, `["--resume="]`, `["--resume=", a]`, `["--resume", ""]`, `["--resume", a, "-r", b]` and `["--session", a, "--resume", b]`. For the valueless cases, assert too that the fake received no `GET /v1/sessions/…` request for one session.
  - `test_resume_args_ignore_flags_after_a_bare_double_dash`: `["--", "--resume", other]` with one matching new session gives that new session.
  - `test_resume_args_name_nothing_without_a_prepared_run`.
  - `test_resume_args_name_nothing_when_the_server_is_gone`: the fake is shut down before the call.
  - `test_resume_args_name_nothing_when_the_reply_is_the_wrong_shape`.
  - `test_resume_args_name_nothing_when_the_login_is_refused`: the account's password is changed on the fake after `prepare_run`. The result is `None`, and the fake records no password reset, no new invite and no admin login after `prepare_run` returned.
- [ ] **Step 5: Implement** `Session`, the two API methods, `login_with_stored_password` and `OmnigentClaudeAgent.get_resume_args`, extracting the argument reading into a small class or private methods, not one long method.
- [ ] **Step 6: Verify.** `uv run pytest -q && uv run mypy src test && uv run ruff check && uv run black --check .`. Expected: all pass.
- [ ] **Step 7: Probe the real server.** Run `docs/superpowers/plans/omnigent-probe/README.md`'s commands up to and including its `curl … /v1/sessions?limit=5` line, call the new `OmnigentApi.list_sessions` and `get_session` against `http://127.0.0.1:18000` with the token in `$PROBE/token`, then run the README's last two lines to stop the probe. Set `PROBE` to a directory under the session's scratchpad, not `/tmp`, and export it again in each shell call, since shell state does not carry over. Expected: the running client's session comes back with its host ID, and an unknown ID gives `None`. If the probe cannot run, for example with no Claude Code binary to be had, say so in the report; do not skip silently.
- [ ] **Step 8: Commit.** Run `git status` to catch any related unstaged or untracked files, then use the `creative-commits` skill.

### Task 4: User docs and the spec

**Files:**
- Modify: `docs/usage/agents/omnigent.rst`, `docs/usage/configuration.rst`, `README.rst`, `docs/superpowers/specs/2026-12-17-agent-run-usability-design.md`

Write to `phx:technical-writing`. Search the repository for an anchor before renaming a heading.

- [ ] **Step 1: `docs/usage/agents/omnigent.rst`.**
  - "Setting up": add `paddock omnigent setup` (and `paddock omni setup`), a replacement command that runs Omnigent's setup in a client container. Say what it writes (`config.yaml`, `secrets.json`), that it applies to every later run in every project, and that it is run again after upgrading from a paddock that kept the config in each run directory.
  - "Setting up": the quoted dry-run output goes stale with Task 2. Update the notice line to the new text, add `-e OMNIGENT_CONFIG_HOME=/root/.omnigent-config -e OMNIGENT_DISABLE_KEYRING=1` to the client's command where a real dry run prints them (from the repository root, run `uv run paddock --workdir=<a scratch directory> --agent=omnigent-claude --image=paddock-omnigent-claude:latest --dry-run` and copy its order), and rewrite "adds one more mount" to name both mounts and the two identity variables a dry run leaves out.
  - "Arguments and mounts": the sentence beginning "Do not mount anything at" gains `/root/.omnigent-config`.
  - "What the agent can reach": add the shared config directory to what a client mounts, with the `secrets.json` exposure.
  - "Removing everything": the comment on the state directory's `rm -rf` names the shared config too.
  - "Signing in and where state lives": add `config/` and `runs/<n>.host.json` to the state table; say each run directory is one Omnigent host named `paddock-<n>`; add, beside the warning on the shared Claude Code volume, that every client can read and write the shared `secrets.json`, and that two clients writing the config at once, during setup or a run, can lose a change. Do not say how Omnigent writes the file: the spec's "fixed temporary name" is wrong for 0.26.0.
  - Replace the sentence in "Arguments and mounts" saying paddock prints no resume hint with a "Resuming a session" section holding ADR 030's rules, including that a hint is for use in the same project, and the rules from Task 3 in user terms: the hint is `paddock [--agent=omnigent-claude] -- --resume <id>`; it appears even when the client quit before a message; it names the newest conversation after `/clear`; it does not appear after the picker, or when the run started more than one conversation on its host some other way, for example from the web interface; and a run resumed by ID repeats that ID even after `/clear`.
- [ ] **Step 2: `docs/usage/configuration.rst`.** In "Markers and the resume hint", three edits: "a `claude` or `opencode` run" gains `omnigent-claude`; the sentence listing runs that never get a hint keeps `false` and drops `omnigent-claude`; and the list of pages that follows it links the Omnigent page's section too. Give that section in `omnigent.rst` the heading "Resuming a session", as the other two agents' pages have.
- [ ] **Step 3: `README.rst`.** The sentence "After a run of ``claude`` or ``opencode``, it can also print the ``paddock`` command that resumes the session" gains `omnigent-claude`.
- [ ] **Step 4: The spec.** Update the note at the top: step 3 is built, and Omnigent's hint with it. In its "Upstream fixes" list, correct the Omnigent item that says `config.yaml` is rewritten "through a temporary file with a fixed name": 0.26.0 reads the file and replaces it whole with no lock, which is the fault to raise. Correct the #124 bullet that says paddock "picks the latest one updated after the client started" to the rule ADR 030 records.
- [ ] **Step 5: Verify.** `uv run make -C docs clean && uv run make -C docs html SPHINXOPTS=-W`. Expected: exit 0.
- [ ] **Step 6: Commit.** Run `git status` to catch any related unstaged or untracked files, then use the `creative-commits` skill.

### Task 5: Local checks for the user

**Files:**
- Create: `docs/superpowers/plans/2026-12-27-omnigent-checks.md`

- [ ] **Step 1: Write the checks**, as numbered steps with the expected result of each, for a person with Docker and an Omnigent sign-in. They cover what this container cannot run:
  1. First read check 7, which needs a note taken before anything runs. Build the image; `paddock omni --version` prints the pinned version.
  2. `paddock omnigent setup` once; a second project's run needs no setup. `ls` of `$XDG_STATE_HOME/paddock/omnigent/config` (by default `~/.local/state/paddock/omnigent/config`) shows `config.yaml`.
  3. Two runs at once: the web interface lists hosts `paddock-1` and `paddock-2`; each run's Claude Code session works.
  4. Send one message, `/clear`, send another, quit: the hint names the conversation holding the second message, the one Omnigent's own `Resume with:` line names. Then, in a fresh run, send one message and `/fork` if this Claude Code has it, quit, and record whether a hint appears and which conversation it names.
  5. Send one message, quit: the last lines are the end marker, then `Resume with paddock, not the agent's own command:` and `paddock … -- --resume <id>`. Run it: the conversation and its message are there, and the run ends with the same hint.
  6. Resume from another run directory, the check ADR 030's evidence lacks. In one project throughout: run A: send one message, quit, and keep its hint. Start run B, which takes `runs/1`, and leave it open. In a second terminal, run A's hint. Expected: its logged mounts name `runs/2`, the conversation opens with its message, and it ends with the same hint.
  7. Only if `~/.local/state/paddock/omnigent/runs/1/config.yaml` existed before check 1: note the web interface's host list before check 1, and after check 2's first run confirm it has gained no host. Record the name that host shows, which may be its old one, not `paddock-1`.
- [ ] **Step 2: Commit and push**, then stop and give the user the file's path. Their results decide Task 6: a failed check 6 reopens ADR 030's resume decision.

### Task 6: Finish the branch

- [ ] **Step 1: Act on the results.** Fix what failed; record in ADR 030 and the pull-request description what was not checked.
- [ ] **Step 2: Run the whole-branch review** (`superpowers:requesting-code-review`) and answer every finding.
- [ ] **Step 3: Delete this plan, `2026-12-27-omnigent-checks.md` and `docs/superpowers/plans/omnigent-probe/`.** Nothing that ships may refer to them.
- [ ] **Step 4: Commit.** Run `git status` to catch any related unstaged or untracked files, then use the `creative-commits` skill.
- [ ] **Step 5: Open the pull request into `develop`**, written to `phx:technical-writing`, with a surrogate review of its description. It closes neither issue: #125 part 2 and #124's banner remain.

## Intentional Decisions

*(Populated during review — reviewers must not re-raise these)*

- ADR 030 is a task, not pre-work committed before the plan: the previous branch wrote its ADRs in-task, and the ADR's evidence section waits on Task 5.
- No YAML dependency for one field read once per old run directory. A `config.yaml` the regular expression cannot read costs one extra host on the server.
- A session cleared by `/clear` is told by a label's suffix, an Omnigent convention with no contract. It fails to no hint.
- A run resumed by ID that then uses `/clear` repeats the ID it was given, as ADR 029 accepts for a session switched inside a run.
- The picker (`--resume` without a value) prints no hint, as ADR 029 rules for Claude Code's bare `--resume`.
- The session list is one request of up to 1000 rows, not paged. A run that outlives 1000 newer conversations prints no hint.
- The e2e skill is unchanged. It has no Omnigent section, and this container cannot run the two-client commands a new one would name; Task 5's checks carry them.
- The plan, the probe directory and the checks file are committed while the branch is in flight and deleted in Task 6.
- The hint appears for a conversation with no messages, unlike OpenCode's and Claude Code's: Omnigent creates the conversation at launch and prints its own resume line for it.

## Self-review checklist

- [ ] Does the plan header include a `**Worktree:**` field naming the existing worktree and branch?
- [ ] Does every commit step remind the agent to run `git status` first?
- [ ] Does the plan include an Intentional Decisions section?
- [ ] Does the final task delete the plan file?
- [ ] Does every spec bullet under "#125 part 1" have a task? (`omni`: Task 1. Shared config, identity, keyring, ADR, end-to-end proof of two clients: Tasks 2 and 5. Setup docs: Task 4.)
