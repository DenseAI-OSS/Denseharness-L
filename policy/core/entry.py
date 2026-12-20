"""Load the deployment-local CLI with system Python, before optional dependencies."""

import sys
from pathlib import Path

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    from core.cli import main

    sys.exit(main(root, sys.argv[1:]))
