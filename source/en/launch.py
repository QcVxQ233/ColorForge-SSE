import sys
from pathlib import Path

if __name__ == "__main__":
    if Path(sys.executable).stem.lower().endswith("cli"):
        from cli import main

        sys.exit(main())
    else:
        from gui import main

        main()
