---
status: Accepted
date: 2026-12-22
scope: [renovate.json, src/paddock/agents/omnigent/__init__.py]
summary: Renovate reads the Omnigent server image's tag in src/paddock/agents/omnigent/__init__.py as the omnigent PyPI package, so one release, with PyPI's date and three-day wait, sets both the client's pin and the server's tag; not the image's own tags from ghcr.io, and not a wait that requires a release date.
revisit-when: Omnigent publishes a PyPI release with no matching server image tag; ghcr.io starts giving Renovate release dates for the image; the server and client stop sharing a version number.
---

# 028: Bump the Omnigent Server Image as the Client's PyPI Release

## Context

Omnigent's client and server are tested together only at the same release, so paddock
pins the client in [`images/omnigent-claude.Dockerfile`][Dockerfile] and the server's
image in [`OmnigentServer.DEFAULT_IMAGE`][omnigent], and a test fails when the two
differ. [`renovate.json`][renovate] groups the PyPI package `omnigent` and the image
`ghcr.io/omnigent-ai/omnigent-server` in one pull request, and its rule says both wait
three days so neither moves without the other.

They don't wait alike. PyPI gives Renovate each release's date, so the client waits its
three days. The image's tags on ghcr.io carry no date Renovate reads, and the template's
`minimumReleaseAgeBehaviour: timestamp-optional` (ADR 030 in todofixthis/cookiecutter-py)
offers an undated release at once, with a Dependency Dashboard warning. Omnigent also
pushes a release's image before its PyPI package: on 22 Dec 2026 the image had `v0.27.0`
while PyPI's newest was 0.26.0. Pull request #127 then proposed client 0.26.0 with
server `v0.27.0`, and the test failed. Earlier, #116 had bumped the client alone.

## Options

### Option 1: Do nothing

**Pros:** No change.

**Cons:** The group's pull request fails whenever the image is ahead of PyPI, which by
Omnigent's release order is most weeks, and someone fixes the tag by hand.

### Option 2: Read the image's tag as the PyPI release (Accepted)

The regex manager for `DEFAULT_IMAGE` reports the tag's version as the PyPI package
`omnigent`, so the client's pin and the server's tag are one dependency to Renovate,
bumped to one version on one date.

**Pros:** The two can't differ, and both wait PyPI's three days.

**Cons:** Renovate no longer checks that the image tag exists. A PyPI release with no
image would pass review and fail when the server starts.

**Risks:** Low while Omnigent publishes the image first. CI's test that the two pins
match still runs.

### Option 3: Require a release date for the image

Set `minimumReleaseAgeBehaviour: timestamp-required` on the image alone.

**Pros:** Keeps the image's own tags as the source.

**Cons:** With no date from ghcr.io, Renovate would never offer the image, so the group
would bump the client alone, as #116 did.

## Decision

Option 2. Renovate tracks the server's tag as the omnigent PyPI release, so one version
and one wait set both pins; Option 3 would stop the image from moving at all.

## Consequences

- The `DEFAULT_IMAGE` annotation names `datasource=pypi depName=omnigent`, and the group
  rule matches `omnigent` alone.
- A release whose image is missing reaches users as a failed server start, not a failed
  pull request.
- The server image's tag history on ghcr.io, including its `.dev` and `rc` tags, no longer
  matters to Renovate.

[Dockerfile]: ../../images/omnigent-claude.Dockerfile
[omnigent]: ../../src/paddock/agents/omnigent/__init__.py
[renovate]: ../../renovate.json
