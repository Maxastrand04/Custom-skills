"""The orchestrator's settings file: which harness and model each station runs on.

Nothing here has a default. Every station's harness, model, rerun harness and
rerun model, and every harness's limits, come from the file. See ADR-0020.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

SETTINGS_PATH = Path(__file__).parent.parent / "settings.json"


class SettingsError(Exception):
    """The settings file can't start a run. `str()` is the one line `run` prints
    as its stop, naming the file or the entry at fault."""


@dataclass(frozen=True)
class StationSetting:
    """Where one station runs on one route, and where it reruns after a failed
    validation. Models are spelled the way their harness spells them."""

    harness: str  # a key of `harnesses` in the file, such as "claude"
    model: str  # passed to the harness as written, such as "sonnet"
    rerun_harness: str
    rerun_model: str


@dataclass(frozen=True)
class Settings:
    """The part of the settings file one run needs.

    `stations` maps every station on the run's route to its setting.
    `limits` maps every harness that any of those stations names, as harness
    or rerun harness, to that harness's limits as the file holds them, such
    as `{"budget_usd": 5}` for "claude".
    """

    stations: dict[str, StationSetting]
    limits: dict[str, dict]


def load(level: str, route: list[str], path: Path = SETTINGS_PATH) -> Settings:
    """Read the settings file and check it can run `route` at `level`.

    The file is JSON:

        {
          "harnesses": {"claude": {"budget_usd": 5}},
          "routes": {
            "<level>": {
              "<station>": {"harness": "claude", "model": "sonnet",
                            "rerun_harness": "claude", "rerun_model": "opus"}
            }
          }
        }

    Reads the file and changes nothing. Checks only `level`'s route; another
    level's entries may be missing or wrong. Stations in the file that are not
    in `route` are ignored.

    Raises SettingsError, naming what failed, when:

    - the file is missing or is not valid JSON, naming the path;
    - `routes` has no `level`, or `level` has no entry for a station in
      `route`, naming the level and station;
    - an entry lacks one of its four keys, or one is not a non-empty
      string, naming the level, station and key;
    - an entry names a harness, as harness or rerun harness, that the
      orchestrator has no harness piece for, or whose command is not
      installed, naming the level, station and harness;
    - a named harness has no block under `harnesses`, or its piece rejects
      the block's limits, naming the harness.
    """
    raise NotImplementedError
