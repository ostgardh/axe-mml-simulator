"""Terminal front end: python3 -m axesim"""
import argparse
import os
import sys

from .session import Session

CTRL_D = "\x04"


def show(text):
    if text:
        print(f"\n{text}\n")


def main():
    args = argparse.ArgumentParser(prog="axesim", description="AXE MML simulator")
    args.add_argument("--state", default=os.path.expanduser("~/.axesim.json"),
                      help="state file (default: %(default)s)")
    args.add_argument("--reset", action="store_true", help="forget the saved state")
    opts = args.parse_args()
    if opts.reset and os.path.exists(opts.state):
        os.remove(opts.state)
    try:
        session = Session(opts.state)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        sys.exit(f"Cannot read {opts.state}: {e!r}\nUse --reset to start over.")
    interactive = sys.stdin.isatty()
    if interactive:
        try:
            import readline  # noqa: F401  (line editing and history)
        except ImportError:
            pass
        print(f"AXE MML SIMULATOR  {session.exchange.identity}\n"
              "HELP; lists commands, Ctrl-D fetches ordered printouts, EXIT; leaves.\n")
    while not session.done:
        prompt = " " if session.buffer else session.PROMPT
        try:
            line = input(prompt if interactive else "")
        except EOFError:
            if not interactive:
                show(session.release())
                break
            print()
            show(session.release() or "NO PRINTOUTS WAITING")
            continue
        except KeyboardInterrupt:
            session.buffer, session.pending = "", None
            print()
            continue
        if not interactive:
            print(f"{prompt}{line.replace(CTRL_D, '')}")
        for i, part in enumerate(line.split(CTRL_D)):
            if i:
                show(session.release())
            if part or CTRL_D not in line:
                show(session.feed(part))


if __name__ == "__main__":
    main()
