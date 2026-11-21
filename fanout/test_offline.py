"""Offline checks for the fan-out family (no SAM, no network): the generated tasks (recomputed from
the log service), task-set filters, the grader on constructed replies, per-call-model pricing, one
attempt through a fake client and a temporary ledger, the tap summaries and per-model gate, and the
lockstep driver against fake arms.

  python -m fanout.test_offline
"""

import collections
import json
import pathlib
import re
import sqlite3
import tempfile
import threading
import time

from arms.sam.client import SamClient
from common import pricing
from common.pricing import CallUsage
from fanout import lockstep, run, specs, tap, tap_models
from fanout.grade import grade
from logsession import api

NOTE_WORDS = 360
# sha256 of each of the first 42 lines (with its newline) of tasks.jsonl when results were collected on them.
FIRST_42_SHA256 = [
    "fabda80009d2a609d19579392b0ed111de742bb4d9f7ad99ca8b27e3829f7e31",
    "7aafb3d234268633b94dc1b0c734b8b4636a72d7d8e5be4ba286bf076d4600ca",
    "e0d0db07e7c26223de8b7755fb4efe7acf6561ae3ef0d4641cde16cfa1908f17",
    "7b4564ec64f40a1c56a8bd85e9620b3f8cd44672452a229f48eb19c3fbe63395",
    "084d81dd26efe02981f1f08283934f494b2b7cc7ddcf095e65d320deaacde66f",
    "d0a84b6510dc14aa22f47e35677cd1bbd0eff418f35561f03199da267d8b88ca",
    "cd673a75e92e053c3b4b9a531567fe61cae8a856487cd0be35aea8631b9b1ad0",
    "18f2a50681d046d1071a327e7c5478cf1bd94210eca1b88423ba0501cc21e6bd",
    "2ec91ffcb59c0174e561190413c1d67bf79e8ad6f20aff1fdbbda27cf08b07f3",
    "801d4a1302ecdf350bd1c1631848588f1926b5b53b84740c43bce9c8adbfc48d",
    "c69013d74acab79fb438687ec1faae1c0ee3ebd60d81fb41465ce2ba8f22d8d7",
    "f4b6726ddbc31ac3f963c28983194993abd91f0741b06f9692418e2d53f8d520",
    "94b9f2bff469da3de8f25fb9c3ea4cf05b34e64f742cda1175a5e18102c62b20",
    "05e660d54d8e24dbb344fa725dcd2d2e2295af46f178af56e5da3c62de3cfeb4",
    "3774baded2b860bbe8697bf00d3d2720d998d13792ec2786cbcef4b97d50ef83",
    "4ef448e90420e2c4a8906e7185957461e5f9d436c8f51d59894c22ab5c14d625",
    "9b38e7c39a888db30b6ed860173386e26831ddddb308bae77da30b1381aabb6c",
    "19e7cdeaf38fd32d78f0075265e9f378fd62b989e5e4403818bde8f16e5730e2",
    "7de4955e9ce5d65c54cb1a394555f3e56df2e7095e40d4309a4175d85f7d5d7b",
    "e83448bd9368f606e4b904475be039408f35efcbbae52ca610f9e330623f4925",
    "cb91fb8a7c1704877f72eae6d4c5b7112389faf45744b8abd048e6c5d9fee562",
    "2c5cdb9859cfa62bdfe4e96cc3cef64e672b9ad715c46e0f0c453b9d93014c02",
    "1204ca996b8b137673fd9d20d06ffc58dc4f55d8862ad0ebadbee0c6a2da43fc",
    "a34cf945e8853d61157d09877b29ef269afab93be6ea32c8d6f25c849acc8136",
    "a404a99020a13765cbb898bf151ccdafa1d466f3e151f0623a0727103534176d",
    "f2d6391136f9b2dee4fbdb9924703f0ed3ffb71d8ef5429b37c93aa8d07410f2",
    "372fd86594335ccaf1f9a61eb7fca6a29f1645dab2c504de8932e1df757aa1d6",
    "0a33158652f5ef0cd44ceca5dffa0a4ea66deee53567886d9bf02340d958d364",
    "06bad3991457d17dc11670f33e21cbf9d86bbaa701c962656447c80d8341110e",
    "fc48f54f37bc1d452e3a96bc523c5b471753b8b6f301c31832d5ad49874bf47e",
    "6234cb96cce492a2ffe2de257f643af52ff779ddfd0717e40b425d456931d2b1",
    "b7ce8d7101d6e369a8258584c233e6275b51e2f6e4083274163d0254460827b3",
    "ed1b2090d55ec08efbe1673a39e8cedb2d53ea6087283673aa12f518f7b9be06",
    "0545310fbb5f7c4c307495215a8c8202dc48783927b1b63eccebabd1877c1d98",
    "a26d41c4a4ba38e1990d7aabbb74d376367e0dcb1338fe29682d088290b4a201",
    "de0658d28ab81f227772eaeea63b3d2dafa569291bfe3927921a2cb3256dca04",
    "275d852c371e5517a3a7c4523b55ade66fe3380587776e6ab7fed6dddb5a605a",
    "cc26847969edd9c7ab0ff5207db611cae83bc211bde38c273d3e5c3a2968823e",
    "595efeb612a4aeb71b771ee442f5e02f086c51f97ce30115655f1e0d619eabeb",
    "ac38633ee960a9809e449e394e4f9c4ed6b93983852fb526b7f1aad7b04c2ada",
    "f0c630c6e2195af92e9f709145f3d6def3e1510ffbcb3351c6d3277bb0525fa0",
    "aebad33dc96737be1dd05c3e967d419215941a1766d38ff8592876a39f12285f",
]


def answer_for(item: dict) -> str:
    return " ".join([*item.get("expectStrings", []), *(str(v) for v, _ in item.get("expectNumbers", []))])


def wrong_number(item: dict) -> str:
    return str(item["expectNumbers"][0][0] + 7)


def reply_for(spec: dict, overrides: dict[str, str] | None = None, fmt: str = "{n}: {a}") -> str:
    answers = {f"A{n}": answer_for(it) for n, it in enumerate(spec["items"], 1)}
    if spec["synth"]:
        answers["S"] = answer_for(spec["synth"])
    answers.update(overrides or {})
    return "Some reasoning first.\nA1: 999 (a draft)\n" + "\n".join(
        fmt.format(n=label, a=a) if label != "S" else f"S: {a}" for label, a in answers.items() if a is not None)


def note_for(item: dict, words: int = NOTE_WORDS, answer: str | None = None, body: str = "") -> str:
    final = f"\nAnswer: {answer_for(item) if answer is None else answer}" if answer != "" else ""
    return f"# Incident note\n{body}\n" + " ".join(["evidence"] * words) + final


def notes_for(spec: dict) -> dict[str, str]:
    return {f"/note-{n}.md": note_for(it) for n, it in enumerate(spec["items"], 1)}


def turn(text: str) -> list[dict]:
    return [{"text": text, "seconds": 1.0, "taskId": "t"}]


def test_specs() -> None:
    ids = lambda s: [t["taskId"] for t in specs.load(s)]
    assert len(specs.load("all")) == 45
    assert ids("all@i1") == [f"fan-{r}-k{k}-i1" for r, k in [("lookup", 4), ("lookup", 8), ("notes", 4), ("notes", 8),
                                                              ("deep", 4), ("deep", 8), ("chain", 4), ("notes", 16)]]
    assert ids("all:k16") == ["fan-notes-k16-i1", "fan-notes-k16-i2", "fan-notes-k16-i3"]
    assert ids("notes:k16@i1") == ["fan-notes-k16-i1"] and ids("notes:k16@i3") == ["fan-notes-k16-i3"]
    assert ids("all:k8@i1") == ["fan-lookup-k8-i1", "fan-notes-k8-i1", "fan-deep-k8-i1"]
    assert ids("all:k4@i2") == ["fan-lookup-k4-i2", "fan-notes-k4-i2", "fan-deep-k4-i2", "fan-chain-k4-i2"]
    assert len(specs.load("notes")) == 15 and len(specs.load("chain")) == 6 and ids("notes:k4@i3") == ["fan-notes-k4-i3"]
    assert ids("notes@i1+i2") == ["fan-notes-k4-i1", "fan-notes-k4-i2", "fan-notes-k8-i1", "fan-notes-k8-i2",
                                  "fan-notes-k16-i1", "fan-notes-k16-i2"]
    assert ids("lookup+notes:k8@i1+i2") == ["fan-lookup-k8-i1", "fan-lookup-k8-i2", "fan-notes-k8-i1", "fan-notes-k8-i2"]
    assert len(specs.load("deep")) == 12 and ids("deep:k4+k8@i6") == ["fan-deep-k4-i6", "fan-deep-k8-i6"]
    assert ids("all")[0] == "fan-lookup-k4-i1" and ids("all")[-1] == "fan-notes-k16-i3"
    assert all(t["dataset"] == "fanout" and t["files"] == [] for t in specs.load("all"))
    for bad in ("chain:k8", "notes:k16@i4", "lookup:k16", "nonsense", "all:k3", "all:x", "all@i9", "all@", "all:", "all@x1", "lookup@i1:k4"):
        try:
            specs.load(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad} should raise ValueError")
    print("ok specs filters: regimes, :k, @instances, pilot all@i1, empty selection raises")


def test_grader() -> None:
    for spec in specs.load("all"):
        files = notes_for(spec) if spec["regime"] == "notes" else {}
        g = grade(spec, turn(reply_for(spec)), files)
        assert g["pass"] and g["itemsPassed"] == spec["k"], (spec["taskId"], g)
        assert g["synthPass"] is (True if spec["synth"] else None)
        assert (g["notesPassed"], g["noteWords"] is None) == ((spec["k"], False) if files else (None, True))
        numeric = next((n for n, it in enumerate(spec["items"], 1) if it.get("expectNumbers")), None)
        wrong = grade(spec, turn(reply_for(spec, {f"A{numeric}": wrong_number(spec["items"][numeric - 1])})), files)
        assert not wrong["pass"] and [d["pass"] for d in wrong["detail"]].count(False) == 1, wrong
        assert not wrong["detail"][numeric - 1]["pass"]
        decorated = grade(spec, turn(reply_for(spec, fmt="**{n}:** `{a}`")), files)
        assert decorated["pass"], decorated
        if spec["synth"]:
            assert grade(spec, turn(reply_for(spec, {"S": None})), files)["synthPass"] is False
    print("ok grader: perfect, wrong number, markdown decoration, missing S")

    spec = specs.load("lookup:k4@i1")[0]
    rejected = next(n for n, it in enumerate(spec["items"], 1) if it.get("rejectStrings"))
    item = spec["items"][rejected - 1]
    both = f"{item['expectStrings'][0]} or {item['rejectStrings'][0]}"
    g = grade(spec, turn(reply_for(spec, {f"A{rejected}": both})), {})
    assert not g["detail"][rejected - 1]["pass"] and g["itemsPassed"] == spec["k"] - 1, g
    assert grade(spec, turn(""), {})["itemsPassed"] == 0
    assert grade(spec, [], {})["detail"][0]["answer"] == ""
    print("ok grader: rejected string beside the right one fails; empty reply fails")

    one = lambda value, line: grade({"regime": "lookup", "items": [{"type": "x", "expectNumbers": [[value, 0]]}], "synth": None},
                                    turn(f"A1: {line}"), {})["pass"]
    assert not one(5, "4 (the 14:27 window had more 5xx responses)") and not one(14, "9 (vs 14:27 window)")
    assert not one(9, "19 (I first counted 9)") and one(1234, "1,234") and one(7358, "7358 ms")
    assert one(5, "5 (14:27 had more)") and one(28, "2026-10-28T14:27:00Z had 28") and not one(5, "no number here")
    synth = lambda line: grade({"regime": "lookup", "items": [], "synth": {"expectNumbers": [[5, 0]]}}, turn(f"S: {line}"), {})
    assert synth("-5")["synthPass"] and synth("5")["synthPass"] and not synth("-6")["synthPass"]
    assert not one(5, "-5") and one(0.5, "0.5") and one(2, "2.0")
    print("ok grader: only the first number counts (clock times, 5xx, dates, thousands separators ignored); S is absolute")

    spec = specs.load("notes:k4@i1")[0]
    items = spec["items"]
    count = items[next(i for i, it in enumerate(items) if it["type"] == "count_5xx")]
    rej = items[next(i for i, it in enumerate(items) if it.get("rejectStrings"))]
    ci, ri = items.index(count), items.index(rej)
    others = [i for i in range(4) if i not in (ci, ri)]
    files = notes_for(spec)
    del files[f"/note-{others[0] + 1}.md"]
    files[f"/note-{others[1] + 1}.md"] = note_for(items[others[1]], 50)
    files[f"/note-{ci + 1}.md"] = note_for(count, answer="")
    g = grade(spec, turn(reply_for(spec)), files)
    expected_pass = [i == ri for i in range(4)]
    assert [d["notePass"] for d in g["detail"]] == expected_pass, g
    assert g["noteWords"][others[0]] == 0 and g["noteWords"][others[1]] < 100 and g["noteWords"][ri] >= NOTE_WORDS
    assert g["itemsPassed"] == 4 and g["synthPass"] and not g["pass"] and g["notesPassed"] == 1
    assert g["detail"][ci]["noteAnswer"] == "" and g["detail"][ri]["noteAnswer"] == answer_for(rej)
    print("ok grader: missing, short and Answer-less notes fail")

    wrong = wrong_number(count)
    cases = {
        "no Answer: line, right value in the body": (count, note_for(count, answer="", body=f"The answer is {answer_for(count)}.")),
        "wrong number in Answer: line, right one in the body": (count, note_for(count, answer=wrong, body=answer_for(count))),
        "rejected string in the Answer: line": (rej, note_for(rej, answer=f"{answer_for(rej)} {rej['rejectStrings'][0]}")),
        "earlier right Answer: line, last one wrong": (count, note_for(count, body=f"Answer: {answer_for(count)}", answer=wrong)),
        "clock time before the value": (count, note_for(count, answer=f"14:27 window had {wrong}")),
        "a 349-word note": (count, note_for(count, words=NOTE_WORDS - 20)),
    }
    for label, (item, note) in cases.items():
        n = items.index(item) + 1
        g = grade(spec, turn(reply_for(spec)), {**notes_for(spec), f"/note-{n}.md": note})
        assert g["detail"][n - 1]["notePass"] is False and g["notesPassed"] == spec["k"] - 1, (label, g)
    body_quote = note_for(rej, body=f"Log: authorization failed code={rej['rejectStrings'][0]} later error")
    g = grade(spec, turn(reply_for(spec)), {**notes_for(spec), f"/note-{ri + 1}.md": body_quote})
    assert g["detail"][ri]["notePass"] is True and g["pass"], g
    print("ok grader: note needs a right last Answer: line (350+ words); rejected string in the body is fine")

    files = {f"/note-01.md": note_for(items[0]), "Note-3.MD": note_for(items[2]),
             "notes/Note-02.md": note_for(items[1]), "/sub/dir/note-4.md": note_for(items[3])}
    g = grade(spec, turn(reply_for(spec)), files)
    assert g["pass"] and g["notesPassed"] == 4, g
    assert not grade(spec, turn(reply_for(spec)), {"/note-1.md.bak": note_for(items[0])})["pass"]
    print("ok grader: /note-01.md, Note-3.MD, directory prefixes accepted")


def test_pricing() -> None:
    long_haiku = CallUsage(uncached=50_000, cache_read=60_000, cache_write=0, output=1_000)
    short_haiku = CallUsage(uncached=10_000, cache_read=20_000, cache_write=5_000, output=500)
    sonnet = CallUsage(uncached=1_000, cache_read=40_000, cache_write=2_000, output=3_000)
    assert long_haiku.prompt > pricing.HAIKU_TIER_THRESHOLD
    assert [run.price_key(n) for n in ("claude-haiku-5-5", "us.anthropic.claude-haiku-5-5-v1:0", "HAIKU-latest",
                                       "anthropic/claude-sonnet-5-5", "claude-sonnet-5-5", "gpt-4o", "")] \
        == ["claude-haiku-5-5"] * 3 + ["claude-sonnet-5-5"] * 2 + [None, None]
    priced = run.price_calls([(long_haiku, "claude-haiku-5-5"), (short_haiku, "claude-haiku-5-5"),
                              (sonnet, "anthropic/claude-sonnet-5-5")])
    long_cost = (50_000 * 0.50 + 60_000 * 0.05 + 1_000 * 2.50) / 1e6
    short_cost = (10_000 * 0.10 + 20_000 * 0.01 + 5_000 * 0.125 + 500 * 0.50) / 1e6
    sonnet_cost = (1_000 * 2.0 + 40_000 * 0.10 + 2_000 * 2.5 + 3_000 * 10.0) / 1e6
    assert priced["costUsd"] == round(long_cost + short_cost + sonnet_cost, 6), priced
    haiku, son = priced["byModel"]["claude-haiku-5-5"], priced["byModel"]["claude-sonnet-5-5"]
    assert haiku["costUsd"] == round(long_cost + short_cost, 6) and haiku["llmCalls"] == 2
    assert haiku["peakPrompt"] == 110_000 and haiku["uncachedInput"] == 60_000 and haiku["cacheWrite"] == 5_000
    assert son["costUsd"] == round(sonnet_cost, 6) and son["output"] == 3_000 and set(son) == set(run.BY_MODEL_FIELDS)
    assert run.call_cost("claude-haiku-5-5", long_haiku) == pricing.call_cost("claude-haiku-5-5", long_haiku)
    unknown = run.price_calls([(sonnet, "claude-sonnet-5-5"), (sonnet, "gpt-4o")])
    assert unknown["costUsd"] is None and unknown["byModel"]["gpt-4o"]["costUsd"] is None
    assert unknown["byModel"]["claude-sonnet-5-5"]["costUsd"] == round(sonnet_cost, 6)
    assert run.price_calls([(sonnet, "")])["byModel"]["unknown"]["costUsd"] is None
    print("ok pricing: long-prompt Haiku tier, anthropic/ prefix, unmatched model -> None")


class FakeClient(SamClient):
    def __init__(self, platform_db: pathlib.Path, text: str, files: dict[str, str]):
        super().__init__("http://127.0.0.1:1", "BenchAgent", platform_db)
        self.text, self.files = text, files

    def send(self, text, session_id, files, data=None):
        return {"taskId": "task-1", "traceId": "trace-1", "contextId": "ctx-1"}

    def follow(self, task_id, timeout_s):
        return {"text": self.text, "tools": {"peer_BenchAgent": 2, "get_logs": 1}, "final": {"result": {}},
                "timedOut": False}

    def session_files(self, session_id):
        return self.files

    def ledger_calls(self, trace_ids, settle_s=1.5):
        return super().ledger_calls(trace_ids, settle_s)


def make_ledger(path: pathlib.Path, rows: list[dict], optional: bool = True, config: bool = False,
                details: tuple[str, ...] | None = None, detail_rows: list[dict] = ()) -> None:
    """A ledger shaped like the real one: `optional` adds agent_name/task_id, `config` model_config_id,
    `details` creates the details table with those columns (plus id)."""
    columns = ["id", "completed_time", "model_name", "trace_id", "uncached_input_tokens", "output_tokens",
               "cache_read_tokens", "cache_write_tokens", *(["agent_name", "task_id"] if optional else []),
               *(["model_config_id"] if config else [])]
    db = sqlite3.connect(path)
    db.execute(f"CREATE TABLE token_spend_ledger ({', '.join(columns)})")
    for r in rows:
        db.execute(f"INSERT INTO token_spend_ledger ({', '.join(columns)}) VALUES ({','.join('?' * len(columns))})",
                   [r.get(c) for c in columns])
    if details is not None:
        db.execute(f"CREATE TABLE token_spend_ledger_details ({', '.join(['id', *details])})")
        for d in detail_rows:
            db.execute(f"INSERT INTO token_spend_ledger_details ({', '.join(['id', *details])}) "
                       f"VALUES ({','.join('?' * (len(details) + 1))})", [d["id"], *(d.get(c) for c in details)])
    db.commit()
    db.close()


def row(id: str, at: int, model: str | None, u: int, r: int, w: int, o: int, trace: str = "trace-1", **extra) -> dict:
    return {"id": id, "completed_time": at, "model_name": model, "trace_id": trace, "uncached_input_tokens": u,
            "cache_read_tokens": r, "cache_write_tokens": w, "output_tokens": o, **extra}


def attempt(spec: dict, **ledger) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        db = pathlib.Path(tmp) / "platform.db"
        make_ledger(db, **ledger)
        rec = run.run_attempt(FakeClient(db, reply_for(spec), notes_for(spec)), spec, "arm", "claude-sonnet-5-5", 0, 5)
    json.dumps(rec)
    return rec


def test_run_attempt() -> None:
    run.DETAIL_SETTLE_S = 0
    spec = specs.load("notes:k4@i1")[0]
    named = [row("a", 1, "claude-sonnet-5-5", 1000, 5000, 2000, 400, agent_name="Orch", task_id="task-1"),
             row("b", 3, "claude-haiku-5-5", 50_000, 60_000, 0, 100, agent_name="Peer", task_id="task-2"),
             row("c", 2, "claude-haiku-5-5", 800, 0, 700, 200, agent_name="Peer", task_id="task-3"),
             row("z", 9, "claude-haiku-5-5", 1, 1, 1, 1, trace="other")]
    for optional in (True, False):
        rec = attempt(spec, rows=named, optional=optional)
        u, calls = rec["usage"], rec["calls"]
        assert rec["status"] == "ok" and rec["grade"]["pass"] and rec["turnSeconds"] == rec["turns"][0]["seconds"]
        assert (rec["regime"], rec["k"], rec["instance"], rec["toolCalls"]) == ("notes", 4, 1, 3)
        assert rec["patternCalls"] == {"peer": 2, "subTask": 0} and rec["cancelled"] is False
        assert u["llmCalls"] == 3 and u["uncachedInput"] == 51_800 and u["cacheRead"] == 65_000 and u["output"] == 700
        assert set(u["byModel"]) == {"claude-sonnet-5-5", "claude-haiku-5-5"} and u["byModel"]["claude-haiku-5-5"]["llmCalls"] == 2
        assert abs(u["costUsd"] - sum(b["costUsd"] for b in u["byModel"].values())) < 2e-6
        assert rec["observedModel"] == ["claude-haiku-5-5", "claude-sonnet-5-5"] and rec["unpricedFallbackCalls"] == 0
        assert [c["completed_time"] for c in calls] == [1, 2, 3] and {c["modelSource"] for c in calls} == {"ledger"}
        assert calls[2]["prompt"] == 110_000 and calls[2]["costUsd"] == round((50_000 * .5 + 60_000 * .05 + 100 * 2.5) / 1e6, 6)
        assert abs(sum(c["costUsd"] for c in calls) - u["costUsd"]) < 3e-6
        assert ("agent_name" in calls[0]) is optional and ("task_id" in calls[0]) is optional
        assert "started_time" not in calls[0] and "caller" not in calls[0] and "model_config_id" not in calls[0]
        assert {"arm", "model", "dataset", "taskId", "repeat", "status", "turns", "startedAt", "seconds", "usage",
                "toolCalls", "toolCallsByName", "observedModel", "files", "extra", "grade"} <= set(rec)
    print("ok run_attempt: record shape, per-call pricing, ledger with and without optional columns")

    # Platform-configured models: ledger model_name is NULL; names come from the details table.
    unnamed = [row("a", 1, None, 1000, 5000, 2000, 400, model_config_id="cfg-1"),
               row("b", 2, None, 50_000, 60_000, 0, 100, model_config_id="cfg-2"),
               row("c", 3, None, 2000, 0, 0, 300, model_config_id="cfg-3"),
               row("d", 4, None, 700, 0, 0, 50, model_config_id="cfg-4")]
    detail_rows = [{"id": "a", "resolved_model_name": "claude-sonnet-5-5", "sent_model_name": "x/other"},
                   {"id": "b", "sent_model_name": "anthropic/claude-haiku-5-5"},
                   {"id": "c"}]
    for sent_column in ("sent_model_name", "requested_model_name"):
        detail_rows_ = [{**{k: v for k, v in d.items() if k != "sent_model_name"}, sent_column: d.get("sent_model_name")}
                        for d in detail_rows]
        rec = attempt(spec, rows=unnamed, config=True, details=("resolved_model_name", sent_column), detail_rows=detail_rows_)
        calls = rec["calls"]
        assert [(c["model"], c["modelSource"]) for c in calls] == [
            ("claude-sonnet-5-5", "resolved"), ("anthropic/claude-haiku-5-5", "requested"),
            ("claude-sonnet-5-5", "arg"), ("claude-sonnet-5-5", "arg")], calls
        assert all(c["costUsd"] is not None for c in calls) and calls[1]["prompt"] == 110_000
        assert calls[1]["costUsd"] == round((50_000 * .5 + 60_000 * .05 + 100 * 2.5) / 1e6, 6)
        assert [c["model_config_id"] for c in calls] == ["cfg-1", "cfg-2", "cfg-3", "cfg-4"]
        assert rec["unpricedFallbackCalls"] == 2 and rec["usage"]["costUsd"] is not None
        assert set(rec["usage"]["byModel"]) == {"claude-sonnet-5-5", "claude-haiku-5-5"}
        assert rec["observedModel"] == ["anthropic/claude-haiku-5-5", "claude-sonnet-5-5"]
    print("ok run_attempt: model from details (resolved, sent/requested column), --model fallback counted")

    for label, ledger in {
            "no details table": {"rows": unnamed, "config": True},
            "details table without model columns": {"rows": unnamed, "config": True, "details": ("tool_name",),
                                                    "detail_rows": [{"id": "a"}]},
            "no model_config_id column": {"rows": unnamed, "details": ()}}.items():
        rec = attempt(spec, **ledger)
        assert rec["status"] == "ok" and rec["unpricedFallbackCalls"] == 4 and rec["usage"]["costUsd"] is not None, label
        assert {c["modelSource"] for c in rec["calls"]} == {"arg"}, label
    unknown = attempt(spec, rows=[row("a", 1, "openai/gpt-4o", 10, 0, 0, 5)])
    assert unknown["calls"][0]["modelSource"] == "ledger" and unknown["usage"]["costUsd"] is None
    assert unknown["unpricedFallbackCalls"] == 0
    print("ok run_attempt: missing details table or columns tolerated; a named but unpriced model stays unpriced")

    with tempfile.TemporaryDirectory() as tmp:
        empty = run.run_attempt(FakeClient(pathlib.Path(tmp) / "missing.db", "", {}), spec, "arm", "claude-sonnet-5-5", 0, 5)
    assert empty["extra"]["usageSource"] == "final_token_usage" and empty["calls"] == [] and not empty["grade"]["pass"]
    assert empty["unpricedFallbackCalls"] == 0
    print("ok run_attempt: no ledger falls back to the final event's usage")


def minute_ts(minute: int) -> str:
    return f"2026-10-28T{12 + minute // 60:02d}:{minute % 60:02d}:00Z"


def export(service: str, lo: int, hi: int) -> str:
    return api.get_logs(service, minute_ts(lo), minute_ts(hi))


def five_xx_paths(text: str) -> collections.Counter:
    return collections.Counter(m.group(1) for m in re.finditer(r"\] (?:GET|POST) (\S+) status=5\d\d ", text))


def max_took(text: str) -> int:
    return max(int(x) for x in re.findall(r"took=(\d+)ms", text))


def warn_count(text: str) -> int:
    return sum(1 for line in text.splitlines() if re.match(r"\S+ WARN ", line))


def text_of_task_item(item: dict, text: str) -> str:
    """The numbered question of a deploy item: the line naming its service."""
    return next(line for line in text.splitlines() if f"Errors in {item['needle']} started" in line)


def recompute_item(item: dict, text_of_task: str) -> None:
    kind, w = item["type"], item.get("window")
    if kind == "count_5xx":
        assert sum(five_xx_paths(export(w["service"], w["lo"], w["hi"])).values()) == item["expectNumbers"][0][0]
    elif kind == "top_endpoint":
        top = five_xx_paths(export(w["service"], w["lo"], w["hi"])).most_common(2)
        assert top[0][0] == item["expectStrings"][0] and top[0][1] - top[1][1] >= 3
    elif kind == "slowest":
        assert max_took(export(w["service"], w["lo"], w["hi"])) == item["expectNumbers"][0][0]
    elif kind == "first_error":
        errors = [re.search(r" code=(\S+)", e).group(1) for e in re.split(r"\n(?=2026-)", export(w["service"], w["lo"], w["hi"]))
                  if f"[req={item['needle']}]" in e and re.match(r"\S+ ERROR ", e) and " code=" in e]
        assert errors == [item["expectStrings"][0], item["rejectStrings"][0]], (errors, item)
    elif kind == "deploy":
        starts = [(e[11:16], re.search(r"version (\S+) \(build", e).group(1)) for e in export(w["service"], w["lo"], w["hi"]).splitlines()
                  if "deploy:" in e and "(build" in e]
        spike = re.search(r"started climbing at about (\d\d:\d\d) UTC", text_of_task_item(item, text_of_task)).group(1)
        assert [v for h, v in starts if h <= spike][-1] == item["expectStrings"][0]
    elif kind in ("deep_took", "deep_warn"):
        w1, w2, w3 = item["windows"]
        top = five_xx_paths(export(w1["service"], w1["lo"], w1["hi"])).most_common(2)
        path = top[0][0]
        n = five_xx_paths(export(w2["service"], w2["lo"], w2["hi"]))[path]
        assert top[0][1] - top[1][1] >= 3 and 5 <= n <= 200 and (w2["lo"], w2["hi"]) != (w1["lo"], w1["hi"])
        assert (w3["lo"], w3["hi"]) == (n, n + 10)
        text3 = export(w3["service"], w3["lo"], w3["hi"])
        final = max_took(text3) if kind == "deep_took" else warn_count(text3)
        assert w3["service"] == ("search" if kind == "deep_took" else "payments")
        assert item["steps"] == {"topPath": path, "count": n, "final": final} and item["expectNumbers"] == [[final, 0]]
        assert all(minute_ts(x["lo"])[11:16] in text_of_task for x in (w1, w2))


def test_generated_tasks() -> None:
    tasks = specs.load("all")
    cells = collections.Counter((t["regime"], t["k"]) for t in tasks)
    assert cells == {("lookup", 4): 6, ("lookup", 8): 6, ("notes", 4): 6, ("notes", 8): 6, ("deep", 4): 6,
                     ("deep", 8): 6, ("chain", 4): 6, ("notes", 16): 3}, cells
    by = {(t["regime"], t["k"], t["instance"]): t for t in tasks}
    assert len({t["taskId"] for t in tasks}) == 45 and all(
        t["taskId"] == f"fan-{t['regime']}-k{t['k']}-i{t['instance']}" for t in tasks)
    orders = set()
    for i in range(1, 7):
        for regime in ("lookup", "notes", "deep"):
            assert by[(regime, 4, i)]["items"] == by[(regime, 8, i)]["items"][:4], (regime, i)
        for k in (4, 8):
            assert by[("lookup", k, i)]["items"] == by[("notes", k, i)]["items"]
        types = [it["type"] for it in by[("lookup", 8, i)]["items"]]
        orders.add(tuple(types))
        slots = [n for n, t in enumerate(types[:4], 1) if t == "count_5xx"]
        assert len(slots) == 2 and types.count("count_5xx") == 2, types
        assert len(set(types)) >= 5
        for regime, k in [(r, k) for r in ("lookup", "notes") for k in (4, 8)] + ([("notes", 16)] if i <= 3 else []):
            t = by[(regime, k, i)]
            a, b = slots
            assert t["synthQuestions"] == slots and f"of the two windows in questions {a} and {b}," in t["turns"][0]
            counts = [t["items"][n - 1]["expectNumbers"][0][0] for n in slots]
            assert counts[0] != counts[1] and t["synth"] == {"expectNumbers": [[abs(counts[0] - counts[1]), 0]]}
        if i <= 3:
            k16 = by[("notes", 16, i)]
            assert k16["items"][:8] == by[("notes", 8, i)]["items"] and len(k16["items"]) == 16
            numbered = lambda text: re.findall(r"^\d+\. .*$", text, re.M)
            assert numbered(k16["turns"][0])[:8] == numbered(by[("notes", 8, i)]["turns"][0]) and len(numbered(k16["turns"][0])) == 16
            assert k16["synth"] == by[("notes", 8, i)]["synth"]
            counts = [it["expectNumbers"][0][0] for it in k16["items"] if it["type"] == "count_5xx"]
            assert len(counts) == len(set(counts)) >= 3, counts
            for n in range(1, 17):
                assert f"\n{n}. " in k16["turns"][0] and f"`A{n}: <answer>`" in k16["turns"][0]
            assert all(it["type"] in ("count_5xx", "top_endpoint", "slowest", "first_error", "root_cause", "deploy")
                       for it in k16["items"][8:])
        for t in (by[(r, k, i)] for r, k in [("lookup", 4), ("lookup", 8), ("notes", 4), ("notes", 8)]
                  + ([("notes", 16)] if i <= 3 else [])):
            needles = [it["needle"] for it in t["items"] if "needle" in it]
            assert len(needles) == len(set(needles)), (t["taskId"], needles)
    assert len(orders) >= 4, "item types should be shuffled per instance"
    for t in tasks:
        text = t["turns"][0]
        assert "Put only the value after the colon." in text and text.count("`A") >= t["k"]
        assert ("`Answer: <value>`, with only the value after the colon" in text) == (t["regime"] == "notes")
        assert (t["synth"] is None) == (t["regime"] in ("deep", "chain")) and ("S:" in text) == (t["synth"] is not None)
        for item in t["items"]:
            recompute_item(item, text)
    for i in range(1, 7):
        t = by[("chain", 4, i)]
        w = [it["window"] for it in t["items"]]
        path = five_xx_paths(export(w[0]["service"], w[0]["lo"], w[0]["hi"])).most_common(1)[0][0]
        assert path == t["items"][0]["expectStrings"][0]
        n2 = five_xx_paths(export(w[1]["service"], w[1]["lo"], w[1]["hi"]))[path]
        assert n2 == t["items"][1]["expectNumbers"][0][0] and (w[2]["lo"], w[2]["hi"]) == (n2, n2 + 10)
        took = max_took(export(w[2]["service"], n2, n2 + 10))
        assert took == t["items"][2]["expectNumbers"][0][0] and (w[3]["lo"], w[3]["hi"]) == (took % 200, took % 200 + 10)
        assert warn_count(export("payments", took % 200, took % 200 + 10)) == t["items"][3]["expectNumbers"][0][0]
    print("ok generated tasks: 45 tasks, prefix (k4 in k8 in k16) and pairing, count slots and synthesis wording, "
          "needles, deep and chain recomputed")


def test_first_42_lines_unchanged() -> None:
    import hashlib
    lines = specs.TASKS.read_bytes().split(b"\n")[:-1]
    assert len(lines) == 45
    assert [hashlib.sha256(l + b"\n").hexdigest() for l in lines[:42]] == FIRST_42_SHA256
    print("ok tasks.jsonl: the first 42 lines are byte-identical to the ones results were collected on")


def test_tap_summary() -> None:
    lines = [{"ts": 100.0, "seconds": 2.0, "ttfb": 0.5, "status": 200, "model": "claude-sonnet-5-5",
              "usage": {"input_tokens": 10, "cache_read_input_tokens": 20, "cache_creation_input_tokens": 3, "output_tokens": 4}},
             {"ts": 101.0, "seconds": 2.0, "ttfb": 1.5, "status": 200, "model": "claude-haiku-5-5",
              "usage": {"input_tokens": 1, "cache_read_input_tokens": 2, "cache_creation_input_tokens": 0, "output_tokens": 5}},
             {"ts": 110.0, "seconds": 1.0, "ttfb": None, "status": 429, "model": "claude-haiku-5-5", "usage": {}},
             {"ts": 500.0, "seconds": 1.0, "ttfb": 0.1, "status": 200, "model": "claude-haiku-5-5", "usage": {}}]
    inside = tap.in_window(lines, 99.0, 20.0)
    assert len(inside) == 3
    t = tap.summarize(inside)
    assert t["calls"] == 3 and t["non200"] == {"429": 1} and t["providerSecondsSum"] == 5.0
    assert t["providerSecondsMaxOverlapEstimate"] == 4.0 and t["ttfbMedian"] == 1.0
    assert t["byModel"]["claude-haiku-5-5"] == {"calls": 1, "input": 1, "cacheRead": 2, "cacheWrite": 0, "output": 5}
    assert t["byModel"]["claude-sonnet-5-5"]["cacheWrite"] == 3
    assert tap.summarize([])["ttfbMedian"] is None and tap.load("/nonexistent/tap.jsonl") == []
    print("ok tap: window by request start, non-200 counts, provider seconds and overlap, per-model usage")


def test_tap_models() -> None:
    sonnet = {"model": "anthropic/claude-sonnet-5-5", "uncached": 100, "cacheRead": 1000, "cacheWrite": 50, "output": 20}
    haiku = {"model": "claude-haiku-5-5", "uncached": 40, "cacheRead": 400, "cacheWrite": 0, "output": 10}
    rec = {"startedAt": 1000.0, "seconds": 10.0, "calls": [sonnet, haiku, haiku]}

    def tap_line(ts, model, u, w, r, o, status=200):
        return {"ts": ts, "seconds": 1.0, "status": status, "model": model,
                "usage": {"input_tokens": u, "cache_creation_input_tokens": w, "cache_read_input_tokens": r, "output_tokens": o}}

    lines = [tap_line(1001, "claude-sonnet-5-5", 100, 50, 1000, 20), tap_line(1002, "claude-haiku-5-5-20260101", 40, 0, 400, 10),
             tap_line(1003, "claude-haiku-5-5", 40, 0, 400, 10), tap_line(1004, "claude-haiku-5-5", 0, 0, 0, 0, 429),
             tap_line(5000, "claude-haiku-5-5", 99, 0, 0, 0)]
    assert tap_models.compare("mixed", [rec], lines)
    assert tap_models.tap_totals(lines, [rec])["claude-haiku-5-5"]["calls"] == 2
    assert not tap_models.compare("no-haiku-in-tap", [rec], [lines[0]])
    drift = [lines[0], lines[1], tap_line(1003, "claude-haiku-5-5", 60, 0, 400, 10)]
    assert not tap_models.compare("drift", [rec], drift)
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        (d / "mixed.jsonl").write_text(json.dumps(rec) + "\n")
        (d / "tap-mixed.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines))
        code = run_main(tap_models.main, [str(d)])
        (d / "tap-mixed.jsonl").write_text("".join(json.dumps(l) + "\n" for l in drift))
        assert (code, run_main(tap_models.main, [str(d)])) == (0, 1)
    print("ok tap_models: per-model match within 1%, haiku calls visible in the tap, mismatch exits 1")


def run_main(main, argv: list[str]) -> int:
    import sys
    old = sys.argv
    sys.argv = ["x", *argv]
    try:
        main()
    except SystemExit as e:
        return int(e.code or 0)
    finally:
        sys.argv = old
    return 0


class FakeHttp:
    def __init__(self, owner: "FakeArm") -> None:
        self.owner = owner

    def post(self, url: str):
        self.owner.cancels.append(url)
        if self.owner.cancel_raises:
            raise OSError("cancel route unreachable")
        return type("Resp", (), {"status_code": 202})()


class FakeArm:
    """Stands in for SamClient: scripted replies, a shared timeline and a tap log it writes itself."""

    def __init__(self, name: str, tap_log: pathlib.Path, timeline: list, script=None, delay: float = 0.03) -> None:
        self.name, self.tap_log, self.timeline, self.script, self.delay = name, tap_log, timeline, script or {}, delay
        self.platform_db = pathlib.Path("/nonexistent/platform.db")
        self.http, self.cancels, self.cancel_raises = FakeHttp(self), [], False
        self.by_text = {t["turns"][0]: t for t in specs.load("all")}
        self.starts: collections.Counter = collections.Counter()
        self.current: dict = {}

    def send(self, text, session_id, files, data=None):
        spec = self.by_text[text]
        self.starts[spec["taskId"]] += 1
        self.timeline.append(("start", self.name, spec["taskId"], time.time()))
        self.current = {"spec": spec, "n": self.starts[spec["taskId"]]}
        return {"taskId": f"{self.name}-{spec['taskId']}-{self.current['n']}", "traceId": "", "contextId": "ctx"}

    def behaviour(self) -> dict:
        spec, n = self.current["spec"], self.current["n"]
        default = {"peer": 2 if self.name.startswith("peers-") else 0, "status": 200, "timedOut": False}
        return {**default, **self.script.get((self.name, spec["taskId"], n), {})}

    def follow(self, task_id, timeout_s):
        spec, b = self.current["spec"], self.behaviour()
        start = time.time()
        time.sleep(self.delay)
        usage = {"input_tokens": 100, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "output_tokens": 10}
        lines = [{"ts": start, "seconds": self.delay, "ttfb": 0.01, "status": 200, "model": "claude-sonnet-5-5", "usage": usage},
                 {"ts": start + 0.001, "seconds": self.delay / 2, "ttfb": 0.02, "status": 200, "model": "claude-haiku-5-5",
                  "usage": usage}]
        if b["status"] != 200:
            lines.append({"ts": start + 0.002, "seconds": 0.001, "ttfb": None, "status": b["status"],
                          "model": "claude-haiku-5-5", "usage": {}})
        with self.tap_log.open("a") as f:
            f.writelines(json.dumps(line) + "\n" for line in lines)
        self.timeline.append(("end", self.name, spec["taskId"], time.time()))
        tokens = {"total_input_tokens": 1000, "total_cached_input_tokens": 0, "total_output_tokens": 100}
        return {"text": reply_for(spec), "tools": {"peer_Investigator": b["peer"]} if b["peer"] else {},
                "final": {"result": {"metadata": {"token_usage": tokens}}}, "timedOut": b["timedOut"]}

    def session_files(self, session_id):
        return notes_for(self.current["spec"]) if self.current["spec"]["regime"] == "notes" else {}

    def ledger_calls(self, trace_ids, settle_s=0):
        return []


def fake_plan(tmp: pathlib.Path, arms: dict[str, str], script=None, delay: float = 0.03):
    timeline: list = []
    clients = {name: FakeArm(name, tmp / f"tap-{name}.jsonl", timeline, script, delay) for name in arms}
    for client in clients.values():
        client.tap_log.write_text(json.dumps({"ts": time.time() - 1000, "seconds": 1.0, "status": 200,
                                              "model": "claude-sonnet-5-5", "usage": {}}) + "\n")
    plan = [{"arm": n, "model": "claude-sonnet-5-5", "set": s, "baseUrl": "x", "platformDb": "x", "tapLog": str(tmp / f"tap-{n}.jsonl")}
            for n, s in arms.items()]
    return plan, clients, timeline


def execute(plan, clients, tmp, **kw) -> int:
    kw = {"max_spend": 100.0, "max_reruns": 1, "warmup_retry_wait_s": 0, **kw}
    return lockstep.execute(plan, tmp / "out", make_client=lambda cfg: clients[cfg["arm"]], **kw)


def load_arm(tmp: pathlib.Path, arm: str, suffix: str = ".jsonl") -> list[dict]:
    path = tmp / "out" / f"{arm}{suffix}"
    return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []


def test_lockstep() -> None:
    sets = {"A": "lookup+notes:k4@i1", "B": "notes:k4@i1+i2"}
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        plan, clients, timeline = fake_plan(tmp, sets, delay=0.1)
        assert execute(plan, clients, tmp, repeats=2, order_seed=7) == 0
        for arm, expected in {"A": {"fan-lookup-k4-i1", "fan-notes-k4-i1"}, "B": {"fan-notes-k4-i1", "fan-notes-k4-i2"}}.items():
            recs = load_arm(tmp, arm)
            assert {(r["taskId"], r["repeat"]) for r in recs} == {(t, r) for t in expected for r in (0, 1)}, arm
            assert all(r["status"] == "ok" and r["rerun"] is False and r["grade"]["pass"] for r in recs)
        order = {arm: [e[2] for e in timeline if e[0] == "start" and e[1] == arm] for arm in sets}
        arms = [lockstep.Arm(c, tmp / "out", lambda cfg: clients[cfg["arm"]]) for c in plan]
        for repeat in (0, 1):
            union = lockstep.schedule(arms, repeat, 7)
            assert union == lockstep.schedule(arms, repeat, 7) and sorted(union) == sorted({*order["A"], *order["B"]})
            for arm in sets:
                seq = [t for t in union if t in order[arm]]
                got = order[arm][repeat * len(seq):(repeat + 1) * len(seq)]
                assert got == seq, (arm, repeat, got, seq)
        print("ok lockstep: same shuffled schedule for every arm, per repeat, each arm runs only its own tasks")

        task_runs = []
        for kind, arm, task, at in timeline:
            if kind == "start" and (not task_runs or task_runs[-1]["task"] != task or arm in task_runs[-1]["arms"]):
                task_runs.append({"task": task, "arms": {}, "end": {}})
            if kind == "start":
                task_runs[-1]["arms"][arm] = at
            else:
                task_runs[-1]["end"][arm] = at
        assert len(task_runs) == 6, [r["task"] for r in task_runs]
        for prev, nxt in zip(task_runs, task_runs[1:]):
            assert min(nxt["arms"].values()) >= max(prev["end"].values()), "next task started before the last one ended"
        shared = [r for r in task_runs if len(r["arms"]) == 2]
        assert shared and all(abs(r["arms"]["A"] - r["arms"]["B"]) < 0.05 for r in shared), "shared task not started together"
        by_task = {r["taskId"]: r for r in load_arm(tmp, "A") if r["repeat"] == 0}
        assert by_task["fan-notes-k4-i1"]["concurrentArms"] == ["A", "B"] and by_task["fan-lookup-k4-i1"]["concurrentArms"] == ["A"]
        assert len({r["lockstepIndex"] for r in load_arm(tmp, "A") if r["repeat"] == 0}) == 2
        print("ok lockstep: barrier (next task starts after every arm finished) and simultaneous starts")

        rec = by_task["fan-notes-k4-i1"]
        assert all(r["tap"]["calls"] == 2 for arm in sets for r in load_arm(tmp, arm)), "tap lines leaked across attempts"
        assert rec["tap"]["calls"] == 2 and rec["tap"]["non200"] == {}
        assert set(rec["tap"]["byModel"]) == {"claude-sonnet-5-5", "claude-haiku-5-5"}
        assert rec["tap"]["byModel"]["claude-haiku-5-5"] == {"calls": 1, "input": 100, "cacheRead": 0, "cacheWrite": 0, "output": 10}
        assert rec["tap"]["providerSecondsSum"] > 0 and rec["tap"]["providerSecondsMaxOverlapEstimate"] > 0
        assert rec["patternCalls"] == {"peer": 0, "subTask": 0} and rec["instance"] == 1
        print("ok lockstep: tap lines attributed by window (the old decoy line is excluded), patternCalls, instance")

        starts_before = sum(sum(c.starts.values()) for c in clients.values())
        assert execute(plan, clients, tmp, repeats=2, order_seed=7) == 0
        assert sum(sum(c.starts.values()) for c in clients.values()) == starts_before
        print("ok lockstep: resumable, a finished (task, repeat) is not run again")

    script = {("B", "fan-notes-k4-i1", 1): {"status": 429}}
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        plan, clients, timeline = fake_plan(tmp, sets, script)
        assert execute(plan, clients, tmp, order_seed=7) == 0
        infra, ok = load_arm(tmp, "B", ".infra-errors.jsonl"), load_arm(tmp, "B")
        assert len(infra) == 1 and infra[0]["tap"]["non200"] == {"429": 1} and infra[0]["status"] == "ok"
        rerun = [r for r in ok if r["taskId"] == "fan-notes-k4-i1"]
        assert len(rerun) == 1 and rerun[0]["rerun"] is True and rerun[0]["concurrentArms"] == ["B"]
        assert len(load_arm(tmp, "A")) == 2 and load_arm(tmp, "A", ".infra-errors.jsonl") == []
        assert clients["A"].starts["fan-notes-k4-i1"] == 1 and clients["B"].starts["fan-notes-k4-i1"] == 2
        print("ok lockstep: a 429 goes to infra-errors and is re-run (only on the arm that needs it), marked rerun")

    persistent = {("B", "fan-notes-k4-i1", n): {"status": 529} for n in (1, 2, 3)}
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        plan, clients, _ = fake_plan(tmp, sets, persistent)
        assert execute(plan, clients, tmp, order_seed=7, max_reruns=1) == lockstep.EXIT_UNFINISHED
        assert len(load_arm(tmp, "B", ".infra-errors.jsonl")) == 2
        print("ok lockstep: attempts that stay rate limited after --max-reruns make the exit code 2")

    script = {("peers-x", "fan-lookup-k4-i1", 1): {"peer": 0}, ("peers-x", "fan-lookup-k4-i1", 2): {"peer": 0},
              ("peers-y", "fan-lookup-k4-i1", 1): {"peer": 0}}
    arms = {"plain": "lookup:k4@i1", "peers-x": "lookup:k4@i1", "peers-y": "lookup:k4@i1"}
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        plan, clients, _ = fake_plan(tmp, arms, script)
        assert execute(plan, clients, tmp, warmup=True) == 0
        dropped = json.loads((tmp / "out" / "dropped-arms.json").read_text())
        assert list(dropped) == ["peers-x"] and "peer_Investigator" in dropped["peers-x"]
        assert [len(load_arm(tmp, a, ".warmup.jsonl")) for a in ("plain", "peers-x", "peers-y")] == [1, 2, 2]
        assert load_arm(tmp, "peers-x") == [] and len(load_arm(tmp, "peers-y")) == 1 and len(load_arm(tmp, "plain")) == 1
        assert all(r["repeat"] == -1 and r["taskId"] == "fan-lookup-k4-i1" for r in load_arm(tmp, "plain", ".warmup.jsonl"))
        print("ok lockstep: warm-up on each arm's first task; a peers- arm without peer calls is retried, then dropped")

    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        plan, clients, _ = fake_plan(tmp, {"peers-z": "lookup:k4@i1"},
                                     {("peers-z", "fan-lookup-k4-i1", n): {"peer": 0} for n in (1, 2)})
        assert execute(plan, clients, tmp, warmup=True) == lockstep.EXIT_NO_ARMS
        print("ok lockstep: every arm dropped exits 4")

    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        plan, clients, _ = fake_plan(tmp, {"A": "lookup+notes:k4@i1", "B": "lookup+notes:k4@i1"})
        assert execute(plan, clients, tmp, max_spend=0.005) == lockstep.EXIT_SPEND
        assert len(load_arm(tmp, "A")) == 1 and len(load_arm(tmp, "B")) == 1
        assert execute(plan, clients, tmp, max_spend=100.0) == 0 and len(load_arm(tmp, "A")) == 2
        print("ok lockstep: spend guard stops before the next task with exit 3 and resumes cleanly")

    script = {("A", "fan-lookup-k4-i1", 1): {"timedOut": True}}
    for raises in (False, True):
        with tempfile.TemporaryDirectory() as tmp_:
            tmp = pathlib.Path(tmp_)
            plan, clients, _ = fake_plan(tmp, {"A": "lookup:k4@i1"}, script)
            clients["A"].cancel_raises = raises
            assert execute(plan, clients, tmp, max_reruns=0) == lockstep.EXIT_UNFINISHED
            infra = load_arm(tmp, "A", ".infra-errors.jsonl")
            assert len(infra) == 1 and infra[0]["status"] == "timeout" and infra[0]["cancelled"] is (not raises)
            assert clients["A"].cancels == ["/api/v1/tasks/A-fan-lookup-k4-i1-1:cancel"] and load_arm(tmp, "A") == []
    print("ok lockstep: a timeout cancels the task (POST /api/v1/tasks/{id}:cancel), a failing cancel never raises")


if __name__ == "__main__":
    test_specs()
    test_generated_tasks()
    test_first_42_lines_unchanged()
    test_grader()
    test_pricing()
    test_run_attempt()
    test_tap_summary()
    test_tap_models()
    test_lockstep()
