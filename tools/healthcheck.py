"""Health check for the relay and stats service, with Discord alerts.

Runs from a systemd timer. It only posts on a state change (or once every six
hours while down), so a quiet channel means healthy, not broken.

The webhook URL is read from a server-side file and never appears in this repo
or in logs.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

WEBHOOK_FILE = os.environ.get("TA_WEBHOOK_FILE", "/etc/the-archives/discord-webhook")
STATE_FILE = os.environ.get("TA_HEALTH_STATE", "/var/lib/the-archives/health.json")

SERVICES = ("the-archives-relay", "ta-stats", "apache2")
LOCAL_JSON = (
    "http://127.0.0.1:38040/api/health",
    "http://127.0.0.1:38041/stats/health",
)
PUBLIC_JSON = (
    "https://overlay.budaslounge.com/api/health",
    "https://overlay.budaslounge.com/stats/health",
)


def http(url: str, timeout: float = 8.0) -> tuple[int | None, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": "TA-health/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except Exception as exc:  # noqa: BLE001
        return None, str(exc).encode()


def check_service(name: str) -> str | None:
    result = subprocess.run(
        ["systemctl", "is-active", name],
        capture_output=True, text=True, timeout=5,
    )
    state = result.stdout.strip() or "unknown"
    return None if state == "active" else f"{name} is {state}"


def check_json(url: str) -> str | None:
    status, body = http(url)
    if status != 200:
        detail = body.decode("utf-8", "replace")[:100]
        return f"{url} -> {status if status is not None else detail}"
    try:
        data = json.loads(body)
    except ValueError:
        return f"{url} -> invalid JSON"
    if not data.get("ok"):
        return f"{url} -> {data}"
    return None


def collect() -> list[str]:
    failures = []
    for service in SERVICES:
        problem = check_service(service)
        if problem:
            failures.append(problem)
    for url in LOCAL_JSON + PUBLIC_JSON:
        problem = check_json(url)
        if problem:
            failures.append(problem)
    return failures


def load_state() -> dict:
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:  # noqa: BLE001
        return {}


def save_state(state: dict) -> None:
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh)
    os.replace(tmp, STATE_FILE)


def send(text: str) -> int:
    with open(WEBHOOK_FILE, encoding="utf-8") as fh:
        url = fh.read().strip()
    if not url:
        raise SystemExit("webhook file is empty")
    payload = json.dumps({
        "content": text[:1900],
        "username": "The Archives health",
        "allowed_mentions": {"parse": []},
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "TA-health/1.0"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true", help="send one test message")
    args = parser.parse_args()

    if args.test:
        code = send(":white_check_mark: The Archives health monitor is configured.")
        print(f"test webhook -> {code}")
        return

    failures = collect()
    now = time.time()
    state = load_state()
    previous = state.get("status")
    status = "down" if failures else "up"

    should_notify = (
        status != previous
        or (status == "down" and now - state.get("lastNotify", 0) > 6 * 3600)
    )

    if should_notify:
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        if failures:
            text = (
                f":red_circle: The Archives overlay health check failed ({stamp})\n"
                + "\n".join(f"- {item}" for item in failures)
            )
        else:
            text = (
                f":green_circle: The Archives overlay is healthy again ({stamp})"
                if previous == "down"
                else f":white_check_mark: The Archives health monitor is running ({stamp})"
            )
        try:
            code = send(text)
        except Exception as exc:  # noqa: BLE001
            print(f"! webhook failed: {type(exc).__name__}", file=sys.stderr)
            raise SystemExit(1)
        state["lastNotify"] = now
        print(f"notified ({code}): {status}")

    state.update({
        "status": status,
        "checked": now,
        "failures": failures,
    })
    save_state(state)
    print(f"{status}: {len(failures)} failure(s)")


if __name__ == "__main__":
    main()
