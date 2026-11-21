"""One line per arm from manytools.analyze output (read from stdin).

  python -m manytools.analyze <dir> --tasks | python -m manytools.table
"""

import json
import sys


def main() -> None:
    d = json.load(sys.stdin)
    print("arm | acc | route ok | wrong-tool calls (attempts) | failed calls | framework calls/att | calls/att | "
          "$ total | $ /att | output | prompt first | prompt median | peak | tools first->last")
    for a, v in d.items():
        print(f"{a} | {v['accuracy']} | {v['requiredCallsMet']} | {v['wrongToolCalls']} ({v['attemptsWithWrongTool']}) | "
              f"{v['failedDomainCalls']} | {v['frameworkCallsPerAttempt']} | {v['llmCallsPerAttempt']} | {v['costTotal']} | "
              f"{v['costPerAttempt']} | {v['outputTotal']} | {v['firstCallPromptMedian']} | {v['medianPromptMedian']} | "
              f"{v['peakPrompt']} | {v['toolsOnFirstCall']}->{v['toolsOnLastCall']} | {v['statuses']}")
        fails = {k: x for k, x in (v.get("perTask") or {}).items() if "F" in x}
        if fails:
            print("   fails:", fails)


if __name__ == "__main__":
    main()
