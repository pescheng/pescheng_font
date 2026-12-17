"""Entry point for the frozen command-line program (PyInstaller)."""
import sys

from kurdifont.cli import main

if __name__ == "__main__":
    sys.exit(main())
