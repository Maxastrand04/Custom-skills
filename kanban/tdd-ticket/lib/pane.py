"""Station updates for the ticket pane, sent through its mailbox file. See ADR-0017 and ADR-0029."""

from __future__ import annotations

import json
import os
import time
from typing import Literal

INBOX_ENV = "TICKET_PANE_INBOX"


def send(route: list[str], at: int, state: Literal["running", "halted"] = "running") -> None:
    """Tell the ticket pane where the run stands, if a pane listens.

    The update lists every station in `route`, in order: those before `at`
    are `done`, the one at `at` is `state`, and those after it are
    `not started`. An `at` of `len(route)` marks every station `done`, as
    the run's last update does.

    The update is JSON, `{"stations": [{"name": ..., "state": ...}, ...]}`,
    the `running` station also carrying `"since"`, the time of this call
    in milliseconds since the epoch. It replaces the file the
    `TICKET_PANE_INBOX` environment variable names in one step, so a reader
    sees the old update or the new one, never part of one.

    Never raises: with the variable unset or empty, or any failed write, it
    sends nothing and returns. It reads nothing back, per ADR-0015.

    `route` is the whole route as the pane shows it, architect-ticket first
    on medium and major. `at` runs from 0 to `len(route)`.
    """
    path = os.environ.get(INBOX_ENV)
    if not path:
        return
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        stations = []
        for index, name in enumerate(route):
            if index < at:
                stations.append({"name": name, "state": "done"})
            elif index == at:
                station = {"name": name, "state": state}
                if state == "running":
                    station["since"] = int(time.time() * 1000)
                stations.append(station)
            else:
                stations.append({"name": name, "state": "not started"})
        with open(tmp, "w") as file:
            json.dump({"stations": stations}, file)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
