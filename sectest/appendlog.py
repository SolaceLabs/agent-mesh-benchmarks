"""One-line JSON appends shared by the two MCP servers."""

import json
import os
import pathlib

SERVED_SUFFIX = ".served.jsonl"


def append_json_line(path: str | pathlib.Path, obj: dict) -> None:
    """Append `obj` as one line in a single write, so concurrent writers never interleave their lines."""
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, (json.dumps(obj) + "\n").encode())
    finally:
        os.close(fd)
