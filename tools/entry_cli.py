# pyinstaller needs a plain script to start from
import sys

from trueinch.cli import main

sys.exit(main())
