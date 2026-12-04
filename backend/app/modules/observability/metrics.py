from os import environ

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest, multiprocess

RESYNC_REASONS = frozenset({"JOIN", "STREAM_TRIMMED", "REDIS_RESET", "RELAY_START"})


class Metrics:
    def __init__(self, *, enabled: bool) -> None:
        self.enabled = enabled
        self.registry = CollectorRegistry()
        options = {"namespace": "bracket_craft", "registry": self.registry}
        http_labels = ("method", "route", "result")
        self.http_requests = Counter("http_requests", "HTTP requests handled.", http_labels, **options)
        self.http_duration = Histogram("http_request_duration_seconds", "HTTP request duration.", http_labels, **options)
        dependency_labels = ("dependency", "result")
        self.dependency_checks = Counter("dependency_checks", "Dependency checks.", dependency_labels, **options)
        self.dependency_duration = Histogram(
            "dependency_check_duration_seconds", "Dependency check duration.", dependency_labels, **options,
        )
        self.postgres_pool_timeouts = Counter("postgres_pool_timeouts", "PostgreSQL pool timeouts.", **options)
        self.socket_connections = Counter("socket_connections", "Socket.IO connection outcomes.", ("result",), **options)
        self.socket_active_connections = Gauge(
            "socket_active_connections", "Active Socket.IO connections.", multiprocess_mode="livesum", **options,
        )
        self.relay_cycles = Counter("relay_cycles", "Redis relay cycle outcomes.", ("result",), **options)
        self.relay_resync = Counter("relay_resync", "Server-side RESYNC emission outcomes.", ("reason", "result"), **options)

    def observe_http(self, method: str, route: str, result: str, duration: float) -> None:
        self.http_requests.labels(method, route, result).inc()
        self.http_duration.labels(method, route, result).observe(duration)

    def observe_dependency(self, dependency: str, result: str, duration: float) -> None:
        if self.enabled:
            self.dependency_checks.labels(dependency, result).inc()
            self.dependency_duration.labels(dependency, result).observe(duration)

    def observe_pool_timeout(self) -> None:
        if self.enabled:
            self.postgres_pool_timeouts.inc()

    def observe_socket(self, result: str, active: int) -> None:
        if self.enabled:
            self.socket_connections.labels(result).inc()
            self.socket_active_connections.set(active)

    def observe_relay_cycle(self, result: str) -> None:
        if self.enabled:
            self.relay_cycles.labels(result).inc()

    def observe_resync(self, reason: str, result: str) -> None:
        if self.enabled:
            self.relay_resync.labels(reason if reason in RESYNC_REASONS else "other", result).inc()

    def render(self) -> bytes:
        path = environ.get("PROMETHEUS_MULTIPROC_DIR")
        if not path:
            return generate_latest(self.registry)
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry, path=path)
        return generate_latest(registry)
