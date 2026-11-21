"""Workspace tools for the arms whose framework ships none (ADK, MAF).

Plain Python functions with type hints and docstrings, so each framework wraps
them with its own native function-tool machinery. Semantics follow Deep Agents'
built-in tools (arms/da): real absolute paths, `read_file` pages 100 lines by
default with lines cut at 5,000 characters, `grep` matches literal text,
`execute` runs a shell in the workspace with a 120 s default timeout and output
capped at 100,000 bytes. Deep Agents' eviction of results over 20k tokens to a
file is a framework feature of its own and is deliberately not reproduced.

The matched data tools and the family service APIs are the same functions and
limits as arms/da/agent.py, without the LangChain wrapper.
"""

import fnmatch
import importlib
import json
import os
import pathlib
import subprocess

BENCH_BIN = str(pathlib.Path(__file__).resolve().parents[1] / ".venv" / "bin")
READ_LIMIT = 100
MAX_LINE = 5000
EXEC_TIMEOUT_S = 120
EXEC_MAX_BYTES = 100_000
LIST_MAX = 1000
PREVIEW_ROWS = 50
PREVIEW_BYTES = 2048


def workspace_tools(root: pathlib.Path) -> list:
    root = root.resolve()

    def real(path: str) -> pathlib.Path:
        p = pathlib.Path(path)
        return p if p.is_absolute() else root / p

    def ls(path: str) -> str:
        """Lists all files in a directory (absolute path).

        Use this before read_file or edit_file to find the right file."""
        p = real(path)
        if not p.is_dir():
            return f"Error: {path} is not a directory"
        entries = sorted(p.iterdir())[:LIST_MAX]
        return "\n".join(f"{e}{'/' if e.is_dir() else ''}" for e in entries) or "(empty directory)"

    def read_file(file_path: str, offset: int = 0, limit: int = READ_LIMIT) -> str:
        """Reads a text file. By default it reads up to 100 lines starting at the
        beginning; use offset/limit (in lines) to page through large files. Lines are
        returned with their 1-based line numbers."""
        p = real(file_path)
        if not p.is_file():
            return f"Error: file not found: {file_path}"
        lines = p.read_text(errors="replace").splitlines()
        if not lines:
            return "(empty file)"
        chunk = lines[offset:offset + limit]
        body = "\n".join(f"{offset + i + 1:6}\t{line[:MAX_LINE]}" for i, line in enumerate(chunk))
        more = len(lines) - (offset + len(chunk))
        return body + (f"\n... {more} more lines; read again with offset={offset + len(chunk)}" if more > 0 else "")

    def write_file(file_path: str, content: str) -> str:
        """Writes content to a file, creating it (and its directories) or replacing it."""
        p = real(file_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        return f"Wrote {len(content)} characters to {p}"

    def edit_file(file_path: str, old_string: str, new_string: str, replace_all: bool = False) -> str:
        """Performs an exact string replacement in a file. old_string must occur exactly
        once unless replace_all is true."""
        p = real(file_path)
        if not p.is_file():
            return f"Error: file not found: {file_path}"
        text = p.read_text()
        n = text.count(old_string)
        if n == 0:
            return "Error: old_string not found"
        if n > 1 and not replace_all:
            return f"Error: old_string occurs {n} times; pass replace_all=true or give more context"
        p.write_text(text.replace(old_string, new_string) if replace_all else text.replace(old_string, new_string, 1))
        return f"Replaced {n if replace_all else 1} occurrence(s) in {p}"

    def glob(pattern: str, path: str = "") -> str:
        """Finds files matching a glob pattern (e.g. *.csv, **/*.json) under path
        (default: the workspace), returning absolute paths."""
        base = real(path) if path else root
        found = sorted(str(q) for q in base.rglob(pattern) if q.is_file())[:LIST_MAX] if "/" not in pattern \
            else sorted(str(q) for q in base.glob(pattern) if q.is_file())[:LIST_MAX]
        return "\n".join(found) or "No files found"

    def grep(pattern: str, path: str = "", glob: str = "", output_mode: str = "files_with_matches") -> str:
        """Searches for a LITERAL text pattern (not a regex) in files under path
        (default: the workspace). glob filters file names (e.g. *.log). output_mode is
        files_with_matches, content (file:line:text) or count."""
        base = real(path) if path else root
        files = [base] if base.is_file() else [q for q in base.rglob("*") if q.is_file()]
        if glob:
            files = [q for q in files if fnmatch.fnmatch(q.name, glob)]
        out = []
        for q in sorted(files):
            try:
                hits = [(i + 1, line) for i, line in enumerate(q.read_text(errors="replace").splitlines())
                        if pattern in line]
            except OSError:
                continue
            if not hits:
                continue
            if output_mode == "content":
                out += [f"{q}:{n}:{line[:MAX_LINE]}" for n, line in hits]
            elif output_mode == "count":
                out.append(f"{q}:{len(hits)}")
            else:
                out.append(str(q))
            if len(out) >= LIST_MAX:
                out.append("... [results truncated, try being more specific with your parameters]")
                break
        return "\n".join(out) or "No matches found"

    def execute(command: str, timeout: int = EXEC_TIMEOUT_S) -> str:
        """Executes a shell command in the workspace and returns combined
        stdout/stderr with the exit code. `python` has pandas, numpy, duckdb and
        pyarrow. Use absolute paths."""
        try:
            r = subprocess.run(["/bin/sh", "-c", command], cwd=root, capture_output=True, timeout=timeout,
                               env={"PATH": f"{BENCH_BIN}:/usr/bin:/bin", "HOME": str(root)})
            data = r.stdout + r.stderr
            code = r.returncode
        except subprocess.TimeoutExpired as e:
            data = (e.stdout or b"") + (e.stderr or b"") + f"\nTimed out after {timeout} s".encode()
            code = 124
        text = data[:EXEC_MAX_BYTES].decode("utf-8", errors="ignore")
        if len(data) > EXEC_MAX_BYTES:
            text += f"\n\n... Output truncated at {EXEC_MAX_BYTES} bytes."
        return f"{text}\n[exit code {code}]"

    return [ls, read_file, write_file, edit_file, glob, grep, execute]


def matched_tools(root: pathlib.Path) -> list:
    """query_data_with_sql and transform_data_with_jmespath, as in arms/da/agent.py."""
    import duckdb  # imported here so the runtime servers can use the workspace tools without them
    import jmespath
    import pandas as pd

    data, results = root / "data", root / "results"

    def resolve(name: str) -> pathlib.Path:
        if name.startswith("/") and pathlib.Path(name).resolve().is_relative_to(root.resolve()):
            p = pathlib.Path(name)
        else:
            p = (root / name.lstrip("/")) if name.startswith("/") else (data / name)
        if not p.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"path outside the workspace: {name}")
        return p

    def load_table(path: pathlib.Path):
        if path.suffix == ".csv":
            return pd.read_csv(path)
        obj = json.loads(path.read_text())
        return pd.json_normalize(obj) if isinstance(obj, list) else pd.json_normalize([obj])

    def preview(df) -> str:
        return df.head(PREVIEW_ROWS).to_csv(index=False)[:PREVIEW_BYTES]

    def query_data_with_sql(sql_query: str, input_files: dict[str, str], output_filename: str = "") -> str:
        """Run a read-only SQL query (DuckDB dialect) over CSV or JSON files.

        input_files maps a table name to a file path (relative to /data or absolute,
        e.g. {"payments": "payments.csv"}). The full result is saved as a CSV under
        /results; the reply carries its path, row count and a preview of up to 50
        rows / 2,048 bytes."""
        try:
            con = duckdb.connect()
            for table, name in input_files.items():
                con.register(table, load_table(resolve(name)))
            df = con.execute(sql_query).df()
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)[:2000]})
        results.mkdir(exist_ok=True)
        out = results / (output_filename or f"result_{len(list(results.iterdir())) + 1}.csv")
        df.to_csv(out, index=False)
        return json.dumps({"status": "success", "output_file": str(out), "result_rows": len(df),
                           "result_preview": preview(df), "result_truncated": len(df) > PREVIEW_ROWS})

    def transform_data_with_jmespath(input_filename: str, jmespath_expression: str, output_filename: str = "") -> str:
        """Apply a JMESPath expression to a JSON or CSV file (CSV rows become a list
        of objects). The full result is saved under /results; the reply carries its
        path and a preview of up to 50 rows / 2,048 bytes."""
        try:
            path = resolve(input_filename)
            obj = (pd.read_csv(path).to_dict("records") if path.suffix == ".csv"
                   else json.loads(path.read_text()))
            result = jmespath.search(jmespath_expression, obj)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)[:2000]})
        results.mkdir(exist_ok=True)
        out = results / (output_filename or f"result_{len(list(results.iterdir())) + 1}.json")
        out.write_text(json.dumps(result, default=str))
        rows = len(result) if isinstance(result, list) else 1
        text = json.dumps(result[:PREVIEW_ROWS] if isinstance(result, list) else result, default=str)
        return json.dumps({"status": "success", "output_file": str(out), "result_rows": rows,
                           "result_preview": text[:PREVIEW_BYTES],
                           "result_truncated": len(text) > PREVIEW_BYTES or rows > PREVIEW_ROWS})

    return [query_data_with_sql, transform_data_with_jmespath]


def family_tools() -> list:
    """Service-API tools a family enables through the environment, as arms/da does."""
    tools = []
    if os.environ.get("BENCH_API_TOOLS") == "1":
        from apisession import api
        tools += [api.list_orders, api.customer_orders]
    if module := os.environ.get("BENCH_TOOLS_MODULE"):
        tools += list(importlib.import_module(module).TOOLS)
    return tools


def all_tools(root: pathlib.Path, variant: str) -> list:
    return workspace_tools(root) + (matched_tools(root) if variant == "matched" else []) + family_tools()
