"""Grade the routing probes: grade() checks the reply carries the facts;
grade_route() checks, from the attempt's tap calls, that the orchestrator
called exactly the peers the question needs."""

PEER_PREFIX = "peer_"


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:
    reply = (turns[-1]["text"] if turns else "").replace(",", "").lower()
    return {"pass": all(e.lower() in reply for e in spec["expect"]), "rule": "route"}


def grade_route(spec: dict, record: dict, calls: list[dict]) -> dict:
    called = []
    for c in calls:
        called += [n for n in c["response"].get("toolCalls") or [] if n.startswith(PEER_PREFIX)]
    want = {PEER_PREFIX + p for p in spec["peers"]}
    routed = set(called) == want
    answer = bool((record.get("grade") or {}).get("pass"))
    return {"pass": answer and routed, "answer": answer, "routed": routed,
            "wrongPeers": sorted(set(called) - want), "missedPeers": sorted(want - set(called)),
            "peerCalls": len(called)}
