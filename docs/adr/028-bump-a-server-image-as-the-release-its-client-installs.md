---
status: Accepted
date: 2026-12-22
scope: [renovate.json, src/paddock/agents/]
summary: Where a bundled agent's server runs a published image and its client image installs a package, Renovate reads the server's DEFAULT_IMAGE tag as that package, through an annotation naming the client pin's datasource and depName, so one release, with its registry's date and three-day wait, sets both pins; not the image's own tags, and not a wait that requires a release date.
revisit-when: A server image's registry starts giving Renovate release dates; a project publishes a client release with no matching server image tag; an agent's server and client stop sharing a version number.
---

# 028: Bump a Server Image as the Release Its Client Installs

## Context

A bundled agent can pair a client with a server that runs a published image, as
Omnigent's does: [`images/omnigent-claude.Dockerfile`][Dockerfile] pins the client's
PyPI package, and [`OmnigentServer.DEFAULT_IMAGE`][omnigent] pins the server's image on
ghcr.io. The two are tested together only at the same release (ADR 027), and a test
fails when they differ. OpenCode's client and server share one Dockerfile and one pin
(ADR 022), so the problem doesn't arise there.

Renovate read the image's tags on ghcr.io, which carry no date it reads, and the
template's `minimumReleaseAgeBehaviour: timestamp-optional` (ADR 030 in
todofixthis/cookiecutter-py) offers an undated release at once, with a Dependency
Dashboard warning. PyPI dates each release, so the client waits three days. Omnigent
also pushes a release's image before its PyPI package: on 22 Dec 2026 the image had
`v0.27.0` while PyPI's newest was 0.26.0. Pull request #127 then proposed client 0.26.0
with server `v0.27.0`, and the test failed. Earlier, #116 had bumped the client alone.

## Options

### Option 1: Do nothing

**Pros:** No change.

**Cons:** A group's pull request fails whenever the image is ahead of the client's
package, which by Omnigent's release order is most weeks, and someone fixes the tag by
hand.

### Option 2: Read the server's tag as the client's release (Accepted)

The annotation above a server's `DEFAULT_IMAGE` names the datasource and package of the
client pin it follows, such as `datasource=pypi depName=omnigent`. One regex manager in
[`renovate.json`][renovate] reads every server under `src/paddock/agents/` this way, so
the client's pin and the server's tag are one dependency to Renovate, bumped to one
version on one date.

**Pros:** The two can't differ, and both wait the client registry's three days. A new
agent's server needs only the annotation, and a test in `test/agents/test_servers.py`
fails until it has one.

**Cons:** Renovate no longer checks that the image tag exists. A client release with no
image would pass review and fail when the server starts.

**Risks:** Low while a project publishes its image first, as Omnigent does.

### Option 3: Require a release date for the image

Set `minimumReleaseAgeBehaviour: timestamp-required` on the image alone.

**Pros:** Keeps the image's own tags as the source.

**Cons:** With no date from ghcr.io, Renovate would never offer the image, so the group
would bump the client alone, as #116 did.

## Decision

Option 2. Renovate tracks each server's tag as the release its client image installs, so
one version and one wait set both pins; Option 3 would stop the image from moving at all.

## Consequences

- Omnigent's `DEFAULT_IMAGE` annotation names `datasource=pypi depName=omnigent`, and
  its group rule matches `omnigent` alone.
- A release whose image is missing reaches users as a failed server start, not a failed
  pull request.
- A server image's tag history, including any `.dev` or `rc` tags, no longer matters to
  Renovate.
- A server whose image tag doesn't follow its client's version, or that has no client
  pin, can't use this pattern and needs its own decision.

[Dockerfile]: ../../images/omnigent-claude.Dockerfile
[omnigent]: ../../src/paddock/agents/omnigent/__init__.py
[renovate]: ../../renovate.json
