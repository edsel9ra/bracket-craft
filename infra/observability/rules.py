import argparse
import json
from pathlib import Path

PROFILE = {
    "heartbeat_age": 90, "heartbeat_for": 30, "queue_age": 120, "queue_for": 120,
    "terminal_count": 1, "terminal_window": 300, "terminal_for": 30,
    "dependency_window": 60, "dependency_for": 60,
    "pool_count": 3, "pool_window": 120, "pool_for": 60,
    "http_error_ratio": 0.05, "http_p95": 0.5, "http_count": 20, "http_window": 120, "http_for": 120,
    "relay_count": 3, "relay_window": 120, "relay_for": 60, "signal_age": 60, "signal_for": 60,
}
SERVICES = ("api", "worker", "sampler", "readiness")
DELIVERY = 'notification_email|webhook|account_email'
TRAFFIC = 'service="api",route!~"/health|/ready|/health/ready"'
PREFIX = "bracket_craft_"


def generate(profile, env, targets):
    if profile.keys() != PROFILE.keys() or any(
        not (type(value) is int and value > 0) if key not in {"http_error_ratio", "http_p95"}
        else not (type(value) in (float, int) and 0 < value < float("inf"))
        for key, value in profile.items()
    ):
        raise ValueError("Perfil incompleto o umbral inválido")
    if targets.keys() != set(SERVICES) or any(not names or len(set(names)) != len(names) for names in targets.values()):
        raise ValueError("Inventario incompleto o duplicado")
    p = profile
    rules = []
    target_meta = {"env": env}

    def alert(condition, component, bad, good, duration, extra=None):
        labels = target_meta | {"condition": condition, "component": component} | (extra or {})
        for phase, expr in (("problem", bad), ("recovery", good)):
            rules.append({
                "alert": "BracketCraftIncident" if phase == "problem" else "BracketCraftRecovery",
                "expr": expr, "for": f"{duration}s", "labels": labels | {"phase": phase},
                "annotations": {"runbook": "docs/despliegue-observabilidad.md#respuesta-a-alertas"},
            })

    def selector(service, instance=None):
        scope = f'env={json.dumps(env)},service="{service}"'
        return scope if instance is None else scope + f',instance={json.dumps(instance)}'

    def fresh(service):
        return "(" + " and ".join(
            f'max by(env) (up{{{selector(service, instance)}}} == 1)' for instance in targets[service]
        ) + ")"

    def paired(condition, service, score, threshold, present, duration, labels="env", operator=">"):
        complement = "<" if operator == ">=" else "<="
        guarded = f'and on({labels}) ({present})'
        alert(condition, service, f'({score}) {operator} {threshold} {guarded}',
              f'({score}) {complement} {threshold} {guarded}', duration)

    for service, instances in targets.items():
        for instance in instances:
            scope = selector(service, instance)
            up = f'up{{{scope}}}'
            valid = f'({up} == 1)'
            if service == "worker":
                heartbeat = f'{PREFIX}worker_heartbeat_timestamp_seconds{{{scope}}}'
                valid = f'({valid} and (time() - {heartbeat} >= 0))'
                paired("stale_heartbeat", service, f'time() - {heartbeat}', p["heartbeat_age"], valid,
                       p["heartbeat_for"], "env,instance")
            elif service == "sampler":
                timestamp = f'{PREFIX}queue_sample_timestamp_seconds{{{scope}}}'
                valid = f'({valid} and (time() - {timestamp} >= 0) and (time() - {timestamp} <= {p["signal_age"]}))'
            elif service == "readiness":
                valid = f'({valid} and probe_success{{{scope}}})'
            alert("missing_signal", service, f'absent({valid})', valid, p["signal_for"], {"instance": instance})

    sampler = selector("sampler")
    count = f'max by(env,work_class) ({PREFIX}queue_jobs{{{sampler},state="eligible"}})'
    age = f'max by(env,work_class) ({PREFIX}queue_oldest_eligible_age_seconds{{{sampler}}})'
    timestamp = f'{PREFIX}queue_sample_timestamp_seconds{{{sampler}}}'
    valid = (f'({fresh("sampler")} and on(env) (time() - {timestamp} >= 0 '
             f'and time() - {timestamp} <= {p["signal_age"]}))')
    alert("queue_backlog", "sampler",
          f'({count} > 0 and {age} > {p["queue_age"]}) and on(env) {valid}',
          f'(({count} == 0 and {age} >= 0) or ({age} <= {p["queue_age"]} and {count} > 0)) and on(env) {valid}',
          p["queue_for"])

    def increase(metric, filters, window, by="env"):
        return f'sum by({by}) (increase({PREFIX}{metric}{{{filters}}}[{window}s]))'

    worker = selector("worker")
    terminal = increase("worker_deliveries_total", f'{worker},work_class=~"{DELIVERY}",result="not_delivered_terminal"',
                        p["terminal_window"], "env,work_class")
    delivery_present = f'count by(env) ({PREFIX}worker_heartbeat_timestamp_seconds{{{worker}}}) == {len(targets["worker"])}'
    paired("terminal_delivery", "worker", terminal, p["terminal_count"],
           f'{fresh("worker")} and {delivery_present}', p["terminal_for"],
           operator=">=")

    api = selector("api")
    status = f'{api},dependency=~"postgresql|redis"'
    dep_total = increase("dependency_checks_total", status, p["dependency_window"], "env,dependency")
    dep_ok = increase("dependency_checks_total", f'{status},result="ok"', p["dependency_window"], "env,dependency")
    dep_bad = increase("dependency_checks_total", f'{status},result=~"error|pool_timeout"',
                       p["dependency_window"], "env,dependency")
    dep_present = f'(({dep_total} > 0) and on(env) {fresh("api")} and on(env) {fresh("readiness")})'
    alert("dependency_unavailable", "api", f'({dep_bad} > 0 unless {dep_ok} > 0) and {dep_present}',
          f'({dep_ok} > 0 unless {dep_bad} > 0) and {dep_present}', p["dependency_for"])

    pool = increase("postgres_pool_timeouts_total", api, p["pool_window"])
    paired("postgres_pool", "api", pool, p["pool_count"], fresh("api"), p["pool_for"], operator=">=")

    traffic = f'env={json.dumps(env)},{TRAFFIC}'
    requests = increase("http_requests_total", traffic, p["http_window"])
    errors = increase("http_requests_total", f'{traffic},result="5xx"', p["http_window"])
    ratio = f'(({errors} or (0 * {requests})) / {requests})'
    p95 = (f'histogram_quantile(0.95, sum by(env,le) (rate({PREFIX}http_request_duration_seconds_bucket'
           f'{{{traffic}}}[{p["http_window"]}s])))')
    traffic_valid = f'and on(env) ({requests} >= {p["http_count"]} and {fresh("api")})'
    alert("http_degraded", "api", f'({ratio} > {p["http_error_ratio"]} or {p95} > {p["http_p95"]}) {traffic_valid}',
          f'({ratio} <= {p["http_error_ratio"]} and {p95} <= {p["http_p95"]}) {traffic_valid}', p["http_for"])

    relay_window = p["relay_window"]
    cycles = increase("relay_cycles_total", f'{api},result="ok"', relay_window)
    errors = increase("relay_cycles_total", f'{api},result="read_error"', relay_window)
    resync = increase("relay_resync_total", f'{api},reason=~"STREAM_TRIMMED|REDIS_RESET|RELAY_START",result="emitted"',
                      relay_window)
    relay_bad = f'({errors} >= {p["relay_count"]} or {resync} >= {p["relay_count"]})'
    relay_good = f'(({cycles} > 0) unless {relay_bad})'
    alert("relay_degraded", "api", f'{relay_bad} and on(env) {fresh("api")}',
          f'{relay_good} and on(env) {fresh("api")}', p["relay_for"])
    return {"groups": [{"name": "bracket-craft", "rules": rules}]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    profile = (json.loads(args.profile.read_text()) if args.profile else
               {"thresholds": PROFILE, "env": "local", "targets": {key: [key + "-1"] for key in SERVICES}})
    args.output.write_text(json.dumps(generate(profile["thresholds"], profile["env"], profile["targets"]), indent=2) + "\n")


if __name__ == "__main__":
    main()
