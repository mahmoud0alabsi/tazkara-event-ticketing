import re
import stat
from pathlib import Path

import pytest

from scripts.create_env import create_env_file

EXAMPLE = Path(__file__).resolve().parent.parent / ".env.example"


def read_values(path):
    lines = path.read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if line and line[0] != "#")


def test_writes_random_key_and_keeps_other_values(tmp_path):
    env_path = tmp_path / ".env"

    create_env_file(EXAMPLE, env_path)

    values = read_values(env_path)
    example = read_values(EXAMPLE)
    assert example.pop("SECRET_KEY") == ""
    assert re.fullmatch(r"[A-Za-z0-9_-]{50,}", values.pop("SECRET_KEY"))
    assert values == example
    assert stat.S_IMODE(env_path.stat().st_mode) == 0o600


def test_each_run_creates_a_different_key(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()

    create_env_file(EXAMPLE, first / ".env")
    create_env_file(EXAMPLE, second / ".env")

    assert (
        read_values(first / ".env")["SECRET_KEY"]
        != read_values(second / ".env")["SECRET_KEY"]
    )


def test_never_overwrites(tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_text("SECRET_KEY=mine\n")

    with pytest.raises(FileExistsError):
        create_env_file(EXAMPLE, env_path)

    assert env_path.read_text() == "SECRET_KEY=mine\n"
