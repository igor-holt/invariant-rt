# InvariantRT — deterministic fixed-point inference under load on QNX 8.0

QNX Global Hackathon 2026 entry. Submissions close **Dec 15, 2026, 2:00 PM ET**.
Target: QNX 8.0 on QEMU x86_64 (no hardware). Language: C. License: MIT.

## The one-line claim

Same inputs give **bit-identical outputs** and **bounded jitter** on QNX Neutrino 8.0,
even while the CPU is saturated — determinism as an invariant under perturbation,
measured, not asserted.

## Why this, and why it is different

Checked Dec 9, 2026: the hackathon already has real-time measurement entries on
Devpost — RT-Probe (latency workbench), QNX Pulse Studio (priority inversion +
jitter), BrakeWatch (collision watchdog latency), NeuroGuard-RT (safety cage).
A plain "measure jitter under load" entry would duplicate them.

InvariantRT measures something none of them do: **computational determinism**.
The periodic workload is a fixed-point neural kernel (Q24 arithmetic, integer
only — no floating point anywhere in the hot path). The demo proves two things
at once:

1. **Timing determinism** — period jitter and deadline misses via `ClockCycles()`,
   the same measurement primitive the existing entries use.
2. **Bit determinism** — a hash of the kernel's outputs, compared across runs
   and under load. It must be identical every time (0 ULP). Floating-point
   inference cannot promise that; fixed-point can, by construction.

This is the same fixed-point determinism behind Igor's deterministic-embedding
work (352/352 exact 0-ULP JAX-to-Circom witness parity), now running as a
real-time task on a real-time OS. The thesis is his: stability under
perturbation is the axiom.

## What runs on the target

Two threads plus the main thread as monitor/reporter, all `SCHED_FIFO`:

| Thread | Priority | Period | Work |
|---|---|---|---|
| worker | 50 | 1 ms | one fixed-point MLP inference (4→8→2, Q24) + output hash |
| load | 10 | — | CPU-hog busy loop (the perturbation; loaded mode only) |
| main (monitor) | — | — | computes stats + prints CSV/summary after the run |

Two runs, back to back, same image: **idle** (load thread parked) and
**loaded** (load thread spinning). The report compares them.

### Measurement

- `ClockCycles()` + `SYSPAGE_ENTRY(qtime)->cycles_per_sec` for cycle-accurate
  timing (QNX docs, verified Dec 9, 2026).
- Per-period: start-time jitter (ns), work duration (ns), deadline miss flag,
  output hash.
- Calibration probe first: an empty `ClockCycles()` pair, so the report states
  its own measurement floor (same practice as RT-Probe).
- Output: CSV on the serial console + a one-page summary (mean/max/RMS jitter,
  deadline misses, hash mismatches, determinism verdict).

### Determinism score (v1)

```
Determinism = (hash mismatches == 0) AND (max jitter <= 100 us) AND (deadline misses == 0)
```

PASS/FAIL, no partial credit. The 100 us bound is a stake in the ground for
QEMU/TCG; it gets revised with measured numbers, and the revision is reported.

## File layout

```
invariant-rt/
  DESIGN.md            this file
  README.md            build / run / reproduce (Devpost-ready)
  src/
    fixedpoint.h/.c    portable Q24 core: mul, exp2, tiny MLP, output hash
    stats.h/.c         portable stats: mean/min/max/RMS jitter, misses
    qnx_main.c         QNX layer: threads, timers, ClockCycles, CSV output
                       (UNCOMPILED until qcc lands — APIs verified, not built)
  tests/
    test_fixedpoint.c  host harness: exactness across runs, exp2 error vs libm
    test_stats.c       host harness: stats on synthetic cycle data
  scripts/
    build-qnx.sh       qcc -Vgcc_ntox86_64 cross-compile (needs ~/qnx800)
```

The portable core (`fixedpoint.c`, `stats.c`) compiles with plain gcc on a
Linux host and is tested there now. The QNX layer is the only part that needs
the SDP.

## Build / run (once the toolchain lands)

1. Install SDP 8.0 per the Colab notebook (`qnx-sdp-8-colab-install.ipynb`).
2. `source ~/qnx800/qnxsdp-env.sh && ./scripts/build-qnx.sh`
3. Image creation is not yet scripted; planned: `mkqnximage` to build a
   bootable QEMU x86_64 image with the probe auto-running at boot, unrun
   until the SDP lands.
4. `qemu-system-x86_64 ... -serial stdio` → CSV + summary on the console.
5. Host script turns the CSV into the report + charts for the demo video.

## Demo video (< 3 min)

QEMU boot → idle run numbers → load run numbers → the two hashes identical →
verdict. No voiceover needed; on-screen text carries it.

## Schedule (Dec 9–15)

| Day | Work |
|---|---|
| Dec 9 | Design + portable core written, host-tested (this file, done today) |
| Dec 10 | Toolchain install (Colab) + qcc cross-compile + QEMU image boots |
| Dec 11 | First loaded/idle numbers; iterate on the 100 us bound if needed |
| Dec 12 | Demo video recorded; repo polished (README, LICENSE, build instructions) |
| Dec 13 | Devpost submission draft; buffer for QEMU/toolchain surprises |
| Dec 14–15 | Buffer; submit by Dec 15, 2:00 PM ET |

## Risks (honest)

- **Toolchain install is the critical path.** Colab is ephemeral; the SDP
  install (several GB) re-runs each session. Mitigation: keep the installer
  in Drive; the notebook is re-runnable.
- **This VM cannot host the SDP.** 7.5 GB free disk; SDP needs 10–20 GB.
  Colab (or the Mac) is the build host, not this VM.
- **QEMU/TCG jitter is host jitter, not target jitter.** The report must say
  so, and the claim is "bounded on QEMU", not "bounded on hardware".
- **The 100 us bound may not hold on TCG.** If measured max jitter exceeds
  it, the bound moves and the move is reported — the score stays PASS/FAIL
  against the revised bound.
- **Existing entries set a high bar.** Differentiation rests entirely on the
  bit-determinism claim; if the fixed-point kernel has a bug, the entry has
  nothing. The host tests exist to kill that risk early.
