# DeadlineForge for QNX 8.0

**Prove your QNX thread deadlines on the host — before you flash a board.**

QNX Neutrino 8.0 gives you deterministic fixed-priority scheduling, but the
priority numbers in most projects are folklore: copied from the last project,
nudged when something missed. DeadlineForge replaces folklore with proof.

Give it a thread set (period, WCET, deadline, blocking, jitter, core,
APS partition) and it:

1. **Assigns QNX priorities optimally** with Audsley's optimal priority
   assignment — if it says no ladder works, *no* fixed-priority ordering
   works, and you learn that in CI instead of on hardware.
2. **Proves every deadline** with exact response-time analysis
   `R = C + B + Σ ceil((R + Jⱼ)/Tⱼ)·Cⱼ`, including the blocking term that
   QNX priority inheritance bounds (MsgSend inheritance unless the channel
   uses `_NTO_CHF_FIXED_PRIORITY`; mutexes at `PTHREAD_PRIO_INHERIT`).
3. **Knows QNX 8.0 rules**: priorities 1–255 with 0/254/255 reserved
   (idle / clock IST / IPI IST), unprivileged ceiling 63 without
   `PROCMGR_AID_PRIORITY`, APS partition budgets, `procnto-smp-instr`
   for tracelogger evidence.
4. **Generates the QNX C scaffolding** (`PTHREAD_EXPLICIT_SCHED` done right —
   policy *and* priority, PI mutex, inheritance-friendly `ChannelCreate(0)`,
   absolute-time periodic sleep) and an mkifs startup snippet (`on -p`,
   `waitfor /dev/slog`, instrumented kernel).
5. **Gates CI**: `deadlineforge gate spec.json` exits non-zero the day a
   WCET regression breaks a deadline.

Zero dependencies, Python 3.10+ host tool (Windows/macOS/Linux), plus a
single-file interactive workbench in `docs/index.html` running the same math.

## Quick start

```bash
python3 -m deadlineforge analyze examples/brake_by_wire.json --sensitivity brake_loop
python3 -m deadlineforge analyze examples/infusion_pump.json
python3 -m deadlineforge gate    examples/overloaded.json   # exits 2: OPA refuses
python3 -m deadlineforge codegen examples/brake_by_wire.json # QNX C + mkifs snippet
python3 -m unittest discover -s tests                        # 16 tests
```

Example result — a brake-by-wire ECU at **76.0% utilization**, above the
74.3% Liu–Layland bound, yet proven schedulable by exact RTA with the
1 ms brake loop responding in **220 µs**:

```
thread                   prio   util   response   deadline      slack  verdict
brake_loop                 30  18.0%      220us    1,000us      780us  OK
can_rx                     25  15.0%      510us    2,000us    1,490us  OK
wheel_speed                20  12.0%     1.26ms    5,000us    3.74ms  OK
diagnostics                15  16.0%     8.00ms    50.00ms    42.00ms  OK
telemetry_log              10  15.0%    23.00ms   100.00ms    77.00ms  OK
SCHEDULABLE
APS safety: needs 45.0% of 60% budget (fits)
```

## Building for the target

`qnx-target/brake_ecu.c` is the generated QNX 8.0 application.
With QNX SDP 8.0 (free for non-commercial use via QNX Everywhere):

```bash
cd qnx-target && make            # qcc -Vgcc_ntoaarch64le
make ARCH=x86_64                 # qcc -Vgcc_ntox86_64 (QEMU)
```

`qnx-target/brake_ecu.build` is the matching mkifs startup snippet.
See `CODELAB.md` for the 10-minute QEMU walkthrough.

## Why this exists

Trace viewers tell you a deadline *was* missed. DeadlineForge tells you
whether it *can* be missed — and hands you the priority ladder and the
QNX code that make the proof true on target.

MIT licensed. Built for the QNX Global Hackathon (Developer Tooling & Host Tools).
