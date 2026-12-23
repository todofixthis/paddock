"""Capture a command's raw terminal output, or list the cursor movements in one.

Capture mode runs a command under a pseudo-terminal sized 120 columns by 40
rows, relays the keyboard to it, and writes the raw bytes it emits to a file::

    python3 -I capture.py --out create.bin -- paddock --agent=opencode

Dump mode lists every cursor-movement escape sequence in a capture, with its
byte offset and the text just before it::

    python3 -I capture.py --dump create.bin

When stdin is not a terminal, capture mode skips raw mode and the keyboard
relay, so a script or agent can run it.
"""

import argparse
import fcntl
import os
import pty
import re
import select
import struct
import sys
import termios
import tty
from collections.abc import Sequence

COLUMNS = 120
ROWS = 40
CHUNK = 65536
CONTEXT_CHARS = 40

# Each alternative names one cursor-movement sequence the dump reports. The
# colour sequence ESC [ n m is deliberately absent.
CURSOR_SEQUENCE = re.compile(
    rb"\x1b\[(?P<up>\d*)A"
    rb"|\x1b\[(?P<row>\d*);(?P<col>\d*)H"
    rb"|\x1b7|\x1b8"
    rb"|\x1b\[s|\x1b\[u"
    rb"|\x1b\[\?1049[hl]"
)


def set_window_size(fd: int) -> None:
    """Size the pseudo-terminal behind `fd` to COLUMNS by ROWS."""
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLUMNS, 0, 0))


def capture(command: Sequence[str], out_path: str) -> int:
    """Run `command` under a pty, write its raw output to `out_path`.

    Returns:
        The command's exit status.
    """
    pid, master = pty.fork()
    if pid == 0:
        # Size the slave before exec, so the command never reads a 0x0 window.
        set_window_size(sys.stdin.fileno())
        try:
            os.execvp(command[0], list(command))
        except OSError as error:
            sys.stderr.write(f"capture.py: cannot run {command[0]}: {error}\n")
            os._exit(127)

    set_window_size(master)

    interactive = os.isatty(sys.stdin.fileno())
    saved_attrs = None
    if interactive:
        saved_attrs = termios.tcgetattr(sys.stdin.fileno())
        tty.setraw(sys.stdin.fileno())

    stdin_open = True
    try:
        # Unbuffered, so a capture killed mid-run (by timeout, say) keeps
        # every byte read before the kill.
        with open(out_path, "wb", buffering=0) as out:
            while True:
                watched: list[int] = [master]
                if interactive and stdin_open:
                    watched.append(sys.stdin.fileno())
                readable, _, _ = select.select(watched, [], [])

                if master in readable:
                    try:
                        data = os.read(master, CHUNK)
                    except OSError:
                        # Linux raises EIO once the child closes the pty.
                        break
                    if not data:
                        break
                    out.write(data)
                    os.write(sys.stdout.fileno(), data)

                if interactive and sys.stdin.fileno() in readable:
                    keys = os.read(sys.stdin.fileno(), CHUNK)
                    if keys:
                        os.write(master, keys)
                    else:
                        stdin_open = False
    finally:
        if saved_attrs is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, saved_attrs)

    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status)


def describe(match: "re.Match[bytes]") -> str:
    """Name the cursor sequence `match` found, in a form readable in a report."""
    return " ".join("ESC" if byte == 0x1B else chr(byte) for byte in match.group(0))


def dump(path: str) -> None:
    """Print every cursor-movement sequence in `path` with offset and context."""
    with open(path, "rb") as handle:
        data = handle.read()

    found = 0
    for match in CURSOR_SEQUENCE.finditer(data):
        found += 1
        start = match.start()
        before = data[max(0, start - CONTEXT_CHARS) : start]
        # Strip other escape sequences, so only readable text remains.
        text = re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]|\x1b[78]", b"", before)
        shown = text.decode("utf-8", errors="replace")
        print(f"offset {start}: {describe(match)}  after {shown!r}")

    print(f"{found} cursor sequence(s) in {len(data)} bytes")


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and run capture or dump mode."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", help="file to write the raw output to")
    parser.add_argument("--dump", metavar="FILE", help="list cursor sequences in FILE")
    parser.add_argument("command", nargs="*", help="command to run, after --")
    args = parser.parse_args(argv)

    if args.dump:
        dump(args.dump)
        return 0
    if not args.out or not args.command:
        parser.error("capture mode needs --out FILE and a command after --")
    return capture(args.command, args.out)


if __name__ == "__main__":
    sys.exit(main())
