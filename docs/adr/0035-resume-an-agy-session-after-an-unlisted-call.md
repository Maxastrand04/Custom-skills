# ADR-0035: Resume an agy session after an unlisted call

**Decision:** When a call on neither list ends an `agy` station's session, the Antigravity harness MUST resume that same session, telling it the call was denied, until the station finishes or its time cap runs out.

**Reason:** `agy -p` ends a session at the first call no rule covers, with exit code 0 and an empty final message, while a call a deny rule matches lets it carry on. Halting the station there and naming the tool lost, because a denied call is a detour for a Claude station and a station should behave the same in either harness. Treating the empty message as a crash lost too, since the rerun would likely ask for the same tool again.

**Consequence:** One station run can be several `agy` processes on one conversation, so the time cap covers them together, never each. The harness has to collect the denied calls from every one of them. An empty final message alone doesn't mean a crash, so the harness has to tell the two apart.

**Scope:** `kanban/tdd-ticket/lib/agy.py`

**Date:** 2026-12-17
