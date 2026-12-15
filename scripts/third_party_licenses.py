"""Rewrite the package tables in THIRD-PARTY-LICENSES.md from uv.lock and the runtime study's
requirements files. Installs each set into a temporary Python 3.12 environment and reads the
licence each package declares, so it needs `uv` and network access.

  python scripts/third_party_licenses.py
"""

import json
import pathlib
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOC = ROOT / "THIRD-PARTY-LICENSES.md"
PIP_LICENSES = "pip-licenses==6.0.1"


def run(*cmd: str) -> str:
    return subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True, text=True).stdout


def licences(requirements: pathlib.Path) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:
        python = f"{tmp}/venv/bin/python"
        run("uv", "venv", "-q", "--python", "3.12", f"{tmp}/venv")
        run("uv", "pip", "install", "-q", "--python", python, "--no-deps", "--require-hashes", "-r", str(requirements))
        return json.loads(run("uvx", PIP_LICENSES, f"--python={python}", "--from=mixed", "--with-urls", "--format=json"))


def harness() -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:
        exported = pathlib.Path(tmp) / "requirements.txt"
        run("uv", "export", "-q", "--frozen", "-o", str(exported))
        return licences(exported)


def licence(declared: str) -> str:
    """Some packages declare the full licence text; keep its title."""
    return "; ".join(dict.fromkeys(part.strip().splitlines()[0] for part in declared.split("; ") if part.strip()))


def url(r: dict) -> str:
    return r["URL"] if r["URL"] != "UNKNOWN" else f"https://pypi.org/project/{r['Name']}/"


def table(rows: list[dict], used_by: dict | None = None) -> str:
    out = ["| Package | Version | Licence | URL |" + (" Used by |" if used_by else ""),
           "|---|---|---|---|" + ("---|" if used_by else "")]
    for r in rows:
        line = f"| {r['Name']} | {r['Version']} | {licence(r['License'])} | {url(r)} |"
        out.append(line + (f" {', '.join(used_by[r['Name'], r['Version']])} |" if used_by else ""))
    return "\n".join(out)


def images() -> str:
    rows, used_by = {}, {}
    for f in sorted((ROOT / "overhead/prod/locks").glob("requirements-*.txt"), key=lambda f: f.stem):
        for r in licences(f):
            key = r["Name"], r["Version"]
            rows[key] = r
            used_by.setdefault(key, []).append(f.stem.removeprefix("requirements-"))
    return table([rows[k] for k in sorted(rows, key=lambda k: (k[0].lower(), k[1]))], used_by)


def replace(doc: str, name: str, body: str) -> str:
    start, end = f"<!-- {name}:start -->\n", f"\n<!-- {name}:end -->"
    head, rest = doc.split(start)
    return head + start + body + end + rest.split(end, 1)[1]


if __name__ == "__main__":
    doc = replace(DOC.read_text(), "harness", table(harness()))
    DOC.write_text(replace(doc, "images", images()))
