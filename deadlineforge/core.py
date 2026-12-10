"""DeadlineForge core: exact response-time analysis for QNX 8.0 thread sets.

QNX facts encoded here (QNX SDP 8.0 docs):
- Thread priorities run 0..255; 0 is the per-processor idle thread,
  254 the clock IST and 255 the IPI IST.
- Unprivileged threads are limited to priorities 1..63 by default;
  going above 63 needs the PROCMGR_AID_PRIORITY ability
  (procmgr_ability()) or a procnto -P range change.
- MsgSend() priority inheritance is on unless the server channel was
  created with _NTO_CHF_FIXED_PRIORITY, so a bounded blocking term B
  is the right model for IPC/mutex critical sections when inheritance
  is left enabled.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict

QNX_PRIO_MIN = 1
QNX_PRIO_MAX = 255
QNX_UNPRIVILEGED_MAX = 63
QNX_RESERVED = {0: "per-processor idle thread", 254: "clock IST", 255: "IPI IST"}


@dataclass
class Thread:
    name: str
    period_us: float
    wcet_us: float
    deadline_us: float | None = None
    priority: int | None = None
    blocking_us: float = 0.0
    jitter_us: float = 0.0
    core: int | None = None
    partition: str | None = None
    policy: str = "SCHED_FIFO"

    def __post_init__(self):
        if self.deadline_us is None:
            self.deadline_us = self.period_us
        if self.period_us <= 0 or self.wcet_us <= 0:
            raise ValueError(f"{self.name}: period and WCET must be positive")
        if self.wcet_us > self.deadline_us:
            raise ValueError(f"{self.name}: WCET exceeds deadline")

    @property
    def utilization(self) -> float:
        return self.wcet_us / self.period_us


@dataclass
class ThreadResult:
    name: str
    priority: int
    utilization: float
    response_us: float
    deadline_us: float
    slack_us: float
    schedulable: bool
    interference_us: float
    blocking_us: float
    warnings: list = field(default_factory=list)


def response_time(thread: Thread, higher: list[Thread], limit_us: float | None = None) -> float:
    """Exact RTA recurrence with release jitter and a blocking term.

    R = C + B + sum_{j in hp} ceil((R + J_j) / T_j) * C_j
    Iterated to a fixed point; returns inf if it diverges past the limit.
    """
    limit = limit_us if limit_us is not None else max(thread.deadline_us, thread.period_us) * 4
    r = thread.wcet_us + thread.blocking_us
    for _ in range(10000):
        interference = sum(
            math.ceil((r + h.jitter_us) / h.period_us) * h.wcet_us for h in higher
        )
        new_r = thread.wcet_us + thread.blocking_us + interference
        if new_r == r:
            return r
        r = new_r
        if r > limit:
            return math.inf
    return math.inf


def _qnx_priority_warnings(t: Thread) -> list[str]:
    w = []
    p = t.priority
    if p is None:
        return w
    if p in QNX_RESERVED:
        w.append(f"priority {p} is reserved on QNX 8.0 ({QNX_RESERVED[p]})")
    elif p > QNX_UNPRIVILEGED_MAX:
        w.append(
            f"priority {p} > {QNX_UNPRIVILEGED_MAX}: needs PROCMGR_AID_PRIORITY "
            "ability or a procnto -P range change"
        )
    if p < QNX_PRIO_MIN:
        w.append(f"priority {p} is below the usable QNX range (1..255)")
    return w


def analyze(threads: list[Thread]) -> dict:
    """Analyze a thread set that already has priorities assigned.

    Higher numeric priority wins on QNX. Threads pinned to different
    cores do not interfere with each other (partitioned scheduling);
    unpinned threads are treated as interfering with everything.
    """
    if any(t.priority is None for t in threads):
        raise ValueError("all threads need a priority; run assign_priorities() first")
    results = []
    for t in threads:
        higher = [
            h for h in threads
            if h.priority > t.priority
            and (h.core is None or t.core is None or h.core == t.core)
        ]
        r = response_time(t, higher)
        interference = 0.0 if math.isinf(r) else r - t.wcet_us - t.blocking_us
        warnings = _qnx_priority_warnings(t)
        if t.policy == "SCHED_FIFO" and t.blocking_us == 0 and t.utilization > 0.5:
            warnings.append(
                "SCHED_FIFO thread using >50% of its period with no blocking: "
                "lower priorities may starve; consider SCHED_SPORADIC budget"
            )
        results.append(ThreadResult(
            name=t.name, priority=t.priority, utilization=t.utilization,
            response_us=r, deadline_us=t.deadline_us,
            slack_us=t.deadline_us - r, schedulable=r <= t.deadline_us,
            interference_us=interference, blocking_us=t.blocking_us,
            warnings=warnings,
        ))
    results.sort(key=lambda x: -x.priority)
    total_u = sum(t.utilization for t in threads)
    n = len(threads)
    ll_bound = n * (2 ** (1.0 / n) - 1) if n else 1.0
    return {
        "threads": [asdict(r) for r in results],
        "total_utilization": total_u,
        "liu_layland_bound": ll_bound,
        "passes_liu_layland": total_u <= ll_bound,
        "schedulable": all(r.schedulable for r in results),
        "worst_slack_us": min((r.slack_us for r in results), default=0.0),
    }


def _schedulable_at(thread: Thread, higher: list[Thread]) -> bool:
    return response_time(thread, higher) <= thread.deadline_us


def assign_priorities(threads: list[Thread], base: int = 10, step: int = 5) -> list[Thread]:
    """Audsley's optimal priority assignment (OPA).

    Assigns the lowest priority first: a thread can sit at the current
    lowest level if it is schedulable assuming every unassigned thread
    has higher priority. If OPA fails, no fixed-priority ordering works
    (for this analysis), which is exactly the answer an engineer needs
    before flashing a board. Priorities are mapped onto QNX values
    base, base+step, ... so system threads keep headroom.
    """
    unassigned = list(threads)
    ordered_low_to_high: list[Thread] = []
    while unassigned:
        placed = None
        # Longest-deadline-first candidate order yields the intuitive
        # rate-monotonic-like ladder among the many optimal solutions.
        for cand in sorted(unassigned, key=lambda t: -t.deadline_us):
            others = [t for t in unassigned if t is not cand]
            # Already-placed threads are lower priority: no interference.
            higher = [
                h for h in others
                if h.core is None or cand.core is None or h.core == cand.core
            ]
            if _schedulable_at(cand, higher):
                placed = cand
                break
        if placed is None:
            raise ValueError(
                "no fixed-priority assignment is schedulable (Audsley OPA failed); "
                "reduce WCET, split cores, or add an APS partition"
            )
        ordered_low_to_high.append(placed)
        unassigned.remove(placed)
    for i, t in enumerate(ordered_low_to_high):
        t.priority = base + i * step
    return threads


def check_partitions(threads: list[Thread], partitions: dict) -> dict:
    """QNX APS (adaptive partitioning) budget check.

    partitions: {name: {"budget_pct": float, "critical_pct": float}}
    A partition whose threads need more utilization than its budget
    will be throttled by APS exactly when the system is busiest.
    """
    total_budget = sum(p["budget_pct"] for p in partitions.values())
    per = {}
    ok = total_budget <= 100.0 + 1e-9
    for name, cfg in partitions.items():
        need = sum(t.utilization for t in threads if t.partition == name) * 100.0
        fits = need <= cfg["budget_pct"] + 1e-9
        ok = ok and fits
        per[name] = {
            "budget_pct": cfg["budget_pct"],
            "critical_pct": cfg.get("critical_pct"),
            "needed_pct": need,
            "fits": fits,
            "headroom_pct": cfg["budget_pct"] - need,
        }
    return {"partitions": per, "total_budget_pct": total_budget, "ok": ok}


def sensitivity(threads: list[Thread], thread_name: str, factors=(1.0, 1.25, 1.5, 2.0)) -> list[dict]:
    """How much WCET growth can one thread absorb before a deadline breaks?"""
    out = []
    for f in factors:
        clone = [Thread(**{**asdict(t)}) for t in threads]
        for t in clone:
            if t.name == thread_name:
                t.wcet_us = min(t.wcet_us * f, t.deadline_us)
        try:
            res = analyze(clone)
            out.append({"factor": f, "schedulable": res["schedulable"],
                        "worst_slack_us": res["worst_slack_us"]})
        except ValueError as e:
            out.append({"factor": f, "schedulable": False, "error": str(e)})
    return out
