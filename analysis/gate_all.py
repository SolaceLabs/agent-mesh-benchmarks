"""Run the accounting gate (analysis/tap_check.py) on every arm of every result folder.

  python -m analysis.gate_all results/repro-*

Each record file <arm>[-<set>].jsonl is checked against its recording-proxy log tap-<arm>.jsonl
(or window-<arm>.jsonl behind the incident's window proxy). Prints one line per arm and exits
non-zero when any arm fails or has no proxy log.
"""

import pathlib
import subprocess
import sys

SKIP = ("tap-", "window-")
SUFFIXES = (".warmup.jsonl", ".infra-errors.jsonl", ".window.jsonl")


def proxy_log(record: pathlib.Path) -> pathlib.Path | None:
    stem = record.stem
    candidates = [stem]
    if "-" in stem:
        candidates.append(stem.rsplit("-", 1)[0])
    for name in candidates:
        for prefix in ("tap-", "window-"):
            path = record.with_name(f"{prefix}{name}.jsonl")
            if path.is_file():
                return path
    return None


def main() -> None:
    failed = 0
    for folder in map(pathlib.Path, sys.argv[1:]):
        for record in sorted(folder.glob("*/*.jsonl")):
            if record.name.startswith(SKIP) or record.name.endswith(SUFFIXES):
                continue
            log = proxy_log(record)
            if log is None:
                print(f"NO PROXY LOG  {record}")
                failed += 1
                continue
            out = subprocess.run([sys.executable, "-m", "analysis.tap_check", str(record), str(log)],
                                 capture_output=True, text=True)
            verdict = "PASS" if "ACCOUNTING GATE: PASS" in out.stdout else "FAIL"
            failed += verdict != "PASS"
            print(f"{verdict:12}  {record}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
