"""Run task specs through the Google ADK arm (see arms/adk/agent.py and arms/fw_common.py).

  BENCH_DATASET=longsession python -m arms.adk.run --dataset longsession --set std-40 \
      --model claude-sonnet-5-5 --variant stock --repeats 1 --out results/x/adk-stock.jsonl
"""

import os
import sys

from arms import fw_common
from arms.adk import agent

if __name__ == "__main__":
    os.environ.setdefault("BENCH_DATASET", sys.argv[sys.argv.index("--dataset") + 1] if "--dataset" in sys.argv else "")
    fw_common.main(agent, agent.VARIANTS)
