#!/usr/bin/env python3
"""Offline InvariantRT serial evidence checker (Python 3.10+, stdlib only)."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from decimal import Decimal, localcontext
import hashlib
import json
from pathlib import Path
import re
import sys

REVISION = "b080b6b2a8bb8f660d1d0bb3ae21531f3c111da6"
PERIOD = 1_000_000
LIMIT = 100_000
CANDIDATE_PATCH_SHA256 = "f1bbb6fc7d56c1f4e5966eb1be8315bb38b3fcbb9f1c56e9d735ea56fbfc434d"
MAX_COUNT = 1_000_000
MAX_BYTES = 256 * 1024 * 1024
D = Decimal
TOL = D("0.1")   # row rounding (±0.05) + printed summary rounding (±0.05)
LEGACY_HEADER = "# csv: period,start_jitter_ns,work_ns,hash,mismatch"
PAIR_HEADER = ("# csv: mode,period,start_jitter_ns,completion_ns,work_ns,"
               "hash,out0,out1,deadline_miss,hash_mismatch,output_mismatch")
LEGACY_VERDICT = " (mismatches==0 && max_jitter<=100us && misses==0)"
HASH = r"0x[0-9a-f]{16}"
UINT = r"[0-9]+"
SINT = r"-?[0-9]+"
DEC = r"-?[0-9]+\.[0-9]"
EXPECTED_HASH = "0x3b882d9f59c61407"
MODES = ("idle", "loaded")
METADATA_FIELDS = (
    "source_commit", "binary_sha256", "image_sha256", "build_toolchain",
    "build_flags", "qnx_version", "execution_environment", "qemu_version",
    "qemu_command", "accelerator", "host_cpu", "host_os", "vcpu_count",
    "effective_worker_policy", "effective_worker_priority",
    "effective_load_policy", "effective_load_priority", "cpu_affinity",
    "load_progress_evidence", "clock_source", "clock_resolution_ns",
    "cycles_per_sec", "capture_timestamp_utc", "input_identity",
    "expected_periods_per_mode", "capture_sha256", "process_exit_codes",
    "api_error_evidence",
)


class Invalid(ValueError):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise Invalid(message)


def integer(s: str, low: int = 0, high: int = (1 << 64) - 1) -> int:
    require(re.fullmatch(SINT, s) is not None and len(s) <= 21,
            f"invalid integer {s[:80]!r}")
    n = int(s)
    require(low <= n <= high, f"integer out of range: {s}")
    return n


def decimal(s: str, signed: bool = False) -> Decimal:
    require(re.fullmatch(DEC, s) is not None and len(s) <= 34,
            f"invalid printed decimal {s[:80]!r}")
    n = D(s)
    require((signed or n >= 0) and abs(n) <= D("1e30"),
            f"invalid timing value: {s}")
    return n


def hash_value(s: str) -> str:
    require(re.fullmatch(HASH, s) is not None, f"invalid hash: {s[:80]!r}")
    return s


def word(s: str) -> int:
    return integer(s, -(1 << 31), (1 << 31) - 1)


def flag(s: str) -> int:
    require(s in ("0", "1"), f"invalid flag: {s!r}")
    return int(s)


def output_hash(words: tuple[int, int]) -> str:
    # Not standard FNV-1a offset basis: reproduce the actual source.
    h = 1469598103934665603
    for w in words:
        for b in (w & 0xffffffff).to_bytes(4, "little"):
            h = ((h ^ b) * 1099511628211) & ((1 << 64) - 1)
    return f"0x{h:016x}"


class Lines:
    def __init__(self, path: Path):
        require(path.stat().st_size <= MAX_BYTES, f"{path}: capture exceeds size limit")
        raw = path.read_bytes()
        self.digest = hashlib.sha256(raw).hexdigest()
        require(raw.endswith(b"\n"), f"{path}: capture missing final newline (possibly truncated)")
        try:
            value = raw.decode("ascii")
        except UnicodeDecodeError as exc:
            raise Invalid(f"{path}: capture is not ASCII") from exc
        # Reject control characters other than LF and CR in normal CRLF.
        value = value.replace("\r\n", "\n")
        require(all(c == "\n" or " " <= c <= "~" for c in value),
                f"{path}: unexpected control characters")
        self.path = str(path)
        self.lines = value.split("\n")
        self.index = 0

    def peek(self) -> str | None:
        while self.index < len(self.lines) and self.lines[self.index] == "":
            self.index += 1
        return self.lines[self.index] if self.index < len(self.lines) else None

    def take(self) -> str:
        line = self.peek()
        require(line is not None, f"{self.path}: unexpected end at line {self.index + 1}")
        self.index += 1
        return line

    def match(self, pattern: str) -> tuple[str, ...]:
        line = self.take()
        m = re.fullmatch(pattern, line)
        require(m is not None,
                f"{self.path}:{self.index}: expected {pattern!r}; got {line[:180]!r}")
        return m.groups()

    def exact(self, value: str) -> None:
        self.match(re.escape(value))


@dataclass
class Row:
    start: Decimal
    work: Decimal
    hash: str
    mismatch: int
    completion: int | None = None
    words: tuple[int, int] | None = None
    deadline_flag: int | None = None
    output_flag: int | None = None


@dataclass
class Run:
    mode: str
    rows: list[Row]
    calibration: Decimal
    producer: dict
    verdict: str | None = None


def stats(rows: list[Row]) -> dict:
    with localcontext() as ctx:
        ctx.prec = 80
        count = len(rows)
        starts = [r.start for r in rows]
        mean = sum(starts) / count
        rms = (sum(x*x for x in starts) / count).sqrt()
        # RMS is about zero; not sample standard deviation.
        return dict(count=count, min_jitter_ns=min(starts), max_jitter_ns=max(starts),
                    max_abs_jitter_ns=max(map(abs, starts)), mean_jitter_ns=mean,
                    rms_jitter_ns=rms, max_work_ns=max(r.work for r in rows))


def close(label: str, computed: Decimal, claimed: Decimal, tolerance: Decimal) -> None:
    require(abs(computed - claimed) <= tolerance,
            f"{label}: claimed {claimed}, recomputed {computed} (tolerance {tolerance})")


def check_summary(computed: dict, claimed: dict, mode: str, tolerance: Decimal) -> None:
    for key in ("min_jitter_ns", "max_jitter_ns", "mean_jitter_ns", "rms_jitter_ns",
                "max_work_ns"):
        # RMS cannot be negative; other nonnegative values parsed accordingly.
        close(f"{mode} {key}", computed[key], claimed[key], tolerance)


def legacy_run(lines: Lines) -> Run:
    mode, count_string = lines.match(r"# invariant-rt: (idle|loaded) mode, ("+UINT+r") periods of 1 ms")
    count = integer(count_string, 1, MAX_COUNT)
    cal, = lines.match(r"# calibration: empty ClockCycles pair = ("+DEC+r") ns")
    lines.exact(LEGACY_HEADER)
    rows = []
    for i in range(count):
        idx, start, work, h, mismatch = lines.match(
            rf"({UINT}),({DEC}),({DEC}),({HASH}),([01])")
        require(integer(idx) == i, f"{mode}: missing, duplicate or reordered period {i}; got {idx}")
        rows.append(Row(decimal(start, True), decimal(work), hash_value(h), flag(mismatch)))
    require(rows[0].start == 0, f"{mode}: legacy first-sample jitter must be zero")
    mean, lo, hi, rms = lines.match(
        rf"# summary: mean_jitter_ns=({DEC}) min=({DEC}) max=({DEC}) rms=({DEC})")
    work, misses, mismatches = lines.match(
        rf"# summary: max_work_ns=({DEC}) deadline_misses=({UINT}) hash_mismatches=({UINT})")
    verdict, = lines.match(r"# verdict: (PASS|FAIL)"+re.escape(LEGACY_VERDICT))
    claimed = dict(mean_jitter_ns=decimal(mean, True), min_jitter_ns=decimal(lo, True),
                   max_jitter_ns=decimal(hi, True), rms_jitter_ns=decimal(rms),
                   max_work_ns=decimal(work), deadline_misses=integer(misses, 0, count),
                   hash_mismatches=integer(mismatches, 0, count))
    return Run(mode, rows, decimal(cal), claimed, verdict)


def verify_legacy(run: Run, reference: str) -> tuple[dict, list[str]]:
    rows = run.rows
    s = stats(rows)
    p = run.producer
    check_summary(s, p, run.mode, TOL)
    first = rows[0].hash
    expected_flags = [int(r.hash != first) for r in rows]
    for i, (r, expected) in enumerate(zip(rows, expected_flags)):
        require(r.mismatch == expected, f"{run.mode} period {i}: false local mismatch flag")
        if i:
            # Actual start sequence reconstructed relative to first observation.
            require(D(PERIOD) + r.start - rows[i-1].start >= -TOL,
                    f"{run.mode} period {i}: reconstructed start time goes backwards")
    local = sum(expected_flags)
    require(local == p["hash_mismatches"], f"{run.mode}: false hash mismatch summary")
    # With one decimal place, a value exactly on the limit may round from either side.
    start_misses = sum(r.start > PERIOD for r in rows)
    start_boundary = sum(r.start == PERIOD for r in rows)
    require(start_misses <= p["deadline_misses"] <= start_misses+start_boundary,
            f"{run.mode}: false legacy deadline summary")
    # Producer's verdict may legitimately differ from the rounded-row verdict at equality.
    possible_pass = local == 0 and s["max_jitter_ns"] <= LIMIT and p["deadline_misses"] == 0
    definite_pass = possible_pass and s["max_jitter_ns"] < LIMIT
    require(not (run.verdict == "PASS" and not possible_pass) and
            not (run.verdict == "FAIL" and definite_pass),
            f"{run.mode}: inconsistent producer verdict")
    cross = sum(r.hash != reference for r in rows)
    completion = [r.start + r.work for r in rows]
    # Two rounded columns: conservative ±0.1 ns interval.
    proxy_min = sum(x > PERIOD + TOL for x in completion)
    proxy_max = sum(x >= PERIOD - TOL for x in completion)
    s.update(first_hash=first, distinct_hashes=len({r.hash for r in rows}),
             local_hash_mismatches=local, idle_reference_hash_mismatches=cross,
             producer_verdict=run.verdict, calibration_ns=run.calibration,
             producer_summary=p,
             legacy_start_misses_on_printed_values=start_misses,
             legacy_start_misses_possible_range=[start_misses, start_misses+start_boundary],
             first_start_anchored_inference_completion_max_ns=max(completion),
             anchored_inference_completion_misses_on_printed_values=sum(x > PERIOD for x in completion),
             anchored_inference_completion_misses_possible_range=[proxy_min, proxy_max],
             reported_grid_jitter_threshold=("FAIL" if s["max_jitter_ns"] > LIMIT else
                                               "BOUNDARY_UNCERTAIN" if s["max_jitter_ns"] == LIMIT else "PASS"),
             legacy_printed_criterion_verdict=("PASS" if not (local or start_misses or s["max_jitter_ns"] > LIMIT) else "FAIL"),
             producer_fail_not_independently_resolved=(run.verdict == "FAIL" and possible_pass and not definite_pass),
             actual_release_relative_completion_misses=None)
    failures = []
    if cross:
        failures.append(f"{run.mode}: {cross} hashes differ from first idle hash")
    if s["max_jitter_ns"] > LIMIT:
        failures.append(f"{run.mode}: reported signed grid jitter exceeds 100 us")
    if start_misses:
        failures.append(f"{run.mode}: {start_misses} legacy start-lateness violations")
    if proxy_min:
        failures.append(f"{run.mode}: {proxy_min} definite first-start-grid inference completion overruns (conditional proxy)")
    return s, failures


def paired_run(lines: Lines) -> tuple[dict, dict, list[str]]:
    n, period, limit, cpu, cps = lines.match(
        rf"# pair: ({UINT}) periods/mode, period_ns=({UINT}) jitter_limit_ns=({UINT}) cpu_count=({UINT}) cycles_per_sec=({UINT})")
    count = integer(n, 1, MAX_COUNT)
    require(integer(period) == PERIOD and integer(limit) == LIMIT and integer(cpu) == 1,
            "unexpected period, threshold or CPU count in corrective schema")
    cps = integer(cps, 1)
    cal, resolution = lines.match(
        rf"# calibration: empty cycle pair=({DEC}) ns monotonic_resolution_ns=({UINT})")
    calibration, resolution_ns = decimal(cal), integer(resolution, 1)
    reported_ref, w0, w1 = lines.match(rf"# reference_hash=({HASH}) reference_words=({SINT}),({SINT})")
    claimed_words = (word(w0), word(w1))
    lines.exact(PAIR_HEADER)
    result = {}
    failures = []
    reference = None
    reference_words = None
    for mode in MODES:
        rows = []
        for i in range(count):
            row_mode, idx, start, end, work, h, a, b, dm, hm, om = lines.match(
                rf"(idle|loaded),({UINT}),({SINT}),({SINT}),({DEC}),({HASH}),({SINT}),({SINT}),([01]),([01]),([01])")
            require(row_mode == mode and integer(idx) == i, f"{mode}: invalid sequence at period {i}")
            start, end = integer(start, 0, (1 << 63)-1), integer(end, 0, (1 << 63)-1)
            require(end >= start, f"{mode} period {i}: completion precedes start")
            words = (word(a), word(b))
            if reference is None:
                reference, reference_words = h, words
                require((reference, reference_words) == (reported_ref, claimed_words),
                        "false reference header")
            require(h == output_hash(words), f"{mode} period {i}: hash does not match raw output words")
            flags = (flag(dm), flag(hm), flag(om))
            want = (int(end > PERIOD), int(h != reference), int(words != reference_words))
            require(flags == want, f"{mode} period {i}: false deadline/hash/word flags")
            if rows:
                require(PERIOD + start >= rows[-1].completion,
                        f"{mode} period {i}: start precedes previous completion")
            rows.append(Row(D(start), decimal(work), h, flags[1], end, words, flags[0], flags[2]))
        prefix = re.escape("# "+mode+": ")
        n2, lo, hi, mean, rms = lines.match(prefix+
            rf"count=({UINT}) min_jitter_ns=({DEC}) max_jitter_ns=({DEC}) mean=({DEC}) rms=({DEC})")
        work, end, dm, hm, om, iterations, first = lines.match(prefix+
            rf"max_work_ns=({DEC}) max_completion_ns=({UINT}) deadline_misses=({UINT}) hash_mismatches=({UINT}) output_mismatches=({UINT}) load_iterations=({UINT}) first_hash=({HASH})")
        claimed = dict(count=integer(n2), min_jitter_ns=decimal(lo), max_jitter_ns=decimal(hi),
                       mean_jitter_ns=decimal(mean), rms_jitter_ns=decimal(rms),
                       max_work_ns=decimal(work), max_completion_ns=integer(end),
                       deadline_misses=integer(dm), hash_mismatches=integer(hm),
                       output_mismatches=integer(om), load_iterations=integer(iterations),
                       first_hash=first)
        s = stats(rows)
        s.update(max_completion_ns=max(r.completion for r in rows),
                 deadline_misses=sum(r.completion > PERIOD for r in rows),
                 hash_mismatches=sum(r.hash != reference for r in rows),
                 output_mismatches=sum(r.words != reference_words for r in rows),
                 first_hash=rows[0].hash, distinct_hashes=len({r.hash for r in rows}))
        # Start timestamps are integral and exact in CSV; C summaries use double.
        # Fixed tolerance is deliberately conservative; extremely large C double summaries may require raw timestamps.
        check_summary(s, claimed, mode, TOL)
        for k in ("count", "max_completion_ns", "deadline_misses", "hash_mismatches",
                  "output_mismatches", "first_hash"):
            require(s[k] == claimed[k], f"{mode}: false {k} summary")
        iterations = claimed["load_iterations"]
        require((mode == "idle" and iterations == 0) or (mode == "loaded" and iterations > 1),
                f"{mode}: missing or inconsistent producer-reported load progress")
        s["producer_reported_load_iterations"] = iterations
        s["producer_summary"] = claimed
        if s["max_abs_jitter_ns"] > LIMIT:
            failures.append(f"{mode}: start jitter exceeds 100 us")
        for k in ("deadline_misses", "hash_mismatches", "output_mismatches"):
            if s[k]:
                failures.append(f"{mode}: {s[k]} {k}")
        result[mode] = s
    verdict, = lines.match(r"# paired verdict: (PASS|FAIL)")
    require((verdict == "PASS") == (not failures), "false paired verdict")
    require(lines.peek() is None, "unexpected trailing or duplicate capture data")
    header = dict(reference_hash=reference, reference_words=reference_words,
                  cycles_per_sec=cps, monotonic_resolution_ns=resolution_ns,
                  calibration_ns=calibration, cpu_count=1, producer_verdict=verdict)
    return result, header, failures


def metadata_report(path: Path | None, captures: list[Lines], count: int, schema: str,
                    producer_verdicts: list[str]) -> dict:
    fields = METADATA_FIELDS + (("producer_patch_sha256",) if schema != "legacy-dec15" else ())
    if path is None:
        return {"status": "MISSING", "missing_fields": list(fields)}
    require(path.stat().st_size <= 1_000_000, "metadata exceeds size limit")
    raw = path.read_bytes()
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f"duplicate metadata key: {key}")
            result[key] = value
        return result
    try:
        m = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object,
                       parse_constant=lambda value: (_ for _ in ()).throw(Invalid(f"invalid metadata constant: {value}")))
    except (ValueError, UnicodeError) as exc:
        raise Invalid(f"unreadable metadata: {exc}") from exc
    require(isinstance(m, dict), "metadata must be an object")
    missing = [k for k in fields if k not in m or m[k] in (None, "", [], {})]
    if "expected_periods_per_mode" not in missing:
        require(type(m["expected_periods_per_mode"]) is int and m["expected_periods_per_mode"] == count,
                "metadata period count does not match capture")
    if "capture_sha256" not in missing:
        require(m["capture_sha256"] == [c.digest for c in captures],
                "metadata capture digests do not match input bytes/order")
    if "source_commit" not in missing and schema == "legacy-dec15":
        require(m["source_commit"] == REVISION, "legacy metadata does not identify pinned commit")
    if schema != "legacy-dec15" and "producer_patch_sha256" not in missing:
        require(m["producer_patch_sha256"] == CANDIDATE_PATCH_SHA256,
                "incorrect corrective proposal patch digest")
    if "process_exit_codes" not in missing:
        expected = [0, 0] if schema == "legacy-dec15" else [int(producer_verdicts[0] == "FAIL")]
        codes = m["process_exit_codes"]
        require(isinstance(codes, list) and all(type(x) is int for x in codes) and codes == expected,
                "metadata exit codes incompatible with producer semantics")
    # Presence is not authenticity. Sidecar cannot recover legacy missing signals.
    return {"status": "INCOMPLETE" if missing else "PRESENT_UNAUTHENTICATED",
            "missing_fields": missing, "capture_digest_bound": "capture_sha256" not in missing,
            "metadata_sha256": hashlib.sha256(raw).hexdigest(),
            "note": "Only count, capture digests, legacy commit, candidate patch identity and exit-code consistency checked; other fields are declarations."}


def verify(paths: list[Path], metadata: Path | None = None,
           expected_count: int | None = None) -> dict:
    require(1 <= len(paths) <= 2, "supply one paired/combined or two legacy captures")
    captures = [Lines(p) for p in paths]
    require(len({c.digest for c in captures}) == len(captures), "duplicate input captures")
    first_line = captures[0].peek() or ""
    failures = []
    head = {}
    if first_line.startswith("# pair:"):
        require(len(captures) == 1, "paired schema expects one capture")
        schema = "dec12-corrective-proposal"
        runs, head, failures = paired_run(captures[0])
        count = runs["idle"]["count"]
        verdicts = [head["producer_verdict"]]
        reference = head["reference_hash"]
    else:
        schema = "legacy-dec15"
        parsed = {}
        for c in captures:
            before = len(parsed)
            while c.peek() is not None:
                run = legacy_run(c)
                require(run.mode not in parsed, f"duplicate {run.mode} run")
                parsed[run.mode] = run
            require(len(parsed) > before, f"{c.path}: empty capture")
            if len(captures) == 2:
                require(len(parsed) == before + 1, "two-file mode requires one run per file")
        require(set(parsed) == set(MODES), "missing idle or loaded run")
        count = len(parsed["idle"].rows)
        require(len(parsed["loaded"].rows) == count, "unequal idle/loaded declared period counts")
        reference = parsed["idle"].rows[0].hash
        runs = {}
        for mode in MODES:
            runs[mode], errors = verify_legacy(parsed[mode], reference)
            failures.extend(errors)
        verdicts = [parsed[m].verdict for m in MODES]
    if expected_count is not None:
        require(expected_count == count, f"expected {expected_count} periods per mode; got {count}")
    md = metadata_report(metadata, captures, count, schema, verdicts)
    status = "FAIL" if failures else ("INCOMPLETE" if schema == "legacy-dec15" else "PASS")
    limitations = [
        "CSV and sidecar are not authenticated execution evidence; no QNX target run is established.",
        "A finite capture cannot establish a worst-case timing bound or hardware WCET.",
        "Cycle-counter work time alone cannot establish scheduler compliance or CPU saturation.",
    ]
    if schema == "legacy-dec15":
        limitations.extend([
            "First-sample anchored grid, integer-truncated cycles-per-period and rounded decimal values prevent true release-relative jitter/deadline recovery.",
            "Work excludes output hashing and record overhead; start+work is only an inference-completion proxy on the reported grid.",
            "Negative legacy jitter is allowed; original threshold is a signed maximum, not absolute maximum.",
            "Only equality of reported 64-bit hashes is checked; raw output words are absent.",
            "Scheduler return codes, sleep/join success, load readiness and CPU contention are not established.",
        ])
    else:
        limitations.append("Corrective paired schema is from a local December 12 proposal, not the pinned main revision or an established approved deployment.")
    return dict(schema=schema, pinned_commit=REVISION,
                candidate_patch_sha256=CANDIDATE_PATCH_SHA256 if schema != "legacy-dec15" else None,
                period_ns=PERIOD,
                jitter_threshold_ns=LIMIT, periods_per_mode=count, trace_status=status,
                target_evidence="NOT_ESTABLISHED", failures=failures, modes=runs,
                reference_hash=reference, reference_matches_reported_host_benchmark=reference==EXPECTED_HASH,
                metadata=md, producer_header=head, limitations=limitations,
                captures=[{"path": c.path, "sha256": c.digest} for c in captures])


def json_default(obj):
    if isinstance(obj, Decimal):
        # Exact decimal strings, never lossy JSON floating point.
        return str(obj)
    raise TypeError(type(obj).__name__)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", nargs="+", type=Path, help="one combined/paired or two legacy serial captures")
    parser.add_argument("--metadata", type=Path, help="optional JSON sidecar (not authentication)")
    parser.add_argument("--expected-count", type=int, help="externally known periods per mode")
    args = parser.parse_args(argv)
    try:
        with localcontext() as ctx:
            ctx.prec = 80
            result = verify(args.captures, args.metadata, args.expected_count)
    except (Invalid, OSError, ArithmeticError) as exc:
        result = dict(trace_status="INVALID", target_evidence="NOT_ESTABLISHED", error=str(exc))
    print(json.dumps(result, indent=2, default=json_default, allow_nan=False))
    return {"PASS": 0, "FAIL": 1, "INCOMPLETE": 2, "INVALID": 2}[result["trace_status"]]


if __name__ == "__main__":
    sys.exit(main())
