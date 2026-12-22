import json
import re
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]


def renovate_matches(path: str) -> dict[str, list[str]]:
    """Each dependency a custom manager extracts from a file, with its versions.

    Applies every match string of every manager whose file pattern names
    the path, as Renovate does. Renovate's regexes are JavaScript's, whose
    named groups Python spells ``(?P<name>…)``.
    """
    config = json.loads((REPOSITORY / "renovate.json").read_text())
    content = (REPOSITORY / path).read_text()
    found: dict[str, list[str]] = {}
    for manager in config["customManagers"]:
        patterns = [pattern.strip("/") for pattern in manager["managerFilePatterns"]]
        if not any(re.search(pattern, path) for pattern in patterns):
            continue
        for match_string in manager["matchStrings"]:
            for match in re.finditer(match_string.replace("(?<", "(?P<"), content):
                groups = match.groupdict()
                name = groups.get("depName") or manager["depNameTemplate"]
                found.setdefault(name, []).append(groups["currentValue"])
    return found
