"""Entry point. Run as:  python -I run.py <command>   (-I keeps the working directory off the import path)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))

from nextpin_data.cli import main  # noqa: E402

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
