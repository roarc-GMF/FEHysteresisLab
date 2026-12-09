"""Source-tree entry point used by run.py: `python run.py [options]`."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fehysteresislab.app import main  # noqa: E402

if __name__ == '__main__':
    raise SystemExit(main())
