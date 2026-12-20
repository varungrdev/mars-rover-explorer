"""Build the AUTH_USERS value (password hashes) for the two allowed users.

Usage:  python scripts/hash_password.py
It asks for each user's password (input is hidden) and prints a line such as
    AUTH_USERS=kavithalschool:pbkdf2_sha256$...,admin:pbkdf2_sha256$...
Put that line in a local .env file, or set AUTH_USERS in the Vercel / Render dashboard.
Never commit it to Git.

When input is piped (not a terminal), one password per line is read from stdin,
in the order of the users listed below.
"""

import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.auth import ALLOWED_USERS, hash_password  # noqa: E402


def main() -> None:
    interactive = sys.stdin.isatty()
    parts = []
    for user in ALLOWED_USERS:
        if interactive:
            pw = getpass.getpass(f"Password for {user}: ")
            if pw != getpass.getpass(f"Repeat password for {user}: "):
                sys.exit(f"Passwords for {user} do not match")
        else:
            pw = sys.stdin.readline().rstrip("\r\n")
        if len(pw) < 8:
            sys.exit(f"Password for {user} must be at least 8 characters")
        parts.append(f"{user}:{hash_password(pw)}")
    print("AUTH_USERS=" + ",".join(parts))


if __name__ == "__main__":
    main()
