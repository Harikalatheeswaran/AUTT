"""Build the standalone AUTT app: Builds\\AUTT\\AUTT.exe (window) and autt-cli.exe (terminal).

    uv run --group build python scripts\\build.py
    uv run --group build python scripts\\build.py --icon my-logo.png --model parakeet-v3-int8

The work is done by src\\autt\\app_build.py, which the window's "Build app" dialog uses too.
Run with --help to see every option.
"""
import sys
from pathlib import Path

# Use the source next to this script; GUI builds prepare dependencies without reinstalling AUTT.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from autt import app_build  # noqa: E402

if __name__ == "__main__":
    try:
        sys.exit(app_build.main())
    except KeyboardInterrupt:
        print("\nStopped. Nothing was finished; run the build again when you are ready.", flush=True)
        sys.exit(130)
