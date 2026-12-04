import hmac
import json
import sqlite3
import ssl
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

SECRETS = Path("/run/local-observability")
CONDITIONS = {
    "api": {"dependency_unavailable", "postgres_pool", "http_degraded", "relay_degraded", "missing_signal"},
    "worker": {"stale_heartbeat", "terminal_delivery", "missing_signal"},
    "sampler": {"queue_backlog", "missing_signal"},
    "readiness": {"missing_signal"},
}
WORK_CLASSES = {"outbox_relay", "notification_email", "webhook", "account_email", "privacy_cleanup"}


def event(alert):
    labels = alert["labels"]
    component, condition, phase = (labels[name] for name in ("component", "condition", "phase"))
    work_class, dependency, instance = (labels.get(name, "") for name in ("work_class", "dependency", "instance"))
    if (alert["status"] != "firing" or labels["env"] != "local"
            or condition not in CONDITIONS.get(component, ()) or phase not in {"problem", "recovery"}
            or work_class not in WORK_CLASSES | {""} or dependency not in {"", "postgresql", "redis"}
            or instance not in {"", f"{component}-1"}):
        return None
    started = datetime.fromisoformat(alert["startsAt"]).timestamp()
    return started, phase, (component, condition, work_class, dependency, instance)


def receive(db, alerts):
    events = sorted(item for alert in alerts if (item := event(alert)) is not None)
    with db:
        for started, phase, key in events:
            incident = json.dumps(key, separators=(",", ":"))
            prior = db.execute("SELECT state, changed_at FROM incidents WHERE key=?", (incident,)).fetchone()
            if prior is not None and started <= prior[1]:
                continue
            if phase == "problem" and (prior is None or prior[0] == "closed"):
                db.execute(
                    "INSERT INTO incidents VALUES (?, 'open', ?, 1, 0) ON CONFLICT(key) DO UPDATE "
                    "SET state='open', changed_at=excluded.changed_at, opens=opens+1", (incident, started),
                )
            elif phase == "problem":
                db.execute("UPDATE incidents SET changed_at=? WHERE key=?", (started, incident))
            elif phase == "recovery" and prior is not None and prior[0] == "open":
                db.execute("UPDATE incidents SET state='closed', changed_at=?, closes=closes+1 WHERE key=?",
                           (started, incident))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def respond(self, status, payload=None):
        data = b"" if payload is None else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        headers = self.headers.get_all("Authorization", [])
        return (self.path == "/incidents" and len(headers) == 1
                and hmac.compare_digest(headers[0].encode(), self.server.bearer))

    def do_GET(self):
        if not self.authorized():
            self.respond(404)
            return
        rows = self.server.db.execute("SELECT key, state, opens, closes FROM incidents ORDER BY key")
        self.respond(200, [{"key": json.loads(key), "state": state, "opens": opens, "closes": closes}
                           for key, state, opens, closes in rows])

    def do_POST(self):
        if not self.authorized():
            self.respond(404)
            return
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 65536:
                raise ValueError("Unexpected message size")
            payload = json.loads(self.rfile.read(length))
            receive(self.server.db, payload["alerts"])
        except (ValueError, KeyError, TypeError, OverflowError):
            self.respond(400)
        else:
            self.respond(200)


def main():
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(SECRETS / "receiver.crt", SECRETS / "receiver.key")
    with HTTPServer(("receiver", 9443), Handler) as server, sqlite3.connect("/state/incidents.sqlite") as db:
        db.execute("CREATE TABLE IF NOT EXISTS incidents "
                   "(key TEXT PRIMARY KEY, state TEXT, changed_at REAL, opens INTEGER, closes INTEGER)")
        server.db = db
        server.bearer = b"Bearer " + (SECRETS / "receiver-token").read_bytes().strip()
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
