# Split the Configuration Reference

`docs/usage/configuration.rst` is about 1,440 lines and grows with every directive and
every message a run can stop on. Its last section, Troubleshooting, is about 240 of
them, and the Agent servers part of that, about 155, gains entries with each agent
server.

## Suggested change

Move Troubleshooting to its own page under `docs/usage/`, leaving the sources,
precedence, reference table and directives where they are.

## Open questions

- Whether the new page also takes the Troubleshooting sections of
  `docs/usage/project-config.rst` and `docs/usage/docker-images.rst`, giving one place
  to look up a message, or whether each page keeps its own.
- Whether the directives are split too, and if so how: only `agents`, `build` and
  `config` form groups, and `agent`, `image`, `network`, `projects` and `volumes`
  stand alone.
- What becomes of a published `configuration.html#troubleshooting` URL. The page
  still exists, so no redirect applies: either the link lands at the top of the page,
  or a stub Troubleshooting heading stays behind to point at the new page.

Seven cross-references use the section's generated label
(`usage/configuration:Troubleshooting`, `usage/configuration:Agent servers`), which
names the file, and `docs/future/v2-deprecations.md` names the section in prose. All
need rewriting; give the moved sections explicit labels in the style of
`usage-configuration-agent`, so the next move breaks nothing. A missed reference
fails the docs build unless a stub heading is kept: `usage/configuration:Troubleshooting`
then resolves to the stub, and the build passes with the reference pointing at it.

## Why deferred

Raised in review of the Omnigent mahi (todofixthis/paddock#104), which added to the
page but is not about its shape. The split moves text other pull requests are
editing, so it is best done on its own.
