# DeadlineForge codelab (10 minutes)

1. Prove the brake ECU on your host:
   `python3 -m deadlineforge analyze examples/brake_by_wire.json --sensitivity brake_loop`
   Note utilization 76% beats the Liu–Layland bound yet exact RTA passes,
   and the brake loop survives a 2x WCET growth.
2. Break it: edit `brake_loop.wcet_us` to 900 and re-run. OPA either finds a
   new ladder or refuses — that refusal is a proof, not a guess.
3. Generate target code: `python3 -m deadlineforge codegen examples/brake_by_wire.json`
   Compare with `qnx-target/brake_ecu.c` (same output, checked in).
4. Build with QNX SDP 8.0: `cd qnx-target && make ARCH=x86_64`
5. Boot it in QEMU with an mkifs image using `qnx-target/brake_ecu.build`
   (instrumented kernel `procnto-smp-instr`), then capture `tracelogger`
   evidence that on-target response times stay inside the proven bounds.
6. Wire the gate into CI: `python3 -m deadlineforge gate examples/brake_by_wire.json`
