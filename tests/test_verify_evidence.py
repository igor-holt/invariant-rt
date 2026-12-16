"""Synthetic CPU regressions. No QNX measurements."""
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import verify_evidence as v

H = "0x3b882d9f59c61407"
W = (15282967, -2531558)
H2 = "0x6ae2de9a6f8104e7"

def legacy(mode, samples=None, hashes=None):
    samples = samples or [(0, 1000), (50000, 1000), (-200, 1200)]
    hashes = hashes or [H] * len(samples)
    js = [s for s, _ in samples]
    n = len(samples)
    mis = [int(h != hashes[0]) for h in hashes]
    misses = sum(j > v.PERIOD for j in js)
    verdict = "PASS" if not (sum(mis) or max(js) > v.LIMIT or misses) else "FAIL"
    return "\n".join([
      f"# invariant-rt: {mode} mode, {n} periods of 1 ms",
      "# calibration: empty ClockCycles pair = 20.0 ns", v.LEGACY_HEADER,
      *[f"{i},{j:.1f},{w:.1f},{hashes[i]},{mis[i]}" for i,(j,w) in enumerate(samples)],
      f"# summary: mean_jitter_ns={sum(js)/n:.1f} min={min(js):.1f} max={max(js):.1f} rms={math.sqrt(sum(j*j for j in js)/n):.1f}",
      f"# summary: max_work_ns={max(w for _,w in samples):.1f} deadline_misses={misses} hash_mismatches={sum(mis)}",
      f"# verdict: {verdict}{v.LEGACY_VERDICT}", ""])

def paired(idle=None, loaded=None, altered_words=False):
    idle = idle or [(50000, 60000), (100000, 120000), (0, 1000000)]
    loaded = loaded or idle
    n = len(idle)
    result = [f"# pair: {n} periods/mode, period_ns=1000000 jitter_limit_ns=100000 cpu_count=1 cycles_per_sec=1000000000",
              "# calibration: empty cycle pair=20.0 ns monotonic_resolution_ns=1",
              f"# reference_hash={H} reference_words={W[0]},{W[1]}", v.PAIR_HEADER]
    fail = False
    for mode, timing in [("idle", idle), ("loaded", loaded)]:
        words = (W[0]+1, W[1]) if mode == "loaded" and altered_words else W
        h = v.output_hash(words)
        hm, om = int(h != H), int(words != W)
        js = [j for j,_ in timing]
        misses = sum(end > v.PERIOD for _,end in timing)
        fail |= bool(misses or hm or om or max(js) > v.LIMIT)
        for i, (j,end) in enumerate(timing):
            result.append(f"{mode},{i},{j},{end},1000.0,{h},{words[0]},{words[1]},{int(end>v.PERIOD)},{hm},{om}")
        result.extend([
          f"# {mode}: count={len(timing)} min_jitter_ns={min(js):.1f} max_jitter_ns={max(js):.1f} mean={sum(js)/len(js):.1f} rms={math.sqrt(sum(j*j for j in js)/len(js)):.1f}",
          f"# {mode}: max_work_ns=1000.0 max_completion_ns={max(e for _,e in timing)} deadline_misses={misses} hash_mismatches={hm*len(timing)} output_mismatches={om*len(timing)} load_iterations={100 if mode == 'loaded' else 0} first_hash={h}"])
    result.append(f"# paired verdict: {'FAIL' if fail else 'PASS'}")
    return "\n".join(result) + "\n"

class TestVerifier(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.idle, self.loaded = legacy("idle"), legacy("loaded")
        self.good_pair = paired()

    def write(self, name, data):
        p = self.base / name
        p.write_bytes(data.encode("ascii") if isinstance(data, str) else data)
        return p

    def run_capture(self, *data, **kwargs):
        paths = [self.write(f"{i}.csv", s) for i,s in enumerate(data)]
        return v.verify(paths, **kwargs)

    def bad(self, *data, **kwargs):
        with self.assertRaises(v.Invalid):
            self.run_capture(*data, **kwargs)

    def test_legacy_pass_is_incomplete(self):
        r = self.run_capture(self.idle, self.loaded)
        self.assertEqual(r["trace_status"], "INCOMPLETE")
        self.assertEqual(r["modes"]["idle"]["mean_jitter_ns"], v.D(16600))
        self.assertEqual(r["modes"]["idle"]["max_work_ns"], v.D(1200))
        self.assertIsNone(r["modes"]["idle"]["actual_release_relative_completion_misses"])
        self.assertEqual(r["target_evidence"], "NOT_ESTABLISHED")

    def test_legacy_combined_and_crlf(self):
        r = self.run_capture((self.loaded+self.idle).replace("\n", "\r\n"))
        self.assertEqual(r["reference_hash"], H)
        self.assertEqual(r["trace_status"], "INCOMPLETE")

    def test_constant_but_cross_run_divergent(self):
        r = self.run_capture(self.idle, legacy("loaded", hashes=[H2]*3))
        self.assertEqual(r["trace_status"], "FAIL")
        self.assertEqual(r["modes"]["loaded"]["local_hash_mismatches"], 0)
        self.assertEqual(r["modes"]["loaded"]["idle_reference_hash_mismatches"], 3)

    def test_local_divergence(self):
        r = self.run_capture(self.idle, legacy("loaded", hashes=[H,H2,H]))
        self.assertEqual(r["trace_status"], "FAIL")
        self.assertEqual(r["modes"]["loaded"]["local_hash_mismatches"], 1)

    def test_inference_overrun_missed_by_producer(self):
        r = self.run_capture(self.idle, legacy("loaded", [(0,1000),(0,1000),(50000,960000)]))
        self.assertEqual(r["trace_status"], "FAIL")
        m = r["modes"]["loaded"]
        self.assertEqual(m["legacy_start_misses_on_printed_values"], 0)
        self.assertEqual(m["anchored_inference_completion_misses_on_printed_values"], 1)
        self.assertEqual(m["producer_verdict"], "PASS")

    def test_legacy_exact_threshold_is_ambiguous(self):
        r = self.run_capture(self.idle, legacy("loaded", [(0,1000),(100000,1000),(0,1000)]))
        self.assertEqual(r["modes"]["loaded"]["reported_grid_jitter_threshold"], "BOUNDARY_UNCERTAIN")
        self.assertEqual(r["trace_status"], "INCOMPLETE")

    def test_legacy_above_threshold(self):
        r = self.run_capture(self.idle, legacy("loaded", [(0,1000),(100000.1,1000),(0,1000)]))
        self.assertEqual(r["trace_status"], "FAIL")

    def test_legacy_start_deadline_boundary(self):
        r = self.run_capture(self.idle, legacy("loaded", [(0,1),(1000000,0),(0,1)]))
        self.assertEqual(r["modes"]["loaded"]["legacy_start_misses_possible_range"], [0,1])

    def test_legacy_signed_max_not_abs(self):
        r = self.run_capture(self.idle, legacy("loaded", [(0,1),(-150000,1),(0,1)]))
        self.assertEqual(r["trace_status"], "INCOMPLETE")
        self.assertEqual(r["modes"]["loaded"]["max_abs_jitter_ns"], v.D(150000))

    def test_legacy_falsified_flags(self):
        self.bad(self.idle, self.loaded.replace(f"{H},0", f"{H},1",1))

    def test_legacy_falsified_summary(self):
        self.bad(self.idle, self.loaded.replace("max_work_ns=1200.0", "max_work_ns=1.0"))

    def test_legacy_falsified_verdict(self):
        self.bad(self.idle, self.loaded.replace("# verdict: PASS", "# verdict: FAIL"))

    def test_missing_mode(self):
        self.bad(self.idle)

    def test_duplicate_run(self):
        self.bad(self.idle+self.idle+self.loaded)

    def test_truncated_and_missing_trailer(self):
        self.bad(self.idle, self.loaded[:-1])
        self.bad(self.idle, self.loaded.split("# verdict:")[0])

    def test_gap_duplicate_reorder(self):
        for replacement in ("0,", "2,", "3,"):
            with self.subTest(replacement=replacement):
                self.bad(self.idle, self.loaded.replace("\n1,", "\n"+replacement, 1))

    def test_schema_invalid_nans_hashes_and_flags(self):
        for old,new in [("50000.0","nan"),("50000.0","inf"),("1000.0","-1.0"),
                        (H,"0x123"),(H,"0xFFFFFFFFFFFFFFFF"),(f"{H},0",f"{H},2"),
                        (v.LEGACY_HEADER,v.LEGACY_HEADER+",other"),
                        ("3 periods","0 periods")]:
            with self.subTest(new=new):
                self.bad(self.idle, self.loaded.replace(old,new,1))

    def test_extra_rows_or_unknown_logs(self):
        self.bad(self.idle,self.loaded+"0,0.0,0.0,"+H+",0\n")
        self.bad(self.idle,self.loaded+"# unexpected target error\n")

    def test_count_mismatch(self):
        self.bad(self.idle,legacy("loaded",[(0,1)]))
        self.bad(self.idle,self.loaded,expected_count=5000)

    def test_pair_exact_deadline_and_jitter(self):
        r = self.run_capture(self.good_pair)
        self.assertEqual(r["trace_status"], "PASS")
        self.assertEqual(r["modes"]["idle"]["deadline_misses"], 0)
        self.assertEqual(r["modes"]["idle"]["max_jitter_ns"], v.D(100000))
        self.assertEqual(r["target_evidence"], "NOT_ESTABLISHED")
        self.assertEqual(v.output_hash(W), H)

    def test_pair_completion_overrun(self):
        # Put overrun at last sample to respect serial worker ordering.
        r = self.run_capture(paired(loaded=[(0,1000),(0,1000),(0,1000001)]))
        self.assertEqual(r["trace_status"], "FAIL")
        self.assertEqual(r["modes"]["loaded"]["deadline_misses"], 1)

    def test_pair_jitter_above_limit(self):
        r = self.run_capture(paired(loaded=[(0,1000),(100001,101001),(0,1000)]))
        self.assertEqual(r["trace_status"], "FAIL")

    def test_pair_changed_words_and_hash(self):
        r = self.run_capture(paired(altered_words=True))
        self.assertEqual(r["trace_status"], "FAIL")
        self.assertEqual(r["modes"]["loaded"]["output_mismatches"], 3)

    def test_pair_hash_collision_claim(self):
        # Same reported hash, altered raw words: hash recomputation rejects.
        self.bad(self.good_pair.replace(f",{H},{W[0]},{W[1]},", f",{H},{W[0]+1},{W[1]},",1))

    def test_pair_corrupt_flag_reference_summary_verdict(self):
        for old,new in [(",0,0,0\n",",1,0,0\n"),("reference_hash="+H,"reference_hash="+H2),
                        ("deadline_misses=0","deadline_misses=1"),("# paired verdict: PASS","# paired verdict: FAIL"),
                        ("load_iterations=100","load_iterations=1"),("jitter_limit_ns=100000","jitter_limit_ns=200000"),
                        ("cpu_count=1","cpu_count=2"),("monotonic_resolution_ns=1","monotonic_resolution_ns=0")]:
            with self.subTest(new=new):
                self.bad(self.good_pair.replace(old,new,1))

    def test_pair_invalid_time(self):
        self.bad(self.good_pair.replace("idle,0,50000,60000","idle,0,-1,60000"))
        self.bad(self.good_pair.replace("idle,0,50000,60000","idle,0,50000,49999"))
        self.bad(self.good_pair.replace("idle,0,50000,60000","idle,0,50000,1200000"))

    def test_pair_incomplete(self):
        self.bad(self.good_pair.split("# paired verdict:")[0])
        self.bad(self.good_pair+self.good_pair)

    def test_metadata_digest_mismatch(self):
        meta = self.write("meta.json",json.dumps({"capture_sha256":["0"*64]}))
        self.bad(self.good_pair, metadata=meta)

    def test_metadata_presence_no_authentication(self):
        meta = self.write("meta.json",json.dumps({"capture_sha256":[hashlib.sha256(self.good_pair.encode()).hexdigest()],
            "expected_periods_per_mode":3,"process_exit_codes":[0]}))
        r = self.run_capture(self.good_pair,metadata=meta)
        self.assertEqual(r["metadata"]["status"],"INCOMPLETE")
        self.assertTrue(r["metadata"]["capture_digest_bound"])
        self.assertEqual(r["target_evidence"],"NOT_ESTABLISHED")

    def test_cli_exit_and_json(self):
        script = Path(v.__file__)
        for expected, data in [(0,self.good_pair),(1,paired(altered_words=True)),(2,self.idle),(2,self.idle+self.loaded)]:
            p = self.write("test.csv",data)
            proc = subprocess.run([sys.executable,str(script),str(p)],capture_output=True,text=True)
            self.assertEqual(proc.returncode,expected,proc.stdout+proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["target_evidence"],"NOT_ESTABLISHED")

if __name__ == "__main__":
    unittest.main()
