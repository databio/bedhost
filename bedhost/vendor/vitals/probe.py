"""Container check for Docker HEALTHCHECK, Swarm and ECS. Standard library only.

    python -m vitals.probe http://127.0.0.1:8138/health/live

Exit 0 only when the URL answers 200 with a JSON body whose ``status`` is
``"UP"``; otherwise exit 1. Checking the body matters: many apps answer 200
with their web page for any path they do not serve, and that must not pass.
Point it at ``/health/live``, never ``/health/ready``: a database outage must
not get a working container restarted.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

# No proxy: the target is always this container, whatever HTTP_PROXY says.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def is_up(url: str, timeout: float = 4.0) -> bool:
    try:
        with _opener.open(url, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            body = json.loads(resp.read(65536))
    except (urllib.error.URLError, OSError, ValueError):
        # HTTPError (503 and the rest) is a URLError; ValueError covers bad JSON.
        return False
    return isinstance(body, dict) and body.get("status") == "UP"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m vitals.probe URL", file=sys.stderr)
        return 2
    return 0 if is_up(args[0]) else 1


if __name__ == "__main__":
    sys.exit(main())
