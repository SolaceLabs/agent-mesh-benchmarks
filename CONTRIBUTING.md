# Contributing

Thank you for your interest in the Agent Mesh benchmarks. Bug reports, fixes to the harness, graders and
analysis scripts, and notes from your own reproduction runs are welcome.

By participating you agree to the [Code of Conduct](CODE_OF_CONDUCT.md). Report security issues as described in
[SECURITY.md](SECURITY.md), not in a public issue.

## Set up

```bash
uv sync
uv run pytest
```

The tests run offline. The benchmarks themselves need an LLM API key and an Agent Mesh release; see
[README.md](README.md) and [REPRODUCE.md](REPRODUCE.md).

## Sign off your commits

This project uses the [Developer Certificate of Origin](https://developercertificate.org/) (DCO). Every commit
in a pull request must carry a `Signed-off-by` line with your real name and email:

```bash
git commit -s -m "Fix the grader's rounding"
```

To add a sign-off to commits you have already made, run `git rebase --signoff main` and force-push your branch.
The DCO check on the pull request fails until every commit is signed off.

## Pull requests

- Keep a change to one topic, and say what changed and why.
- Run `uv run pytest` first.
- Pins in `pyproject.toml` and `uv.lock` are what make the published results reproducible. Do not bump a
  dependency in an unrelated change. If you must, regenerate [THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md)
  with `python scripts/third_party_licenses.py`.
- Do not commit credentials, internal hostnames or customer data. Run outputs belong in release assets, not in git.

## Licence

Contributions are licensed under the [Apache License 2.0](LICENSE).
