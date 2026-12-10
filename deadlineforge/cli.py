"""DeadlineForge CLI: analyze / assign / codegen / gate for QNX 8.0 specs."""
from __future__ import annotations

import argparse
import json
import math
import sys

from .core import Thread, analyze, assign_priorities, check_partitions, sensitivity
from .codegen import generate_c, generate_mkifs


def load_spec(path: str):
    with open(path) as f:
        spec = json.load(f)
    threads = [Thread(**t) for t in spec["threads"]]
    return spec, threads


def _fmt_us(v: float) -> str:
    if math.isinf(v):
        return "inf"
    return f"{v:,.0f}us" if abs(v) < 10000 else f"{v/1000:,.2f}ms"


def print_report(spec, threads, result) -> None:
    print(f"== DeadlineForge: {spec.get('name', 'unnamed')} (QNX 8.0) ==")
    print(f"{'thread':<24} {'prio':>4} {'util':>6} {'response':>10} {'deadline':>10} {'slack':>10}  verdict")
    for r in result["threads"]:
        verdict = "OK" if r["schedulable"] else "MISS"
        print(f"{r['name']:<24} {r['priority']:>4} {r['utilization']*100:>5.1f}% "
              f"{_fmt_us(r['response_us']):>10} {_fmt_us(r['deadline_us']):>10} "
              f"{_fmt_us(r['slack_us']):>10}  {verdict}")
        for w in r["warnings"]:
            print(f"    ! {w}")
    print(f"total utilization {result['total_utilization']*100:.1f}%  "
          f"Liu-Layland bound {result['liu_layland_bound']*100:.1f}% "
          f"({'pass' if result['passes_liu_layland'] else 'exceeded - exact RTA decides'})")
    print("SCHEDULABLE" if result["schedulable"] else "NOT SCHEDULABLE")
    if spec.get("partitions"):
        part = check_partitions(threads, spec["partitions"])
        for name, p in part["partitions"].items():
            print(f"APS {name}: needs {p['needed_pct']:.1f}% of {p['budget_pct']:.0f}% budget "
                  f"({'fits' if p['fits'] else 'OVER BUDGET - APS will throttle'})")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="deadlineforge",
                                 description="Prove QNX 8.0 thread deadlines on the host, before you flash.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("analyze", "assign", "codegen", "gate"):
        p = sub.add_parser(name)
        p.add_argument("spec")
        p.add_argument("--json", action="store_true")
        p.add_argument("--sensitivity", metavar="THREAD")
    args = ap.parse_args(argv)
    spec, threads = load_spec(args.spec)

    if args.cmd in ("assign", "codegen") or any(t.priority is None for t in threads):
        try:
            assign_priorities(threads)
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        if args.cmd == "assign":
            for t in sorted(threads, key=lambda x: -x.priority):
                print(f"{t.name:<24} priority {t.priority}")
            return 0

    if args.cmd == "codegen":
        print(generate_c(threads, spec.get("binary", "deadlineforge_app")))
        print(generate_mkifs(threads, spec.get("binary", "deadlineforge_app")))
        return 0

    result = analyze(threads)
    if args.json:
        clean = json.loads(json.dumps(result, default=lambda v: None if isinstance(v, float) and math.isinf(v) else v))
        print(json.dumps(clean, indent=2))
    else:
        print_report(spec, threads, result)
        if args.sensitivity:
            print(f"-- WCET sensitivity for {args.sensitivity} --")
            for row in sensitivity(threads, args.sensitivity):
                print(f"  x{row['factor']}: {'schedulable' if row['schedulable'] else 'BREAKS'}"
                      + (f" (worst slack {_fmt_us(row['worst_slack_us'])})" if "worst_slack_us" in row else ""))
    if args.cmd == "gate":
        return 0 if result["schedulable"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
