# Agent Mesh benchmarks

Harness, workloads, graders and analysis behind the Agent Mesh benchmark posts. Read [README.md](README.md) first.

## Rules

- Commit with sign-off: `git commit -s`. The DCO check fails a pull request with an unsigned commit.
- Set `user.email` to a GitHub noreply address or another non-personal address before committing. Commit authors
  are permanent in public history.
- Keep dependency pins exact. After changing `pyproject.toml`, run `uv lock`, and regenerate
  `THIRD-PARTY-LICENSES.md` with the command in its header.
- Never commit credentials, internal hostnames or customer data. `*.env` is ignored for this reason. Run outputs are
  release assets, not git content.
- Run `uv run pytest` before pushing. The tests run offline.
