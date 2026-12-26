The ``claude`` Agent
====================

Runs `Claude Code <https://claude.com/claude-code>`__ in the container. It is the
default :ref:`agent <usage-configuration-agent>`, so a config that sets only an
:ref:`image <usage-configuration-image>` with Claude Code installed is enough:

.. code:: toml

   image = "paddock-claude:latest"

What paddock runs
-----------------

- **The command:** ``claude``, followed by a :ref:`new session ID
  <usage/agents/claude:Resuming a session>` on most runs, your :ref:`extra_args
  <usage/agents/claude:Arguments on every run>` and anything after ``--``. The image
  needs ``claude`` on its ``PATH``; see :doc:`Custom Docker Images
  </usage/docker-images>`.
-  **The container:** ``paddock-<workdir name>-claude``, removed when Claude Code exits.
- **No server.** Claude Code runs whole in the one container, so none of the
  :ref:`agents.\<name>.server <usage-configuration-agentsnameserver>` settings apply to
  it.

What persists between runs
--------------------------

paddock mounts two paths from your home directory, both read-write, so the container
shares your host's Claude Code state rather than keeping its own:

.. list-table::
   :header-rows: 1

   * - Host
     - Container
     - Holds
   * - ``~/.claude``
     - ``/root/.claude``
     - Claude Code's config directory, so settings and sign-in carry over.
   * - ``~/.claude.json``
     - ``/root/.claude.json``
     - Onboarding and account state.

``~/.claude.json`` is mounted only if it exists as a file when paddock starts; until
then, runs start at onboarding.

The mount pins the file as it was when the container started, and Claude Code on the
host replaces the file on each save. Run both at once and the container reads stale
state, and what it writes to the file is lost.

Resuming a session
------------------

Unless your arguments rule it out, as listed below, paddock starts Claude Code with a
new ``--session-id``, so ``paddock`` runs ``claude --session-id <new ID>``. A dry run
prints one too, so its ``docker run`` command differs each time. When Claude Code exits,
paddock prints the command that resumes that session, ending in ``-- --resume <ID>``;
see :ref:`Markers and the resume hint <usage/configuration:Markers and the resume
hint>`.

If you name the session by its ID, with ``--resume``, ``-r`` or ``--session-id``,
paddock prints the hint for that session. A run started from paddock's own hint
therefore ends with the same hint.

Some runs :ref:`never get a hint <usage/configuration:Markers and the resume hint>`,
whatever the agent. paddock also prints none in these cases:

- **You quit a new session before your first message.** Claude Code has saved no session
  to resume.
- **Your own arguments choose the session without settling its ID.** This applies to
  arguments in ``extra_args`` as well as after ``--``. They leave the ID open if they
  include ``--continue``, ``-c``, ``--from-pr`` or ``--teleport``, ``-c`` or ``-r``
  joined to other text, as in ``-cp`` or ``-r<ID>``, more than one flag that chooses a
  session, ``--fork-session`` beside such a flag, or ``--resume`` with no value or with a
  session's name.
- **Your first argument is a subcommand or a one-word prompt.** Claude Code recognises
  some subcommands, such as ``logs`` and ``rm``, only as its first argument, so paddock
  puts no ``--session-id`` before a single lower-case word. It can't tell
  ``paddock -- hi`` from a subcommand: to get a hint, write a prompt of two or more
  words, in quotes, as in ``paddock -- "say hi"``.
- **You passed** ``--bg``, ``--background``, ``--cloud``, ``--environment`` **or**
  ``--pool``. Claude Code rejects or ignores a ``--session-id`` beside these, or runs the
  session in the cloud.
- **paddock can't find the session on your host.** It looks for the session's transcript
  under ``~/.claude/projects``. It finds none if you mount another directory at
  ``/root/.claude/projects``, or if your user can't open the directory that holds the
  transcript. The second can happen under rootful Docker on Linux, where the container
  writes as root.

To resume without a hint, take the ID from the resume command Claude Code prints, and run
``paddock -- --resume <ID>`` with your usual paddock flags.

If you set :ref:`extra_args <usage/agents/claude:Arguments on every run>`, they come
before anything after ``--``, so a subcommand there is no longer Claude Code's first
argument. Claude Code then takes ``logs``, ``rm`` and the like as a prompt. Run those as
a replacement command instead, which leaves ``extra_args`` out:
``paddock claude logs <ID>``.

Building the image
------------------

When paddock :ref:`builds the image <usage-configuration-builddockerfile>`, it passes
the build argument ``AGENT=claude``. The bundled ``images/claude.Dockerfile`` installs
Claude Code for that value, at the version its ``CLAUDE_CODE_VERSION`` argument pins;
see `Docker Image <https://phx-paddock.readthedocs.io/en/latest/#docker-image>`__. A
:ref:`build.args.AGENT <usage-configuration-buildargs>` of your own overrides it, and a
Dockerfile without ``ARG AGENT`` ignores it.

Arguments on every run
----------------------

Set arguments Claude Code should get on every run under ``[agents.claude]``:

.. code:: toml

   [agents.claude]
   extra_args = ["--verbose"]

``paddock -- "fix it"`` then runs ``claude --session-id <new ID> --verbose "fix it"``.
Your arguments come before anything after ``--``, so don't end the list with an option
whose value is optional, such as ``--resume``: Claude Code would take your prompt as its
value. Pass those after ``--`` instead: ``paddock -- --resume``.

:ref:`agents.\<name>.extra_args <usage-configuration-agentsnameextra_args>` covers how
sources combine, how to clear the list for one project, and what a project file may set.
