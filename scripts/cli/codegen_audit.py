"""Audit native objects from CTest without the CLI environment."""

import argparse
import sys
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    verify = parser.add_subparsers(dest="command", required=True).add_parser("verify")
    verify.add_argument("--tier", type=int, choices=(1,), required=True)
    verify.add_argument("--object", nargs="+", action="extend", required=True)
    verify.add_argument("--gates", required=True)
    verify.add_argument("--ir")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts.cli.commands.core import audit

    for obj in args.object:
        audit(obj, args.gates, args.ir)


if __name__ == "__main__":
    main()
