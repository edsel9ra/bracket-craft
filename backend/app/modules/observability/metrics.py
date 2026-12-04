from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest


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

    def render(self) -> bytes:
        return generate_latest(self.registry)
