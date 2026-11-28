# Claude Code's Config in a Named Volume

Design for giving the `claude` agent its own config and state, kept in a named Docker
volume, separate from the host. Agreed with Phoenix on 2026-11-27. Items marked
**(call)** are the author's decisions, not Phoenix's; challenge them at review.

## Intent

Paddock mounts the host's `~/.claude` read-write at `/root/.claude`, and the host's
`~/.claude.json` at `/root/.claude.json`. Two problems follow:

- **The agent can reach the host through its user-level config.** A hook it adds to
  `~/.claude/settings.json` runs on the host the next time Claude Code starts there. It
  can read every transcript, and on a Linux host the credentials too (macOS keeps them
  in the Keychain). Project-level config in the read-write workdir remains a route to
  the host, as it is today; this design doesn't change that.
- **Paths break.** Claude Code records absolute paths in its config directory. The
  host writes `/Users/<user>/.claude/...` into `plugins/known_marketplaces.json`, and
  the container, whose config directory is `/root/.claude`, rejects them. Every plugin
  update in a container warns that the marketplace "has a corrupted installLocation".

OpenCode already solved the same problem: ADR 021 keeps its state in named volumes,
separate from the host, with sharing as the user's opt-in. This design applies that
principle to Claude Code.

## The principle

**By default, an agent's container shares no config or state with the host.** Paddock
keeps what the agent needs to persist in named volumes. For Claude Code that is the
whole config directory. OpenCode's config directory keeps no volume, as ADR 021
decided. Keeping the volumes in sync with the host is a separate, later problem. The
principle binds paddock's defaults, not the volumes a user configures.

## Goals

- The `claude` agent mounts nothing from the host's Claude Code config or state.
- Claude Code's config and state, `.claude.json` included, persist between runs in a
  named volume.
- An agent can set env vars on its client container whether or not it has a server.

## Non-goals

- **Any way to share or sync config with the host.** This includes read-only overlays
  of host files, a full host mount as an opt-in, a sync before launch, and a one-off
  import command. The options aren't understood well enough yet, and need their own
  brainstorming. They are recorded as a backlog note that blocks the next release (see
  Docs).
- Path parity between host and container for Claude Code's config directory. With no
  host mount, the container records its own paths.
- Changes to `.paddock`'s lifecycle, or to how the "Mounting" log groups mounts.

## Anti-goals

- **Mounting any host Claude Code file by default.** A read-only overlay is one of the
  sync options and waits for that work.
- **Hard-coding a sync mechanism into this change.** The next release decides what
  users can choose from.

## Constraints

Verified on 2026-11-27 against Claude Code 2.1.326:

- Claude Code takes its config directory from `CLAUDE_CONFIG_DIR`, falling back to
  `~/.claude`. With the variable set, it reads its global config from
  `$CLAUDE_CONFIG_DIR/.claude.json`, not `~/.claude.json`. Without the variable,
  `.claude.json` would sit in the container's throwaway `/root` and every run would
  start at onboarding.
- On a fresh config directory, Claude Code starts and answers a prompt. It prints a
  one-off notice that `.claude.json` was not found, and creates it.
- Enabled plugins don't install themselves into a fresh config directory: in testing,
  Claude Code cloned one declared marketplace and installed nothing.
- Some files ignore `CLAUDE_CONFIG_DIR` and are built from the home directory as
  `~/.claude/...` (`.device-keys.json`, one credential lookup). The volume therefore
  works only at `$HOME/.claude`, which is `/root/.claude` while containers run as root.

Two existing facts:

- `BaseAgent` offers only `get_server_env()`, and `DockerCommandBuilder.environment` is
  empty for a client without a server.
- ADR 021 gives a server's configured mount precedence over the server's own mount at
  the same container path. Clients have no such rule, so a user's `[volumes]` entry at
  `/root/.claude` would collide with the named volume, and Docker refuses duplicate
  mount points.

## Approaches

1. **A named volume, mounting nothing from the host (chosen).** It applies ADR 021's
   principle: the leak closes, and the path bug can't happen.
2. **Mount the host's config directory at its own host path.** This sets
   `CLAUDE_CONFIG_DIR` to that path and mounts `~/.claude.json` inside it. It fixes the
   paths but leaves the leak, and it needs placeholder files on the host for the nested
   mount. Designed, then dropped: it makes sharing work better, and sharing is the leak.
3. **A named volume with host config overlaid read-only.** A spike showed it works:
   Claude Code starts, loads skills, and fails loudly with `EBUSY` when it tries to
   write a read-only `settings.json`. It is a sync option, so it waits for that work.

Phoenix chose approach 1.

## Decided

- `ClaudeAgent.get_volumes()` returns nothing.
- `ClaudeAgent.get_scratch_volumes()` returns one named volume at `/root/.claude`,
  read-write, the same whatever the image, as OpenCode's client volume is.
- The volume is named `paddock-client-claude-config`. **(call)** This follows ADR 021's
  `paddock-<side>-<agent>-<what>` pattern, and the volume holds what Claude Code calls
  its config directory.
- The volume's path and `CLAUDE_CONFIG_DIR` must both be `/root/.claude`
  (`$HOME/.claude`); see Constraints. Don't pick a tidier path.
- `ClaudeAgent` sets `CLAUDE_CONFIG_DIR=/root/.claude` through a new hook,
  `BaseAgent.get_env(self) -> Mapping[str, str | Secret]`, which defaults to `{}`.
  **(call)** `Secret` values are allowed, and `ContainerEnvironment` keeps them out of
  the printed command whether or not the client has a server. `BaseServer` has its own
  `get_env(self, secret)`; the two classes don't share a base, and the matching name
  reads as "this side's env".
- `DockerCommandBuilder.environment` merges `get_env()` with `get_server_env()`. Where
  both set a name, the server's value wins. **(call)** It is computed per connection,
  and the client cannot work without it. Its docstring, which says the environment is
  empty for an unpaired client, changes to match.
- Tests that build the agent as a `MagicMock` need `get_env` set explicitly. Left unset,
  the mock's return value may merge as empty and pass silently, testing nothing.

## Consequences to document

- One volume serves every project and image. Sessions, memory and credentials are
  readable across projects, and a hook or skill the agent writes there takes effect in
  every later project. Signing in once is the reason; a volume per project was weighed
  and not chosen. **(call)**
- Docker seeds an empty named volume from the image's `/root/.claude`, once. Config
  baked into an image is hidden after that, and the first image to run decides what
  the volume starts with.
- A `[volumes]` entry at exactly `/root/.claude` collides with the named volume, but
  entries beneath it mount over it.
- The workdir stays mounted read-write, so project-level config (`.claude/settings.json`,
  `.mcp.json`) is still a route to the host. The `claude` agent is not isolated from the
  host by this change alone.

## Docs

- ADR 027 records the principle and this decision, naming ADR 021 as the precedent.
- `README.rst`, `docs/usage/agents/claude.rst` and `docs/usage/docker-images.rst` drop
  the host mounts. They describe the volume, signing in once inside the container, and
  what no longer carries over: settings, sign-in, plugins, sessions and memory. They
  also cover the consequences above. **(call)** They don't suggest mounting host files
  beneath `/root/.claude` as a workaround: that is the sync work's to decide.
- `docs/usage/docker-images.rst` has two stale passages. Its root-user requirement
  ("Agent config mounts to `/root` (e.g. `~/.claude` → `/root/.claude`)") now rests on
  the `$HOME/.claude` constraint instead. It also justifies the same-path workdir mount
  by "Claude Code's per-project settings", which needs rewording.
- `docs/usage/project-config.rst` says that granting a project file `agent` and
  selecting `claude` "mounts your `~/.claude` read-write, plus `~/.claude.json`". Rewrite
  that bullet, don't just delete it: the grant now gives the project's container the
  shared `paddock-client-claude-config` volume, with the cross-project reach described
  above.
- The `BaseAgent` docstring examples (`'/home/user/.claude'`,
  `'paddock_ubuntu_22_04_claude'`) go stale.
- A new backlog note in `docs/future/` covers syncing agent config and state with the
  host, and marks it as blocking the next release. It names the kinds of option raised
  so far without claiming the list is complete, records the spike's findings, and notes
  that the options need brainstorming before planning.

## Left to the builder

- Test layout, following `.agents/rules/testing.md` and `project.md`.
- Where in the docs the breaking change is called out, and the backlog note's file name.

## After shipping

- Existing users sign in again inside the container, and their host-side Claude Code
  state stays where it was.
- The stale `~/.claude/.claude.json` on Phoenix's host is no longer read by anything,
  and can be deleted.
