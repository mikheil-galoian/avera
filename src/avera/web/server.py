"""Local web screen: browse evidence packs and check two JUnit files.

Standard library only, so the engine keeps its zero-dependency promise. The
server listens on 127.0.0.1 and has no login: it is a local tool, not a
deployment target (use ``avera_api`` for that). Every verdict comes from the
same comparator, classifier and gate as the CLI.
"""

from __future__ import annotations

import json
import secrets
from collections import OrderedDict
from http.client import HTTPException
from threading import Lock
import tempfile
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from avera.adapters import adapt_junit_xml
from avera.classify.risk_classifier import classify_risk
from avera.compare.baseline_comparator import compare_runs
from avera.gates import evaluate_gate, load_builtin_policy
from avera.ingestion.component_map import load_component_map
from avera.ingestion.requirements import load_requirements
from avera.ingestion.verification_results import load_verification_results
from avera.reports.json_report import assessment_to_dict
from avera.signals import load_signal_trace
from avera.validation import validate_workspace
from avera.web import explanation

HOST = "127.0.0.1"
MAX_BODY_BYTES = 20 * 1024 * 1024
_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
_STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


def find_projects(root: Path) -> dict[str, Path]:
    """Evidence packs directly inside ``root`` (or ``root`` itself), by name."""
    if validate_workspace(root).ok:
        return {root.resolve().name: root}
    return {
        path.name: path
        for path in sorted(root.iterdir())
        if path.is_dir() and validate_workspace(path).ok
    }


def _review(name: str, report: dict[str, Any], policy: str) -> dict[str, Any]:
    gate = evaluate_gate(report, policy=load_builtin_policy(policy))
    return {
        "name": name,
        "gate": gate.status,
        "gate_reasons": gate.reasons,
        "policy": gate.report_summary.get("policy_id"),
        "report": report,
    }


def review_project(name: str, project: Path, policy: str) -> dict[str, Any]:
    """Run the deterministic pipeline on one evidence pack."""
    assessment = classify_risk(
        comparison=compare_runs(
            baseline=load_verification_results(project / "baseline_results.json"),
            current=load_verification_results(project / "current_results.json"),
        ),
        requirements=load_requirements(project / "requirements.csv"),
        component_map=load_component_map(project / "component_map.json"),
    )
    review = _review(name, assessment_to_dict(assessment), policy)
    description = project / "change_description.txt"
    if description.exists():
        review["change_description"] = description.read_text(encoding="utf-8").strip()
    trace = project / "signal_trace.csv"
    review["signals"] = (
        [
            {"t": p.timestamp_ms, "test_id": p.test_id, "signal": p.signal,
             "value": p.value, "unit": p.unit}
            for p in load_signal_trace(trace)
        ]
        if trace.exists()
        else []
    )
    return review


def review_junit(baseline: str, current: str, policy: str) -> dict[str, Any]:
    """Compare two JUnit documents. Raises ValueError when either is unusable."""
    runs = []
    with tempfile.TemporaryDirectory(prefix="avera_ui_") as tmp:
        for stage, text in (("baseline", baseline), ("current", current)):
            path = Path(tmp) / f"{stage}.xml"
            path.write_text(text, encoding="utf-8")
            label = "before" if stage == "baseline" else "after"
            try:
                run = adapt_junit_xml(path, run_id=stage, stage=stage)
            except ValueError as exc:
                raise ValueError(f'The "{label}" file is not a readable JUnit report.') from exc
            if not run["tests"]:
                raise ValueError(f'The "{label}" file contains no tests.')
            runs.append(run)
    assessment = classify_risk(comparison=compare_runs(baseline=runs[0], current=runs[1]))
    review = _review("Your test files", assessment_to_dict(assessment), policy)
    review["signals"] = []
    return review


class _Handler(BaseHTTPRequestHandler):
    server: "ReviewServer"

    def do_GET(self) -> None:  # noqa: N802
        if not self._host_ok():
            return
        path = urlsplit(self.path).path
        if path in _STATIC:
            name, content_type = _STATIC[path]
            self._send(200, files("avera.web").joinpath("static", name).read_bytes(), content_type)
        elif path == "/api/projects":
            reviews = [self._project(name) for name in self.server.projects]
            self._json(200, [
                {"name": r["name"], "error": r["error"]} if "error" in r else
                {"name": r["name"], "gate": r["gate"], "verdict": r["report"]["verdict"]}
                for r in reviews
            ])
        elif path.startswith("/api/projects/"):
            name = unquote(path.removeprefix("/api/projects/"))
            # Only names found at start-up are served, so a path cannot escape the folder.
            if name not in self.server.projects:
                self._json(404, {"error": "No such check."})
                return
            review = self._project(name)
            if "error" in review:
                self._json(422, review)
            else:
                self._send_review(review)
        else:
            self._json(404, {"error": "Not found."})

    def do_POST(self) -> None:  # noqa: N802
        if not self._host_ok():
            return
        # JSON-only: another site cannot send this type without a CORS preflight.
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            self._json(415, {"error": "Send application/json."})
            return
        path = urlsplit(self.path).path
        if path not in {"/api/check", "/api/explain"}:
            self._json(404, {"error": "Not found."})
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if length < 0:
            self._json(411, {"error": "Content-Length is required."})
            return
        if length > MAX_BODY_BYTES:
            self.close_connection = True
            self._json(413, {"error": "The files are too large. The limit is 20 MB together."})
            return
        try:
            body = json.loads(self.rfile.read(length))
            if path == "/api/explain":
                self._explain(body)
                return
            baseline, current = body["baseline"], body["current"]
            if not isinstance(baseline, str) or not isinstance(current, str):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            self._json(400, {"error": "Send the before and after files as text."})
            return
        try:
            self._send_review(review_junit(baseline, current, self.server.policy))
        except ValueError as exc:
            self._json(422, {"error": str(exc)})

    def _send_review(self, review):
        # A short-lived handle binds Explain to this snapshot, including uploaded runs.
        key = secrets.token_urlsafe(24)
        options = explanation.choices(review)
        with self.server.cache_lock:
            cache = self.server.explanations
            cache[key] = options
            if len(cache) > 32:
                cache.popitem(last=False)
        self._json(200, {**review, "explanation_id": key})

    def _explain(self, body):
        key = body.get("id") if isinstance(body, dict) else None
        with self.server.cache_lock:
            options = self.server.explanations.get(key) if isinstance(key, str) else None
        if not options:
            self._json(404, {"error": "Reopen this check to request an explanation."})
            return
        try:
            text = explanation.explain(options)
        except BlockingIOError:
            self._json(409, {"error": "Bonsai is busy. Try again shortly."})
        except (OSError, HTTPException):
            self._json(503, {"error": "Local Bonsai is unavailable. The check is unchanged."})
        except (ValueError, KeyError, TypeError, IndexError, RecursionError):
            self._json(502, {"error": "Could not verify the explanation against this report."})
        else:
            self._json(200, {"text": text})

    def _project(self, name: str) -> dict[str, Any]:
        try:
            return review_project(name, self.server.projects[name], self.server.policy)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return {"name": name, "error": f"This evidence pack could not be read: {exc}"}

    def _host_ok(self) -> bool:
        """Refuse foreign Host headers so a website cannot reach us by DNS rebinding."""
        port = self.server.server_address[1]
        if self.headers.get("Host") in {f"{HOST}:{port}", f"localhost:{port}"}:
            return True
        self._json(403, {"error": "Open AVERA at its local address."})
        return False

    def _json(self, status: int, payload: Any) -> None:
        self._send(status, json.dumps(payload).encode(), "application/json; charset=utf-8")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", _CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        """Keep the terminal quiet."""


class ReviewServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, projects: dict[str, Path], policy: str, port: int = 0) -> None:
        load_builtin_policy(policy)
        self.projects = projects
        self.cache_lock = Lock()
        self.explanations = OrderedDict()
        self.policy = policy
        super().__init__((HOST, port), _Handler)


def run_ui(projects_dir: Path, port: int, policy: str, open_browser: bool = True) -> int:
    if not projects_dir.is_dir():
        print(f"Folder not found: {projects_dir}")
        return 2
    projects = find_projects(projects_dir)
    try:
        server = ReviewServer(projects, policy, port)
    except OSError as exc:
        print(f"Could not open port {port}: {exc.strerror}. Try another one with --port.")
        return 2
    url = f"http://{HOST}:{server.server_address[1]}"
    print(f"AVERA is open at {url} ({len(projects)} evidence packs). Press Ctrl+C to stop.", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
