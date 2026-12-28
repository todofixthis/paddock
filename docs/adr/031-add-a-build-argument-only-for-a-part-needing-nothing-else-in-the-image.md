---
status: Accepted
date: 2026-12-28
scope: [images/, docs/usage/, README.rst]
summary: Beyond ADR 016's version pins and ADR 022's AGENT, a bundled Dockerfile takes a build argument that chooses what to install only for an optional part the agent's own package declares that adds something to the harness the command paddock runs starts (another harness reachable only through a sub-agent session does not count) and needs nothing else in the image, and whose run-time needs paddock's config can already supply, one named part per argument and never a list passed through; any other optional part, and anything the package does not declare, goes in a Dockerfile of the user's own built on the bundled image, with a recipe in the user docs where one is worth writing; a plugin or MCP server the agent keeps in its config directory gets a place for that state to persist, a part an agent's own command requires is simply installed, and no bundled Dockerfile installs every optional part; no part passes yet, so there is no OMNIGENT_EXTRAS.
revisit-when: Users ask to run sub-agents on another harness from a bundled client; paddock publishes its bundled images to a registry; paddock gains a way to set a client's environment variables or publish a client's port; the command paddock runs for a bundled agent changes; one recipe draws repeated issues; a bundled agent's package makes optional a part most of its users need.
---

# 031: Add a Build Argument Only for a Part Needing Nothing Else in the Image

## Context

In the bundled Dockerfiles, every `ARG` pins a version ([ADR 016][]) except `AGENT`,
and `AGENT` changes what is installed only in [`claude.Dockerfile`][], where it chooses
between Claude Code and no agent ([ADR 022][]). [#125][] asked for a second argument
that chooses what to install: `OMNIGENT_EXTRAS`, naming pip extras of the `omnigent`
package, so that `omnigent setup` could route models through Databricks, which needs
the `databricks` extra.

The request recurs with every agent whose package has optional parts, so the answer has
to be a rule, not a verdict on one argument. Three questions were researched for it on
2026-12-18 and rechecked on 2026-12-28 against PyPI, npm and the `omnigent` 0.26.0
source. Nothing below was installed or run.

**Does an Omnigent extra help once installed?** `omnigent` 0.26.0 declares 33 extras,
counting `all`. The bundled client runs one command, `omnigent claude`.

- Most serve Omnigent's server or its sandboxes: databases, key management, cloud
  sandboxes, Kubernetes, Slack, load testing, and `dictation`.
- `bedrock` and `vertex` add `boto3` and `google-auth` for Omnigent's own model adapters.
  `omnigent claude` reaches both through Claude Code instead.
- `tracing` does nothing until an environment variable switches it on and names a
  collector.
- `copilot`, `cursor` and `antigravity` each add a Python SDK for another harness, and
  `agents-sdk` adds instrumentation for one. `omnigent claude` starts Claude Code, not
  those harnesses. It can, though, start sub-agent sessions from an agent config, and by
  the source such a session runs in the client's own runner, which can launch those
  harnesses, with keys `omnigent setup` stores in the config directory paddock already
  persists. So a sub-agent on Cursor or Antigravity may work in a paddock client once
  the extra is installed. This was read, not run. The Copilot SDK also downloads its
  runtime on first use into a cache directory paddock does not persist.
- `hindsight` and `nimble` back tools that an agent config switches on, and each needs a
  key for another service. The config `omnigent claude` generates declares neither, so
  they too are reachable only through a sub-agent's config.
- `workspace-api` makes the client advertise an API that two server features use. Both
  are off unless the server's environment switches them on, which paddock cannot set.
- `databricks` also needs the `databricks` CLI, `uv`, `sudo` and four directories that
  outlive the container, as #125's second comment records.

So `OMNIGENT_EXTRAS` would not have given the user who raised #125 what they needed: a
Databricks user writes a Dockerfile of their own regardless, for the CLI, `uv` and
`sudo`.

**Would Claude Code or OpenCode users gain from such an argument?** No. Both are npm
packages whose optional dependencies are platform binaries that npm picks itself. Their
users extend them at run time, with plugins and MCP servers kept under the agent's own
config directory.

**Would agents paddock might bundle later need one?** They split the same way.
GitHub Copilot CLI (`@github/copilot`) and Gemini CLI (`@google/gemini-cli`) are npm
packages whose optional dependencies are platform binaries or native helpers, and Pi
(`@earendil-works/pi-coding-agent`) declares none. Aider (`aider-chat`) is a Python
package with extras, like Omnigent. Its `help` extra answers questions about Aider and
downloads an embedding model the first time it is used. Aider offers to install `help`
and `browser` itself, into its own Python environment, when a command needs one.
`browser` serves a web interface on a port, and paddock clients publish none.
`playwright` needs browsers and system libraries.

Choosing what to install at build time is a need of agents packaged for Python, and even
there few optional parts help the one command a paddock client runs.

## Options

### Option 1: Do nothing

No rule. Each request for such an argument is argued when it arrives.

**Pros:** Nothing to maintain until a request arrives.
**Cons:** #125 is open now and needs an answer. Each later request repeats this research.
**Risks:** The first argument accepted becomes the precedent, whatever its merits.

### Option 2: An argument only for a part that needs nothing else in the image (Accepted)

A bundled Dockerfile takes a build argument that chooses what to install only for an
optional part that passes three tests:

1. **The agent's own package declares it**, as a pip extra is declared.
2. **It adds something to the harness that the command paddock runs starts**, in a
   container paddock runs from that image. A part reachable only through a sub-agent
   session does not count.
3. **It needs nothing else in the image**: no system package, no other CLI, nothing
   downloaded at build time beyond the part itself.

What the part needs at run time is judged separately, by whether paddock's config can
supply it today. A mount can be supplied (`volumes`), and so can a sign-in the agent
keeps in a directory paddock already persists. An environment variable or a published
port cannot, so a part that needs one fails until paddock can supply it. A download the
part makes at run time passes, since the user can mount its directory with `volumes`;
without the mount it repeats each run.

An argument switches on one named part, at the version the image pins, and never
passes a list of parts through to the installer. Everything else gets no argument:

- **An optional part that fails a test, and anything the package does not declare**,
  such as another tool or a preinstalled MCP server package, goes in a Dockerfile of the
  user's own that starts `FROM` the bundled image. Where it is worth writing down, the
  user docs give a recipe.
- **A plugin or MCP server the agent keeps in its config directory** needs that
  directory to persist, not an argument. An optional part the package declares is judged
  by the three tests even where the agent can install it itself, as Aider can.
- **A part an agent's own command requires** is installed by that agent's Dockerfile,
  with no argument.

**Pros:** An argument paddock offers is one whose feature works after the build.
**Cons:** A user who needs anything else builds two images, the bundled one and their
own. Only the second is rebuilt on `build.policy`'s schedule, so the first goes stale
until they rebuild it. A `build.dockerfile` left pointing at the bundled file under the
same tag replaces their image.
**Risks:** A recipe is prose, so nothing builds it in CI and it can go stale unnoticed.

### Option 3: An argument for any optional part the package declares

`OMNIGENT_EXTRAS` as #125 proposed: the argument installs whatever is named, and the
user adds whatever else the part needs.

**Pros:** For a part that needs only itself and a credential, one line of config
replaces a Dockerfile.
**Cons:** For `databricks`, the user still writes a Dockerfile for the rest, so the
argument saves nothing. A free list admits every extra, including the many that serve
only the server. The smoke test could check only that a module imports.
**Risks:** An argument in the bundled image reads as support for the feature. Reports
that it does not work then arrive as paddock's bugs.

### Option 4: Install every optional part in the bundled image

**Pros:** No argument and no recipe.
**Cons:** The `databricks` extra alone adds a database driver stack and an
instrumentation distribution, and there are 33 extras. Every user pays in image size and
build time for parts that mostly serve another command.
**Risks:** One extra's dependency conflict breaks the image for everyone.

## Decision

Option 2. The tests ask what decides whether an argument helps: after the build, does
the command paddock runs gain a feature that works? Test 2 excludes the SDKs for other
harnesses and the tools reachable only through a sub-agent's config. That is a choice,
not a finding: paddock's bundled agent is Omnigent driving Claude Code, sub-agents on
another harness are a use nobody has asked for, and none was run to see it work. A user
who wants one installs the extra in a Dockerfile of their own. Test 3 excludes
`databricks`, whose user needs a Dockerfile anyway, and a recipe that shows all of it serves them
better than an argument that does part of it. That matches ADR 022's reason for one
Dockerfile per agent: the bundled file is what a user reads to learn what an agent
needs.

Under these tests no bundled agent's package has a part that passes today, so no
bundled Dockerfile gains an argument, and there is no `OMNIGENT_EXTRAS`. If a later check shows a part passing,
that part gets an argument under this rule, with no new decision. `AGENT` stands as ADR
022 left it, and ADR 016 is untouched: an argument added under this rule chooses nothing
about versions.

A recipe installs an optional part at the version the base image already has, since
pip would otherwise move it, and Omnigent's client must match its server ([ADR 028][]).
Anything else it downloads follows the bundled Dockerfiles: a pinned version, and a
checksum where the release publishes one. It says how to rebuild the base image, and
warns about `build.dockerfile`.

## Consequences

- Databricks routing for Omnigent is a recipe in the user docs, built on the bundled
  image. It is the first recipe, and the model for later ones.
- An argument added under this rule needs an entry in the `image` job's matrix that sets
  it, the deepest smoke-test check that works without credentials, and a recorded manual
  run of the feature. The build step passes only `AGENT` today, so the first such
  argument also adds a way to pass build arguments there, and a row in `README.rst`'s
  build-argument table.
- A recipe is not built in CI. Each says which versions it was last checked against.
- Were Aider bundled, its `help` extra would pass and take an argument. Bundling it
  raises a question this rule does not answer: `aider-chat` needs a Python older than
  the 3.13 the bundled Dockerfiles pin.

[#125]: https://github.com/todofixthis/paddock/issues/125
[`claude.Dockerfile`]: ../../images/claude.Dockerfile
[ADR 016]: 016-pin-the-bundled-dockerfiles-installs-and-smoke-test-its-image.md
[ADR 022]: 022-give-each-bundled-agent-its-own-dockerfile.md
[ADR 028]: 028-bump-a-server-image-as-the-release-its-client-installs.md
