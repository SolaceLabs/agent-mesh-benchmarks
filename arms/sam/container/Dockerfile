# Agent Mesh for the cost study: a Secure Tool Runtime (STR) image, which carries the tools including
# the Python sandbox behind execute_python_code, plus the `sam` binary. scripts/portal_setup.sh takes
# both from Solace Product Portal downloads (Images/<arch>/ and CLI/), and scripts/source_setup.sh
# builds both from the public source. arms/sam/up.sh runs it when SAM_CONTAINER_IMAGE is set.
# The base image is a local one on both routes, so it has no registry digest to pin here;
# portal_setup.sh checks the archive against scripts/portal-archives.sha256 before loading it.
ARG STR_IMAGE
FROM ${STR_IMAGE}
USER root
COPY sam /usr/local/bin/sam
COPY requirements-mcp.txt /tmp/requirements-mcp.txt
# The benchmark's MCP servers (logs, orders API, monitor, 80 tools, incident) run as stdio
# subprocesses of Agent Mesh, so they need Python with the mcp and pandas packages in here.
RUN UV_PYTHON_PREFERENCE=only-system uv venv --python /usr/bin/python3 /opt/bench-venv \
 && uv pip install --python /opt/bench-venv/bin/python -r /tmp/requirements-mcp.txt \
 && chmod -R a+rX /opt/bench-venv \
 && sam --version
ENV SAM_TOOLS_DIR=/opt/sam/builtin-tools BENCH_MCP_PYTHON=/opt/bench-venv/bin/python
ENTRYPOINT []
