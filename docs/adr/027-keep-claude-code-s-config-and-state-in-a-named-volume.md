---
status: Accepted
date: 2026-11-27
scope: [README.rst, docs/usage/, images/, src/paddock/__main__.py, src/paddock/agents/, src/paddock/config/, src/paddock/docker/]
summary: By default no agent's container shares config or state with the host; the claude agent mounts the paddock-client-claude-config named volume at /root/.claude (which must stay $HOME/.claude) with CLAUDE_CONFIG_DIR set to it, and paddock mounts nothing from the host's Claude Code config or state by default, read-only overlays included, until a later decision gives users sync options; a user's own [volumes] entries stay theirs; clients set env vars through BaseAgent.get_env(), which the server's get_server_env() overrides on a name clash.
revisit-when: The host-sync work chooses an option; config the agent wrote to the shared volume is found taking effect in another project; Paddock runs containers as a user other than root; Claude Code drops CLAUDE_CONFIG_DIR or stops reading .claude.json from it.
---

# 027: Keep Claude Code's Config and State in a Named Volume

## Context

[`ClaudeAgent`][] mounts the host's `~/.claude` read-write at `/root/.claude`, and
`~/.claude.json` at `/root/.claude.json`. Two problems follow from sharing them.

**The agent can reach the host through its user-level config.** It can write the host's
`~/.claude/settings.json`, so a hook it adds there runs on the host the next time Claude
Code starts. It can read every session transcript, and on a Linux host the host's
credentials too (on macOS they live in the Keychain).

**Recorded paths break.** Claude Code records absolute paths in its config directory.
Each marketplace in `plugins/known_marketplaces.json` carries an `installLocation`
written by whichever Claude Code installed it, and Claude Code refuses to refresh one
lying outside its own `<config dir>/plugins/marketplaces`. The host writes
`/Users/<user>/.claude/...`, so in a container every plugin update warns that the
marketplace "has a corrupted installLocation".

[ADR 021][] met the same choice for OpenCode. It kept OpenCode's state in named volumes,
with sharing as the user's opt-in through a server mount at the same path. It gave
OpenCode's config directory no volume, so the config is thrown away with each container
and never shared by default; a user who wants settings mounts a host directory there
read-only.

Checked against Claude Code 2.1.326 on 2026-11-27:

- Claude Code takes its config directory from `CLAUDE_CONFIG_DIR`, falling back to
  `~/.claude`. With the variable set, it reads its global config from
  `$CLAUDE_CONFIG_DIR/.claude.json`.
- Some files ignore the variable: `.device-keys.json` and one credential lookup are
  built from the home directory, as `~/.claude/...`.
- On a fresh config directory it starts normally, printing a one-off notice as it
  creates `.claude.json`.
- With `settings.json` mounted read-only, it starts, loads skills, and fails loudly with
  `EBUSY` on any settings write.
- Plugins enabled in `settings.json` do not install themselves into a fresh config
  directory.

[`BaseAgent`][] has no hook for an env var on a client container: `get_server_env()`
applies only to a client paired with a server.

## Options

### Option 1: Do nothing

**Pros:** Host and container share settings, sign-in, plugins, sessions and memory.
**Cons:** Every plugin update in a container warns, and marketplaces never refresh
there.
**Risks:** An agent plants a hook that runs on the host.

### Option 2: A named volume, nothing from the host (Accepted)

Mount a named volume, `paddock-client-claude-config`, at `/root/.claude`, the same
whatever the image, and set `CLAUDE_CONFIG_DIR=/root/.claude` through a new
`BaseAgent.get_env()` hook, so `.claude.json` lives in the volume too.

**Pros:**
- The container records its own paths, so they always match.
- No single-file mount of `.claude.json`, so no stale reads or lost writes when host and
  container run at once, and no reliance on Claude Code writing in place after `EBUSY`.

**Cons:** Nothing carries over from the host: users sign in again, and set up settings
and plugins again.
**Risks:** `docker volume prune -a` removes the volume whenever no Claude Code container
is running.

### Option 3: Mount the host's config directory at its host path

Mount `~/.claude` at its own path, with `CLAUDE_CONFIG_DIR` set to it and
`~/.claude.json` mounted inside it.

**Pros:** Fixes the recorded paths and keeps everything shared.
**Cons:** The nested file mount needs a placeholder created on, and cleaned up from,
the host's `~/.claude`, which is safe across concurrent and killed runs only with
locking.
**Risks:** The same as Option 1's.

### Option 4: A named volume with host config overlaid read-only

As Option 2, plus the host's `settings.json`, `CLAUDE.md`, `skills/` and similar mounted
read-only on top.

**Pros:** Host config reaches the container, and the agent cannot change it.
**Cons:** Which files to overlay, and how plugins reach the volume, are unsettled.
**Risks:** A hook in the overlaid settings runs inside the container, carrying the
host's assumptions about paths and tools.

## Decision

Option 2. It extends ADR 021's principle to Claude Code: by default, an agent's
container shares no config or state with the host. Paddock keeps what the agent needs
to persist in named volumes. For Claude Code that is the whole config directory, since
Claude Code keeps sign-in, settings and plugins together there. OpenCode's config
directory stays without a volume, as ADR 021 decided. This closes the user-level path
to the host and makes the path bug impossible, where Option 3 fixes the paths by
improving the very sharing that opens that path.

The volume must sit at `$HOME/.claude`, and `CLAUDE_CONFIG_DIR` must name the same path,
because some of Claude Code's files ignore the variable.

One volume serves every project and image, so users sign in once. A volume per project
would isolate projects from each other at the cost of signing in for each.

Keeping the volumes in sync with the host is a separate problem. Option 4 is one answer
to it, and so are user-maintained config repositories, a sync paddock runs before
launch, and a one-off import command. Some users will want none of them. These aren't
understood well enough to choose between, so [the backlog note][sync note] records them
for brainstorming, and none is built in now. The rule binds paddock's defaults. A
user's own `[volumes]` entries stay the user's to write.

`get_env()` returns the env vars an agent's client needs, paired with a server or not.
Where it and `get_server_env()` set the same name, the server's value wins: it is
computed per connection, and the client cannot work without it.

## Consequences

- Breaking: settings, sign-in, plugins, sessions and memory no longer carry over from
  the host. The docs say so, and say that users sign in once inside the container.
- Until the sync options land, users cannot mount the whole host directory back. A
  `[volumes]` entry at `/root/.claude` duplicates the named volume's mount point, which
  Docker refuses, since only servers have ADR 021's rule letting a configured mount
  replace the class's. Entries beneath `/root/.claude` still mount over the volume.
- The workdir stays mounted read-write at its host path, so project-level config such
  as `.claude/settings.json` and `.mcp.json` remains a route to the host, as it was.
- Every Claude Code container shares one writable volume. Sessions, memory and
  credentials from one project are readable from another's container, and a hook or
  skill the agent writes there takes effect in every later project.
- Docker seeds an empty named volume from the image's `/root/.claude`, once. After
  that, config baked into an image is hidden by the volume, and the first image to run
  decides what the volume starts with.
- A client with no server can now carry env vars.

[ADR 021]: 021-keep-opencode-s-server-state-in-named-volumes.md
[`BaseAgent`]: ../../src/paddock/agents/__init__.py
[`ClaudeAgent`]: ../../src/paddock/agents/claude.py
[sync note]: ../future/agent-config-host-sync.md
