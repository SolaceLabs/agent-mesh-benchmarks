"""Compare the tool definitions two arms actually sent (tap --dump-bodies), for the fairness check.

  python -m manytools.compare_bodies <a.bodies/request-001.json> <b.bodies/request-001.json>
"""

import json
import sys


def main() -> None:
    a, b = (json.load(open(p)) for p in sys.argv[1:3])
    ta, tb = ({t.get("name"): t for t in x.get("tools") or []} for x in (a, b))
    common = sorted(set(ta) & set(tb))
    same_desc = sum(ta[n].get("description") == tb[n].get("description") for n in common)
    same_schema = sum(ta[n].get("input_schema") == tb[n].get("input_schema") for n in common)
    print(f"tools a={len(ta)} b={len(tb)} common={len(common)} sameDescription={same_desc} sameSchema={same_schema}")
    for n in common:
        if ta[n].get("input_schema") != tb[n].get("input_schema") or ta[n].get("description") != tb[n].get("description"):
            print(" differs:", n)
            print("  a", json.dumps({k: ta[n].get(k) for k in ("description", "input_schema")})[:400])
            print("  b", json.dumps({k: tb[n].get(k) for k in ("description", "input_schema")})[:400])
            break
    print("only a:", sorted(set(ta) - set(tb)))
    print("only b:", sorted(set(tb) - set(ta)))
    sys_len = lambda x: len(json.dumps(x.get("system")))  # noqa: E731
    print("system chars a", sys_len(a), "b", sys_len(b))


if __name__ == "__main__":
    main()
