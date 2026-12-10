import sys
from pathlib import Path

# Make `config` and `app` importable without installing the backend as a package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
