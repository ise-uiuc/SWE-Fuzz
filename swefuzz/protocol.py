"""The round protocol's parameters (Sections 3.2, 3.3 and 4.4): code defaults, overridable on the command line and
recorded in run.json. One run = one Protocol (F-36: changing it starts a new run)."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass


@dataclass(frozen=True)
class Protocol:
    calls: int = 100                 # tool calls per round (counted when admitted, F-39, F-40)
    cmd_timeout: int = 600           # seconds a command may run
    round_wall: int = 7200           # seconds a round may run
    notices: tuple[int, ...] = (15, 5)   # calls left when the agent is told
    max_rounds: int = 20             # counted rounds at most (stated in every task, F-36)
    flat_pp: float = 0.5             # stop rule: a gain below this many points ...
    flat_rounds: int = 2             # ... in this many rounds in a row (compared in hundredths, F-35)
    unit_min: int = 40               # targeted: bundle small items of one file up to this many arms (F-51, F-57)
    unit_max: int = 100              # targeted: an item has at most this many arms (F-50)
    unit_members: int = 12           # targeted: functions per bundled unit at most
    proximity: bool = True           # targeted: bundle in source order (F-57)
    stop_after: int | None = None    # whole programs: counted rounds per call (round-robin over modules)

    @classmethod
    def whole(cls) -> Protocol:
        """RQ4 (Section 5.4): RQ1's protocol on each module, three counted rounds per module; WholeProgram runs them one
        counted round per module per pass (RoundRunner stop_after=1)."""
        return cls(stop_after=3)

    def replace(self, **kw) -> Protocol:
        return dataclasses.replace(self, **kw)
