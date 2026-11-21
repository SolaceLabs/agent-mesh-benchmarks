"""Synthetic, seeded logs for six services of a web shop over four hours
(2026-10-28 12:00-16:00 UTC): gateway access lines, service lines with request
ids, Java stack traces with Caused-by chains, deploy and rollback lines, and four
incidents (three after a bad deploy, one database pool exhaustion).

Needles the task generator asks about are planted here and returned in
`Corpus.planted`: requests whose first ERROR code differs from a later one, and
requests whose stack trace ends in a known root-cause class.

  python -m logsession.corpus   # writes data/logsession/logs/<service>.log
"""

import dataclasses
import datetime as dt
import json
import pathlib

import numpy as np

OUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "logsession" / "logs"
SEED = 20261104
START = dt.datetime(2026, 10, 28, 12, 0, 0, tzinfo=dt.UTC)
HOURS = 4
SERVICES = ["api-gateway", "checkout", "payments", "inventory", "auth", "search"]
# Requests per second; the gateway logs one access line per request, the others 1-4 lines.
RATE = {"api-gateway": 3.0, "checkout": 0.7, "payments": 0.55, "inventory": 0.6, "auth": 0.8, "search": 1.1}
PATHS = {
    "/api/v1/checkout": "checkout", "/api/v1/orders": "checkout", "/api/v1/cart": "checkout",
    "/api/v1/payments/authorize": "payments", "/api/v1/payments/refund": "payments",
    "/api/v1/inventory/reserve": "inventory", "/api/v1/stock": "inventory",
    "/api/v1/login": "auth", "/api/v1/token/refresh": "auth",
    "/api/v1/search": "search", "/api/v1/products": "search",
}
JAVA = {"checkout", "payments", "inventory"}
OUTER = {"checkout": "CheckoutFailedException", "payments": "PaymentProcessingException",
         "inventory": "ReservationException"}
MIDDLE = {"checkout": ["OrderRepositoryException", "PricingServiceException"],
          "payments": ["GatewayClientException", "LedgerWriteException"],
          "inventory": ["StockStoreException", "WarehouseSyncException"]}
ROOTS = ["com.zaxxer.hikari.pool.HikariPool$PoolTimeoutException", "java.net.SocketTimeoutException",
         "java.net.ConnectException", "java.sql.SQLTransientConnectionException",
         "javax.net.ssl.SSLHandshakeException", "com.fasterxml.jackson.core.JsonParseException",
         "java.lang.NullPointerException", "java.lang.IllegalStateException",
         "jakarta.persistence.OptimisticLockException",
         "org.springframework.dao.DeadlockLoserDataAccessException"]
PKG = {"checkout": "com.acme.checkout", "payments": "com.acme.payments", "inventory": "com.acme.inventory"}


@dataclasses.dataclass(frozen=True)
class Incident:
    service: str
    start: str  # HH:MM:SS
    end: str
    error_rate: float
    bad_version: str | None  # deployed just before start, rolled back near end
    good_version: str | None
    root: str  # dominant root cause during the incident


INCIDENTS = [
    Incident("checkout", "12:43:10", "12:58:40", 0.22, "3.8.2", "3.8.1", "java.lang.NullPointerException"),
    Incident("search", "13:47:20", "13:56:30", 0.15, "7.1.0", "7.0.3", ""),
    Incident("payments", "14:24:05", "14:40:20", 0.25, "5.2.1", "5.2.0", "javax.net.ssl.SSLHandshakeException"),
    Incident("inventory", "15:05:00", "15:21:00", 0.20, None, None,
             "com.zaxxer.hikari.pool.HikariPool$PoolTimeoutException"),
]
# (service, HH:MM:SS, version, kind) kind: deploy | rollback | hotfix
DEPLOYS = [
    ("checkout", "12:12:30", "3.8.1", "deploy"), ("checkout", "12:41:35", "3.8.2", "deploy"),
    ("checkout", "12:57:50", "3.8.1", "rollback"), ("checkout", "15:30:15", "3.8.3", "deploy"),
    ("search", "12:20:05", "7.0.3", "deploy"), ("search", "13:31:40", "7.0.4", "deploy"),
    ("search", "13:45:55", "7.1.0", "deploy"), ("search", "13:55:45", "7.1.1", "hotfix"),
    ("payments", "13:30:20", "5.2.0", "deploy"), ("payments", "14:22:10", "5.2.1", "deploy"),
    ("payments", "14:39:30", "5.2.0", "rollback"),
    ("inventory", "13:05:00", "2.4.7", "deploy"), ("inventory", "15:35:10", "2.4.8", "deploy"),
    ("auth", "13:50:30", "1.19.0", "deploy"), ("auth", "15:45:00", "1.19.1", "deploy"),
    ("api-gateway", "12:30:00", "0.44.2", "deploy"),
]


def at(hms: str) -> float:
    h, m, s = (int(x) for x in hms.split(":"))
    return (h - 12) * 3600 + m * 60 + s


def iso(t: float) -> str:
    return (START + dt.timedelta(seconds=t)).strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(t * 1000) % 1000:03d}Z"


@dataclasses.dataclass
class Corpus:
    entries: dict[str, list[tuple[float, str]]]
    planted: list[dict]


class _Gen:
    def __init__(self, seed: int) -> None:
        self.rng = np.random.default_rng(seed)
        self.entries: dict[str, list[tuple[float, str]]] = {s: [] for s in SERVICES}
        self.planted: list[dict] = []
        self.used_ids: set[str] = set()

    def rid(self) -> str:
        while True:
            r = "".join("0123456789abcdef"[i] for i in self.rng.integers(0, 16, 12))
            if r not in self.used_ids:
                self.used_ids.add(r)
                return r

    def host(self, svc: str) -> str:
        return f"{svc}-{['7c9f', 'b21d', '5e04'][self.rng.integers(3)]}-{self.rng.integers(1, 4)}"

    def line(self, svc: str, t: float, level: str, rid: str, msg: str, host: str | None = None) -> None:
        self.entries[svc].append((t, f"{iso(t)} {level:<5} [{svc}] [{host or self.host(svc)}] [req={rid}] {msg}"))

    def incident(self, svc: str, t: float) -> Incident | None:
        for inc in INCIDENTS:
            if inc.service == svc and at(inc.start) <= t < at(inc.end):
                return inc
        return None

    def trace(self, svc: str, root: str, middle: str) -> str:
        pkg = PKG[svc]
        frames = lambda cls, n: "".join(  # noqa: E731
            f"\n\tat {pkg}.{cls}.{m}({cls}.java:{int(self.rng.integers(30, 400))})"
            for m in ["handle", "process", "execute", "invoke", "apply", "run"][:n])
        mid_cls = middle.removesuffix("Exception")
        root_simple = root.rsplit(".", 1)[-1]
        lib = root.rsplit(".", 1)[0]
        return (f"\n{pkg}.{OUTER[svc]}: request processing failed{frames(OUTER[svc].removesuffix('Exception'), 4)}"
                f"\n\tat org.springframework.web.servlet.FrameworkServlet.service(FrameworkServlet.java:897)"
                f"\nCaused by: {pkg}.store.{middle}: downstream call failed{frames(mid_cls, 3)}"
                f"\nCaused by: {root}: {self.root_message(root_simple)}"
                f"\n\tat {lib}.Internal.call(Internal.java:{int(self.rng.integers(50, 900))})"
                f"\n\t... {int(self.rng.integers(8, 40))} more")

    def root_message(self, simple: str) -> str:
        return {"HikariPool$PoolTimeoutException": "Connection is not available, request timed out after 30000ms",
                "SocketTimeoutException": "Read timed out", "ConnectException": "Connection refused",
                "SQLTransientConnectionException": "connection closed by peer",
                "SSLHandshakeException": "PKIX path building failed",
                "JsonParseException": "Unexpected character ('<' (code 60))",
                "NullPointerException": "Cannot invoke \"Price.amount()\" because \"line.price\" is null",
                "IllegalStateException": "order already finalized",
                "OptimisticLockException": "Row was updated or deleted by another transaction",
                "DeadlockLoserDataAccessException": "Deadlock found when trying to get lock"}[simple]

    def error_code(self, svc: str) -> str:
        prefix = {"checkout": "CHK", "payments": "PAY", "inventory": "INV", "auth": "AUT", "search": "SRC"}[svc]
        return f"{prefix}-{int(self.rng.integers(1000, 9999))}"

    def service_request(self, svc: str, t: float) -> None:
        rng, rid, host = self.rng, self.rid(), self.host(svc)
        inc = self.incident(svc, t)
        p_err = inc.error_rate if inc else 0.012
        amount = round(float(rng.uniform(5, 900)), 2)
        sku = f"SKU-{int(rng.integers(10000, 99999))}"
        if svc == "checkout":
            self.line(svc, t, "INFO", rid, f"cart validated items={int(rng.integers(1, 8))} total={amount}", host)
            t2 = t + float(rng.uniform(0.05, 0.6))
            if rng.random() < p_err:
                root = inc.root if inc and rng.random() < 0.8 else ROOTS[rng.integers(len(ROOTS))]
                self.line(svc, t2, "ERROR", rid, f"order submission failed code={self.error_code(svc)}"
                          + self.trace(svc, root, MIDDLE[svc][rng.integers(2)]), host)
            else:
                self.line(svc, t2, "INFO", rid, f"order created order_id=ORD-{int(rng.integers(10**6, 10**7))} "
                          f"payment=authorized", host)
        elif svc == "payments":
            psp = ["stripe", "adyen", "braintree"][rng.integers(3)]
            self.line(svc, t, "INFO", rid, f"authorize request amount={amount} currency=USD psp={psp}", host)
            t2 = t + float(rng.uniform(0.1, 1.5))
            if rng.random() < 0.05:
                self.line(svc, t2, "WARN", rid, f"provider latency high psp={psp} latency={int(rng.integers(900, 4000))}ms "
                          "retrying attempt=2", host)
                t2 += float(rng.uniform(0.2, 1.0))
            if rng.random() < p_err:
                root = inc.root if inc and rng.random() < 0.8 else ROOTS[rng.integers(len(ROOTS))]
                body = f"authorization failed code={self.error_code(svc)} psp={psp}"
                if rng.random() < 0.6:
                    body += self.trace(svc, root, MIDDLE[svc][rng.integers(2)])
                self.line(svc, t2, "ERROR", rid, body, host)
            else:
                self.line(svc, t2, "INFO", rid, f"provider response psp={psp} status=approved "
                          f"latency={int(rng.integers(80, 700))}ms", host)
        elif svc == "inventory":
            self.line(svc, t, "INFO", rid, f"reserve sku={sku} qty={int(rng.integers(1, 5))}", host)
            t2 = t + float(rng.uniform(0.02, 0.4))
            if rng.random() < p_err:
                root = inc.root if inc and rng.random() < 0.85 else ROOTS[rng.integers(len(ROOTS))]
                self.line(svc, t2, "ERROR", rid, f"reservation failed code={self.error_code(svc)} sku={sku}"
                          + self.trace(svc, root, MIDDLE[svc][rng.integers(2)]), host)
            elif rng.random() < 0.08:
                self.line(svc, t2, "WARN", rid, f"stock low sku={sku} remaining={int(rng.integers(0, 4))}", host)
            elif rng.random() < 0.5:
                self.line(svc, t2, "DEBUG", rid, f"stock level sku={sku} remaining={int(rng.integers(5, 900))}", host)
        elif svc == "auth":
            user = f"u-{int(rng.integers(100000, 999999))}"
            r = rng.random()
            if r < 0.04:
                self.line(svc, t, "WARN", rid, f"invalid credentials user={user} attempt={int(rng.integers(1, 6))}", host)
            elif r < 0.04 + p_err:
                self.line(svc, t, "ERROR", rid, f"token signing failed code={self.error_code(svc)} kid=k{int(rng.integers(1, 9))}",
                          host)
            else:
                self.line(svc, t, "INFO", rid, f"token issued user={user} ttl=3600s scope=shop", host)
        else:  # search
            took = int(rng.gamma(2.0, 40.0))
            if inc:
                took = int(took * rng.uniform(6, 25))
            words = ["usb-c cable", "running shoes", "coffee grinder", "desk lamp", "4k monitor", "yoga mat",
                     "backpack", "headphones", "air fryer", "phone case", "garden hose", "water bottle"]
            q = words[rng.integers(len(words))]
            level = "WARN" if took > 1000 else "INFO"
            if rng.random() < p_err:
                self.line(svc, t, "ERROR", rid, f"query failed code={self.error_code(svc)} q=\"{q}\" "
                          f"shard={int(rng.integers(0, 12))} reason=timeout", host)
            else:
                self.line(svc, t, level, rid, f"query q=\"{q}\" hits={int(rng.integers(0, 4000))} took={took}ms", host)

    def gateway_request(self, t: float) -> None:
        rng = self.rng
        path = list(PATHS)[rng.integers(len(PATHS))]
        inc = self.incident(PATHS[path], t)
        p5 = (inc.error_rate * 0.8) if inc else 0.004
        r = rng.random()
        if r < p5:
            status = int([500, 502, 503, 504][rng.integers(4)])
        elif r < p5 + 0.03:
            status = int([400, 401, 404, 409, 429][rng.integers(5)])
        else:
            status = int([200, 200, 200, 201, 204][rng.integers(5)])
        method = "GET" if path in ("/api/v1/search", "/api/v1/products", "/api/v1/stock", "/api/v1/cart") else "POST"
        level = "ERROR" if status >= 500 else "WARN" if status >= 400 else "INFO"
        dur = int(rng.gamma(2.0, 30.0)) + (int(rng.integers(500, 9000)) if status >= 500 else 0)
        ip = f"10.{int(rng.integers(0, 255))}.{int(rng.integers(0, 255))}.{int(rng.integers(1, 255))}"
        self.line("api-gateway", t, level, self.rid(), f"{method} {path} status={status} dur={dur}ms "
                  f"bytes={int(rng.integers(120, 48000))} client={ip}")

    def deploys(self) -> None:
        for svc, hms, version, kind in DEPLOYS:
            t = at(hms)
            build = int(self.rng.integers(8000, 9999))
            verb = {"deploy": "rolling out", "rollback": "ROLLBACK: rolling back to", "hotfix": "hotfix: rolling out"}[kind]
            self.line(svc, t, "INFO", "-", f"deploy: {verb} version {version} (build {build}, triggered by "
                      f"{'oncall' if kind == 'rollback' else 'ci-bot'})", f"{svc}-deployer")
            self.line(svc, t + float(self.rng.uniform(40, 90)), "INFO", "-",
                      f"deploy: version {version} is live on 3/3 pods", f"{svc}-deployer")

    def plant_first_error(self, svc: str, t: float) -> None:
        """A request whose first ERROR code differs from its last one, with a WARN before."""
        rid, host = self.rid(), self.host(svc)
        first, second = self.error_code(svc), self.error_code(svc)
        psp = ["stripe", "adyen", "braintree"][self.rng.integers(3)]
        steps = {"payments": [("INFO", f"authorize request amount={round(float(self.rng.uniform(50, 900)), 2)} "
                                       f"currency=USD psp={psp}"),
                              ("WARN", f"provider latency high psp={psp} latency=3120ms retrying attempt=2"),
                              ("ERROR", f"authorization failed code={first} psp={psp}"),
                              ("INFO", "retrying with fallback psp=braintree"),
                              ("ERROR", f"fallback authorization failed code={second} psp=braintree")],
                 "checkout": [("INFO", f"cart validated items=3 total={round(float(self.rng.uniform(50, 900)), 2)}"),
                              ("WARN", "inventory reservation slow 2210ms"),
                              ("ERROR", f"order submission failed code={first}"),
                              ("INFO", "retrying order submission attempt=2"),
                              ("ERROR", f"order submission failed code={second}")],
                 "inventory": [("INFO", "reserve sku=SKU-55120 qty=2"),
                               ("WARN", "stock store slow response 1840ms"),
                               ("ERROR", f"reservation failed code={first} sku=SKU-55120"),
                               ("INFO", "retrying reservation on replica"),
                               ("ERROR", f"reservation failed code={second} sku=SKU-55120")]}[svc]
        for i, (level, msg) in enumerate(steps):
            self.line(svc, t + i * float(self.rng.uniform(4, 25)), level, rid, msg, host)
        self.planted.append({"kind": "first_error", "service": svc, "t": t, "rid": rid, "first": first,
                             "later": second})

    def plant_root_cause(self, svc: str, t: float, root: str) -> None:
        rid, host = self.rid(), self.host(svc)
        middle = MIDDLE[svc][self.rng.integers(2)]
        self.line(svc, t, "INFO", rid, "request received", host)
        self.line(svc, t + float(self.rng.uniform(1, 6)), "ERROR", rid,
                  f"unhandled exception code={self.error_code(svc)}" + self.trace(svc, root, middle), host)
        self.planted.append({"kind": "root_cause", "service": svc, "t": t, "rid": rid,
                             "root": root.rsplit(".", 1)[-1].split("$")[-1],
                             "others": [OUTER[svc], middle]})

    def build(self) -> Corpus:
        span = HOURS * 3600
        for svc in SERVICES:
            n = int(self.rng.poisson(RATE[svc] * span))
            for t in np.sort(self.rng.uniform(0, span, n)):
                if svc == "api-gateway":
                    self.gateway_request(float(t))
                else:
                    self.service_request(svc, float(t))
        self.deploys()
        for svc in ["payments", "checkout", "inventory", "payments", "checkout", "inventory"]:
            self.plant_first_error(svc, float(self.rng.uniform(600, span - 900)))
        roots = list(self.rng.permutation([r for r in ROOTS if "PoolTimeout" not in r]))
        for i, svc in enumerate(["inventory", "payments", "checkout", "inventory", "payments", "checkout"]):
            self.plant_root_cause(svc, float(self.rng.uniform(600, span - 900)), roots[i])
        for svc in SERVICES:
            self.entries[svc].sort(key=lambda e: e[0])
        return Corpus(self.entries, self.planted)


def build(seed: int = SEED) -> Corpus:
    return _Gen(seed).build()


def main() -> None:
    corpus = build()
    OUT.mkdir(parents=True, exist_ok=True)
    for svc, entries in corpus.entries.items():
        (OUT / f"{svc}.log").write_text("\n".join(text for _, text in entries) + "\n")
    (OUT.parent / "planted.json").write_text(json.dumps(corpus.planted, indent=1))
    sizes = {s: (OUT / f"{s}.log").stat().st_size for s in SERVICES}
    print({s: f"{v / 1e6:.1f} MB" for s, v in sizes.items()})


if __name__ == "__main__":
    main()
