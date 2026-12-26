"""Sign in as paddock's shared account and write a token for clients a and b."""

import sys
import time
from pathlib import Path

from paddock.agents.omnigent.account import OmnigentAccount
from paddock.agents.omnigent.api import OmnigentApi
from paddock.agents.omnigent.rundirs import RunDirectories

URL = "http://127.0.0.1:18000"

probe = Path(sys.argv[1])
state = probe / "state"
state.mkdir(exist_ok=True)
login = OmnigentAccount(
    OmnigentApi(URL), state, "paddock-admin", "probe-admin-pw"
).login()
for name in ("a", "b"):
    run_dir = probe / "home" / name / ".omnigent"
    run_dir.mkdir(parents=True, exist_ok=True)
    RunDirectories.write_token(run_dir, URL, login, time.time())
(probe / "token").write_text(login.token)
