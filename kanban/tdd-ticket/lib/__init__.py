import sys
from pathlib import Path

# The commit tool and its leg list ship in helper-skill, beside this skill.
COMMIT_TOOL = Path(__file__).resolve().parents[2] / "helper-skill" / "commit.py"
sys.path.append(str(COMMIT_TOOL.parent))
