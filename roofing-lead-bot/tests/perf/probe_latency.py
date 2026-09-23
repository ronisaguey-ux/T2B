#!/usr/bin/env python3
"""Latency performance probe for T2B Engine.
Measures sequential and p50 latency for:
- /webhooks/twilio-sms ack
- /api/health
- / (portal landing)
Gate assertions:
- webhook ack p50 < 300ms
- portal p50 < 250ms
"""

import os
import sys
import time
import statistics
import threading
from typing import List, Dict

# Ensure roofing-lead-bot is in path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))


def _safe_json(resp):
    try:
        return resp.json()
    except Exception:
        return {}


def is_accepted_sample(status_code: int, body) -> bool:
    """Is this HTTP response a valid latency sample for the webhook ack?

    PERF-01: the old gate counted `status_code in (200, 403)` — so an UNSIGNED
    webhook that was refused (403) reported its ~6ms rejection latency as the
    "webhook ack", for a request the pipeline never actually entered. A sample
    is only valid for an ACCEPTED turn: HTTP 200 AND the webhook's own
    `status == "accepted"` acknowledgement. A 403 — or any 200 that is not an
    acceptance — is a refusal, not a sample.
    """
    if status_code != 200:
        return False
    if isinstance(body, dict):
        return body.get("status") == "accepted"
    return False


def run_probe(base_url: str = "http://127.0.0.1:5000", iterations: int = 15) -> Dict[str, List[float]]:
    import httpx

    results: Dict[str, List[float]] = {
        "webhook_ack": [],
        "webhook_rejected": [],
        "api_health": [],
        "portal": [],
    }

    client = httpx.Client(base_url=base_url, timeout=5.0)

    # Warm-up phase
    try:
        client.get("/api/health")
    except Exception:
        pass

    for i in range(iterations):
        # 1. API Health
        t0 = time.perf_counter()
        r1 = client.get("/api/health")
        t1 = time.perf_counter()
        if r1.status_code == 200:
            results["api_health"].append((t1 - t0) * 1000)

        # 2. Webhook Ack — only an ACCEPTED turn is a sample; a refusal is not.
        t0 = time.perf_counter()
        r2 = client.post(
            "/webhooks/twilio-sms",
            data={"From": f"+1954555{1000 + i}", "Body": f"Perf test ping {i}"}
        )
        t1 = time.perf_counter()
        if is_accepted_sample(r2.status_code, _safe_json(r2)):
            results["webhook_ack"].append((t1 - t0) * 1000)
        else:
            results["webhook_rejected"].append(r2.status_code)

        # 3. Portal
        t0 = time.perf_counter()
        r3 = client.get("/")
        t1 = time.perf_counter()
        if r3.status_code == 200:
            results["portal"].append((t1 - t0) * 1000)

        time.sleep(0.02)

    client.close()
    return results


def print_results(results: Dict[str, List[float]]):
    print("\n" + "=" * 65)
    print(f"{'Endpoint':<25} | {'Min (ms)':<10} | {'p50 (ms)':<10} | {'p95 (ms)':<10}")
    print("-" * 65)

    for name, latencies in results.items():
        if name == "webhook_rejected":
            continue
        if not latencies:
            print(f"{name:<25} | {'N/A':<10} | {'N/A':<10} | {'N/A':<10}")
            continue
        latencies.sort()
        p50 = statistics.median(latencies)
        idx95 = int(len(latencies) * 0.95)
        p95 = latencies[min(idx95, len(latencies) - 1)]
        min_lat = min(latencies)
        print(f"{name:<25} | {min_lat:<10.2f} | {p50:<10.2f} | {p95:<10.2f}")
    print("=" * 65 + "\n")


def main():
    import socket

    port = 5055
    # Check if server is already running on port
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    is_running = s.connect_ex(("127.0.0.1", port)) == 0
    s.close()

    server_thread = None
    if not is_running:
        from app import app
        from waitress import create_server
        server = create_server(app, host="127.0.0.1", port=port, threads=4)
        server_thread = threading.Thread(target=server.run, daemon=True)
        server_thread.start()
        time.sleep(0.5)

    base_url = f"http://127.0.0.1:{port}"
    print(f"Running latency probe against {base_url}...")
    results = run_probe(base_url=base_url, iterations=20)
    print_results(results)

    # Gate assertions
    # PERF-01: a REFUSED webhook (403 / non-accepted) is not a latency sample. If
    # the probe could not get an accepted turn, it must fail rather than report a
    # fake ~6ms "ack" for a request the pipeline never entered.
    if results["webhook_rejected"]:
        statuses = sorted(set(results["webhook_rejected"]))
        print(f"⚠️ {len(results['webhook_rejected'])} webhook request(s) were REFUSED (status {statuses}) — a refusal is not an accepted turn.")
        assert not results["webhook_rejected"], (
            "the latency probe measured refused webhook requests, not accepted turns; "
            "configure a valid signature or ALLOW_MOCK_WEBHOOKS=1 + a test context to get accepted samples"
        )

    if results["webhook_ack"]:
        ack_p50 = statistics.median(results["webhook_ack"])
        print(f"Webhook Ack p50: {ack_p50:.2f}ms (Gate: < 300ms)")
        assert ack_p50 < 300, f"Webhook ack p50 {ack_p50}ms exceeded 300ms gate"

    if results["portal"]:
        portal_p50 = statistics.median(results["portal"])
        print(f"Portal p50: {portal_p50:.2f}ms (Gate: < 250ms)")
        assert portal_p50 < 250, f"Portal p50 {portal_p50}ms exceeded 250ms gate"

    print("✅ All latency gates passed!")


if __name__ == "__main__":
    main()
