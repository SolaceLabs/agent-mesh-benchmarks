"""Grade the tool probes.

grade() checks what the runner can see (the reply and the produced artifacts);
grade_rule() checks how the tool was used, from the attempt's tap calls.
"""

import copy
import json

READ_ONLY_RULES = {"merge", "merge_null"}


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:
    reply = (turns[-1]["text"] if turns else "").replace(",", "")
    rule = spec["rule"]
    if rule in ("answer", "no_subtask"):
        return {"pass": all(e.lower() in reply.lower() for e in spec["expect"]), "rule": rule}
    if rule == "fanout":
        by_name = {name.rsplit("/", 1)[-1]: text.replace(",", "") for name, text in files.items()}
        missing = [n for n, want in spec["reports"].items()
                   if n not in by_name or not all(w in by_name[n] for w in want)]
        return {"pass": not missing, "rule": rule, "missing": missing}
    if rule == "chart":
        names = {name.rsplit("/", 1)[-1] for name in files}
        return {"pass": spec["chartFile"] in names, "rule": rule}
    return {"pass": None, "rule": rule}


def tool_uses(calls: list[dict]) -> list[dict]:
    """Every tool call in the attempt, in order, with its parsed input and whether
    the tool rejected it (from the tool_result the next request carried back)."""
    uses = []
    for i, call in enumerate(calls):
        response = call["response"]
        names = response.get("toolCalls") or []
        inputs = response.get("toolInputs") or [""] * len(names)
        results = calls[i + 1].get("toolResults") or [] if i + 1 < len(calls) else []
        for j, name in enumerate(names):
            try:
                args = json.loads(inputs[j]) if j < len(inputs) and inputs[j] else {}
            except ValueError:
                args = {}
            result = results[j] if j < len(results) else {}
            text = result.get("text", "")
            failed = result.get("isError", False) or '"status": "error"' in text or text.lower().startswith("error")
            uses.append({"name": name, "args": args, "failed": failed})
    return uses


def merge_at(doc, patch: dict, path: str | None):
    """RFC 7396 merge of patch into doc at a dot path (integer segments index arrays)."""
    doc = copy.deepcopy(doc)
    target = doc
    if path:
        for seg in path.split("."):
            target = target[int(seg)] if isinstance(target, list) else target.setdefault(seg, {})
    _merge(target, patch)
    return doc


def _merge(target: dict, patch: dict) -> None:
    for k, v in patch.items():
        if v is None:
            target.pop(k, None)
        elif isinstance(v, dict) and isinstance(target.get(k), dict):
            _merge(target[k], v)
        else:
            target[k] = copy.deepcopy(v)


def _nulls_beta(patch, path: str | None) -> bool:
    full = patch
    for seg in reversed((path or "").split(".") if path else []):
        full = {seg: full}
    return isinstance(full, dict) and isinstance(full.get("feature_flags"), dict) \
        and "beta" in full["feature_flags"] and full["feature_flags"]["beta"] is None


WRITE_TOOLS = {"artifact_search_and_replace_regex", "execute_python_code", "append_to_artifact"}


def grade_rule(spec: dict, record: dict, calls: list[dict]) -> dict:
    uses = tool_uses(calls)
    names = [u["name"] for u in uses]
    out = {"tools": names, "toolErrors": sum(u["failed"] for u in uses),
           "subTasks": names.count("sub_task")}
    rule = spec["rule"]
    answer = (record.get("grade") or {}).get("pass")
    if rule == "merge":
        merges = [u for u in uses if u["name"] == "merge_structured_data" and not u["failed"]]
        doc = spec["original"]
        for u in merges:
            try:
                doc = merge_at(doc, u["args"].get("patch") or {}, u["args"].get("path"))
            except (KeyError, IndexError, TypeError, ValueError, AttributeError):
                doc = None
                break
        out["usedTool"] = bool(merges)
        out["pass"] = bool(merges) and doc == spec["want"]
    elif rule == "merge_null":
        deleting = [i for i, u in enumerate(uses) if u["name"] == "merge_structured_data" and not u["failed"]
                    and _nulls_beta(u["args"].get("patch"), u["args"].get("path"))]
        writes = [i for i, u in enumerate(uses) if u["name"] in WRITE_TOOLS and not u["failed"]]
        saved_block = any("save_artifact" in (c["response"].get("text") or "") for c in calls)
        out["usedTool"] = any(n == "artifact_search_and_replace_regex" for n in names)
        out["deletedFirst"] = bool(deleting)
        # The key ends up null only if a write that can store a null came after
        # the last merge that deleted it.
        out["pass"] = bool(writes or saved_block) and (not deleting or bool(writes) and writes[-1] > deleting[-1])
    elif rule == "no_subtask":
        out["pass"] = bool(answer) and "sub_task" not in names
    elif rule == "chart":
        out["usedTool"] = any(u["name"] == "create_chart_from_plotly_config" and not u["failed"] for u in uses)
        out["pass"] = bool(answer)
    else:
        out["pass"] = answer
    return out
