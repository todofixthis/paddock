The ``omnigent-claude`` Agent
=============================

Runs `Claude Code <https://claude.com/claude-code>`__ under `Omnigent
<https://github.com/omnigent-ai/omnigent>`__, which coordinates coding agents through
one server that their hosts connect to. paddock runs it in two containers:

- **A server**, ``paddock-server-omnigent``, which only coordinates: it runs none of the
  agent's tools and mounts nothing of yours. paddock starts one on first use, and every
  project shares it from then on.
- **A client** per run, ``paddock-<workdir name>-omnigent-claude``, which runs
  ``omnigent claude``. It holds the project, Claude Code and its sign-in, and every
  process the agent starts, and is removed when you quit.

.. caution::

   **Projects are not isolated from one another**

   The sandbox still separates the agent from your host: it reaches only what the
   client's container mounts. It does not separate one project's agent from another's:

   - **Every client signs in to the server as one account.** An agent in one project can
     run a shell in another project's running session, with that project's workdir and
     mounts.
   - **Every client shares one Claude Code config volume.** An agent can read other
     projects' transcripts there, and write settings and hooks that take effect in every
     later session, in any project.

   Run this agent only in projects you would let reach each other.

Omnigent support is a beta in this release, developed against Omnigent 0.23.0. Checked
by hand, not in CI:

- On Docker Desktop for macOS (Apple silicon): the published server image and a full
  turn through ``omnigent claude``, with the containers set up by hand as paddock sets
  them up, before paddock's own support was written.
- On rootful Docker on Linux: paddock's account and run-directory handling, against a
  pip-installed server and a stub in place of the client.

Not yet exercised: paddock itself starting the published server image and a real
client, the bundled image beyond CI's build and smoke test, a full turn on
rootful Docker on Linux, and sessions long enough for a token to be refreshed.

A run with this agent needs Docker Engine 25.0 or newer, client and daemon, as any agent
with a server does.

Setting up
----------

Build the client's image from the bundled ``images/omnigent-claude.Dockerfile``, in a
checkout of `paddock <https://github.com/todofixthis/paddock>`__:

.. code:: bash

   docker build -t paddock-omnigent-claude:latest -f images/omnigent-claude.Dockerfile images

Then choose the agent and name the image for each project that is to use it, in your
user config (``~/.config/paddock/config.toml``). The key is the project's path, written
in full:

.. code:: toml

   [projects."/home/alice/code/widgets"]
   agent = "omnigent-claude"
   image = "paddock-omnigent-claude:latest"

For one run, pass ``--agent=omnigent-claude --image=paddock-omnigent-claude:latest``
instead. The same two keys at the top level of the file switch every project to
Omnigent, and so let every project reach every other.

The server needs no settings: it has a default image, Omnigent's published
``ghcr.io/omnigent-ai/omnigent-server`` at the release the bundled Dockerfile installs,
and no mounts.

If a :ref:`build.dockerfile <usage-configuration-builddockerfile>` applies to the
project, it must be ``images/omnigent-claude.Dockerfile``. paddock passes each build
``AGENT=omnigent-claude``, which the bundled ``claude.Dockerfile`` rejects, failing the
build with ``Unknown agent: omnigent-claude``. Set the project's own:

.. code:: toml

   [projects."/home/alice/code/widgets".build]
   dockerfile = "~/src/paddock/images/omnigent-claude.Dockerfile"

``paddock --dry-run``, in the project, checks the config without starting anything and
prints the commands a real run would execute: the server's, unless a server is already
running, then the client's:

::

   docker run -d --name paddock-server-omnigent --network paddock-server-omnigent … -p 127.0.0.1::8000 -e DATABASE_URL=sqlite:////data/omnigent.db -e OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD -e OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME=paddock-admin -e PADDOCK_SERVER_SECRET -v paddock-server-omnigent-data:/data:rw ghcr.io/omnigent-ai/omnigent-server:<version>
   Dry run: skipped the client's run preparation; its mounts are not shown
   docker run --rm -it --name paddock-widgets-omnigent-claude --workdir=/home/alice/code/widgets -v /home/alice/code/widgets:/home/alice/code/widgets:rw -v paddock-client-claude-config:/root/.claude:rw --network paddock-server-omnigent -e CLAUDE_CONFIG_DIR=/root/.claude -e OMNIGENT_NO_UPDATE_CHECK=1 paddock-omnigent-claude:latest omnigent claude --server http://paddock-server-omnigent:8000

A variable printed without a value is a secret paddock passes through the environment.
The middle line marks what a dry run leaves out: a real run signs in to the server and
adds one more mount to the client, ``-v <run directory>:/root/.omnigent:rw``. A dry run
does neither, so it cannot show which :ref:`run directory
<usage/agents/omnigent:Signing in and where state lives>` the run would get.

The first run
-------------

Run ``paddock`` in a project. It starts the server, waits up to 30 seconds for it to
answer, logs ``Server: omnigent (http://127.0.0.1:<port>)``, creates its account on the
server, then starts the client.

Claude Code starts logged out. Type ``/login`` inside it and follow its prompts. The
sign-in is stored in a Docker volume, so later runs, in any project, start signed in.

Your host's Claude Code config is not used: neither ``~/.claude`` nor ``~/.claude.json``
is mounted, so settings, plugins, sessions and sign-in are separate from the host's and
from the :doc:`claude agent's </usage/agents/claude>`.

What the agent can reach
------------------------

The agent works in the client's container, so it reaches what that container mounts:

- the workdir, read-write, at the same path as on the host;
- your top-level :ref:`volumes <usage-configuration-volumes>`;
- Claude Code's config volume, shared by every project;
- its run directory, holding the token it signs in to the server with.

It also reaches the server, over the server's Docker network, as the account every
client shares: hence the caution at the top of this page.

The server's admin password never reaches a client, so an agent cannot create or remove
accounts.

Signing in and where state lives
--------------------------------

paddock keeps state in two Docker volumes and one directory on your host.

.. list-table::
   :header-rows: 1

   * - Volume
     - Mounted in
     - At
     - Holds
   * - ``paddock-server-omnigent-data``
     - the server
     - ``/data``
     - The server's database, ``omnigent.db``, which holds its accounts.
   * - ``paddock-client-claude-config``
     - every client
     - ``/root/.claude``
     - Claude Code's config directory (``CLAUDE_CONFIG_DIR``): settings, hooks,
       transcripts and your sign-in, shared by every project.

The state directory is ``$XDG_STATE_HOME/paddock/omnigent/``, by default
``~/.local/state/paddock/omnigent/``. paddock creates it with mode ``0700`` and its
credential files with mode ``0600``:

.. list-table::
   :header-rows: 1

   * - Path
     - Holds
   * - ``account.json``
     - The username, ``paddock``, and password of the one account every client signs in
       to the server as, in plain text.
   * - ``runs/1``, ``runs/2``, …
     - Run directories. Each run mounts one at ``/root/.omnigent``. It holds
       ``auth_tokens.json``, the server token paddock writes for that run, and whatever
       Omnigent keeps there itself.
   * - ``account.lock``, ``runs/<n>.lock``
     - Lock files, which hold nothing.

Each run signs in to the server from the host, through its loopback port, with the
password in ``account.json``, and writes the token it gets into its run directory. The
token lasts eight hours, and comes with a refresh token, good for up to thirty days,
that the client uses by itself. Anything running as you on the host can read these
files.

A run takes the lowest-numbered run directory that no other paddock process holds and no
running container mounts, so the directories number as many as the most runs you have
had open at once. The server records a host for each one and has no way to delete it.

Keep ``account.json``. If it is lost, the next run resets the account's password, which
signs out every running client, and that works only while the server's container is the
one that created the database; after that, see :ref:`Recovering from a sign-in error
<usage/agents/omnigent:Recovering from a sign-in error>`. Two Docker daemons used from
one host account share the state directory, and their servers would reset the password
in turn.

``docker volume prune -a`` removes either volume when no container holds it. The config
volume goes whenever no client is running: ``/login`` again on the next run. The data
volume goes only once the server has been removed, and the next run then creates a new
server and a new account by itself.

Two clients at once
-------------------

Start paddock in a second project, or in a second terminal in the same project, while
the first is running: each run gets a run directory and a container of its own, and both
connect to the one server. A second container in one project takes a numeric suffix,
``paddock-widgets-omnigent-claude-1``.

The server and its web interface
--------------------------------

The server follows :ref:`the lifecycle every server does <usage/agents/opencode:The
server's lifecycle>`, under the name ``paddock-server-omnigent``: started on first use,
never stopped by paddock, shared by every project, and recreated when found stopped. A
run that finds its image or port different from your config uses it as it is and warns,
naming the command that recreates it. That happens after a paddock upgrade that moves
the default image; rebuild the client's image then too, so the two stay at one release.

``docker rm -f paddock-server-omnigent`` cuts every running client off from the server.
Whether a client recovers once the next run has created a new server is untested, so
quit and restart them. The accounts and your sign-in are in the volumes and carry
across, as long as ``account.json`` is intact.

The server publishes port 8000 on your machine's loopback address only, at a port Docker
assigns; each run logs it as ``Server: omnigent (http://127.0.0.1:<port>)``. Omnigent's
web interface is at that address; ``docker port paddock-server-omnigent 8000`` prints it
again. Sign in as ``paddock`` with the password in ``account.json``. To fix the port, set it and recreate the server:

.. code:: toml

   [agents.omnigent.server]
   port = 8000

:ref:`agents.\<name>.server <usage-configuration-agentsnameserver>` covers the server's
other settings, such as an ``image`` of your own. They go under the server's name,
``omnigent``, not the client's.

Recovering from a sign-in error
-------------------------------

A run stops with this when the server accepts neither the password in ``account.json``
nor the admin password paddock would reset it with:

::

   [agent.server] paddock cannot sign in to the Omnigent server as its "paddock" account, and cannot repair the account: the server was recreated since its data was made, so paddock no longer holds its admin password. Remove the server and its data, then run again: docker rm -f paddock-server-omnigent && docker volume rm paddock-server-omnigent-data

It means ``account.json`` was lost, or belongs to another server, and the server's
container has been recreated since its database was made: the admin password is fixed
when the database is created, and paddock mints a new one with each container.

Run the printed command. It cuts every running client off and discards the server's own
data: its accounts and its session records. The next run creates a new server and
account. Your Claude Code
sign-in is in the other volume, and survives.

For the other messages a run can stop with, see :ref:`Agent servers
<usage/configuration:Agent servers>` under Troubleshooting in the configuration
reference.

The client's image
------------------

The client's :ref:`image <usage-configuration-image>` needs ``omnigent`` and ``claude``
on its ``PATH``, with tmux, which Omnigent runs Claude Code in, and git. The bundled
Dockerfile installs all four whatever its ``AGENT`` argument says, each at the version
its build arguments pin; see `Docker Image
<https://phx-paddock.readthedocs.io/en/latest/#docker-image>`__.

paddock sets two variables in the client: ``CLAUDE_CONFIG_DIR=/root/.claude``, and
``OMNIGENT_NO_UPDATE_CHECK=1``, which turns off Omnigent's update check so that the
image's pinned version stays in use. Telemetry and Omnigent's other defaults are left as
Omnigent ships them.

Arguments and mounts
--------------------

Arguments for every run go under the client's name, and one-off arguments after ``--``.
Both follow the ``--server`` flag paddock adds:

.. code:: toml

   [agents.omnigent-claude]
   extra_args = ["--example"]

``paddock`` then runs ``omnigent claude --server http://paddock-server-omnigent:8000
--example``, where ``--example`` stands for an argument of Omnigent's. See :ref:`agents.\<name>.extra_args
<usage-configuration-agentsnameextra_args>` for how sources combine.

paddock prints no :ref:`resume hint <usage/configuration:Markers and the resume hint>`
after a run with this agent.

Do not mount anything at ``/root/.omnigent`` or ``/root/.claude``. paddock mounts the
run directory and the config volume there, and Docker refuses a :ref:`volumes
<usage-configuration-volumes>` entry at either path as a duplicate, so the host's
``~/.claude`` cannot stand in for the config volume. A top-level entry written for the
``claude`` agent does this in an Omnigent project:

::

   docker: Error response from daemon: Duplicate mount point: /root/.claude

The client cannot run without its server, and a paired run joins the server's network;
:ref:`the opencode agent's page <usage/agents/opencode:Arguments and commands>`
describes both stops.

Removing everything
-------------------

Quit every client first, since a running one holds the config volume. Then:

.. code:: bash

   # The server and its network
   docker rm -f paddock-server-omnigent
   docker network rm paddock-server-omnigent
   # The server's database, and Claude Code's config with your sign-in
   docker volume rm paddock-server-omnigent-data paddock-client-claude-config
   # The account's password and the run directories. If XDG_STATE_HOME is set, they are
   # under "$XDG_STATE_HOME/paddock/omnigent" instead
   rm -rf ~/.local/state/paddock/omnigent
   # The images: the client's, under the tag you built, and the server's
   docker image rm paddock-omnigent-claude:latest
   docker image ls ghcr.io/omnigent-ai/omnigent-server

Remove the server's image by the tag the last command lists, then delete the ``agent``,
``image`` and ``build`` lines you added to your user config, and any
``[agents.omnigent.server]`` or ``[agents.omnigent-claude]`` table.

Under rootful Docker on Linux the ``rm -rf`` may need ``sudo``, for files a client left
in a run directory as root.
