# Syncing Agent Config and State with the Host

**Blocks the next release.** Unlike the other notes here, this is active work, not a
deferred feature: it needs brainstorming and a decision before paddock releases again.

ADR 027 stops paddock sharing agent config and state with the host by default. The
`claude` agent keeps its config directory in a paddock-named volume and no longer mounts
the host's `~/.claude` or `~/.claude.json`. A user's settings, sign-in, plugins,
sessions and memory therefore stop carrying over. A `[volumes]` entry at
`/root/.claude` duplicates the named volume's mount point, which Docker refuses, so the
whole directory can't be mounted back.

Some users built their setups around the old shared mount, so before the next release
paddock needs to give them choices.

## Options raised so far

This list is not complete. The options need proper brainstorming before any of them is
planned.

- **Keep the container fully separate.** Some users will want this, and it is what ADR
  027 does today.
- **User-maintained config repositories** that bootstrap each side, host and container,
  from one source.
- **Overlay host config read-only**, mounting files such as `settings.json`, `CLAUDE.md`
  and `skills/` on top of the volume.
- **Sync before launch**: paddock copies host config, state or both into the volume
  before starting the container.
- **A one-off import command** that copies from the host when the user asks.
- **Opt back in to the full host mount**, for users who accept the risks below. This
  needs a client-side rule like ADR 021's, letting a configured mount replace an
  agent's own.

## What is known

Checked against Claude Code 2.1.326 on 2026-11-27:

- With `settings.json` mounted read-only, Claude Code starts, loads skills, and fails
  loudly when it tries to write settings:
  `EBUSY: resource busy or locked, rename 'settings.json.tmp…' -> 'settings.json'`.
  Plugin enable, disable and install all write `settings.json`, and so does adding a
  marketplace.
- Plugins enabled in `settings.json` do not install themselves into a fresh config
  directory. Any option that shares settings but not the plugin cache has to install
  plugins some other way.
- Claude Code records absolute paths in its config directory, such as
  `installLocation` in `plugins/known_marketplaces.json`. Copying or mounting state
  between host and container carries the other side's paths, and Claude Code rejects a
  marketplace whose path lies outside its own config directory.
- A read-write mount of the host's config directory lets the agent add hooks to the
  host's `settings.json`, which then run on the host.
- `[volumes]` entries beneath `/root/.claude`, such as a single file or `skills/`, do
  mount over the named volume today. Only an entry at `/root/.claude` itself collides.
- Docker seeds an empty named volume from the image's `/root/.claude`, once. Config
  baked into an image stops reaching the container after the first run.
- The volume must stay at `$HOME/.claude`: some of Claude Code's files ignore
  `CLAUDE_CONFIG_DIR` and use the home directory.

## Open questions

- Which of config (settings, instructions, skills, agents, hooks) and state (sign-in,
  sessions, memory, plugin cache) each option covers.
- Whether paddock owns the mechanism or documents how users can build their own.
- How a choice is configured: globally, per project, or per agent.
- How the options fit OpenCode, which already lets a user mount host config read-only
  and share its server's data directory (ADR 021).
