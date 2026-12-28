# Check Omnigent's shared setup and resume hint in real containers

These checks cover what only a real container shows about paddock's `omnigent-claude`
agent: the bundled image, the shared setup, one host per run directory, and resuming. Run
them after a change to any of these:

- Omnigent's shared setup, host identities, run directories or resume hint;
- its client or server class;
- its image or version.

They need a machine where all three of these hold:

- it can pull images from Docker Hub and GHCR;
- the steps of an image build have network access;
- a person can sign Claude Code in.

On any other machine, don't start. Report the checks as not run, and ask the maintainer to
run them.

"The checkout" means the paddock checkout that holds the change. Work through the checks in
order, because later checks use what earlier ones leave. Check 14 is optional.

Two cases have never been run, as of December 2026. Both need a machine with data from
paddock 2.0.0b1's Omnigent server:

- the newer server opening the older server's database;
- an old host being renamed `paddock-1` or `paddock-2`.

On such a machine, "Back up the server", check 1's step 3, and the old-ID cases in checks 3,
8 and 12 are the parts that matter most.

If an agent runs these checks for you, fill this in first. A person fills it in; an agent
never does. Blank means no:

**Agent may send messages: yes / no** →

Don't commit your answer: the next run must start from a blank line.

**Three rules hold throughout:**

- **Never run a command that contains `docker volume rm`, even one paddock prints.**
  Paddock prints one when the server refuses its stored password, and it deletes the
  server's data. Stop there and paste the message.
- **Checks that send messages use your own model sign-in.** Each one says how many it
  sends. An agent skips them unless the line above says yes, and reports them as not run.
- **Never paste a secret back.** No check needs the contents of `account.json`,
  `auth_tokens.json`, `secrets.json` or `config.yaml`, or anything `/login` or
  `omnigent setup` shows you. The `docker run` lines paddock prints are safe to paste:
  they name secret variables without their values.

The checks use your real Omnigent server, account and Claude Code volume, which every
project shares. They leave these changes behind:

- The server's database is upgraded to the checkout's Omnigent version, one way. "Back
  up the server" covers this.
- The server gains conversations, and up to two hosts, which it can't delete. Existing
  hosts may be renamed `paddock-1` and `paddock-2`.
- Check 6 may add to the Omnigent config that every project uses from then on.
- Check 12 replaces the ID of the host `paddock-2`.

## Conventions

- Run the commands in bash or zsh, in the order given.
- Paddock gives every container it runs for a client a terminal, so a run whose input isn't
  a terminal fails, and only after the server has started and upgraded its database. An
  agent needs terminals it can type in, such as tmux panes: one for each terminal the
  checks name, three in all. Without them, don't start, and report every check as not run.
- "Type" means type the text in Claude Code, press Enter, and wait for the reply.
- If Claude Code asks `Try the new fullscreen renderer?` before its prompt, press Esc,
  then type. `Yes` would change a setting in the Claude Code volume that every project
  shares.
- `<ID>` stands for a conversation ID that a run printed.
- "The hint" means the last two lines a run prints:

  ```text
  Resume with paddock, not the agent's own command:
  paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks -- --resume <ID>
  ```

- To run the hint, copy its second line and run it.
- Some checks need an earlier one, and say so under their title. If that one wasn't run,
  report the later check as not run.
- If a check fails, also paste everything the run printed from the first `Mounting` line
  to the end, leaving out the Claude Code screen. If check 1 fails, stop altogether. After
  any other failure, carry on with the next check.

## Prepare

### Quit every client

List the running Omnigent clients:

```bash
docker ps --filter name=omnigent-claude --format '{{.Names}}'
```

If it prints an error, stop here and paste it. If it prints a name, a person quits that
client, then runs the command again until it prints nothing. An agent never stops a client
it didn't start: it stops here and asks.

### Identify the checkout and its versions

Do this before the backup, so that a stop here leaves the server as it was.

1. In the checkout, with the change you are checking checked out, print what it holds:

   ```bash
   git status --short
   git log -1 --oneline
   ```

2. Print the Omnigent versions it uses:

   ```bash
   grep '^ARG OMNIGENT_VERSION=' images/omnigent-claude.Dockerfile
   grep 'DEFAULT_IMAGE = ' src/paddock/agents/omnigent/__init__.py
   ```

   Expected: one line each, with the same version, apart from the `v` before the second.
   **If the versions differ, or either command prints nothing, stop here and paste the
   output. Don't start paddock.**

   Below, "the checkout's Omnigent version" is the first line's version, and "the
   checkout's server image" is the image the second line names.

3. See whether a server exists, running or stopped:

   ```bash
   docker ps -a --filter 'name=^paddock-server-omnigent$' --format 'server: {{.Names}}'
   ```

   If it prints an error, stop here and paste it. If it prints nothing, go to "Back up the
   server". If only the server's data volume remains, the version that wrote it can't be
   read at this point. Carry on, since the backup covers it. If check 1's server then
   refuses the database, the data is newer than the checkout: stop there.

4. Print the server's image:

   ```bash
   docker inspect --format '{{.Config.Image}}' paddock-server-omnigent
   ```

   **If its version is newer than the checkout's Omnigent version, or you can't tell, stop
   here and paste the output.** The checkout would replace that server with an older one,
   which would refuse the database.

**Paste back:** the output of every step you ran.

### Back up the server

**The upgrade is one-way.** A paddock whose default Omnigent server image is newer than the
server that wrote your data starts that newer server, which migrates the server's database.
An older server, such as the one paddock 2.0.0b1 runs, then refuses that database. From then
on, only a paddock whose default Omnigent server image is at least as new as the checkout's
can use your server's data.

Run this section in a new terminal, before you load any settings. In a terminal that has
loaded the checks' settings, step 3 would read their empty config instead of yours.

**If a `docker` command in this section prints an error, stop here and paste it.** An error
is not an empty list.

1. See whether you already have a backup:

   ```bash
   ls -d "$HOME/paddock-omnigent-backup" "$HOME/paddock-omnigent-backup/complete"
   ```

   - **Both are missing.** Go on to step 2.
   - **Both exist, and you made the backup for this run of the checks.** Don't back up
     again: the backup holds the data from before the upgrade, and a new one would not. Go
     to "Install the checkout".
   - **Both exist, but the backup is from an earlier run of the checks, or you don't know.**
     Stop here. It may not hold your newest data. A person moves the directory aside, which
     keeps it. Then start this section again.
   - **Only the directory exists.** An earlier attempt failed part-way. Stop here. A person
     decides whether to move the directory aside and start again.

2. See what there is to back up:

   ```bash
   docker ps -a --filter 'name=^paddock-server-omnigent$' --format 'server: {{.Names}}'
   docker volume ls -q --filter 'name=^paddock-server-omnigent-data$'
   ls "${XDG_STATE_HOME:-$HOME/.local/state}/paddock/omnigent/account.json"
   ```

3. Find out where the server's data is. If step 2 printed `server:
   paddock-server-omnigent`, run this:

   ```bash
   docker inspect --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Type}} {{.Name}} {{.Source}}{{end}}{{end}}' paddock-server-omnigent
   ```

   The first two words must be exactly `volume` and `paddock-server-omnigent-data`. **If they
   are anything else, or nothing is printed, stop here and paste the output.**

   If step 2 printed no `server:` line, search your own config instead:

   ```bash
   grep -n '/data' "${XDG_CONFIG_HOME:-$HOME/.config}/paddock/config.toml"
   ```

   No output, or `No such file or directory`, is fine. **If it prints a line, stop here and
   paste it.** A person decides whether that line mounts something at `/data` in the
   Omnigent server.

   Both stops protect your account. The checks ignore your own config, so they would start
   a server on the wrong data, and paddock would overwrite `account.json`.

4. Choose what to do from step 2's output:

   | Server or volume listed | `account.json` exists | Do this |
   | --- | --- | --- |
   | yes | yes | Go on to step 5. |
   | yes | no | **Stop here, and don't stop the server.** Paste the output. |
   | no | yes | Skip to step 7. |
   | no | no | There is nothing to back up. Go to "Install the checkout". |

   In the second case, the running server holds the only password that can repair the
   account. Paddock never restarts a stopped server: it replaces it, with a new password.

5. If step 2 printed a `server:` line, stop the server, so that the backup is consistent:

   ```bash
   docker stop paddock-server-omnigent
   ```

6. Back up the server's data and paddock's Omnigent state. This is one command, which stops
   at the first part that fails:

   ```bash
   mkdir -m 700 "$HOME/paddock-omnigent-backup" &&
   docker run --rm -v paddock-server-omnigent-data:/data:ro -v "$HOME/paddock-omnigent-backup:/backup" busybox:1.36 tar czf /backup/server-data.tgz -C /data . &&
   tar tzf "$HOME/paddock-omnigent-backup/server-data.tgz" | grep -x './omnigent.db' &&
   cp -Rp "${XDG_STATE_HOME:-$HOME/.local/state}/paddock/omnigent" "$HOME/paddock-omnigent-backup/state" &&
   ls "$HOME/paddock-omnigent-backup/state/account.json" &&
   touch "$HOME/paddock-omnigent-backup/complete" && echo 'backup complete'
   ```

   Expected: the last line is `backup complete`. Go to "Install the checkout". **If it isn't,
   stop here and paste the output.** Before you use paddock again, start the server you
   stopped:

   ```bash
   docker start paddock-server-omnigent
   ```

7. Only if step 4 sent you here, back up paddock's Omnigent state alone:

   ```bash
   mkdir -m 700 "$HOME/paddock-omnigent-backup" &&
   cp -Rp "${XDG_STATE_HOME:-$HOME/.local/state}/paddock/omnigent" "$HOME/paddock-omnigent-backup/state" &&
   ls "$HOME/paddock-omnigent-backup/state/account.json" &&
   touch "$HOME/paddock-omnigent-backup/complete" && echo 'backup complete'
   ```

   Expected: the last line is `backup complete`. If it isn't, stop here and paste the output.

The backup holds passwords, tokens and any secret you gave `omnigent setup`. Keep it private,
and delete it once the paddock you use every day runs the upgraded server and works for you:
`rm -r "$HOME/paddock-omnigent-backup"`. If the upgrade fails, see "Restore the backup".

**Paste back:** the output of every step you ran.

### Install the checkout

In the checkout, install it:

```bash
uv sync --group=dev
```

### Create the scratch projects

Still in the checkout, create two scratch projects and the settings each terminal
loads. The empty config file keeps your own paddock config out of the checks. The first
line asks uv where the checkout's virtual environment is, because `UV_PROJECT_ENVIRONMENT`
can move it away from `.venv`.

```bash
VENV="$(uv run --no-sync python -c 'import sys; print(sys.prefix)')"
CHECKS="$HOME/paddock-omnigent-checks"
mkdir -p "$CHECKS/omni-check-a" "$CHECKS/omni-check-b" "$CHECKS/config-home/paddock"
touch "$CHECKS/config-home/paddock/config.toml"
cat > "$CHECKS/env.sh" <<EOF
. "$VENV/bin/activate"
export CHECKS="$CHECKS"
export REPO="$PWD"
export STATE="${XDG_STATE_HOME:-$HOME/.local/state}/paddock/omnigent"
export XDG_CONFIG_HOME="$CHECKS/config-home"
EOF
```

### Create the listing script

This script lists the server's hosts and its 20 newest conversations. It signs in with the
password in `account.json`, and prints no secret and no message.

```bash
cat > "$CHECKS/state.py" <<'EOF'
import json
import os
import subprocess
import time
from pathlib import Path

from paddock.agents.http import LoopbackClient
from paddock.agents.omnigent.api import OmnigentApi

port = subprocess.run(
    ["docker", "port", "paddock-server-omnigent", "8000"],
    capture_output=True, text=True, check=True,
).stdout.split()[0]
url = f"http://{port}"
account = json.loads((Path(os.environ["STATE"]) / "account.json").read_text())
api = OmnigentApi(url)
login = api.login(account["username"], account["password"], issue_refresh=False)
assert login is not None, "the server refused the password in account.json"
status, reply = LoopbackClient(10).request(
    "GET", f"{url}/v1/hosts", headers={"Authorization": f"Bearer {login.token}"}
)
assert status == 200, f"GET /v1/hosts answered {status}"
names = {host["host_id"]: host["name"] for host in reply["hosts"]}
print("HOSTS")
for host in reply["hosts"]:
    print(host["name"], host["status"], host["host_id"])
print("CONVERSATIONS, newest first")
for session in api.list_sessions(login.token)[:20]:
    created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(session.created_at))
    host = names.get(session.host_id, session.host_id)
    print(session.id, created, host, "cleared" if session.cleared else "")
EOF
```

### Load the settings

Run this line first in every new terminal you use for the checks:

```bash
. "$HOME/paddock-omnigent-checks/env.sh" && cd "$CHECKS/omni-check-a"
```

### Confirm the preparation

```bash
echo "$VIRTUAL_ENV"
command -v paddock
env | grep '^PADDOCK_'
paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks --dry-run
```

Expected: the first command prints the checkout's virtual environment, and the second
prints the same directory followed by `/bin/paddock`. If the second prints another path,
such as `~/.local/bin/paddock`, the settings didn't load and the checks would run another
install: stop here and paste the output. The third prints nothing; if it prints a
variable, `unset` it. The fourth ends in a `docker run` line for
`paddock-omni-check-a-omnigent-claude`, whose last words are
`omnigent claude --server http://paddock-server-omnigent:8000`.

### Record what earlier versions left

Do this before anything changes it:

```bash
ls -l "$STATE" "$STATE/config" "$STATE/runs/1"
grep -r --include=config.yaml host_id "$STATE/runs"
cat "$STATE"/runs/*.host.json; echo
```

Expected: a list for each directory that exists, and `No such file or directory` for
each path that doesn't. The second command prints the host ID that each run directory's old
`config.yaml` holds, if any. Checks 3, 8 and 12 call these the old IDs. The third prints
the ID and name of each host that an earlier run of paddock recorded. If there are none, it
prints `No such file or directory` or `no matches found`.

**Paste back:** the output of the last two steps.

## 1. The rebuilt image runs `omni`

Sends no messages.

1. Build the image:

   ```bash
   docker build -t paddock-omnigent-claude:checks -f "$REPO/images/omnigent-claude.Dockerfile" "$REPO/images"
   ```

2. Run `omni` in it:

   ```bash
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks omni --version
   ```

   Expected: a line that starts with `omnigent` and the checkout's Omnigent version, then
   `⏹️ paddock: omnigent-claude exited with code 0`, and no hint.

3. Record the server's image and its hosts, before any client from the checkout connects:

   ```bash
   docker inspect --format '{{.Config.Image}}' paddock-server-omnigent
   python "$CHECKS/state.py"
   ```

   Expected: the checkout's server image, then a `HOSTS` list, empty on a new server.

**Paste back:** the output of steps 2 and 3. If either isn't as expected, stop here: the
other checks depend on this one.

## 2. A client works with `/login` alone

Sends 1 message. The docs say that this works.

This check also signs Claude Code in, which every later check needs. An agent that may not
send messages follows every step but 4, and reports this check as not run.

1. Confirm that setup has never written the shared config. This command must list no
   `config.yaml`. If it lists one, skip to check 3 and say so: this check can't be run.

   ```bash
   ls -l "$STATE/config"
   ```

2. Start a client:

   ```bash
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks
   ```

3. If Claude Code isn't signed in, a person must sign in: type `/login` and follow its
   prompts. An agent stops here and asks for one.
4. Type `Reply with only: kia ora`.
5. Type `/exit`.
6. See whether the client wrote a config of its own:

   ```bash
   ls -l "$STATE/config"
   ```

Expected: Claude Code replies `kia ora`, and nothing asked you to run `omnigent setup`.

**Paste back:** whether it replied, whether you had to `/login` or were signed in already,
any request for setup word for word, and the output of step 6.

## 3. The first client registers one host, or keeps an old one

Sends no messages. If check 2 sent you here, first start a client, sign in as check 2's
steps 2 and 3 say, and type `/exit`.

```bash
cat "$STATE/runs/1.host.json"; echo
python "$CHECKS/state.py"
```

Expected: `runs/1.host.json` and the `HOSTS` list give the same ID for `paddock-1`. The
rest depends on whether `runs/1` had an old ID. Compare IDs without dashes or a `host_`
prefix.

If check 1 already listed `paddock-1`, its ID must be the one listed there. A new ID is a
failure, even if everything else is as expected. This run then shows only that the host is
kept: report registering a new host as NOT TESTED.

- **`runs/1` had an old ID, and check 1 listed it.** The ID is still the old one, and
  `HOSTS` has as many lines as in check 1. If the host had another name there, it has been
  renamed `paddock-1`.
- **`runs/1` had an old ID, but check 1 didn't list it.** The ID is still the old one, and
  `HOSTS` has gained one line. The server had never met that host, so this isn't a failure.
- **`runs/1` had no old ID.** `HOSTS` has gained `paddock-1`, unless check 1 already listed
  it. Report the rename as NOT TESTED.

**Paste back:** the output, and which of the three applied.

## 4. A run that sent no message still gets a hint

Sends no messages.

1. Start a client:

   ```bash
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks
   ```

2. When Claude Code's prompt appears, type `/exit`.

Expected: the last lines are these, with one ID throughout:

```text
Resume with: omnigent claude --server http://paddock-server-omnigent:8000 --resume <ID>
⏹️ paddock: omnigent-claude exited with code 0
Resume with paddock, not the agent's own command:
paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks -- --resume <ID>
```

**Paste back:** everything after the Claude Code screen.

## 5. The server's clock doesn't cost a new run its hint

Needs check 4. Sends no messages. A new run loses its hint if the clock in Docker Desktop's virtual
machine is behind your computer's.

```bash
date -u; docker exec paddock-server-omnigent date -u
```

Expected: check 4 printed a hint, and the second time isn't earlier than the first.

**Paste back:** whether check 4 printed a hint, and both times. If any later check loses
its hint, run this command again straight away and paste both times with that check.

## 6. Setup writes to the shared config

Sends no messages.

**What you choose here applies to every project from now on.** A key you add can become
Claude's default, and then later checks and later runs are charged to that key. So add as
little as possible, and don't change the default for Claude.

1. Record the shared config as it is before setup:

   ```bash
   ls -l "$STATE/config"
   shasum -a 256 "$STATE/config/config.yaml"
   ```

   If there is no `config.yaml` yet, the second command prints `No such file or directory`.

2. Start setup:

   ```bash
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks omnigent setup
   ```

   - If it reports that it found existing credentials, such as your Claude sign-in, it has
     already written its config. Choose `Quit`.
   - If it reports none, but the `Claude` row shows `✓`, choose `Quit` too.
   - If it reports none and that row shows `✗`, a person must add a credential, for
     a harness other than Claude if possible, then choose `Quit`. An agent stops here and
     asks for one. Use an API key or a token: a browser sign-in that returns to `localhost`
     can't finish in the container.

3. List what it wrote:

   ```bash
   ls -l "$STATE/config" "$STATE/runs/1"
   shasum -a 256 "$STATE/config/config.yaml"
   ```

Expected: `config/` holds `config.yaml` and, if you entered a secret, `secrets.json` with
mode `-rw-------`. `runs/1/` holds neither. If "Record what earlier versions left" listed
either file in `runs/1/`, it is still there with the same size and time.

If step 1 printed a checksum and step 3 prints the same one, setup wrote nothing this time:
report "already set up; writing NOT TESTED", not a pass.

**Paste back:** the output of steps 1 and 3, whether setup found existing credentials,
and whether you entered a secret (not the secret).

## 7. A second project sees the same setup

Needs the `config.yaml` that check 6 listed in `config/`. Sends no messages.

1. Compare the config a client in the second project sees with the one on your host:

   ```bash
   cd "$CHECKS/omni-check-b"
   shasum -a 256 "$STATE/config/config.yaml"
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks sha256sum /root/.omnigent-config/config.yaml
   ```

   Expected: both commands print the same checksum. This step decides the result.

2. List the setup as Omnigent reads it, then return to the first project:

   ```bash
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks omni config list
   cd "$CHECKS/omni-check-a"
   ```

   Expected: the list shows the credential from check 6. This doesn't prove that the config
   is shared, since the list also shows credentials Omnigent detects for itself.

**Paste back:** the two checksum lines, and yes or no for step 2.

## 8. Two clients at once are two hosts

Sends 2 messages. Needs two terminals, plus a third for the script.

1. In terminal 1, start a client in the first project:

   ```bash
   cd "$CHECKS/omni-check-a"
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks
   ```

2. When its prompt appears, start another in terminal 2, in the second project:

   ```bash
   . "$HOME/paddock-omnigent-checks/env.sh" && cd "$CHECKS/omni-check-b"
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks
   ```

3. In each client, type `Run pwd and reply with only its output.` Allow the command if
   Claude Code asks.
4. While both are open, run this in terminal 3:

   ```bash
   . "$HOME/paddock-omnigent-checks/env.sh"
   python "$CHECKS/state.py"
   ```

5. Type `/exit` in each client.

Expected:

- Terminal 1 logged `Mounting …/runs/1 -> /root/.omnigent:rw`, and terminal 2 the same
  with `runs/2`.
- The first client replied with a path that ends in `omni-check-a`, the second with one
  that ends in `omni-check-b`.
- `HOSTS` shows `paddock-1` and `paddock-2`, both `online`, with different IDs.
- Each run ended with a hint. The ID in terminal 1's is listed against `paddock-1`, and
  the ID in terminal 2's against `paddock-2`.
- If `runs/2` had an old ID, `paddock-2` still has it, apart from any dashes or `host_`
  prefix.
- If check 1 already listed `paddock-2`, its ID is the one listed there. A new ID is a
  failure.

**Paste back:** the two `Mounting … -> /root/.omnigent:rw` lines, both replies, the output
of step 4, and both hints.

## 9. The hint resumes a conversation with its messages

Sends 2 messages.

1. In terminal 1, start a client:

   ```bash
   cd "$CHECKS/omni-check-a"
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks
   ```

2. Type `The codeword for this conversation is pukeko. Don't save it to memory. Reply with only: ok`.
3. Type `/exit`. Keep the hint: checks 10 and 14 use it.
4. Run the hint. The conversation must open with the message from step 2 on screen.
5. Type `What is the codeword? Reply with only the codeword.`
6. Type `/exit`.

Expected: Claude Code replies `pukeko`, and the second run ends with the same hint as the
first. A resumed run has no `Resume with:` line from Omnigent. The message on screen in
step 4 is the stronger proof: `pukeko` alone proves nothing if check 10's step 2 fails or
wasn't run.

**Paste back:** both hints, whether the earlier message was on screen, and the reply.

## 10. A conversation resumes from another run directory

Needs check 9's hint. Sends 2 messages. ADR 030's decision on resuming depends on this check. Stay in the first
project throughout.

1. In terminal 1, start a new client, so that it holds `runs/1`:

   ```bash
   cd "$CHECKS/omni-check-a"
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks
   ```

2. In terminal 1, type `What is the codeword? If you don't know, reply with only: unknown`.
   This is the control: a fresh conversation must not know the codeword.
   Leave the client open.
3. In terminal 2, go to the same project, then run the hint from check 9:

   ```bash
   cd "$CHECKS/omni-check-a"
   ```

4. In terminal 2, before you type anything, note whether check 9's messages are on screen.
5. In terminal 2, type `What is the codeword? If you don't know, reply with only: unknown`.
6. In terminal 2, type `/exit`. Then type `/exit` in terminal 1.
7. List the conversations:

   ```bash
   python "$CHECKS/state.py"
   ```

Expected:

- Terminal 1 logged `Mounting …/runs/1 -> /root/.omnigent:rw`, and terminal 2 the same
  with `runs/2`.
- Claude Code replied `unknown` in terminal 1. If it replied `pukeko`, it knows the
  codeword from elsewhere, such as its memory, so terminal 2's reply proves nothing. Only
  step 4 then decides.
- Check 9's messages were on screen in step 4.
- Claude Code replied `pukeko` in terminal 2.
- Terminal 2's run ended with the hint from check 9.
- The list shows check 9's conversation against `paddock-2`, the host that resumed it.
  Another host there is worth reporting, and isn't a failure.

**Paste back:** the two `Mounting … -> /root/.omnigent:rw` lines, whether check 9's messages
were on screen in step 4, both replies, both hints, and the output of step 7. If the
conversation didn't open, paste everything on the screen too.

## 11. After `/clear`, the hint names the new conversation

Sends 2 messages.

1. In terminal 1, start a client:

   ```bash
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks
   ```

2. Type `Reply with only: one`.
3. Type `/clear`, and wait for the empty prompt.
4. Type `Reply with only: two`.
5. Type `/exit`.
6. List the conversations:

   ```bash
   python "$CHECKS/state.py"
   ```

7. Run the hint, note which messages are on screen, and type `/exit`.

Expected: the hint has the same ID as Omnigent's `Resume with:` line. That conversation
isn't marked `cleared`, and the one listed below it is. Step 7 shows `two` and not `one`.

**Paste back:** Omnigent's line, the hint, the first two conversations listed in step 6,
and which messages step 7 showed.

## 12. A lost identity file adds no host

Needs check 8, in this run of the checks: a `runs/2.host.json` from an earlier run isn't
enough. Sends no messages. **This check permanently replaces the ID of your real host
`paddock-2`**, and moves its conversations to the new ID. Skip it if you don't want that.
An agent skips it, and reports it as not run, unless a person has agreed to replace that
host's ID.

1. In terminal 1, start a client and leave it open, so that it holds `runs/1`:

   ```bash
   cd "$CHECKS/omni-check-a"
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks
   ```

2. In terminal 2, record the hosts, then delete the second run directory's identity:

   ```bash
   cd "$CHECKS/omni-check-a"
   cat "$STATE/runs/2.host.json"; echo
   python "$CHECKS/state.py"
   rm "$STATE/runs/2.host.json"
   ```

3. In terminal 2, start a client, then type `/exit` when its prompt appears:

   ```bash
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks
   ```

4. In terminal 2, list the hosts again:

   ```bash
   cat "$STATE/runs/2.host.json"; echo
   python "$CHECKS/state.py"
   ```

5. In terminal 1, type `/exit`.

Expected:

- Terminal 2 logged `Mounting …/runs/2 -> /root/.omnigent:rw`.
- `HOSTS` has as many lines in step 4 as in step 2. Only one is `paddock-2`, with the ID in
  the rebuilt `runs/2.host.json`.
- That ID differs from the one in step 2, unless `runs/2` had an old ID. Paddock then takes
  the old one again, and the check shows only that the file is rebuilt: say so.
- Every conversation listed against `paddock-2` in step 2 still is. The oldest may have
  dropped off the list, which stops at 20.

**Paste back:** the `Mounting … -> /root/.omnigent:rw` line and the output of steps 2 and 4.

## 13. Record what `/fork` does

Sends 1 message.

1. Start a client in the first project:

   ```bash
   cd "$CHECKS/omni-check-a"
   paddock --agent=omnigent-claude --image=paddock-omnigent-claude:checks
   ```

2. Type `Reply with only: fork`.
3. Type `/fork`. If this Claude Code doesn't have it, or answers `Usage: /fork <directive>`,
   say so and go on to step 4. Don't give it a directive, which would send another message.
4. Type `/exit`.
5. List the conversations:

   ```bash
   python "$CHECKS/state.py"
   ```

No result is a failure. If `/fork` creates a second conversation on the same host, paddock
prints no hint, since it can't tell which one you want. If the server lists the new one
against another host or none, the hint names the original.

**Paste back:** Omnigent's `Resume with:` line, the hint or "no hint", and the first two
conversations listed.

## 14. Optional: resume from a different project

Needs check 9's hint. Sends no messages. The docs tell users to resume in the original project. This check
records what Omnigent offers when they don't.

**Don't choose "Move conversation to …".** It may be highlighted already, so pressing Enter
alone would move the conversation from check 9.

1. With no client open, go to the second project:

   ```bash
   cd "$CHECKS/omni-check-b"
   ```

2. Run the hint from check 9.
3. If a menu titled `Resume from another directory` appears, copy it. Omnigent may draw
   a `Preparing Claude...` spinner below the menu while the menu still waits: nothing has
   been chosen. Press the down arrow until `Leave` is highlighted, then press Enter.
4. If Claude Code opens instead, type `/exit`.

Expected: the menu offers `Move conversation to …/omni-check-b`
and `Leave`, and doesn't offer to switch directory. `Leave` prints
`Error: Resume cancelled.`, the exit marker has a code other than 0, and paddock prints the hint
again. Omnigent also prints a line about a "runner tunnel rejection (HTTP 401)" that
suggests `omnigent stop`. Nothing was rejected, so don't run that command.

**Paste back:** the menu word for word, or what happened instead, and everything printed
after it.

## Clean up

Remove the scratch projects and the image:

```bash
cd "$HOME"
rm -r "$HOME/paddock-omnigent-checks"
docker image rm paddock-omnigent-claude:checks
```

Then close the terminals, which still have the checks' settings.

The server is still running with the checks' settings. If your own config has an
`[agents.omnigent.server]` table, `docker rm -f paddock-server-omnigent` makes your next run
create the server again with yours. **Run it only if both of these hold:**

- the default Omnigent server image of the paddock you use every day is at least as new as
  the checkout's server image;
- your config sets no server `image` older than the checkout's server image.

The upgrade is one-way: an older server refuses the upgraded database.

The shared setup, your sign-in, the hosts, the conversations and the backup stay.

## Restore the backup

**Only a person may do this, and only if the upgrade fails.** It deletes everything the
server has stored since the backup. Step 2's command was tested on scratch volumes, never
on a real Omnigent database. You need the full backup, with a `server-data.tgz`.

1. Quit every client, then remove the server. Its data stays in the volume:

   ```bash
   docker rm -f paddock-server-omnigent
   ```

2. Empty the volume and unpack the backup into it. Unpacking over the newer files isn't
   enough: a newer `omnigent.db-wal` would stay beside the old database.

   ```bash
   docker run --rm -v paddock-server-omnigent-data:/data -v "$HOME/paddock-omnigent-backup:/backup:ro" busybox:1.36 sh -c 'tar tzf /backup/server-data.tgz >/dev/null && find /data -mindepth 1 -delete && tar xzf /backup/server-data.tgz -C /data' && echo restored
   ```

   Expected: `restored`. If it isn't printed, don't start paddock.

3. Put back the account's password, which must match the restored database:

   ```bash
   cp -p "$HOME/paddock-omnigent-backup/state/account.json" "${XDG_STATE_HOME:-$HOME/.local/state}/paddock/omnigent/account.json"
   ```

4. From then on, start only the paddock you used before the checks. The checkout would
   upgrade the database again.
