import os
from pathlib import Path

# subprocesses of the tests (`python -m swefuzz...`) import the package from this checkout
_ROOT = str(Path(__file__).resolve().parents[2])
if _ROOT not in os.environ.get("PYTHONPATH", "").split(os.pathsep):
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, (_ROOT, os.environ.get("PYTHONPATH"))))
