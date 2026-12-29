"""Isolated loopback HTTP server for disposable Chrome UIA probes.

Provides an out-of-band /oracle endpoint with exact server-side state so the
evaluator never trusts browser UI labels or agent self-reports.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict

FORM_HTML = """<!doctype html>
<html><head><title>AdaEvolve Chrome Form Fixture</title></head>
<body>
  <h1>Form Entry Fixture</h1>
  <label for="supplier">Supplier Name</label>
  <input id="supplier" name="supplier" aria-label="Supplier Name" value="" />
  <br/>
  <label for="qref">Quote Reference</label>
  <input id="qref" name="qref" aria-label="Quote Reference" value="" />
  <br/>
  <button id="saveBtn" type="button" onclick="saveDraft()">Save Draft</button>
  <p id="status">WAITING</p>
  <script>
    function saveDraft() {
      const payload = {
        action: "save_draft",
        supplier: document.getElementById("supplier").value,
        qref: document.getElementById("qref").value
      };
      fetch("/api/event", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(payload)
      }).then(() => {
        document.getElementById("status").textContent = "DRAFT_SAVED";
      });
    }
  </script>
</body></html>"""

DYNAMIC_HTML = """<!doctype html>
<html><head><title>AdaEvolve Chrome Dynamic DOM Fixture</title></head>
<body>
  <h1>Dynamic DOM Fixture</h1>
  <p id="status">LOADING</p>
  <div id="slot"></div>
  <script>
    setTimeout(() => {
      const b = document.createElement("button");
      b.id = "confirmBtn";
      b.textContent = "Confirm Order";
      b.onclick = () => {
        fetch("/api/event", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({action: "dynamic_confirm"})
        }).then(() => {
          document.getElementById("status").textContent = "ORDER_CONFIRMED";
        });
      };
      document.getElementById("slot").appendChild(b);
      document.getElementById("status").textContent = "READY";
    }, 650);
  </script>
</body></html>"""

MULTISTEP_HTML = """<!doctype html>
<html><head><title>AdaEvolve Chrome Multistep Fixture</title></head>
<body>
  <h1>Multistep Workflow Fixture</h1>
  <p id="status">STEP_1</p>
  <div id="controls">
    <button id="startBtn" onclick="goStep2()">Start Review</button>
  </div>
  <script>
    function post(action) {
      return fetch("/api/event", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({action})
      });
    }
    function goStep2() {
      post("start").then(() => {
        document.getElementById("status").textContent = "STEP_2";
        document.getElementById("controls").innerHTML =
          '<button onclick="pickDecoy()">Select Q-2026-999</button> ' +
          '<button onclick="pickTarget()">Select Q-2026-041</button>';
      });
    }
    function pickDecoy() {
      post("select_decoy").then(() => {
        document.getElementById("status").textContent = "WRONG_QUOTE";
      });
    }
    function pickTarget() {
      post("select_target").then(() => {
        document.getElementById("status").textContent = "STEP_3";
        document.getElementById("controls").innerHTML =
          '<button onclick="completeReview()">Complete Review</button>';
      });
    }
    function completeReview() {
      post("complete").then(() => {
        document.getElementById("status").textContent = "REVIEW_COMPLETE";
      });
    }
  </script>
</body></html>"""


class FixtureState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.events: list[dict[str, Any]] = []
        self.form_data: dict[str, str] = {}

    def record(self, payload: Dict[str, Any]) -> None:
        with self.lock:
            self.events.append(payload)
            if payload.get("action") == "save_draft":
                self.form_data = {
                    "supplier": str(payload.get("supplier", "")),
                    "qref": str(payload.get("qref", "")),
                }

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "events": list(self.events),
                "form_data": dict(self.form_data),
                "actions": [e.get("action") for e in self.events],
            }


def start_fixture_server() -> tuple[HTTPServer, FixtureState, int]:
    state = FixtureState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/form":
                self._send(200, FORM_HTML.encode("utf-8"), "text/html; charset=utf-8")
            elif self.path == "/dynamic":
                self._send(200, DYNAMIC_HTML.encode("utf-8"), "text/html; charset=utf-8")
            elif self.path == "/multistep":
                self._send(200, MULTISTEP_HTML.encode("utf-8"), "text/html; charset=utf-8")
            elif self.path == "/oracle":
                self._send(200, json.dumps(state.snapshot()).encode("utf-8"), "application/json")
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self) -> None:
            if self.path == "/api/event":
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except json.JSONDecodeError:
                    payload = {"action": "invalid_json"}
                state.record(payload)
                self._send(200, b'{"ok":true}', "application/json")
            else:
                self._send(404, b"not found", "text/plain")

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, state, port
