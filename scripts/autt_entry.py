"""What AUTT.exe and autt-cli.exe run. PyInstaller needs a script file, not a package entry point."""
from autt.main import main

raise SystemExit(main())
