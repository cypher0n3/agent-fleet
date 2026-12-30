"""Rewrite, or with --check verify, the generated entry bootstrap blocks of every tool."""

import sys

from agent_fleet_lib.bootstrap_blocks import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
