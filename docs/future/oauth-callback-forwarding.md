# Forward OAuth Callbacks into a Client During Sign-In

Many CLIs sign in through a loopback redirect: they listen on a fixed `localhost` port
and send the browser to the provider, which redirects back to that port. In a paddock
client the listener is inside the container and the browser is on the host, so the
redirect reaches nothing and the CLI times out (#126). Publishing the port would not
help: the Databricks CLI binds the container's loopback, which a published port does
not reach, and clients publish no ports.

Today's workaround is manual: while the CLI still waits, copy the failed redirect's URL
from the browser and replay it inside the client with
`docker exec <client> curl -s '<url>'`.

## Suggested change

Decided by the maintainer: forward the callback ports only while `paddock login`
(`cli-subcommands.md`) runs a client's sign-in. During an ordinary run the ports stay
closed.

Proposed in the design the maintainer reviewed for #126, and not reopened since:

- **A relay container in the client's network namespace**, started with
  `docker run --rm -i --network container:<client>`, so it reaches a listener bound to
  the client's loopback and needs nothing added to the client's image. Paddock listens
  on the host's `127.0.0.1:<port>` and copies bytes both ways through it. This form is
  untested.
- **Loopback only** on the host, as servers publish their ports (ADR 019). Anything on
  the host can still connect to the port while the sign-in runs, which is accepted.
- **Ports read only from the user config's global section**, as
  `agents.<name>.server` is (ADR 019). `agents` is one allowlist directive (ADR 017),
  so an allowlisted project file could otherwise make paddock listen on a host port.
  #126 suggests the key `agents.<name>.callback_ports`.
- **No default ports on agent classes**, for the same reason: an allowlisted project
  file can choose the agent.
- **A port already in use** on the host draws a warning and is skipped, and the user
  falls back to the manual replay. The redirect URI fixes the port, so the host port
  must equal the container's, and a second sign-in wanting the same port cannot be
  given another.

It adds a host-side listener to a client's sign-in, where today only a server publishes
a port, so it needs an ADR.

## Open questions

- What image the relay runs: `socat` in a small pinned image, or the client's own image
  with a Python relay. #126's test reached a loopback listener with a Python socket
  relay through `docker exec -i`, the mechanism the relay container replaces. The
  obvious bash `/dev/tcp` relay hangs, since non-interactive bash gives its background
  `cat` `/dev/null` as stdin.
- Whether the `databricks` CLI gains a sign-in that needs no local browser, which would
  remove the need for Databricks.

## Why deferred

It waits on subcommands: the maintainer wants the ports open only during `paddock login`,
never during an ordinary run. Raised as #126 while setting up Omnigent's Databricks
routing (#125).
