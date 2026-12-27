import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['ABT_CONFIG'] = str(Path(tempfile.gettempdir()) / 'abt-tests-have-no-config.json')   # defaults, never an installed copy
