# Vendored DABstep files

These files come from the DABstep benchmark's Hugging Face Space,
[adyen/DABstep](https://huggingface.co/spaces/adyen/DABstep), at commit
`d4431c2e4a695cbe43c33aab2adaa304a37ae64a`:

| File here | Upstream path |
|---|---|
| `scorer.py` | `dabstep_benchmark/evaluation/scorer.py` |
| `test_scorer.py` | `dabstep_benchmark/tests/test_scorer.py` |
| `prompts.py` | `baseline/prompts.py` |

DABstep: Data Agent Benchmark for Multi-step Reasoning © 2025 by Alexander David Egg, Martin Iglesias
Goyanes, Andreu Mora, Friso H. Kingma, Thomas Wolf and Leandro Von Werra is licensed under
[Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/).
These files keep that licence; the rest of this repository is under the Apache License 2.0.

Changes: each file has a licence and source header, and `test_scorer.py` imports the scorer from this
folder (`from scorer import question_scorer`) instead of from its upstream package. Nothing else is
changed. `../prompt.py` adapts the task prompt in `prompts.py` and lists its own changes.
