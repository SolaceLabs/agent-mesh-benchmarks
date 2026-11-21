#!/bin/sh
# Build the bench's Agent Mesh build (main f54855f6ea) as a Linux binary, following the repo
# Dockerfile's builder steps: generated schema and OpenAPI spec, the bundled skill tools, then
# `go build ./cmd/sam` with the Solace client (no nosolace tag). Runs inside golang:1.27-bookworm.
set -eu
cd /src
go mod download
go run ./cmd/generate-connector-schema -o pkg/schema/schemas/connector.schema.yaml
go run -tags nosolace ./cmd/gen-openapi -out /tmp/openapi
cp /tmp/openapi/sam-openapi.yaml internal/platform/openapispec/spec/sam-openapi.yaml
for t in test_harness:sam-test-harness xlsx:sam-excel docx:sam-docx build_apply:sam-build-apply; do
  tool="${t%%:*}"; skill="${t##*:}"
  mkdir -p "internal/builtinskills/files/$skill/tools/$tool"
  CGO_ENABLED=0 GOOS=linux go build -tags nosolace -o "internal/builtinskills/files/$skill/tools/$tool/$tool" "./tools/go/$tool"
done
go build -o /out/sam ./cmd/sam
/out/sam --version || true
