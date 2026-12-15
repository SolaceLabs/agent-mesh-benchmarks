# Third-party licences

This repository contains one set of third-party files: `dabstep/vendor/` holds three files from
[DABstep](https://huggingface.co/spaces/adyen/DABstep), licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), and `dabstep/prompt.py` adapts one of its prompts. The
attribution and the changes are in [NOTICE](NOTICE), [dabstep/vendor/README.md](dabstep/vendor/README.md) and the
header of each file.

Everything below is installed from PyPI when you run the benchmarks and is not part of this repository, which is not
packaged (`package = false` in `pyproject.toml`). The licence shown for each package is the one it declares in its own
metadata.

Regenerate both tables after any change to `uv.lock` or `overhead/prod/locks/`:

```bash
python scripts/third_party_licenses.py
```

## Notes on licences a scanner may flag

- **pywin32** (contains `adodbapi`, LGPL-2.1-or-later) is not installed. It is a Windows-only dependency of `mcp`, and
  `uv.lock` resolves for macOS and Linux only.
- **psycopg**, **psycopg-binary** and **psycopg-pool** are LGPL-3.0-only. Only the runtime study's Deep Agents image
  installs them, unmodified from PyPI, because LangGraph's Postgres checkpointer needs them. You build that image
  yourself; neither it nor the packages are distributed here.
- **ormsgpack** is `Apache-2.0 OR MIT`, a choice of either, as its metadata and source headers state.
- **regex** is `Apache-2.0 AND CNRI-Python`: it derives from CPython's `re` module, which has the CNRI Python 1.6
  licence, and its own additions are Apache-2.0.
- **tqdm** is `MPL-2.0 AND MIT`, and **certifi** and **orjson** also include MPL-2.0 files. MPL-2.0 applies to those
  files only. They are installed unmodified.

## The harness

Installed from `uv.lock`.

<!-- harness:start -->
| Package | Version | Licence | URL |
|---|---|---|---|
| PyJWT | 2.15.1 | MIT | https://github.com/jpadilla/pyjwt |
| PyYAML | 6.0.5 | MIT; MIT License | https://pyyaml.org/ |
| Pygments | 2.21.0 | BSD-2-Clause | https://pygments.org |
| annotated-types | 0.8.0 | MIT | https://github.com/annotated-types/annotated-types |
| anthropic | 2.3.0 | Apache Software License; Apache-2.0 | https://github.com/anthropics/anthropic-sdk-python |
| anyio | 4.15.1 | MIT | https://anyio.readthedocs.io/en/stable/versionhistory.html |
| attrs | 26.1.0 | MIT | https://www.attrs.org/en/stable/changelog.html |
| bracex | 3.2.4 | MIT | https://github.com/facelessuser/bracex |
| certifi | 2026.10.23 | MPL-2.0; Mozilla Public License 2.0 (MPL 2.0) | https://github.com/certifi/python-certifi |
| cffi | 2.1.1 | MIT-0 | https://cffi.readthedocs.io/en/latest/whatsnew.html |
| charset-normalizer | 3.5.2 | MIT | https://github.com/jawah/charset_normalizer/blob/master/CHANGELOG.md |
| click | 8.5.0 | BSD-3-Clause | https://github.com/pallets/click/ |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | https://github.com/pyca/cryptography |
| deepagents | 0.7.34 | MIT; MIT License | https://docs.langchain.com/oss/python/deepagents/overview |
| distro | 1.9.0 | Apache License, Version 2.0; Apache Software License | https://github.com/python-distro/distro |
| docstring_parser | 0.18.0 | MIT; MIT License | https://github.com/rr-/docstring_parser |
| duckdb | 2.0.0 | MIT License | https://github.com/duckdb/duckdb-python |
| filelock | 4.3.0 | MIT | https://github.com/tox-dev/filelock |
| filetype | 1.2.0 | MIT; MIT License | https://github.com/h2non/filetype.py |
| fsspec | 2026.9.0 | BSD-3-Clause | https://github.com/fsspec/filesystem_spec |
| google-auth | 2.62.0 | Apache 2.0; Apache Software License | https://github.com/googleapis/google-cloud-python/tree/main/packages/google-auth |
| google-genai | 2.34.0 | Apache-2.0 | https://github.com/googleapis/python-genai |
| h11 | 0.16.0 | MIT; MIT License | https://github.com/python-hyper/h11 |
| hf-xet | 1.7.1 | Apache-2.0 | https://github.com/huggingface/xet-core |
| httpcore | 1.0.9 | BSD-3-Clause | https://www.encode.io/httpcore/ |
| httpcore2 | 2.18.0 | BSD-3-Clause | https://github.com/pydantic/httpx2 |
| httpx | 0.28.1 | BSD License; BSD-3-Clause | https://github.com/encode/httpx |
| httpx2 | 2.18.0 | BSD-3-Clause | https://github.com/pydantic/httpx2 |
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
| opentelemetry-api | 1.45.2 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-python/tree/main/opentelemetry-api |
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
| pytest | 9.2.0 | MIT | https://docs.pytest.org/en/latest/ |
| python-dateutil | 3.0.0 | Apache Software License; BSD License; Dual License | https://github.com/dateutil/dateutil |
| python-multipart | 0.0.32 | Apache-2.0 | https://github.com/Kludex/python-multipart |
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
| wcmatch | 13.0 | MIT | https://github.com/facelessuser/wcmatch |
| websockets | 17.3 | BSD-3-Clause | https://github.com/python-websockets/websockets |
| xxhash | 4.0.2 | BSD-2-Clause | https://github.com/ifduyue/python-xxhash |
| zstandard | 0.25.0 | BSD-3-Clause | https://github.com/indygreg/python-zstandard |
<!-- harness:end -->

## The runtime study's images

Installed by `overhead/prod/Dockerfile.*` from the hash-pinned `overhead/prod/locks/requirements-*.txt`. The last column
names the requirements files that contain each version.

<!-- images:start -->
| Package | Version | Licence | URL | Used by |
|---|---|---|---|---|
| a2a-sdk | 1.3.1 | Apache-2.0 | https://a2a-protocol.org/ | adk |
| agent-framework-anthropic | 1.0.0b261106 | MIT License | https://aka.ms/agent-framework | maf |
| agent-framework-core | 1.25.0 | MIT License | https://aka.ms/agent-framework | maf |
| agent-framework-hosting | 1.0.0a261106 | MIT License | https://aka.ms/agent-framework | maf |
| agent-framework-hosting-responses | 1.0.0a261106 | MIT License | https://aka.ms/agent-framework | maf |
| agent-framework-redis | 1.0.0b261106 | MIT License | https://aka.ms/agent-framework | maf |
| aiologic | 0.17.1 | ISC License (ISCL) | https://github.com/x42005e1f/aiologic | adk |
| aiosqlite | 0.22.1 | MIT License | https://aiosqlite.omnilib.dev | adk |
| alembic | 1.20.1 | MIT | https://alembic.sqlalchemy.org | adk |
| annotated-doc | 0.0.5 | MIT | https://github.com/fastapi/annotated-doc | da-2026-11-10 |
| annotated-doc | 0.0.7 | MIT | https://github.com/fastapi/annotated-doc | adk, da, maf, strands |
| annotated-types | 0.8.0 | MIT | https://github.com/annotated-types/annotated-types | adk, da, da-2026-11-10, maf, strands |
| anthropic | 0.125.0 | MIT; MIT License | https://github.com/anthropics/anthropic-sdk-python | strands |
| anthropic | 1.17.0 | MIT; MIT License | https://github.com/anthropics/anthropic-sdk-python | maf |
| anthropic | 2.10.0 | Apache Software License; Apache-2.0 | https://github.com/anthropics/anthropic-sdk-python | da |
| anthropic | 2.7.0 | Apache Software License; Apache-2.0 | https://github.com/anthropics/anthropic-sdk-python | da-2026-11-10 |
| anthropic | 2.8.0 | Apache Software License; Apache-2.0 | https://github.com/anthropics/anthropic-sdk-python | adk |
| anyio | 4.16.0 | MIT | https://anyio.readthedocs.io/en/stable/versionhistory.html | adk, da, da-2026-11-10, maf, strands |
| asyncpg | 0.32.0 | Apache-2.0 | https://pypi.org/project/asyncpg/ | adk |
| attrs | 26.1.0 | MIT | https://www.attrs.org/en/stable/changelog.html | adk, strands |
| Authlib | 1.9.9 | BSD License; BSD-3-Clause | https://github.com/authlib/authlib | adk |
| boto3 | 1.44.6 | Apache-2.0 | https://github.com/boto/boto3 | strands |
| botocore | 1.44.6 | Apache-2.0 | https://github.com/boto/botocore | strands |
| bracex | 3.2.2 | MIT | https://github.com/facelessuser/bracex | da-2026-11-10 |
| bracex | 3.2.3 | MIT | https://github.com/facelessuser/bracex | da |
| certifi | 2026.10.23 | MPL-2.0; Mozilla Public License 2.0 (MPL 2.0) | https://github.com/certifi/python-certifi | adk, da, da-2026-11-10, strands |
| cffi | 2.1.1 | MIT-0 | https://cffi.readthedocs.io/en/latest/whatsnew.html | adk, da, da-2026-11-10, strands |
| charset-normalizer | 3.5.2 | MIT | https://github.com/jawah/charset_normalizer/blob/master/CHANGELOG.md | adk, da, da-2026-11-10 |
| click | 8.5.1 | BSD-3-Clause | https://github.com/pallets/click/ | adk, da, da-2026-11-10, maf, strands |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | https://github.com/pyca/cryptography | adk, da, da-2026-11-10, strands |
| culsans | 0.11.0 | ISC License (ISCL) | https://github.com/x42005e1f/culsans | adk |
| deepagents | 0.7.34 | MIT; MIT License | https://docs.langchain.com/oss/python/deepagents/overview | da, da-2026-11-10 |
| distro | 1.9.0 | Apache License, Version 2.0; Apache Software License | https://github.com/python-distro/distro | adk, da, da-2026-11-10, strands |
| docstring_parser | 0.18.0 | MIT; MIT License | https://github.com/rr-/docstring_parser | adk, da, da-2026-11-10, maf, strands |
| fastapi | 0.162.2 | MIT | https://github.com/fastapi/fastapi | da-2026-11-10 |
| fastapi | 0.165.0 | MIT | https://github.com/fastapi/fastapi | adk, da, maf, strands |
| filetype | 1.2.0 | MIT; MIT License | https://github.com/h2non/filetype.py | da, da-2026-11-10 |
| google-adk | 2.14.0 | Apache Software License | https://google.github.io/adk-docs/ | adk |
| google-api-core | 2.44.0 | Apache 2.0; Apache Software License | https://github.com/googleapis/google-cloud-python/tree/main/packages/google-api-core | adk |
| google-auth | 2.62.1 | Apache 2.0; Apache Software License | https://github.com/googleapis/google-cloud-python/tree/main/packages/google-auth | da-2026-11-10 |
| google-auth | 2.62.2 | Apache 2.0; Apache Software License | https://github.com/googleapis/google-cloud-python/tree/main/packages/google-auth | adk, da |
| google-cloud-core | 2.8.0 | Apache 2.0; Apache Software License | https://github.com/googleapis/google-cloud-python/tree/main/packages/google-cloud-core | adk |
| google-cloud-monitoring | 2.32.0 | Apache Software License; Apache-2.0 | https://github.com/googleapis/google-cloud-python/tree/main/packages/google-cloud-monitoring | adk |
| google-cloud-spanner | 3.72.0 | Apache Software License; Apache-2.0 | https://github.com/googleapis/google-cloud-python/tree/main/packages/google-cloud-spanner | adk |
| google-genai | 2.34.0 | Apache-2.0 | https://github.com/googleapis/python-genai | adk |
| google-genai | 3.0.0 | Apache-2.0 | https://github.com/googleapis/python-genai | da-2026-11-10 |
| google-genai | 3.6.1 | Apache-2.0 | https://github.com/googleapis/python-genai | da |
| googleapis-common-protos | 1.76.0 | Apache-2.0 | https://github.com/googleapis/google-cloud-python/tree/main/packages/googleapis-common-protos | adk |
| graphviz | 0.21 | MIT | https://github.com/xflr6/graphviz | adk |
| greenlet | 3.5.6 | MIT AND PSF-2.0 | https://greenlet.readthedocs.io | adk |
| grpc-google-iam-v1 | 0.14.6 | Apache 2.0; Apache Software License | https://github.com/googleapis/google-cloud-python | adk |
| grpc-interceptor | 0.15.4 | MIT; MIT License | https://github.com/d5h-foss/grpc-interceptor | adk |
| grpcio | 1.85.3 | Apache-2.0 | https://grpc.io | adk |
| grpcio-status | 1.85.3 | Apache-2.0 | https://grpc.io | adk |
| h11 | 0.16.0 | MIT; MIT License | https://github.com/python-hyper/h11 | adk, da, da-2026-11-10, maf, strands |
| httpcore | 1.0.9 | BSD-3-Clause | https://www.encode.io/httpcore/ | adk, da, da-2026-11-10, strands |
| httpcore2 | 2.16.0 | BSD-3-Clause | https://github.com/pydantic/httpx2 | da-2026-11-10 |
| httpcore2 | 2.16.2 | BSD-3-Clause | https://github.com/pydantic/httpx2 | adk, da, maf, strands |
| httptools | 0.9.0 | MIT | https://github.com/MagicStack/httptools | adk, da, da-2026-11-10, maf, strands |
| httpx | 0.28.1 | BSD License; BSD-3-Clause | https://github.com/encode/httpx | adk, da, da-2026-11-10, strands |
| httpx2 | 2.16.0 | BSD-3-Clause | https://github.com/pydantic/httpx2 | da-2026-11-10 |
| httpx2 | 2.16.2 | BSD-3-Clause | https://github.com/pydantic/httpx2 | adk, da, maf, strands |
| idna | 3.20 | BSD-3-Clause | https://github.com/kjd/idna | adk, da, da-2026-11-10, maf, strands |
| jiter | 0.19.0 | MIT | https://github.com/pydantic/jiter/ | adk, da, da-2026-11-10, maf, strands |
| jmespath | 1.1.0 | MIT; MIT License | https://github.com/jmespath/jmespath.py | strands |
| joserfc | 1.8.0 | BSD License; BSD-3-Clause | https://github.com/authlib/joserfc | adk |
| json-rpc | 1.15.0 | MIT; MIT License | https://github.com/pavlov99/json-rpc | adk |
| jsonpatch | 1.45 | BSD-3-Clause | https://github.com/stefankoegl/python-json-patch | da-2026-11-10 |
| jsonpatch | 1.47 | BSD-3-Clause | https://github.com/stefankoegl/python-json-patch | da |
| jsonpath-ng | 1.16.0 | Apache-2.0 | https://github.com/jsonpath-ng/jsonpath-ng | maf |
| jsonpointer | 3.10 | BSD License; Modified BSD License | https://github.com/stefankoegl/python-json-pointer | da-2026-11-10 |
| jsonpointer | 3.12 | BSD-3-Clause | https://github.com/stefankoegl/python-json-pointer | da |
| jsonschema | 4.26.0 | MIT | https://github.com/python-jsonschema/jsonschema | adk, strands |
| jsonschema-specifications | 2025.9.1 | MIT | https://github.com/python-jsonschema/jsonschema-specifications | adk, strands |
| langchain | 1.4.9 | MIT; MIT License | https://docs.langchain.com/ | da, da-2026-11-10 |
| langchain-anthropic | 1.7.10 | MIT; MIT License | https://docs.langchain.com/oss/python/integrations/providers/anthropic | da, da-2026-11-10 |
| langchain-core | 1.7.6 | MIT; MIT License | https://docs.langchain.com/ | da, da-2026-11-10 |
| langchain-google-genai | 4.4.3 | MIT | https://docs.langchain.com/oss/python/integrations/providers/google | da, da-2026-11-10 |
| langchain-protocol | 0.0.21 | MIT; MIT License | https://github.com/langchain-ai/agent-protocol/tree/main/streaming | da, da-2026-11-10 |
| langgraph | 1.2.20 | MIT | https://docs.langchain.com/oss/python/langgraph/overview | da, da-2026-11-10 |
| langgraph-checkpoint | 4.3.1 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint | da-2026-11-10 |
| langgraph-checkpoint | 4.3.2 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint | da |
| langgraph-checkpoint-postgres | 3.2.0 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint-postgres | da-2026-11-10 |
| langgraph-checkpoint-postgres | 3.2.1 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint-postgres | da |
| langgraph-prebuilt | 1.1.1 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/prebuilt | da-2026-11-10 |
| langgraph-prebuilt | 1.1.3 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/prebuilt | da |
| langgraph-sdk | 0.4.14 | MIT | https://github.com/langchain-ai/langgraph/tree/main/libs/sdk-py | da, da-2026-11-10 |
| langsmith | 0.14.17 | MIT; MIT License | https://github.com/langchain-ai/langsmith-python | da-2026-11-10 |
| langsmith | 0.15.0 | MIT | https://github.com/langchain-ai/langsmith-python | da |
| Mako | 1.4.3 | MIT | https://www.makotemplates.org/ | adk |
| MarkupSafe | 3.0.4 | BSD-3-Clause | https://github.com/pallets/markupsafe/ | adk |
| mcp | 2.3.0 | MIT; MIT License | https://modelcontextprotocol.io | strands |
| mcp-types | 2.3.0 | MIT; MIT License | https://modelcontextprotocol.io | strands |
| ml_dtypes | 0.7.0 | Apache-2.0 | https://github.com/jax-ml/ml_dtypes | maf |
| mmh3 | 5.3.1 | MIT License | https://pypi.org/project/mmh3/ | adk |
| msgspec | 0.22.0 | BSD-3-Clause | https://msgspec.dev | maf |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | https://numpy.org | maf |
| openai | 3.55.1 | Apache-2.0 | https://github.com/openai/openai-python | maf |
| opentelemetry-api | 1.45.2 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-python/tree/main/opentelemetry-api | adk, da, da-2026-11-10, maf, strands |
| opentelemetry-instrumentation | 0.66b2 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-python-contrib/tree/main/opentelemetry-instrumentation | strands |
| opentelemetry-instrumentation-threading | 0.66b2 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-threading | strands |
| opentelemetry-resourcedetector-gcp | 1.14.0 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-python-contrib/tree/main/resource/opentelemetry-resourcedetector-gcp | adk |
| opentelemetry-sdk | 1.45.2 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-python/tree/main/opentelemetry-sdk | adk, strands |
| opentelemetry-semantic-conventions | 0.66b2 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-python/tree/main/opentelemetry-semantic-conventions | adk, strands |
| orjson | 3.13.0 | MPL-2.0 AND (Apache-2.0 OR MIT) | https://github.com/ijl/orjson | da, da-2026-11-10 |
| ormsgpack | 1.13.1 | Apache-2.0 OR MIT | https://github.com/ormsgpack/ormsgpack | da, da-2026-11-10 |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | https://github.com/pypa/packaging | adk, da, da-2026-11-10, strands |
| proto-plus | 1.29.0 | Apache 2.0; Apache Software License | https://github.com/googleapis/google-cloud-python/tree/main/packages/proto-plus | adk |
| protobuf | 7.36.2 | 3-Clause BSD License | https://developers.google.com/protocol-buffers/ | adk |
| psycopg | 3.3.8 | LGPL-3.0-only | https://psycopg.org/ | da-2026-11-10 |
| psycopg | 3.3.9 | LGPL-3.0-only | https://psycopg.org/ | da |
| psycopg-binary | 3.3.8 | LGPL-3.0-only | https://psycopg.org/ | da-2026-11-10 |
| psycopg-binary | 3.3.9 | LGPL-3.0-only | https://psycopg.org/ | da |
| psycopg-pool | 3.3.3 | LGPL-3.0-only | https://psycopg.org/ | da, da-2026-11-10 |
| pyasn1 | 0.6.5 | BSD-2-Clause | https://github.com/pyasn1/pyasn1 | adk, da, da-2026-11-10 |
| pyasn1_modules | 0.4.2 | BSD; BSD License | https://github.com/pyasn1/pyasn1-modules | adk, da, da-2026-11-10 |
| pycparser | 3.12 | BSD-3-Clause | https://github.com/eliben/pycparser | adk, da, da-2026-11-10, strands |
| pydantic | 2.14.3 | MIT | https://github.com/pydantic/pydantic | adk, da, da-2026-11-10, maf, strands |
| pydantic_core | 2.50.4 | MIT | https://github.com/pydantic | adk, da, da-2026-11-10, maf, strands |
| PyJWT | 2.15.1 | MIT | https://github.com/jpadilla/pyjwt | strands |
| python-dateutil | 2.9.0post0 | Apache Software License; BSD License; Dual License | https://github.com/dateutil/dateutil | strands |
| python-dotenv | 1.2.4 | BSD-3-Clause | https://github.com/theskumar/python-dotenv | adk, da, da-2026-11-10, maf, strands |
| python-multipart | 0.0.34 | Apache-2.0 | https://github.com/Kludex/python-multipart | adk, strands |
| python-ulid | 4.2.0 | MIT | https://github.com/mdomke/python-ulid | maf |
| PyYAML | 6.0.3 | MIT; MIT License | https://pyyaml.org/ | adk, da, da-2026-11-10, maf, strands |
| redis | 7.2.0 | MIT | https://github.com/redis/redis-py | maf |
| redisvl | 0.31.0 | MIT | https://github.com/redis/redis-vl-python | maf |
| referencing | 0.37.0 | MIT | https://github.com/python-jsonschema/referencing | adk, strands |
| regex | 2026.11.19 | Apache-2.0 AND CNRI-Python | https://github.com/mrabarnett/mrab-regex | maf |
| requests | 2.34.2 | Apache Software License; Apache-2.0 | https://github.com/psf/requests | adk, da, da-2026-11-10 |
| requests-toolbelt | 1.0.0 | Apache 2.0; Apache Software License | https://toolbelt.readthedocs.io/ | da, da-2026-11-10 |
| rpds-py | 2026.9.1 | MIT | https://github.com/crate-py/rpds | adk, strands |
| s3transfer | 0.19.3 | Apache License 2.0; Apache Software License | https://github.com/boto/s3transfer | strands |
| six | 1.17.0 | MIT; MIT License | https://github.com/benjaminp/six | strands |
| sniffio | 1.3.1 | Apache Software License; MIT License; MIT OR Apache-2.0 | https://github.com/python-trio/sniffio | adk, da, da-2026-11-10, maf, strands |
| SQLAlchemy | 2.1.9 | MIT | https://www.sqlalchemy.org | adk |
| sqlalchemy-spanner | 1.21.0 | Apache 2.0; Apache Software License | https://github.com/googleapis/google-cloud-python/tree/main/packages/sqlalchemy-spanner | adk |
| sqlparse | 0.6.1 | BSD License | https://github.com/andialbrecht/sqlparse | adk |
| sse-starlette | 3.7.0 | BSD-3-Clause | https://github.com/sysid/sse-starlette | adk, strands |
| starlette | 1.10.0 | BSD-3-Clause | https://github.com/Kludex/starlette | adk, da, da-2026-11-10, maf, strands |
| strands-agents | 1.64.0 | Apache Software License; Apache-2.0 | https://github.com/strands-agents/harness-sdk | strands |
| tenacity | 9.1.4 | Apache 2.0; Apache Software License | https://github.com/jd/tenacity | adk, da, da-2026-11-10 |
| tenacity | 9.2.1 | Apache-2.0 | https://github.com/jd/tenacity | maf |
| truststore | 0.10.5 | MIT | https://github.com/sethmlarson/truststore | adk, da, da-2026-11-10, maf, strands |
| typing-inspection | 0.4.5 | MIT | https://github.com/pydantic/typing-inspection | adk, da, da-2026-11-10, maf, strands |
| typing_extensions | 4.16.0 | PSF-2.0 | https://github.com/python/typing_extensions | adk, da, da-2026-11-10, maf, strands |
| urllib3 | 2.8.0 | MIT | https://github.com/urllib3/urllib3/blob/main/CHANGES.rst | adk, da, da-2026-11-10, strands |
| uuid_utils | 0.19.0 | BSD-3-Clause | https://github.com/aminalaee/uuid-utils | da, da-2026-11-10 |
| uvicorn | 0.54.0 | BSD-3-Clause | https://uvicorn.dev/ | adk, da, da-2026-11-10, maf, strands |
| uvloop | 0.23.0 | Apache Software License; MIT License | https://pypi.org/project/uvloop/ | adk, da, da-2026-11-10, maf, strands |
| watchdog | 6.0.0 | Apache Software License; Apache-2.0 | https://github.com/gorakhargosh/watchdog | adk, strands |
| watchfiles | 1.3.0 | MIT; MIT License | https://github.com/samuelcolvin/watchfiles | adk, da, da-2026-11-10, maf, strands |
| wcmatch | 12.0.1 | MIT | https://github.com/facelessuser/wcmatch | da-2026-11-10 |
| wcmatch | 12.0.3 | MIT | https://github.com/facelessuser/wcmatch | da |
| websockets | 15.0.1 | BSD License; BSD-3-Clause | https://github.com/python-websockets/websockets | adk |
| websockets | 17.4 | BSD-3-Clause | https://github.com/python-websockets/websockets | da, da-2026-11-10, maf, strands |
| wrapt | 2.5.2 | BSD-2-Clause | https://github.com/GrahamDumpleton/wrapt | adk, strands |
| xxhash | 4.1.0 | BSD-2-Clause | https://github.com/ifduyue/python-xxhash | da, da-2026-11-10 |
| zstandard | 0.25.0 | BSD-3-Clause | https://github.com/indygreg/python-zstandard | da, da-2026-11-10 |
<!-- images:end -->
