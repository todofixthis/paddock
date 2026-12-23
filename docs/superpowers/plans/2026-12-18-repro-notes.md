# #124 reproduction notes

Outcome: none of A, B or C. How paddock lays out the `docker run` line has no effect on the garble. It comes from OpenCode's exit banner, and probably depends on the terminal: a hypothesis until the test below runs in the terminal that showed #124.

Sources: the maintainer's captures from the bundled image (macOS, OpenCode 2.5.1, 2026-12-23), then OpenCode 2.5.1 and 2.6.4 from npm, run natively in a cloud session with `opencode serve` and a client in a 120×40 pty. No model provider was reachable, so messages were submitted but never answered.

## The garble

- **OpenCode prints its exit banner only when a session is open.** The maintainer's four captures quit before a message, so they had no banner and no garble. With a session open, 2.5.1 and 2.6.4 both print the banner that #124 shows, straight after `ESC[?1049l`, with no cursor movement of their own.
- **So the banner prints wherever `ESC[?1049l` restores the cursor.** On entering the alternate screen (`ESC[?1049h`, which saves the cursor), OpenCode saves it a second time with `ESC[s`, before it has moved. The maintainer's captures hold the same sequence.
- **Terminals that save one cursor per screen are unaffected.** Replaying a banner capture in tmux 3.4 and xterm.js put the banner below paddock's output, with a wrapped `docker run` line above it.
- **Hypothesis:** the terminal in #124 keeps one save slot for both screens and moves the cursor home on entering the alternate screen. The second save then overwrites the first, and the banner lands at the top of the screen. Simulating that gave #124's picture: the logo over the mount lines, with the tail of the `docker run` line showing to its right.

Test, in the terminal that showed #124:

```bash
clear; for i in 1 2 3 4 5 6 7 8 9 10; do echo "line $i"; done; printf '\033[?1049h\033[s\033[?1049l'; echo BANNER
```

`BANNER` below `line 10` disproves the hypothesis. `BANNER` over an earlier line confirms it.

## Upstream report for OpenCode (draft, only if the test confirms it)

> On exit, the session banner can overwrite earlier terminal output. OpenCode sends `ESC[?1049h` and then `ESC[s` while in the alternate screen. In a terminal that keeps one saved cursor for both screens and moves the cursor home on entering the alternate screen, the `ESC[s` replaces the position `ESC[?1049h` saved, so `ESC[?1049l` restores the wrong row and the banner prints there. Seen in 2.5.1 and 2.6.4. Reading the cursor position instead of saving it, or saving it only before `ESC[?1049h`, would avoid this.

## OpenCode's sessions

The same on 2.5.1 and 2.6.4, except where a version is named.

- `--server <url> -s <id>` resumes an existing session.
- `--server <url> -s <new id>` creates the session under that ID at the first message. Quitting before one creates nothing, and prints no banner.
- `ses_` followed by a UUID's 32 hex digits works as an ID.
- `GET /api/session/<id>` answers 200 with `{"data": {"id": …}}`, or 404 when there is no such session.
- **`-s` before a subcommand fails.** `opencode --server <url> -s <id> models` exits 1 with `Unrecognized flag: --session in command opencode models`. On 2.5.1, `run`, `session list`, `mcp list`, `stats` and `auth list` also exit 1. `--version` works.
- `-c` picks the newest session by time, whatever its ID, so a chosen ID doesn't disturb it (the ordering was tested on 2.5.1 only).
- `location.directory` is the directory the client started in, subdirectories included. `time` values are milliseconds since the Unix epoch.

## Claude Code

All checks passed on macOS with 2.1.345. The Linux check is still open.
