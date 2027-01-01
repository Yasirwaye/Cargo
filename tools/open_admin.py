"""Open the owner console in your browser. The first time, paste once (the token is already on your clipboard); this browser remembers it after that.

    python tools/open_admin.py [--server https://labuuh-cargo-test.yasirwaye.workers.dev]

The token is never printed or put in a web address."""
import argparse
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

TOKEN = Path(os.environ.get("LBC_OWNER_TOKEN_FILE") or Path.home() / ".labuuh_cargo_owner_token")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", default=os.environ.get("LBC_SERVER", "https://labuuh-cargo-test.yasirwaye.workers.dev"))
    args = parser.parse_args(argv)
    if not TOKEN.exists():
        print(f"There is no owner token at {TOKEN}.")
        return 1
    copied = False
    for command in (["pbcopy"], ["clip"], ["xclip", "-selection", "clipboard"]):
        try:
            subprocess.run(command, input=TOKEN.read_bytes().strip(), check=True)
            copied = True
            break
        except (OSError, subprocess.CalledProcessError):
            continue
    webbrowser.open(args.server.rstrip("/") + "/admin")
    print("Opened the owner console." + (" The token is on your clipboard: paste it once, and this browser will remember it." if copied else " Paste your owner token once."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
