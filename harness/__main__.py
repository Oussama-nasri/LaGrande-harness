"""python -m harness demo | rehearse"""
import argparse
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m harness")
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="run the whole loop here, with simulated services")
    demo.add_argument("--ask", action="store_true", help="press the buttons yourself")
    demo.add_argument("--folder", type=Path, default=Path(".harness"), help="where the database and trace pages go")
    rehearse = commands.add_parser("rehearse", help="try the cloud version here: a page for the player and one for your phone")
    rehearse.add_argument("--port", type=int, default=8799)
    rehearse.add_argument("--origins", default="", help="other pages that may send feedback, such as a local copy of the game")
    args = parser.parse_args()
    if args.command == "rehearse":
        from .cloud.rehearsal import run
        run(args.port, args.origins)
        return 0
    # Windows consoles may not use UTF-8, and players write in Arabic.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from .demo import run
    index = run(args.folder, args.ask)
    print(f"\nTrace of every step: {index.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
