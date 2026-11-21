"""Accounting gate for every arm in a results directory: records vs tap within 1%.

  python -m manytools.gate results/manytools/claude-sonnet-5-5 [--set all]

Runs analysis.tap_check on each <arm>-<set>.jsonl / tap-<arm>.jsonl pair and
prints one line per arm.
"""

import argparse
import pathlib
import subprocess
import sys


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--set", default="all")
    args = ap.parse_args()
    d = pathlib.Path(args.dir)
    ok = True
    for rec in sorted(p for p in d.glob(f"*-{args.set}.jsonl") if not p.name.startswith("tap-")):
        arm = rec.name[: -len(f"-{args.set}.jsonl")]
        tap = d / f"tap-{arm}.jsonl"
        res = subprocess.run([sys.executable, "-m", "analysis.tap_check", str(rec), str(tap)], capture_output=True, text=True)
        lines = res.stdout.splitlines()
        diffs = " ".join(l.split()[0] + "=" + l.split("diff=")[1] for l in lines if "diff=" in l)
        sent = next((l for l in lines if l.startswith("requests as sent")), "")
        print(f"{arm:16} {'PASS' if res.returncode == 0 else 'FAIL'}  {diffs}  {sent[18:200]}")
        ok &= res.returncode == 0
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
