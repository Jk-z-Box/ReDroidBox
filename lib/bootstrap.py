import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from main import cli

cli(["install"] + sys.argv[1:])
