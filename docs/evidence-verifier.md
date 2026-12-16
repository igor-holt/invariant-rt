# InvariantRT standalone serial evidence verifier

**Pinned compatibility:** igor-holt/invariant-rt at
[b080b6b2a8bb8f660d1d0bb3ae21531f3c111da6](https://github.com/igor-holt/invariant-rt/commit/b080b6b2a8bb8f660d1d0bb3ae21531f3c111da6).
No runtime, kernel, QNX SDK, or third-party Python dependency is required.
Python 3.10+; tested on Linux x86_64 with Python 3.12.16.

## Run

From the package root or repository root:

```sh
python3 scripts/verify_evidence.py idle.csv loaded.csv --expected-count 5000
# Or a clean concatenation containing both complete legacy runs:
python3 scripts/verify_evidence.py combined.csv --expected-count 5000
# Corrective proposal (different producer schema; not committed to main):
python3 scripts/verify_evidence.py pair.csv --expected-count 5000 \
  --metadata target-metadata.json > evidence.json
python3 -m unittest discover -s tests -p test_verify_evidence.py -v
```

All result fields are JSON. Decimal quantities are strings to preserve decimal
precision. SHA-256 digests bind the exact capture bytes, including line endings.
Run with stdout redirected to a report; preserve stderr and process exit codes.
Keep the complete unedited console log separately. Pass clean captures consisting
only of the complete probe output; boot banners, stderr, extra text, missing
headers/trailers and unexpected records are not silently discarded. CRLF and blank
lines are supported. A final newline is required. This deliberate strictness
avoids accidentally certifying a partial or contaminated run.

| Trace status | Exit | Meaning |
|---|---:|---|
| PASS | 0 | All **corrective-schema** recorded checks pass; not target authentication. |
| FAIL | 1 | Consistent evidence contains an observed violation; legacy completion failures are explicitly conditional grid proxies. |
| INCOMPLETE | 2 | Both legacy runs parse and no definite observed violation is found, but real release-relative deadline evidence is absent. |
| INVALID | 2 | Missing/truncated/duplicate record or mode, malformed data, inconsistent summary/flag/verdict, contradictory timing or sidecar linkage. |

Every result sets `target_evidence: NOT_ESTABLISHED`; this tool is an offline
verifier, not a signer or execution attestor. Even a complete and apparently
authentic trace cannot establish worst-case timing or hardware WCET.

## Exact pinned schema: legacy separate runs

Producer: `src/qnx_main.c` Git blob
`1c9435e8dbe4a20f9adc316f43d7dcc5ea4c2f6d`.
Statistics: `src/stats.c` blob `c43eb1529aee443936aa679b34114499448f66bf`.

```text
# invariant-rt: idle mode, 5000 periods of 1 ms
# calibration: empty ClockCycles pair = 20.0 ns
# csv: period,start_jitter_ns,work_ns,hash,mismatch
0,0.0,1000.0,0x3b882d9f59c61407,0
...
# summary: mean_jitter_ns=... min=... max=... rms=...
# summary: max_work_ns=... deadline_misses=... hash_mismatches=...
# verdict: PASS (mismatches==0 && max_jitter<=100us && misses==0)
```

The above is a schema illustration, not runnable CSV or a measurement. A real
capture includes every row and numeric summary. The parser requires one idle
and one loaded run, equal positive declared counts, contiguous zero-based
period indices, a calibration line, both summaries, and the verdict trailer.
For two separate inputs it requires exactly one run per file.

The independent global reference is the first **idle** hash, regardless of
capture ordering. Local flags are recomputed against first hash of each run;
global differences are independently counted against idle. Constant loaded
hash B and constant idle hash A fail if A != B, regardless of reported PASS.
The expected fixed-input host hash is reported as a diagnostic only, not taken
as proof of target output equality. Legacy 64-bit equality cannot prove
raw-word equality or a collision-free digest.

Recomputed stats: count, signed minimum/maximum, absolute maximum, arithmetic
mean, RMS about zero (not stddev), maximum work, local/global hash mismatches.
The producer tests strictly `j > 1000000`; the verifier counts the same
start-only condition and separately counts `j + work > 1000000` on the *reported
first-start grid*, including a conservative possible range from decimal rounding.
The original signed maximum threshold is fixed at **100000 ns**. No threshold
override is available. A printed value of 100000.0 ns is ambiguous because C
printed one decimal digit; exactly 1000000.0 ns is similarly ambiguous for
legacy deadline counts. The reported-grid criterion is independently shown;
producer-only boundary failure is retained but is not independently confirmed.
Summaries are compared using 0.1 ns absolute allowance (0.05 ns per printed
row and 0.05 ns for the printed summary). This is not an accuracy claim about
ClockCycles itself. For extreme timestamps, producer double arithmetic can
exceed that allowance; the evidence is then rejected rather than silently
widening tolerance.

Actual release-relative timing is **not reconstructible** from this data:
- Legacy first-start jitter is always zero by construction. Grid origin is
  actual first start, not scheduled first release.
- Cycles per period use truncated cycles_per_sec/1000; raw cycles and
  cycles_per_sec are missing. Conversion subtracts two large doubles.
- Work stops before output hash and record bookkeeping; start + work is only
  an inference-completion proxy, not an observed full-task deadline.
- Scheduler, sleep, and join return values are not reliably checked; restored
  metadata cannot retroactively fix unsynchronized load startup or a data race.
- Negative grid jitter can be valid in this definition; it is not an
  independently observed early wake. Absolute maximum is a diagnostic only.
- Legacy producer exits 0 even on a measured FAIL. Exit code alone is not proof.

## Corrective proposal schema (separate compatibility path)

December 12 local proposal, SHA-256
`f1bbb6fc7d56c1f4e5966eb1be8315bb38b3fcbb9f1c56e9d735ea56fbfc434d`.
The user-requested Dec 15 pinned commit is documentation-only; GitHub comparison
returned main identical (0 ahead/behind), PR search returned none, and no
explicit approval of the Dec 12 patch was recovered. This is compatibility
with a reviewed-but-not-authorized proposal, not a claim that it is merged.

```text
# csv: mode,period,start_jitter_ns,completion_ns,work_ns,hash,out0,out1,deadline_miss,hash_mismatch,output_mismatch
```

A single paired run contains pair header (count, 1 ms, 100 us, one CPU, cycle
frequency), calibration/clock resolution, first idle hash/raw-word reference,
idle rows/summaries, loaded rows/summaries, and paired verdict.
The verifier checks the exact row order, positive counts, start >= 0, completion
>= start, no next start before prior completion, exact integer completion
deadline (completion > 1 ms is a miss; equality passes), jitter <= 100000 ns,
raw-word equality and hash equality versus first idle record, flags, summaries,
reported positive load progress and the paired verdict. Work cycle duration is
diagnostic; it is not substituted for release-relative monotonic completion.
It also independently recomputes the legacy FNV-style hash over each pair of
signed 32-bit output words in little-endian byte order (seed
1469598103934665603, prime 1099511628211, modulo 2^64). This is not standard
FNV-1a's offset basis. It is not a cryptographic authenticity mechanism.

## Metadata and limits

Copy `invariant-rt-metadata.template.json` and fill with retained receipts, not
guesses. `capture_sha256` is a JSON array of full SHA-256 hex digests in CLI
input order. `process_exit_codes` is the JSON array for idle then loaded (legacy
[0,0] on complete output, even measured FAIL), or the single paired process
[0] or [1]. `expected_periods_per_mode` is an integer set from the experiment
plan, not copied from a possibly altered capture. `producer_patch_sha256`
is required for corrective-schema sidecars only; never claim that the
proposal is the pinned commit. Missing fields are reported. Presence of all
fields is classified as PRESENT_UNAUTHENTICATED; linkage and count checks do
not establish provenance. If sidecar fields conflict with digests, count,
pinned legacy commit, candidate patch identity or process semantics, the
capture is invalid. Remaining fields are retained declarations, not
independently authenticated by this offline script.

Priority missing evidence: true release/start/completion timestamps per period,
source/dirty-tree + binary and boot image hashes; actual QNX and SDP versions,
compiler/flags, QEMU version, full command/acceleration, host CPU/OS and vCPU
topology/affinity; clock frequency, effective timer mode/resolution and
calibration; actual effective worker/load FIFO policy and priority; documented
load-ready/progress and contention; API return/error records, both raw output
words, fixed-input identity; complete raw capture, exit codes, timestamps and
capture digests. The corrected schema supplies some of this structurally,
but not authenticated target provenance.

Evidence must be collected from the intended binary and same guest image,
with one vCPU and load competing on the same CPU. Finite samples support
only observed behavior for the captured configuration. QEMU/TCG results
are not native hardware results. If QNX timing fails the threshold, report FAIL;
do not change the 100 us criterion. The checker limits input to 1,000,000 periods
per mode and 256 MiB per file, processes in memory, and is designed for trusted
local probe captures, not a network-facing ingest service. No arbitrary
console-log extraction or signature verification is implemented.

## Reproducibility

The delivered archive contains `evidence/` with actual host logs, exact
source-blob/SHA-256 manifest, hand-generated legacy captures and
producer-generated corrective fixtures, JSON reports and the previous patch
as a private provenance artifact. All fixtures are synthetic and labelled as
such. Run `python3 -m unittest discover -s tests -p test_verify_evidence.py -v`.
Optional integration reproduction with a clean local pinned checkout:
`bash evidence/reproduce_candidate_shim.sh /path/to/invariant-rt /tmp/fixture-results`.
No QNX SDK needed for either; no QNX measurement is implied.
