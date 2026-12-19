---
status: Accepted
date: 2026-12-19
scope: [src/paddock/agents/, src/paddock/__main__.py, src/paddock/cli.py, src/paddock/docker/builder.py, src/paddock/run_output.py]
summary: Each client names its own run arguments and resume arguments through two optional BaseAgent hooks, get_run_args() and get_resume_args(), and paddock prints the resume hint from them, rather than paddock knowing any agent's session store or flags; Claude Code is given a generated --session-id on every run whose own arguments choose no session.
revisit-when: A client needs a fact only paddock holds, beyond what FinishedRun carries; an agent prints a resume command paddock can reuse unchanged; a client needs its run arguments placed somewhere other than before extra_args.
---

# 028: Let Each Client Name Its Own Run and Resume Arguments

## Context

When an agent exits, it prints its own command to resume the session, such as
`opencode -s ses_1`. That command runs on the host, where the agent isn't installed, and
without the image, mounts and server the run had. The user has to rebuild the paddock
command by hand ([#124][]).

Every agent finds its session differently. OpenCode keeps sessions on its server, which
paddock started and holds the password for. Claude Code keeps a transcript per session
under `~/.claude/projects/` and accepts a session ID chosen up front with
`--session-id`. Omnigent keeps conversations on its server, tagged with the host that
ran them. Claude Code needs an argument before the run starts. The others need to look
something up after the run ends.

`.agents/rules/project.md` requires that adding a client takes only a new class, with no
edit to the orchestrator. Clients are also loaded from entry points, so a third party's
client must be able to take part.

## Options

### Option 1: Do nothing

**Pros:** No new hooks to maintain.
**Cons:** Users rebuild the paddock command after every run.
**Risks:** A user pastes the agent's own resume command into the host shell, where it
runs the host's copy of the agent, if any, against a different session store.

### Option 2: Two optional client hooks; paddock prints the hint (Accepted)

`BaseAgent.get_run_args(agent_args)` adds arguments to the client's command on every run
without a replacement command, dry runs included, placed after the server arguments and
before `extra_args`. `BaseAgent.get_resume_args(run)` runs after a real run's client
exits and returns the client's resume arguments; `None` or an empty list means no hint.
It receives a `FinishedRun` carrying the agent arguments, the server connection, the
start time and the workdir. Paddock prints `Resume with:` and then `paddock`, the user's
arguments before the first `--` or the first positional argument, `--` and the resume
arguments.

One client instance serves the whole run, so it sees `prepare_run` (when paired),
`get_run_args` and `get_resume_args` in turn. A client keeps what it chose in an earlier
hook on `self`, such as a run directory, a host ID or a generated session ID, and reads
it back in a later one.

**Pros:** Each agent's session knowledge stays in its own class. A third-party client
gets a hint by overriding one method.
**Cons:** A client with no session to name still inherits both hooks.
**Risks:** A third party's `get_resume_args` raises. Paddock catches any exception
from it, logs a warning (silenced by `--quiet`, like every other log line) and prints no
hint. The hook runs synchronously before paddock exits, so a hook that looks the session
up over the network needs a timeout, or a dead server holds paddock open.

### Option 3: Paddock knows each agent's session store

`run()` looks up the session itself, keyed by agent: OpenCode's server API, Claude
Code's transcript directory, Omnigent's conversations.

**Pros:** No change to `BaseAgent`.
**Cons:** Every new client means an edit to the orchestrator, which the project rule
forbids. A third-party client can never get a hint.

### Option 4: Wrap the agent's own resume line

Paddock reads the agent's output and rewrites its resume command into a paddock one.

**Pros:** Uses what the agent already knows.
**Cons:** Paddock would have to pass through and parse a TUI's output, whose wording
each agent can change in any release.

## Decision

Option 2. It is the only option that satisfies the project's rule on clients, and the
only one a third-party client can use. A hook that adds arguments is needed as well as
one that reads the session, because the server and run hooks (`get_server_args`,
`prepare_run`) run only for a client paired with a server, and Claude Code has none.

Claude Code gets a generated `--session-id` on every run, so its hint names the session
the run used rather than the latest one in the workdir. It skips that when the user's
own arguments already choose a session (`--resume`, `-r`, `--continue`, `-c`,
`--session-id`, `--from-pr`, `--teleport`, in either `--flag value` or `--flag=value`
form), since a second session flag would conflict; in that case the client adds no
`--session-id` and prints no hint. It also prints no hint when no transcript exists under
the generated ID.

## Consequences

- `run()` in [`__main__.py`][] calls `get_resume_args` only after a real run without a
  replacement command ([ADR 007][]), never on a dry run.
- The hint is the last thing paddock prints, after the `.paddock` warning, and goes to
  stderr through the `paddock` logger, so `--quiet` silences it.
- The hint never changes paddock's exit code, which stays the client's.
- The user's arguments after `--` are left out of the hint, since they may hold a one-off
  prompt.
- Every Claude Code run's printed `docker run` command carries a fresh `--session-id`,
  unless the user's own arguments choose a session, so two such runs' printed commands
  always differ.
- `ParsedArgs` gains `paddock_args`, the user's arguments before the first `--` or the
  first positional argument, `--build-args-*` entries included, so the hint can repeat
  them.
- Resuming may need host-side state the original run had, which `FinishedRun` does not
  carry forward to the next run. Omnigent tags conversations with the host that ran them,
  and under [ADR 027][] a later run may take a different run directory, so a resumed
  conversation could land on a different host. `prepare_run` does not see the agent
  arguments, so it cannot pick the original run's directory. The Omnigent branch (#125
  part 1) must settle this, possibly by passing the agent arguments to `prepare_run`;
  this ADR neither sanctions nor forbids that.
- [`BaseAgent`][] gains `get_run_args` and `get_resume_args`, and the agents package
  gains `FinishedRun`.

[#124]: https://github.com/todofixthis/paddock/issues/124
[ADR 007]: 007-split-agent-args-from-replacement-command.md
[ADR 027]: 027-give-omnigent-s-clients-one-shared-account-that-paddock-creates.md
[`BaseAgent`]: ../../src/paddock/agents/__init__.py
[`__main__.py`]: ../../src/paddock/__main__.py
