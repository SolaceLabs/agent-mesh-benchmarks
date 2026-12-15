FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl && rm -rf /var/lib/apt/lists/*
COPY sam /usr/local/bin/sam
COPY agent-prod.yaml webui-prod.yaml platform-prod.yaml /config/
WORKDIR /state
# One process with the agent runtime, gateway, tool runtime and platform, on the external Solace
# broker (SOLACE_DEV_MODE=false) and Postgres. The token-ledger feature flag stays off (default).
CMD ["sh", "-c", ": > /state/.env && mkdir -p /state/data /state/home && exec sam run /config/agent-prod.yaml /config/webui-prod.yaml /config/platform-prod.yaml --embedded --sam-home /state/home --listen :8800"]
