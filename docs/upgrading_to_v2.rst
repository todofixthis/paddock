Upgrading to paddock v2
=======================

This page covers every change in paddock 2 that can stop a configuration or an
install that worked under paddock 1.1. Each section starts with the error you
see, so search this page for the text paddock or your installer printed. Breaking
changes released later in the 2.x line get their own section here, headed by the
version that introduced them.

If you set ``project_toml = true`` in your allowlist, read :ref:`the section on
project files <upgrading-project-toml>` even though nothing fails: the upgrade
widens what that grant lets a project file do.

Your installer can't resolve paddock 2
--------------------------------------

paddock 2 needs ``phx-filters`` 4 (it needed 3) and ``phx-class-registry`` 6 (it
needed 5). If you install paddock into an environment that pins either package
to its old major, the resolver stops. uv prints:

.. code-block:: text

   error: No solution found when resolving dependencies
     cause: Because phx-paddock>=2.0.0b1 depends on phx-filters>=4.0.0b1,<5 and you require phx-paddock==2.0.0b1, we can conclude that you require phx-filters>=4.0.0b1,<5.
            And because you require phx-filters<4, we can conclude that your requirements are unsatisfiable.

To fix it, install paddock in an environment of its own, which also keeps its
dependencies away from your projects':

.. code-block:: bash

   uv tool install phx-paddock==2.0.0b1

While paddock 2 is in beta, name the version as above: without it, pip and uv
install paddock 1.1. The beta depends on a beta of ``phx-filters`` 4, which pip
and uv install with no extra flags.

If something else in the environment needs the old major, keep paddock 1.1 there
until that package supports the new one.

paddock ignores your config in ``~/.config/paddock``
----------------------------------------------------

.. code-block:: text

   Ignoring /home/alice/.config/paddock/config.toml because XDG_CONFIG_HOME is set; /home/alice/.local/config/paddock/config.toml does not exist, so no user config was read. Move /home/alice/.config/paddock/config.toml to /home/alice/.local/config/paddock/config.toml, or unset XDG_CONFIG_HOME.
   [final:image] Non-empty value expected.

With ``XDG_CONFIG_HOME`` set to somewhere other than ``~/.config``, paddock 2
reads only ``$XDG_CONFIG_HOME/paddock/config.toml``. paddock 1.1.0 fell back to
``~/.config/paddock/config.toml`` when that file was missing, with a deprecation
warning. ``--quiet`` hides the paddock 2 warning above, as it hid paddock 1.1's.
If you run with ``--quiet`` and set ``XDG_CONFIG_HOME``, check where your file
is before you rely on a run.

The run stops on ``[final:image]`` only if no other source sets ``image``.
Otherwise it goes ahead without anything else in your user config, including
your ``[projects]`` entries and allowlist grants, so paddock drops every key a
project file sets.

To fix it, move the file to the path the warning names. With the warning's
paths:

.. code-block:: bash

   mkdir -p /home/alice/.local/config/paddock
   mv /home/alice/.config/paddock/config.toml /home/alice/.local/config/paddock/config.toml

Alternatively, run paddock without ``XDG_CONFIG_HOME``, as in
``env -u XDG_CONFIG_HOME paddock``. Unsetting it in your shell profile moves the
config of every tool that reads it, not only paddock's.

.. warning::

   **A run without** ``XDG_CONFIG_HOME`` **reads only** ``~/.config/paddock/``

   Whichever fix you choose, every place you run paddock, such as an IDE, cron or
   ``sudo``, needs ``XDG_CONFIG_HOME`` set the same way. After you move the file,
   a run without the variable finds no user config and prints no warning about
   it.

A ``PADDOCK_*`` environment variable stops the run
--------------------------------------------------

.. code-block:: text

   [env:PADDOCK_BUILD_ARGS_NODE_VERSION] Unexpected key "PADDOCK_BUILD_ARGS_NODE_VERSION".

paddock 2 rejects every ``PADDOCK_*`` variable it does not support, and names the
variable in the error. paddock 1.1 accepted some unsupported names and passed
garbled values on:

- ``PADDOCK_BUILD_ARGS_<NAME>`` reached Docker as a nested value, such as
  ``--build-arg node={'version': '24'}`` for ``PADDOCK_BUILD_ARGS_NODE_VERSION=24``.
- ``PADDOCK_VOLUMES_<NAME>`` mounted a lower-cased relative path:
  ``PADDOCK_VOLUMES_TMP=/x`` mounted ``./tmp`` at ``/x``.
- ``PADDOCK_BUILD_ARGS`` was ignored.
- A misspelt name with an empty value, such as ``PADDOCK_IMGAE=``, was ignored.

For a ``PADDOCK_BUILD_ARGS`` variable or a misspelt name, unset the variable to
keep paddock 1.1's behaviour: none of them reached Docker as its name suggests.
For a ``PADDOCK_VOLUMES_<NAME>`` mount, or a build argument you now want to take
effect, unset the variable and move its value to a config file. Build arguments and volumes have no environment form, because a
variable name can't carry a Dockerfile ``ARG`` name or a host path faithfully.
For a volume, write the host path as absolute: paddock 1.1 resolved ``./tmp``
against the directory you ran paddock from.

.. code-block:: toml

   # ~/.config/paddock/config.toml, or a [projects."<path>"] entry
   [build.args]
   NODE_VERSION = "24"

   [volumes]
   "/home/alice/tmp" = "/x"

.. warning::

   **A moved build argument takes effect for the first time**

   ``NODE_VERSION = "24"`` overrides the Dockerfile's own default, which paddock
   1.1 kept because the garbled argument never matched it. The next build
   changes your image's Node.js version.

The :doc:`Configuration Reference </usage/configuration>` lists the variables
paddock supports under each directive.

A ``[projects]`` entry stops every run
--------------------------------------

.. code-block:: text

   [user:projects.~/code/widgets] Project key '~/code/widgets' can never match a workdir: use an absolute path with no '~', '.' or '..' segments and no doubled or trailing slash.

paddock matches a ``[projects]`` key against the workdir's resolved absolute path,
character for character. A key that starts with ``~``, is relative, ends in a
slash, or holds ``.``, ``..`` or ``//`` never matched in paddock 1.1 either, so
its settings never applied. paddock 2 stops the run instead of skipping the
entry silently.

To keep paddock 1.1's behaviour, delete the entry. To make it apply, re-key it
with the project directory's real path, which ``pwd -P`` prints from inside the
project:

.. code-block:: toml

   [projects."/home/alice/code/widgets"]
   image = "ubuntu:24.04"

A re-keyed entry starts to apply, so paddock checks its host paths on disk, and
they can raise new errors. While any key is bad, paddock reports no errors in the
values of other ``[projects]`` entries, so deleting one bad entry can reveal an
error in another.

In the other direction, paddock 2 checks host paths only in the entry for the
current workdir. A moved or deleted project no longer stops runs in every other
project.

A relative path names a different directory under ``--workdir``
---------------------------------------------------------------

.. code-block:: text

   [cli:volumes.cache] Path 'cache' does not exist or cannot be resolved (checked /home/alice/code/widgets/cache).

paddock 2 resolves every relative host path against the workdir: ``volumes``
keys, ``build.context`` and ``build.dockerfile``, from every source, the
command line and ``PADDOCK_*`` variables included. paddock 1.1 resolved them
against the shell's current directory.

Without ``--workdir``, the workdir is the current directory, so nothing changes.
With ``--workdir`` pointing somewhere else, a relative path now names a directory
under the workdir. The error above comes from
``paddock --workdir=/home/alice/code/widgets --volume=cache:/cache`` run from
``/home/alice``: paddock 1.1 mounted ``/home/alice/cache``.

To fix it, write the path as absolute, or start it with ``~``:

.. code-block:: bash

   paddock --workdir=/home/alice/code/widgets --volume="$PWD/cache:/cache"

.. warning::

   **A relative path that exists under the workdir changes silently**

   paddock 2 mounts or builds from the directory under the workdir, with no error.
   To see which directory each relative path names, run the same command with
   ``--dry-run`` and read the ``docker run`` line it prints.

Your ``build.dockerfile`` points at ``images/Dockerfile``
---------------------------------------------------------

.. code-block:: text

   [user:build.dockerfile] Path '/home/alice/src/paddock/images/Dockerfile' does not exist or cannot be resolved (checked /home/alice/src/paddock/images/Dockerfile).

paddock 2 bundles one Dockerfile per agent, so ``images/Dockerfile`` in a paddock
checkout is now ``images/claude.Dockerfile``. It builds the same image as before.
To fix it, repoint the setting:

.. code-block:: toml

   [build]
   dockerfile = "/home/alice/src/paddock/images/claude.Dockerfile"

.. warning::

   **A global** ``build.dockerfile`` **builds every agent's image**

   The ``opencode`` and ``omnigent-claude`` agents have their own files,
   ``images/opencode.Dockerfile`` and ``images/omnigent-claude.Dockerfile``.
   ``claude.Dockerfile`` rejects them, and the build fails with
   ``Unknown agent: opencode`` or ``Unknown agent: omnigent-claude``. To try
   either agent, set ``agent``, an ``image`` tag of its own and its Dockerfile in
   that project's ``[projects."<path>"]`` entry. Without its own ``image``, the
   project's build overwrites the image your other projects run:

   .. code-block:: toml

      [projects."/home/alice/code/widgets"]
      agent = "opencode"
      image = "paddock-opencode:latest"

      [projects."/home/alice/code/widgets".build]
      dockerfile = "/home/alice/src/paddock/images/opencode.Dockerfile"

   The :doc:`OpenCode </usage/agents/opencode>` and :doc:`Omnigent
   </usage/agents/omnigent>` pages cover the rest of each agent's set-up, such
   as OpenCode's server.

.. _upgrading-project-toml:

``project_toml = true`` grants a project file your agents' arguments
--------------------------------------------------------------------

Nothing fails here. paddock 2 adds the ``agents`` table, which sets arguments
passed to an agent on every run (``agents.<name>.extra_args``).
``project_toml = true`` grants every key, so after the upgrade a project's
``.paddock/config.toml`` can set those arguments without any change on your part.

.. caution::

   **A project file can switch off your agent's safeguards**

   An argument can switch off an agent's own safeguards, such as Claude Code's
   ``--dangerously-skip-permissions``. For the shell agent (``agent = false``),
   the arguments are a command. A project file also granted ``agent`` can choose
   which agent runs.

To keep a project file from setting arguments, replace every
``project_toml = true`` with a list of the keys you grant, and leave ``agents``
out. Check ``[projects."<path>".config.allowlist]`` entries as well as the global
``[config.allowlist]``: a per-project rule replaces the global one for that
project. The list below grants everything paddock 1.1's ``true`` granted:

.. code-block:: toml

   # ~/.config/paddock/config.toml
   [config.allowlist]
   project_toml = ["agent", "build", "image", "network", "volumes"]

A key you leave out is dropped from the project file with a warning, not an
error, so the run goes ahead without it.
:ref:`config.allowlist <usage-configuration-configallowlist>` names every key.

Setting ``extra_args`` yourself, even to ``[]``, also overrides a project file,
but only for the agents you set it for. Under ``project_toml = true`` the file can
also choose the agent, the shell included, so that defence holds only if you set
it for every installed agent and for ``[agents.false]``.
:doc:`Project-Level Config and the Allowlist </usage/project-config>` has the
details.
