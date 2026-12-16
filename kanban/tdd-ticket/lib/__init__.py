import sys
from pathlib import Path

# The commit tool and its leg list ship in helper-skill, beside this skill.
sys.path.append(str(Path(__file__).resolve().parents[2] / "helper-skill"))
