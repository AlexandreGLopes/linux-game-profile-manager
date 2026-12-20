#!/usr/bin/env python3
"""Game Profile Manager: ponto de entrada."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

from gpm.main import main  # noqa: E402

if __name__ == "__main__":
    main()
