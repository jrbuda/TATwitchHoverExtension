"""Append-only audit log (LCA integration contract, section 10): one JSON line per action,
one file per UTC day, kept for 90 days."""

from __future__ import annotations

import datetime
import json
import os
import re
import sys
import threading
import time

RETENTION_DAYS = 90
FILE_RE = re.compile(r"^audit-(\d{4}-\d{2}-\d{2})\.jsonl$")


class AuditLog:
    def __init__(self, directory: str, clock=time.time) -> None:
        self._directory = directory
        self._clock = clock
        self._lock = threading.Lock()
        self._pruned_on: datetime.date | None = None

    def write(self, *, claims: dict, via: str, channel: str, result: str,
              detail: str = "") -> None:
        now = datetime.datetime.fromtimestamp(self._clock(), datetime.timezone.utc)
        line = json.dumps({
            "ts": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "actor_id": str(claims.get("sub") or ""),
            "actor_name": str(claims.get("name") or ""),
            "via": via,
            "claim_id": str(claims.get("claim_id") or ""),
            "channel": channel,
            "action": "overlay.publish",
            "target": f"overlay:{channel}",
            "result": result,
            "detail": detail,
        }, ensure_ascii=False) + "\n"
        with self._lock:
            try:
                os.makedirs(self._directory, exist_ok=True)
                path = os.path.join(self._directory, f"audit-{now:%Y-%m-%d}.jsonl")
                with open(path, "a", encoding="utf-8") as fh:
                    fh.write(line)
                if self._pruned_on != now.date():
                    self._prune(now.date())
                    self._pruned_on = now.date()
            except OSError as exc:
                # A full disk must not take the overlay off the air.
                sys.stderr.write(f"  ! audit log could not be written: {type(exc).__name__}\n")

    def _prune(self, today: datetime.date) -> None:
        for name in os.listdir(self._directory):
            match = FILE_RE.match(name)
            if not match:
                continue
            try:
                day = datetime.date.fromisoformat(match[1])
            except ValueError:
                continue
            if (today - day).days > RETENTION_DAYS:
                os.remove(os.path.join(self._directory, name))
