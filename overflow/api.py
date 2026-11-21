"""The service-logs API both arms call in the overflow family.

get_service_logs(service, hour) returns every log entry one service wrote in one
hour, as JSON: 200-900 entries, about 30-150 KB. SAM reaches it through the
stdio MCP server (mcp_server.py), Deep Agents through native tools wrapping the
same functions, so both see the same text.

Every batch has exactly one FATAL entry, one circuit-breaker WARN, one config
reload INFO and a handful of ERROR entries with distinct request ids, so each
question about a batch has one answer a reader can find without arithmetic.
"""

import functools
import hashlib
import json
import random

SERVICES = ["checkout", "payments", "auth", "search", "inventory-sync", "notifications", "pricing", "shipping-api"]
ROUTES = {
    "checkout": ["/api/cart", "/api/cart/items", "/api/checkout", "/api/checkout/confirm", "/api/promo"],
    "payments": ["/v2/charges", "/v2/refunds", "/v2/payment-methods", "/v2/payouts", "/v2/disputes"],
    "auth": ["/oauth/token", "/oauth/authorize", "/session", "/mfa/verify", "/password/reset"],
    "search": ["/q", "/q/suggest", "/q/facets", "/index/refresh", "/q/similar"],
    "inventory-sync": ["/sync/batch", "/sync/sku", "/sync/warehouse", "/reconcile", "/sync/status"],
    "notifications": ["/send/email", "/send/sms", "/send/push", "/templates", "/digest"],
    "pricing": ["/price/quote", "/price/rules", "/price/bulk", "/price/currency", "/price/override"],
    "shipping-api": ["/rates", "/labels", "/track", "/pickup", "/manifest"],
}
UPSTREAMS = ["ledger-db", "fraud-scorer", "tax-service", "redis-sessions", "kafka-orders", "geo-lookup",
             "currency-feed", "carrier-gateway", "user-profile", "feature-flags"]
FATAL_MSGS = ["panic: nil pointer dereference in {fn}", "fatal: out of memory allocating {n} bytes in {fn}",
              "fatal: unrecoverable state in {fn}, exiting", "panic: index out of range [{n}] in {fn}"]
FUNCS = ["applyDiscount", "resolveTenant", "encodeReceipt", "loadRules", "flushBatch", "signToken", "mergeFacets",
         "routeParcel", "quoteRate", "renderTemplate"]
ERROR_MSGS = ["upstream timeout after {n}ms", "connection reset by peer", "503 from upstream", "deadline exceeded",
              "invalid response from upstream"]
WARN_MSGS = ["slow request", "retrying upstream call", "cache miss storm", "queue depth high"]


def _rng(*parts) -> random.Random:
    return random.Random(int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:16], 16))


@functools.cache
def batch(service: str, hour: str) -> dict:
    """All entries for one service-hour, plus the facts the questions ask about."""
    r = _rng("logs", service, hour)
    n = r.randrange(150, 370) if r.random() < 0.6 else r.randrange(420, 720)
    hosts = [f"{service}-{r.choice('abcdef')}{r.randrange(10, 99)}-{k}" for k in range(1, 7)]
    seconds = sorted(r.sample(range(3600), n))
    entries = []
    for i, s in enumerate(seconds):
        route = r.choice(ROUTES[service])
        lat = int(r.lognormvariate(4.6, 0.6))
        entries.append({"ts": f"{hour}:{s // 60:02d}:{s % 60:02d}.{r.randrange(1000):03d}Z", "level": "INFO",
                        "host": r.choice(hosts), "request_id": f"r-{r.getrandbits(32):08x}", "route": route,
                        "status": 200, "latency_ms": lat, "msg": "request completed"})
    idx = r.sample(range(n), 12)
    fatal, breaker, reload_, errors, warns = idx[0], idx[1], idx[2], idx[3:8], idx[8:]
    fn = r.choice(FUNCS)
    entries[fatal].update(level="FATAL", status=500,
                          msg=r.choice(FATAL_MSGS).format(fn=fn, n=r.randrange(2, 64) * 1048576))
    upstream = r.choice(UPSTREAMS)
    entries[breaker].update(level="WARN", status=503, msg=f"circuit breaker opened for upstream {upstream}")
    version = f"v{r.randrange(3, 9)}.{r.randrange(0, 30)}.{r.randrange(0, 15)}"
    entries[reload_].update(level="INFO", msg=f"config reloaded, version {version}")
    for e in errors:
        entries[e].update(level="ERROR", status=r.choice([502, 503, 504]), latency_ms=r.randrange(3000, 30000),
                          msg=r.choice(ERROR_MSGS).format(n=r.randrange(3000, 30000)))
    for e in warns:
        entries[e].update(level="WARN", latency_ms=r.randrange(1500, 5000), msg=r.choice(WARN_MSGS))
    return {
        "entries": entries,
        "fatal": entries[fatal], "breaker": entries[breaker], "upstream": upstream,
        "reload": entries[reload_], "version": version, "errors": [entries[e] for e in sorted(errors)],
    }


def get_service_logs(service: str, hour: str) -> str:
    """Every log entry one service wrote in one hour, oldest first, as JSON. hour is YYYY-MM-DDTHH (UTC),
    for example 2026-11-03T14. Each entry has ts, level, host, request_id, route, status, latency_ms and msg."""
    if service not in SERVICES:
        return json.dumps({"error": f"unknown service {service!r}; services: {SERVICES}"})
    if len(hour) != 13 or hour[10] != "T":
        return json.dumps({"error": "hour must be YYYY-MM-DDTHH, e.g. 2026-11-03T14"})
    entries = batch(service, hour)["entries"]
    return json.dumps({"service": service, "hour": hour, "count": len(entries), "entries": entries})


def list_services() -> str:
    """The services whose logs get_service_logs can return."""
    return json.dumps({"services": SERVICES})
