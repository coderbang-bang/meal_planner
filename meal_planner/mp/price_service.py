"""Price service (PRD 7.3, ADR-3): independent HTTP service with a *batch* endpoint.

POST /v1/prices   {"items": [{"ingredient_id", "need_qty", "unit"}]}
GET  /health

Uses FastAPI when installed (Colab), otherwise a stdlib ThreadingHTTPServer with identical behaviour.
Fault injection (PRICE_FAULT_RATE) is for the demo of timeout / degradation paths and can be disabled.
"""
from __future__ import annotations

import json
import math
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .data_store import DataStore
from .errors import AgentError
from .units import convert


def compute_quote(store: DataStore, item: dict, drop_ids: frozenset[str] = frozenset()) -> dict:
    iid, need, unit = item["ingredient_id"], float(item["need_qty"]), item["unit"]
    base = {"ingredient_id": iid, "need_qty": need, "unit": unit}
    p = store.prices.get(iid)
    if p is None or iid in drop_ids:
        return {**base, "status": "NOT_FOUND"}
    try:
        need_in_pack = convert(need, unit, p["pack_unit"], store.density(iid))
    except AgentError as exc:
        return {**base, "status": exc.code}
    packs = max(1, math.ceil(need_in_pack / p["pack_qty"] - 1e-9)) if need > 0 else 0
    return {**base, "status": "ok", "price": p["price"], "pack_qty": p["pack_qty"], "pack_unit": p["pack_unit"],
            "packs": packs,
            "pack_cost": round(packs * p["price"], 2),                       # basis for the budget decision (D1)
            "consumption_cost": round(need_in_pack / p["pack_qty"] * p["price"], 2),  # display only
            "updated_at": p["updated_at"], "source": p.get("store", "service"), "estimated": False}


def compute_quotes(store: DataStore, items: list[dict], drop_ids=()) -> list[dict]:
    drop = frozenset(drop_ids)
    return [compute_quote(store, it, drop) for it in items]


class PriceServer:
    """Handle to a running price service (in a background thread)."""

    def __init__(self, store: DataStore, host="127.0.0.1", port=0, fault_rate=0.0, fault_delay=4.0,
                 drop_ids=(), seed=7):
        self.store, self.fault_rate, self.fault_delay = store, fault_rate, fault_delay
        self.drop_ids = tuple(drop_ids)
        self.rng = random.Random(seed)
        self.requests = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):          # keep notebooks quiet
                pass

            def _send(self, code: int, payload: dict):
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/health":
                    self._send(200, {"ok": True, "prices_updated_at": store.prices_updated_at})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self):
                if self.path != "/v1/prices":
                    return self._send(404, {"error": "not found"})
                outer.requests += 1
                n = int(self.headers.get("Content-Length", 0))
                try:
                    items = json.loads(self.rfile.read(n) or b"{}").get("items", [])
                except json.JSONDecodeError:
                    return self._send(400, {"error": "bad json"})
                if outer.fault_rate and outer.rng.random() < outer.fault_rate:
                    if outer.rng.random() < 0.5:
                        time.sleep(outer.fault_delay)              # looks like a timeout to the client
                    else:
                        return self._send(503, {"error": "injected failure"})
                self._send(200, {"quotes": compute_quotes(store, items, outer.drop_ids)})

        self.httpd = ThreadingHTTPServer((host, port), Handler)
        self.url = f"http://{host}:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self) -> "PriceServer":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def create_fastapi_app(store: DataStore, fault_rate: float = 0.0):      # pragma: no cover - needs fastapi
    """Same contract as the stdlib server, for `uvicorn mp.price_service:app` style deployment."""
    from fastapi import FastAPI, HTTPException

    app = FastAPI(title="price-service")
    rng = random.Random(7)

    @app.get("/health")
    def health():
        return {"ok": True, "prices_updated_at": store.prices_updated_at}

    @app.post("/v1/prices")
    def prices(body: dict):
        if fault_rate and rng.random() < fault_rate:
            if rng.random() < 0.5:
                time.sleep(4)
            else:
                raise HTTPException(status_code=503, detail="injected failure")
        return {"quotes": compute_quotes(store, body.get("items", []))}

    return app
