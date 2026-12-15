# InvariantRT — deterministic fixed-point inference under load on QNX 8.0

QNX Global Hackathon 2026 entry. Submissions close **Dec 15, 2026, 2:00 PM ET**.

**Claim:** same inputs give **bit-identical outputs** and **bounded jitter** on
QNX Neutrino 8.0, even while the CPU is saturated. Determinism as an invariant
under perturbation — measured, not asserted.

## What it is

A 1 ms periodic `SCHED_FIFO` task runs a small fixed-point neural kernel
(4→8→2 MLP, Q24 integer arithmetic — no floating point in the hot path) while
a low-priority CPU-hog thread tries to disturb it. Each period records start
jitter (via `ClockCycles()`), work duration, and a hash of the kernel's
outputs. Two runs — idle and loaded — and the verdict is PASS only if the
hash never changes, max jitter stays under 100 µs, and no deadline is missed.

This is the fixed-point determinism from the deterministic-embedding work
(352/352 exact 0-ULP parity), running as a real-time task on a real-time OS.

## Status (Dec 12, 2026)

- Portable core (`src/fixedpoint.c`, `src/stats.c`) **host-verified**: both
  test suites re-run Dec 12, 2026 — **ALL PASS**. exp2 max rel err 1.284e-05
  (Q24 quantization floor); MLP bit-identical across 10,000 runs
  (hash `0x3b882d9f59c61407`); stats suite PASS.
- QNX layer (`src/qnx_main.c`) written against verified QNX 8.0 APIs;
  SDP cross-compile and QEMU run are the remaining step, pending the
  SDP 8.0 toolchain. No on-target QNX numbers are claimed yet — the jitter
  and deadline verdicts exist only once the target run produces them.

## Layout

- `DESIGN.md` — full design, differentiation, schedule, risks.
- `src/fixedpoint.{h,c}` — portable Q24 core (exp2, sigmoid, MLP, hash).
- `src/stats.{h,c}` — portable jitter statistics.
- `src/qnx_main.c` — QNX layer (threads, timers, CSV + verdict).
- `tests/` — host test harnesses (exact commands under "Reproduce the host tests" below).
- `scripts/build-qnx.sh` — `qcc -Vgcc_ntox86_64` cross-compile (needs SDP).

## Build (once the toolchain lands)

QNX version: Neutrino 8.0 (SDP 8.0). Target: QEMU x86_64 (no hardware).
Toolchain: `qcc -Vgcc_ntox86_64` via `scripts/build-qnx.sh`.

### QNX evidence map

- `src/qnx_main.c` — the QNX layer: `SCHED_FIFO` priority-50 periodic task,
  `ClockCycles()` jitter measurement, `clock_nanosleep` absolute periods,
  CSV output plus PASS/FAIL verdict.
- Image creation and boot are not yet scripted; planned: `mkqnximage` +
  `qemu-system-x86_64 -serial stdio`, unrun until the SDP lands. No
  on-target numbers are claimed yet.

```sh
source ~/qnx800/qnxsdp-env.sh
./scripts/build-qnx.sh
# then mkqnximage + QEMU boot; see DESIGN.md
```

## Reproduce the host tests

```sh
gcc -std=c11 -Wall -Wextra -O2 -Isrc -o /tmp/test_fixedpoint \
    tests/test_fixedpoint.c src/fixedpoint.c -lm && /tmp/test_fixedpoint
gcc -std=c11 -Wall -Wextra -O2 -Isrc -o /tmp/test_stats \
    tests/test_stats.c src/stats.c -lm && /tmp/test_stats
```

## License

MIT — see `LICENSE`.
