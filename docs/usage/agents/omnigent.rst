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
   - **Every client shares one Omnigent config directory.** An agent can read the secrets
     you gave ``omnigent setup``, and change the config every other project uses.

   Run this agent only in projects you would let reach each other.

Omnigent support is a beta in this release, developed against Omnigent 0.23.0. Checked
by hand, not in CI:

- On Docker 29.10.2 (``docker --version``) on Docker Desktop for macOS, once, on 29 December
  2026, with Omnigent 0.26.0 and Claude Code 2.1.352: paddock starting the
  published server image and clients from the bundled image, full turns, ``omnigent setup``
  reaching a second project, two clients at once, the resume hint (after ``/clear`` too),
  and resuming a conversation, including from another :ref:`run directory <usage/agents/omnigent:Signing in and where state lives>`.
- On rootful Docker on Linux: paddock's account and run-directory handling, against a
  pip-installed server and a stub in place of the client.

Not yet exercised:

- a full turn on rootful Docker on Linux;
- the 0.26.0 server opening a database that an older server wrote;
- the server renaming a host from an earlier version of paddock to ``paddock-<n>``;
- sessions long enough for a token to be refreshed.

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

You can skip Omnigent's own setup: a client works with Claude Code's ``/login`` alone,
as in :ref:`The first run <usage/agents/omnigent:The first run>`. Run setup only to
choose model providers and credentials for Omnigent itself.

Setup runs in a client's container. Quit every other client first, since two that write
the config at the same time can lose a change. Then, in a project whose config chooses
this agent:

.. code:: bash

   paddock omnigent setup

If you choose the agent by flags, pass them here too:

.. code:: bash

   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:latest omnigent setup

``omni setup`` in place of ``omnigent setup`` does the same. Setup writes your choices
to ``config.yaml``, and any secret you give it to ``secrets.json``, in a :ref:`config
directory <usage/agents/omnigent:Signing in and where state lives>` that every client
shares. You run it once: it applies to every later run, in every project.

If you have already signed in with ``/login``, setup may need nothing from you. In the one
test of this, it found that sign-in and wrote its config without asking for a secret. If
yours does the same and you have no other provider to add, choose **Quit**.

.. warning::

   **A browser sign-in that returns to** ``localhost`` **can't finish**

   This affects ``omnigent setup``, not Claude Code's ``/login``. The client's container
   publishes no ports, so your browser can't reach the address the provider sends it
   back to. Where the provider takes an API key or a token, give setup that instead.

If you used this agent with paddock 2.0.0b1, its server and client images hold an older
Omnigent, and its setup went to a single run directory. After you upgrade paddock:

1. Quit every client. This command lists any still running:

   .. code:: bash

      docker ps --filter name=omnigent-claude

2. Remove the old server, which paddock never stops by itself. The next run creates one at
   the new release:

   .. code:: bash

      docker rm -f paddock-server-omnigent

   Your conversations, the server's account and your Claude Code sign-in are in Docker
   volumes, which this command leaves alone. Keep ``account.json``, which holds the
   account's password: the new server can't replace a lost one. See :ref:`The server and
   its web interface <usage/agents/omnigent:The server and its web interface>`.

   Whether the new server can open the old server's database is untested. Back the
   database up before your next run, while no server is writing to it:

   .. code:: bash

      docker run --rm -v paddock-server-omnigent-data:/data:ro -v "$PWD":/backup busybox:1.36 tar czf /backup/omnigent-data.tgz -C /data .

   This writes a copy of the server's data volume to ``omnigent-data.tgz`` in the current
   directory.

   The backup is the only way back to 2.0.0b1 with your data: the new server
   changes the database's schema when it starts, and the old server then refuses to open
   it. This comes from reading Omnigent's source, not from a test.

3. In your checkout of paddock, check out the tag of the version you installed, which
   ``paddock --version`` prints, and rebuild the client's image. The old image has no
   ``omni`` command.

   .. code:: bash

      git fetch --tags
      git checkout <version>
      docker build -t paddock-omnigent-claude:latest -f images/omnigent-claude.Dockerfile images

4. If you had run ``omnigent setup`` and still want the providers or credentials you gave
   it, run it once more, as above: paddock doesn't copy the old config across. ``/login``
   alone needs no setup.

The old setup's ``config.yaml`` and ``secrets.json`` stay in
``~/.local/state/paddock/omnigent/runs/<n>/``, or in
``$XDG_STATE_HOME/paddock/omnigent/runs/<n>/`` if that variable is set, until you delete
them:

- Delete ``secrets.json`` once you have run setup again, or decided not to.
- Keep ``config.yaml`` until ``runs/<n>.host.json`` exists beside the directory. paddock
  takes the host ID from the old file when it writes that one.

Under rootful Docker on Linux, deleting them may need ``sudo``.

``paddock --dry-run``, in the project, checks the config without starting anything and
prints the commands a real run would execute: the server's, unless a server is already
running, then the client's:

::

   docker run -d --name paddock-server-omnigent --network paddock-server-omnigent … -p 127.0.0.1::8000 -e DATABASE_URL=sqlite:////data/omnigent.db -e OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD -e OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME=paddock-admin -e PADDOCK_SERVER_SECRET -v paddock-server-omnigent-data:/data:rw ghcr.io/omnigent-ai/omnigent-server:<version>
   Dry run: skipped the client's run preparation; its mounts and per-run environment are not shown
   docker run --rm -it --name paddock-widgets-omnigent-claude --workdir=/home/alice/code/widgets -v /home/alice/code/widgets:/home/alice/code/widgets:rw -v paddock-client-claude-config:/root/.claude:rw --network paddock-server-omnigent -e CLAUDE_CONFIG_DIR=/root/.claude -e OMNIGENT_CONFIG_HOME=/root/.omnigent-config -e OMNIGENT_DISABLE_KEYRING=1 -e OMNIGENT_NO_UPDATE_CHECK=1 paddock-omnigent-claude:latest omnigent claude --server http://paddock-server-omnigent:8000

A variable printed without a value is a secret paddock passes through the environment.
The middle line marks what a dry run leaves out. A real run also signs in to the server,
takes a :ref:`run directory <usage/agents/omnigent:Signing in and where state lives>`,
and adds these to the client's command:

- the run directory, ``-v <run directory>:/root/.omnigent:rw``;
- the shared config directory, ``-v <config directory>:/root/.omnigent-config:rw``;
- the Omnigent host the run directory stands for, ``-e OMNIGENT_HOST_ID=<ID>`` and
  ``-e OMNIGENT_HOST_NAME=paddock-<n>``.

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
- its run directory, holding the token it signs in to the server with;
- Omnigent's config directory, shared by every project. Its ``secrets.json`` holds the
  secrets you gave ``omnigent setup``, in plain text, and the agent can read and change
  them.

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
   * - ``runs/1.host.json``, ``runs/2.host.json``, …
     - The ID and name of the Omnigent host each run directory stands for. No client
       mounts these files.
   * - ``config/``
     - What ``omnigent setup`` writes: ``config.yaml``, ``secrets.json`` and a few smaller
       files. Every client mounts it at ``/root/.omnigent-config``.
   * - ``account.lock``, ``runs/<n>.lock``
     - Lock files, which hold nothing.

Each run signs in to the server from the host, through its loopback port, with the
password in ``account.json``, and writes the token it gets into its run directory. The
token lasts eight hours, and comes with a refresh token, good for up to thirty days,
that the client uses by itself. Anything running as you on the host can read
``account.json`` and the ``auth_tokens.json`` paddock writes.

A run takes the lowest-numbered run directory that no other paddock process holds and no
running container mounts, so the directories number as many as the most runs you have
had open at once. Each one is a host on the Omnigent server, named ``paddock-<n>`` after
the directory: a run in ``runs/2`` is ``paddock-2``. The server has no way to delete a
host.

.. caution::

   **Two clients can overwrite each other's config**

   Every client can read and write ``config/``, ``secrets.json`` included. When two write
   the config at the same time, during setup or a run, one change can be lost. Quit the
   other clients before you run ``omnigent setup``.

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
quit and restart them. The accounts and your sign-in are in the volumes, which recreating
the server leaves alone. Keep ``account.json`` too, since it holds the account's password.
Whether a newer server can open an older one's database is untested.

The server publishes port 8000 on your machine's loopback address only, at a port Docker
assigns; each run logs it as ``Server: omnigent (http://127.0.0.1:<port>)``. Omnigent's
web interface is at that address; ``docker port paddock-server-omnigent 8000`` prints it
again. Sign in as ``paddock`` with the password in ``account.json``. To fix the port, set
it and recreate the server:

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
account. Your Claude Code sign-in is in the other volume, and survives.

For the other messages a run can stop with, see :ref:`Agent servers
<usage/configuration:Agent servers>` under Troubleshooting in the configuration
reference.

The client's image
------------------

The client's :ref:`image <usage-configuration-image>` needs ``omnigent`` and ``claude``
on its ``PATH``, with tmux, which Omnigent runs Claude Code in, and git. The bundled
Dockerfile installs all four whatever its ``AGENT`` argument says, each at the version
its build arguments pin, and links Omnigent's other name, ``omni``, onto the ``PATH``;
see `Docker Image <https://phx-paddock.readthedocs.io/en/latest/#docker-image>`__.

paddock sets these variables in the client:

.. list-table::
   :header-rows: 1

   * - Variable
     - Effect
   * - ``CLAUDE_CONFIG_DIR=/root/.claude``
     - Claude Code keeps its config in the shared volume.
   * - ``OMNIGENT_CONFIG_HOME=/root/.omnigent-config``
     - Omnigent keeps its config in the shared config directory.
   * - ``OMNIGENT_DISABLE_KEYRING=1``
     - Omnigent keeps secrets in ``secrets.json``, never in a keyring inside the
       container.
   * - ``OMNIGENT_HOST_ID``, ``OMNIGENT_HOST_NAME``
     - The client is the Omnigent host its run directory stands for.
   * - ``OMNIGENT_NO_UPDATE_CHECK=1``
     - Omnigent doesn't check for updates, so the image's pinned version stays in use.

Telemetry and Omnigent's other defaults are left as Omnigent ships them.

Arguments and mounts
--------------------

Arguments for every run go under the client's name, and one-off arguments after ``--``.
Both follow the ``--server`` flag paddock adds:

.. code:: toml

   [agents.omnigent-claude]
   extra_args = ["--example"]

``paddock`` then runs ``omnigent claude --server http://paddock-server-omnigent:8000
--example``, where ``--example`` stands for an argument of Omnigent's. See
:ref:`agents.\<name>.extra_args <usage-configuration-agentsnameextra_args>` for how
sources combine.

Do not mount anything at ``/root/.claude``, ``/root/.omnigent`` or
``/root/.omnigent-config``. paddock mounts Claude Code's config volume, the run directory
and Omnigent's config directory there, and Docker refuses a :ref:`volumes
<usage-configuration-volumes>` entry at any of these paths as a duplicate, so the host's
``~/.claude`` cannot stand in for the config volume. A top-level entry written for the
``claude`` agent does this in an Omnigent project:

::

   docker: Error response from daemon: Duplicate mount point: /root/.claude

The client cannot run without its server, and a paired run joins the server's network;
:ref:`the opencode agent's page <usage/agents/opencode:Arguments and commands>`
describes both stops.

Resuming a session
------------------

Omnigent calls a session a conversation, and the server keeps a record of each one. When
you quit, paddock asks the server which conversation the run used, and prints the command
that resumes it:

::

   Resume with paddock, not the agent's own command:
   paddock --agent=omnigent-claude -- --resume <ID>

The flags before ``--`` are the ones you typed, so ``--agent`` is missing when your
config chooses the agent; see :ref:`Markers and the resume hint
<usage/configuration:Markers and the resume hint>`. The run that resumes a conversation
may take a different run directory from the one that started it: the conversation still
opens with its messages. That has been tested once, with the versions at the top of this
page.

Run the command in the project the conversation was started in: Claude Code exits when
asked to resume a session from another directory. In another project, Omnigent may first
show a menu that offers **Move conversation to** that project's directory, or **Leave**.
**Move conversation to** may already be highlighted, so don't press Enter yet. Press the
down arrow until **Leave** is highlighted, then press Enter. A ``Preparing Claude...``
spinner below the menu can make it look stuck, but it is still waiting for your choice.

**Leave** cancels the resume: Omnigent prints ``Error: Resume cancelled.`` and exits with
code 1, and paddock prints the hint again. Then run the command in the original project.

**Leave** also prints a line about a "runner tunnel rejection (HTTP 401)" that suggests
``omnigent stop``. Ignore it: the server rejected nothing.

Your arguments decide which conversation the hint names. Those in ``extra_args`` count as
well as those after ``--``, but not any after a second ``--``, which Omnigent passes to
Claude Code. There are two cases:

- **You name no conversation.** The hint names the one the run started, even if you quit
  before your first message. If you used ``/clear``, which starts a new conversation, it
  names the newest.
- **You name one by its ID**, with ``--resume``, ``-r`` or ``--session``. The hint repeats
  that ID, even if you used ``/clear`` during the run. A run started from paddock's own
  hint therefore ends with the same hint.

To continue a conversation without its ID, run paddock with your usual flags and
``-- --resume``, and choose from Omnigent's picker. Use it to return to the newest
conversation after ``/clear`` in a run you resumed by ID. The picker lists only the
conversations of one host, the one this run's run directory registers as. Once a run has
ended, resuming its conversation from another run directory moves the conversation to that
directory's host. So look for it from the run directory that last resumed it, not
the one that started it.

If a conversation is missing from the picker, quit the other clients and try again: the
run then takes ``runs/1``. If it is still missing, try again with one other client open, so
that the run takes ``runs/2``, and so on for each further run directory you have. If you
know the conversation's ID, resume it by ID instead, which doesn't depend on the run
directory.

When you quit a new conversation, Omnigent prints a resume command of its own first,
``omnigent claude --server <URL> --resume <ID>``. Don't run it on your host: its URL works
only inside a container on the server's network. If paddock then prints no hint, use the
ID from Omnigent's command in ``paddock -- --resume <ID>``, with your usual paddock
flags.

Some runs :ref:`never get a hint <usage/configuration:Markers and the resume hint>`,
whatever the agent. paddock also prints none in these cases:

- **You chose from Omnigent's picker**, with ``--resume`` or ``-r`` and no ID.
- **You passed more than one of these flags**, or joined the ID to ``-r``, as in
  ``-r<ID>``.
- **The run started more than one conversation** other than with ``/clear``, for example
  because you started another on its host from the server's web interface.
- **The server shows no conversation started during the run.** The client stopped before
  it started one, or the server's clock is behind your machine's, which can happen on
  Docker Desktop. It can also happen if this run lost its connection to the server and
  another run then resumed the conversation. That last case comes from reading Omnigent's
  source, not from a test.
- **The server can't confirm the conversation.** It has stopped, doesn't answer, refuses
  the password in ``account.json``, or has no conversation with the ID you gave.
- ``account.json`` **is missing or unreadable**, so paddock can't sign in to ask.

Removing everything
-------------------

Quit every client first, since a running one holds the config volume. Then:

.. code:: bash

   # The server and its network
   docker rm -f paddock-server-omnigent
   docker network rm paddock-server-omnigent
   # The server's database, and Claude Code's config with your sign-in
   docker volume rm paddock-server-omnigent-data paddock-client-claude-config
   # The account's password, the run directories and their host identity files, and the
   # shared config with the secrets you gave omnigent setup. If XDG_STATE_HOME is set,
   # they are under "$XDG_STATE_HOME/paddock/omnigent" instead
   rm -rf ~/.local/state/paddock/omnigent
   # The images: the client's, under the tag you built, and the server's
   docker image rm paddock-omnigent-claude:latest
   docker image ls ghcr.io/omnigent-ai/omnigent-server

Remove the server's image by the tag the last command lists, then delete the ``agent``,
``image`` and ``build`` lines you added to your user config, and any
``[agents.omnigent.server]`` or ``[agents.omnigent-claude]`` table.

Under rootful Docker on Linux the ``rm -rf`` may need ``sudo``, for files a client left
in a run directory or the config directory as root.
