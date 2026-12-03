"""Run a command and forward SIGINT and SIGTERM to it, as `uv run` does.

The container stop smoke test puts the launcher behind this wrapper: a group
signal then reaches the launcher twice, once directly and once forwarded.
"""

from __future__ import annotations

import contextlib
import signal
import subprocess
import sys


def main() -> int:
    child = subprocess.Popen(sys.argv[1:])

    def forward(signum: int, _frame: object) -> None:
        with contextlib.suppress(ProcessLookupError):
            child.send_signal(signum)

    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, forward)
    code = child.wait()
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(main())
