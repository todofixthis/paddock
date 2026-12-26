import argparse
from dataclasses import dataclass

from paddock import __version__

_KNOWN_BOOL_FLAGS = frozenset({"--dry-run", "--quiet", "--version"})
_KNOWN_VALUE_FLAGS = frozenset(
    {
        "--agent",
        "--agent-client",
        "--agent-server",
        "--build-context",
        "--build-dockerfile",
        "--build-policy",
        "--image",
        "--network",
        "--volume",
        "--workdir",
    }
)


@dataclass
class ParsedArgs:
    agent: str | bool | None
    agent_args: list[str]
    agent_client: str | bool | None
    agent_server: str | bool | None
    build_args: dict[str, str]
    build_context: str | None
    build_dockerfile: str | None
    build_policy: str | None
    command: list[str]
    dry_run: bool
    image: str | None
    network: str | None
    # Every token before the first '--' or positional, as the user typed it.
    paddock_args: list[str]
    quiet: bool
    volumes: dict[str, str]
    workdir: str | None


def _split_argv(argv: list[str]) -> tuple[list[str], list[str], list[str]]:
    """
    Split argv into (paddock_flags, command, agent_args).

    Scans left-to-right collecting known paddock flags. Stops at:

    - '--' (consumed): everything after becomes agent_args, appended to the
      agent's command
    - A non-flag token (positional): this token and everything after become
      command, replacing the agent's command; a later '--' is part of it

    Unknown flags (starting with '-' but not in the known set) remain in
    paddock_flags so argparse can report them as errors.
    """
    paddock: list[str] = []
    i = 0
    while i < len(argv):
        token = argv[i]

        if token == "--":
            return paddock, [], argv[i + 1 :]

        if token in _KNOWN_BOOL_FLAGS:
            paddock.append(token)
            i += 1
            continue

        flag = token.split("=", 1)[0]
        if flag in _KNOWN_VALUE_FLAGS or flag.startswith("--build-args-"):
            paddock.append(token)
            if "=" not in token:
                i += 1
                if i < len(argv):
                    paddock.append(argv[i])
            i += 1
            continue

        if token.startswith("-"):
            # Unknown flag — leave in paddock so argparse exits with an error.
            paddock.append(token)
            i += 1
            continue

        # Positional — this token and everything after replaces the agent's command.
        return paddock, argv[i:], []

    return paddock, [], []


def _parse_volume(value: str) -> tuple[str, str]:
    """
    Parse '--volume=/host:/container[:mode]' into (host_path, container_spec).

    Intentionally does not use the Volume filter — the CLI format separates
    host and container paths with ':', whereas TOML stores them as separate fields.
    """
    host, _, rest = value.partition(":")
    return host, rest


def parse_args(argv: list[str]) -> ParsedArgs:
    """
    Parse paddock CLI arguments.

    Stops consuming paddock flags at the first positional arg or '--'. Unknown
    flags before either stop-point are errors. A positional and everything
    after it replaces the agent's command. '--' is consumed; everything after
    it is appended to the agent's command, preserving any subsequent '--'.
    """
    paddock_argv, command, agent_args = _split_argv(argv)

    # Extract --build-args-<key>=<value> entries before argparse sees them.
    build_args: dict[str, str] = {}
    filtered: list[str] = []
    for entry in paddock_argv:
        if entry.startswith("--build-args-") and "=" in entry:
            raw_key, _, val = entry[len("--build-args-") :].partition("=")
            build_args[raw_key.replace("-", "_")] = val
        else:
            filtered.append(entry)

    parser = argparse.ArgumentParser(
        prog="paddock",
        usage="paddock [FLAGS] [COMMAND...] | paddock [FLAGS] -- [ARGS...]",
        epilog="  --build-args-KEY=VALUE   Build-time ARG (repeatable)\n"
        "\n"
        "COMMAND (the first positional argument and everything after it)\n"
        "replaces the agent's command. ARGS (everything after '--') are\n"
        "appended to the agent's command.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=True,
        # _split_argv matches flags exactly, so an abbreviation it passed through
        # as unknown must stay unknown rather than resolve to a paddock flag.
        allow_abbrev=False,
    )
    parser.add_argument("--agent")
    parser.add_argument("--agent-client")
    parser.add_argument("--agent-server")
    parser.add_argument("--build-context")
    parser.add_argument("--build-dockerfile")
    parser.add_argument("--build-policy")
    parser.add_argument("--dry-run", action="store_true", default=False)
    parser.add_argument("--image")
    parser.add_argument("--network")
    parser.add_argument("--quiet", action="store_true", default=False)
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument("--volume", action="append", default=[])
    parser.add_argument("--workdir")

    namespace = parser.parse_args(filtered)

    volumes: dict[str, str] = {}
    for vol in namespace.volume:
        host, rest = _parse_volume(vol)
        volumes[host] = rest

    return ParsedArgs(
        agent=namespace.agent,
        agent_args=agent_args,
        agent_client=namespace.agent_client,
        agent_server=namespace.agent_server,
        build_args=build_args,
        build_context=namespace.build_context,
        build_dockerfile=namespace.build_dockerfile,
        build_policy=namespace.build_policy,
        command=command,
        dry_run=namespace.dry_run,
        image=namespace.image,
        network=namespace.network,
        paddock_args=paddock_argv,
        quiet=namespace.quiet,
        volumes=volumes,
        workdir=namespace.workdir,
    )
