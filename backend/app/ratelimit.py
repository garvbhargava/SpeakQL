"""Rate limits (§10.8).

One module, and **every limit is a configuration value rather than a
literal** — so tightening one during a demo is an environment change, not a
deployment.

The paths that cost something real, with the §10.8 ceilings:

    ask      60 per person and 600 per organisation an hour: every question
             runs the local model and may escalate to Gemma
    upload   20 per organisation an hour: disk, and an index rebuild
    export   30 per person an hour: a second full read of the result
    correct  120 per person an hour, shared by POST /api/rows/correct and
             /api/rows/undo: each one is a write

Sign-in has two more (§7.3), keyed by address and by client IP rather than by
account, because the person asking for a code does not have an account yet:

    code per address   10 an hour -- bounds mail-bombing one stranger
    code per IP        30 an hour -- bounds mail-bombing many of them

Guessing a code is bounded separately, by the lockout in auth/otp.py.

A refused request still writes its `query_log` row. Rate limiting is an
outcome, not an absence of one.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Hashable
from dataclasses import dataclass, field
from enum import Enum


class Limited(Enum):
    ASK = "ask"
    ASK_ORG = "ask, across the organisation"
    UPLOAD = "upload"
    EXPORT = "export"
    CORRECT = "correct"
    CODE_PER_ADDRESS = "sign-in codes for this address"
    CODE_PER_IP = "sign-in codes from this network"
    # One code per address per cooldown (OTP_RESEND_COOLDOWN_SECONDS, §3.5).
    # Kept for every address asked about, with an account or without, so the
    # answer never tells a caller which addresses have one.
    CODE_RESEND = "a new code for this address"


@dataclass
class Decision:
    allowed: bool
    remaining: int
    retry_after_seconds: int = 0
    limit: int = 0
    window: str = ""

    @property
    def message(self) -> str:
        if self.allowed:
            return ""
        minutes = max(1, round(self.retry_after_seconds / 60))
        return (
            f"You have used all {self.limit} of this {self.window}. "
            f"Try again in about {minutes} minute{'s' if minutes != 1 else ''}."
        )


@dataclass
class _Bucket:
    hits: list[float] = field(default_factory=list)


class RateLimiter:
    """A sliding window, in process.

    In process is the right call for a single-container deployment and the
    wrong one for several — the note is here rather than in a comment further
    away because it is the first thing to change when this is scaled, and the
    fix is to move these buckets into Postgres or Redis without touching any
    call site.
    """

    def __init__(self, *, ask_per_hour: int = 60, ask_per_org_hour: int = 600,
                 upload_per_org_hour: int = 20, export_per_hour: int = 30,
                 correct_per_hour: int = 120, codes_per_address_hour: int = 10,
                 codes_per_ip_hour: int = 30,
                 resend_cooldown_seconds: int = 60) -> None:
        self._limits = {
            Limited.ASK: (ask_per_hour, 3600, "hour"),
            Limited.ASK_ORG: (ask_per_org_hour, 3600, "hour"),
            Limited.UPLOAD: (upload_per_org_hour, 3600, "hour"),
            Limited.EXPORT: (export_per_hour, 3600, "hour"),
            Limited.CORRECT: (correct_per_hour, 3600, "hour"),
            Limited.CODE_PER_ADDRESS: (codes_per_address_hour, 3600, "hour"),
            Limited.CODE_PER_IP: (codes_per_ip_hour, 3600, "hour"),
            Limited.CODE_RESEND: (1, resend_cooldown_seconds, "minute"),
        }
        self._buckets: dict[tuple[Hashable, Limited], _Bucket] = {}
        self._lock = threading.Lock()

    def check(self, person_id: Hashable, what: Limited) -> Decision:
        """Test and consume in one step, under a lock.

        Separating "check" from "consume" invites the race where two requests
        both see the last slot. `person_id` is whatever identifies the caller
        for this limit: a person, or for sign-in an address or an IP.
        """
        limit, window, label = self._limits[what]
        now = time.time()
        key = (person_id, what)

        with self._lock:
            bucket = self._buckets.setdefault(key, _Bucket())
            cutoff = now - window
            bucket.hits = [t for t in bucket.hits if t > cutoff]

            if len(bucket.hits) >= limit:
                oldest = min(bucket.hits)
                return Decision(
                    allowed=False,
                    remaining=0,
                    retry_after_seconds=int(oldest + window - now) + 1,
                    limit=limit,
                    window=label,
                )

            bucket.hits.append(now)
            return Decision(
                allowed=True,
                remaining=limit - len(bucket.hits),
                limit=limit,
                window=label,
            )

    def check_all(self, *checks: tuple[Hashable, Limited]) -> Decision:
        """Several limits at once -- ask is per person AND per organisation.

        All are tested under one lock and a slot is consumed in each only if
        every one allows it, so a request refused by the organisation's
        ceiling does not also use up one of the person's own.
        """
        now = time.time()
        with self._lock:
            refusals: list[Decision] = []
            for key, what in checks:
                limit, window, label = self._limits[what]
                bucket = self._buckets.setdefault((key, what), _Bucket())
                bucket.hits = [t for t in bucket.hits if t > now - window]
                if len(bucket.hits) >= limit:
                    refusals.append(Decision(
                        allowed=False, remaining=0,
                        retry_after_seconds=int(min(bucket.hits) + window - now) + 1,
                        limit=limit, window=label,
                    ))
            if refusals:
                # The longest wait: retrying before it would be refused again.
                return max(refusals, key=lambda d: d.retry_after_seconds)
            remaining = None
            for key, what in checks:
                limit, _, label = self._limits[what]
                bucket = self._buckets[(key, what)]
                bucket.hits.append(now)
                left = limit - len(bucket.hits)
                remaining = left if remaining is None else min(remaining, left)
            return Decision(allowed=True, remaining=remaining or 0)

    def peek(self, person_id: Hashable, what: Limited) -> int:
        """How many remain, without consuming one."""
        limit, window, _ = self._limits[what]
        now = time.time()
        with self._lock:
            bucket = self._buckets.get((person_id, what))
            if bucket is None:
                return limit
            live = [t for t in bucket.hits if t > now - window]
            return max(0, limit - len(live))

    def reset(self, person_id: Hashable | None = None) -> None:
        """Tests, and the demo reset button."""
        with self._lock:
            if person_id is None:
                self._buckets.clear()
            else:
                for key in [k for k in self._buckets if k[0] == person_id]:
                    del self._buckets[key]
