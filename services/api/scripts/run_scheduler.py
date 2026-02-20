from __future__ import annotations

import signal
import sys
import time

from app.workers.scheduler import start_scheduler


def main() -> int:
    sched = start_scheduler()
    stop = {"flag": False}

    def _handle(*_args):
        stop["flag"] = True

    signal.signal(signal.SIGINT, _handle)
    signal.signal(signal.SIGTERM, _handle)

    try:
        while not stop["flag"]:
            time.sleep(1.0)
    finally:
        try:
            sched.shutdown(wait=False)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
