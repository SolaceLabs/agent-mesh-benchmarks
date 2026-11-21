"""Run task specs through the Microsoft Agent Framework arm (see arms/maf/agent.py and arms/fw_common.py).

  BENCH_DATASET=longsession python -m arms.maf.run --dataset longsession --set std-40 \
      --model claude-sonnet-5-5 --variant stock --repeats 1 --out results/x/maf-stock.jsonl
"""

import os
import sys

from arms import fw_common
from arms.maf import agent

if __name__ == "__main__":
    os.environ.setdefault("BENCH_DATASET", sys.argv[sys.argv.index("--dataset") + 1] if "--dataset" in sys.argv else "")
    fw_common.main(agent, agent.VARIANTS)
