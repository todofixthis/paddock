# CLI Subcommands

Give `paddock` named commands. Today a bare word after `paddock` replaces the agent's
command (ADR 007), so there is nowhere to put one.

## Commands

- `paddock run`: today's behaviour. `paddock claude` and `paddock run claude` do the
  same thing.
- `paddock service`: manage server containers (list, stop, restart, logs) without
  starting a client. Replaces the `docker rm -f paddock-server-<key>` line Paddock
  prints today.
- `paddock login`: run a client's sign-in, such as `omnigent setup`, with that client's
  OAuth callback ports forwarded from the host for as long as the sign-in runs
  (`oauth-callback-forwarding.md`). It could fold into `paddock setup`.
- `paddock setup`: a guided wizard that writes the user config.
- `paddock doctor`: check config and the environment, and fix common faults.
  It should flag `project_toml = true` and recommend a narrower grant, above all
  for a project under a tool-running server's mounts, where the agent can write the
  project file (ADR 019).

## Open questions

- A reserved word shadows a replacement command of the same name: `paddock doctor`
  runs the doctor, and `paddock run doctor` runs `doctor` in the container. Adding a
  reserved word later breaks anyone already running that command bare, so settle the
  full list before shipping the first one.
- Whether `service restart` should refuse while clients are connected.
- Whether a client should detect a missing sign-in and start `paddock login` itself on
  the first run, through a hook on `BaseAgent`, to save the user a step (raised on #125).
  The callback ports would still open only for that sign-in, and close before the
  agent's own run starts.

## Why deferred

Raised while designing agent servers
(ADR 019, `docs/adr/019-run-one-shared-container-per-agent-server.md`). Server-management
flags were left out of that mahi so they would not need deprecating here.
