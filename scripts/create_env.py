"""Create .env from .env.example with a fresh random SECRET_KEY.

Uses only the standard library, so it runs before Django can start.
"""

import os
import secrets
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def create_env_file(example_path, env_path):
    """Write env_path; raise FileExistsError rather than overwrite it."""
    lines = Path(example_path).read_text(encoding="utf-8").splitlines()
    if "SECRET_KEY=" not in lines:
        raise ValueError(f"{example_path} has no blank SECRET_KEY= line.")
    key_line = f"SECRET_KEY={secrets.token_urlsafe(50)}"
    lines = [key_line if line == "SECRET_KEY=" else line for line in lines]

    # O_EXCL makes the existence check atomic; 0o600 keeps the file private.
    fd = os.open(env_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as env_file:
        env_file.write("\n".join(lines) + "\n")


def main():
    try:
        create_env_file(BASE_DIR / ".env.example", BASE_DIR / ".env")
    except FileExistsError:
        print(".env already exists; leaving it unchanged.", file=sys.stderr)
        return 1
    print("Created .env with a new SECRET_KEY.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
