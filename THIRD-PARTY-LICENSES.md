# Third-party licences

This repository ships no third-party code and is not packaged (`package = false` in `pyproject.toml`). Running the
benchmarks installs the dependencies below from PyPI, pinned by `uv.lock`. The licence of each is the one the package
declares in its own metadata. Vendored DABstep files are covered in [NOTICE](NOTICE).

Regenerate after any change to `uv.lock`:

```bash
uv sync --frozen
uv pip install pip-licenses
pip-licenses --from=mixed --with-urls --format=markdown --ignore-packages pip-licenses prettytable wcwidth
```

Generated on Linux/macOS with Python 3.12. Three packages in the lock are installed only on other platforms and are not
listed: `colorama` and `pywin32` (Windows) and `httpx2-jsfetch` (Emscripten).

| Package | Version | Licence | URL |
|---|---|---|---|
| annotated-types | 0.8.0 | MIT | https://github.com/annotated-types/annotated-types |
| anthropic | 2.3.0 | Apache Software License; Apache-2.0 | https://github.com/anthropics/anthropic-sdk-python |
| anyio | 4.15.1 | MIT | https://anyio.readthedocs.io/en/stable/versionhistory.html |
| attrs | 26.1.0 | MIT | https://www.attrs.org/en/stable/changelog.html |
| bracex | 3.2 | MIT | https://github.com/facelessuser/bracex |
| certifi | 2026.10.23 | MPL-2.0; Mozilla Public License 2.0 (MPL 2.0) | https://github.com/certifi/python-certifi |
| cffi | 2.1.1 | MIT-0 | https://cffi.readthedocs.io/en/latest/whatsnew.html |
| charset-normalizer | 3.5.2 | MIT | https://github.com/jawah/charset_normalizer/blob/master/CHANGELOG.md |
| click | 8.5.0 | BSD-3-Clause | https://github.com/pallets/click/ |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | https://github.com/pyca/cryptography |
| deepagents | 0.7.34 | MIT; MIT License | https://docs.langchain.com/oss/python/deepagents/overview |
| distro | 1.9.0 | Apache License, Version 2.0; Apache Software License | https://github.com/python-distro/distro |
| docstring_parser | 0.18.0 | MIT; MIT License | https://github.com/rr-/docstring_parser |
| duckdb | 2.0.0 | MIT License | https://github.com/duckdb/duckdb-python |
| filelock | 4.2.4 | MIT | https://github.com/tox-dev/py-filelock |
| filetype | 1.2.0 | MIT; MIT License | https://github.com/h2non/filetype.py |
| fsspec | 2026.9.0 | BSD-3-Clause | https://github.com/fsspec/filesystem_spec |
| google-auth | 2.62.0 | Apache 2.0; Apache Software License | https://github.com/googleapis/google-cloud-python/tree/main/packages/google-auth |
| google-genai | 2.34.0 | Apache-2.0 | https://github.com/googleapis/python-genai |
| h11 | 0.16.0 | MIT; MIT License | https://github.com/python-hyper/h11 |
| hf-xet | 1.7.1 | Apache-2.0 | https://github.com/huggingface/xet-core |
| httpcore | 1.0.9 | BSD-3-Clause | https://www.encode.io/httpcore/ |
| httpcore2 | 2.16.0 | BSD-3-Clause | https://github.com/pydantic/httpx2 |
| httpx | 0.28.1 | BSD License; BSD-3-Clause | https://github.com/encode/httpx |
| httpx2 | 2.16.0 | BSD-3-Clause | https://github.com/pydantic/httpx2 |
| huggingface_hub | 2.3.0 | Apache Software License; Apache-2.0 | https://github.com/huggingface/huggingface_hub |
| idna | 3.20 | BSD-3-Clause | https://github.com/kjd/idna |
| iniconfig | 2.3.1 | MIT | https://github.com/pytest-dev/iniconfig |
| jiter | 0.18.0 | MIT | https://github.com/pydantic/jiter/ |
| jmespath | 1.1.0 | MIT; MIT License | https://github.com/jmespath/jmespath.py |
| jsonpatch | 1.38 | BSD-3-Clause | https://github.com/stefankoegl/python-json-patch |
| jsonpointer | 3.6 | BSD License; Modified BSD License | https://github.com/stefankoegl/python-json-pointer |
| jsonschema | 4.26.0 | MIT | https://github.com/python-jsonschema/jsonschema |
| jsonschema-specifications | 2025.9.1 | MIT | https://github.com/python-jsonschema/jsonschema-specifications |
| langchain | 1.4.9 | MIT; MIT License | https://docs.langchain.com/ |
| langchain-anthropic | 1.7.10 | MIT; MIT License | https://docs.langchain.com/oss/python/integrations/providers/anthropic |
| langchain-core | 1.7.6 | MIT; MIT License | https://docs.langchain.com/ |
| langchain-google-genai | 4.4.3 | MIT | https://docs.langchain.com/oss/python/integrations/providers/google |
| langchain-openai | 1.7.4 | MIT; MIT License | https://docs.langchain.com/oss/python/integrations/providers/openai |
| langchain-protocol | 0.0.20 | MIT; MIT License | https://github.com/langchain-ai/agent-protocol/tree/main/streaming |
| langgraph | 1.2.20 | MIT | https://docs.langchain.com/oss/python/langgraph/overview |
| langgraph-checkpoint | 4.3.1 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint |
| langgraph-prebuilt | 1.1.1 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/prebuilt |
| langgraph-sdk | 0.4.10 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/sdk-py |
| langsmith | 0.15.0 | MIT | https://github.com/langchain-ai/langsmith-python |
| mcp | 2.3.0 | MIT; MIT License | https://modelcontextprotocol.io |
| mcp-types | 2.3.0 | MIT; MIT License | https://modelcontextprotocol.io |
| numpy | 2.5.4 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | https://numpy.org |
| openai | 3.55.1 | Apache-2.0 | https://github.com/openai/openai-python |
| opentelemetry-api | 1.45.1 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-python/tree/main/opentelemetry-api |
| orjson | 3.13.0 | MPL-2.0 AND (Apache-2.0 OR MIT) | https://github.com/ijl/orjson |
| ormsgpack | 1.13.0 | Apache-2.0 OR MIT | https://github.com/ormsgpack/ormsgpack |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | https://github.com/pypa/packaging |
| pandas | 3.1.0 | BSD-3-Clause | https://pandas.pydata.org |
| pluggy | 1.7.0 | MIT; MIT License | https://github.com/pytest-dev/pluggy |
| pyarrow | 26.0.0 | Apache-2.0 | https://arrow.apache.org/ |
| pyasn1 | 0.6.5 | BSD-2-Clause | https://github.com/pyasn1/pyasn1 |
| pyasn1_modules | 0.4.2 | BSD; BSD License | https://github.com/pyasn1/pyasn1-modules |
| pycparser | 3.12 | BSD-3-Clause | https://github.com/eliben/pycparser |
| pydantic | 2.14.1 | MIT | https://github.com/pydantic/pydantic |
| pydantic_core | 2.50.1 | MIT | https://github.com/pydantic |
| Pygments | 2.21.0 | BSD-2-Clause | https://pygments.org |
| PyJWT | 2.15.1 | MIT | https://github.com/jpadilla/pyjwt |
| pytest | 9.2.0 | MIT | https://docs.pytest.org/en/latest/ |
| python-dateutil | 3.0.0 | Apache Software License; BSD License; Dual License | https://github.com/dateutil/dateutil |
| python-multipart | 0.0.32 | Apache-2.0 | https://github.com/Kludex/python-multipart |
| PyYAML | 6.0.3 | MIT; MIT License | https://pyyaml.org/ |
| referencing | 0.37.0 | MIT | https://github.com/python-jsonschema/referencing |
| regex | 2026.11.19 | Apache-2.0 AND CNRI-Python | https://github.com/mrabarnett/mrab-regex |
| requests | 2.34.2 | Apache Software License; Apache-2.0 | https://github.com/psf/requests |
| requests-toolbelt | 1.0.0 | Apache 2.0; Apache Software License | https://toolbelt.readthedocs.io/ |
| rpds-py | 2026.9.1 | MIT | https://github.com/crate-py/rpds |
| six | 1.17.0 | MIT; MIT License | https://github.com/benjaminp/six |
| sniffio | 1.3.1 | Apache Software License; MIT License; MIT OR Apache-2.0 | https://github.com/python-trio/sniffio |
| sse-starlette | 3.6.0 | BSD-3-Clause | https://github.com/sysid/sse-starlette |
| starlette | 1.10.0 | BSD-3-Clause | https://github.com/Kludex/starlette |
| tabulate | 0.10.0 | MIT | https://github.com/astanin/python-tabulate |
| tenacity | 9.1.4 | Apache 2.0; Apache Software License | https://github.com/jd/tenacity |
| tiktoken | 0.14.0 | MIT License | https://github.com/openai/tiktoken |
| tqdm | 4.70.1 | MPL-2.0 AND MIT | https://tqdm.github.io |
| truststore | 0.10.5 | MIT | https://github.com/sethmlarson/truststore |
| typing-inspection | 0.4.4 | MIT | https://github.com/pydantic/typing-inspection |
| typing_extensions | 4.16.0 | PSF-2.0 | https://github.com/python/typing_extensions |
| tzdata | 2026.6 | Apache-2.0 | https://github.com/python/tzdata |
| urllib3 | 2.8.0 | MIT | https://github.com/urllib3/urllib3/blob/main/CHANGES.rst |
| uuid_utils | 0.19.0 | BSD-3-Clause | https://github.com/aminalaee/uuid-utils |
| uvicorn | 0.54.0 | BSD-3-Clause | https://uvicorn.dev/ |
| wcmatch | 11.2 | MIT | https://github.com/facelessuser/wcmatch |
| websockets | 17.3 | BSD-3-Clause | https://github.com/python-websockets/websockets |
| xxhash | 4.0.2 | BSD-2-Clause | https://github.com/ifduyue/python-xxhash |
| zstandard | 0.25.0 | BSD-3-Clause | https://github.com/indygreg/python-zstandard |
