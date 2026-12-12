/* test_fixedpoint.c — host harness for the Q24 core.
 * Checks: (1) exp2 accuracy vs libm, (2) MLP output is bit-identical across
 * repeated runs (the determinism claim), (3) different inputs change the hash.
 * Exit 0 = pass, 1 = fail. Prints measured numbers, never just PASS. */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include "fixedpoint.h"

static int failures = 0;

#define CHECK(cond, ...) do { \
    if (!(cond)) { failures++; printf("FAIL: "); printf(__VA_ARGS__); printf("\n"); } \
} while (0)

int main(void)
{
    /* (1) exp2 accuracy vs libm over [-8, 7): 2^7 = 128 is the Q24 ceiling. */
    double max_rel_err = 0.0, worst_x = 0.0;
    int i;
    for (i = -800; i <= 699; i++) {
        double x = i / 100.0;
        q24_t qx = (q24_t)(x * (1 << 24));
        double got = (double)q24_exp2(qx) / (1 << 24);
        double want = pow(2.0, x);
        double rel = fabs(got - want) / want;
        if (rel > max_rel_err) {
            max_rel_err = rel;
            worst_x = x;
        }
    }
    printf("exp2: max rel err %.3e at x=%.2f (want < 2e-5; Q24 quantization floor near x=-8 is ~1.3e-5)\n", max_rel_err, worst_x);
    CHECK(max_rel_err < 2e-5, "exp2 max rel err %.3e exceeds 2e-5", max_rel_err);

    /* (2) Bit-identical outputs across 10,000 repeated inferences. */
    q24_t in[4] = { (q24_t)(0.5 * (1 << 24)), (q24_t)(-0.25 * (1 << 24)),
                    (q24_t)(0.75 * (1 << 24)), (q24_t)(-1.0 * (1 << 24)) };
    q24_t out[2];
    mlp_infer(in, out);
    uint64_t h0 = mlp_output_hash(out);
    int identical = 1;
    for (i = 0; i < 10000; i++) {
        q24_t o[2];
        mlp_infer(in, o);
        if (mlp_output_hash(o) != h0 || o[0] != out[0] || o[1] != out[1])
            identical = 0;
    }
    printf("mlp: 10000 runs, hash 0x%016llx, bit-identical=%d\n",
           (unsigned long long)h0, identical);
    CHECK(identical, "MLP outputs not bit-identical across runs");

    /* (3) Different inputs change the output (sanity: the kernel responds). */
    q24_t in2[4] = { (q24_t)(0.5 * (1 << 24)), (q24_t)(-0.25 * (1 << 24)),
                     (q24_t)(0.75 * (1 << 24)), (q24_t)(0.5 * (1 << 24)) };
    q24_t out2[2];
    mlp_infer(in2, out2);
    uint64_t h2 = mlp_output_hash(out2);
    printf("mlp: input change -> hash 0x%016llx (differs=%d)\n",
           (unsigned long long)h2, h2 != h0);
    CHECK(h2 != h0, "MLP hash did not change with input");

    /* (4) Sigmoid sanity: sigmoid(0) ~ 0.5, monotone. */
    double s0 = (double)q24_sigmoid(0) / (1 << 24);
    double s1 = (double)q24_sigmoid((q24_t)(2.0 * (1 << 24))) / (1 << 24);
    double sm1 = (double)q24_sigmoid((q24_t)(-2.0 * (1 << 24))) / (1 << 24);
    printf("sigmoid: s(-2)=%.4f s(0)=%.4f s(2)=%.4f\n", sm1, s0, s1);
    CHECK(fabs(s0 - 0.5) < 1e-4, "sigmoid(0)=%.4f, want 0.5", s0);
    CHECK(sm1 < s0 && s0 < s1, "sigmoid not monotone");

    printf(failures ? "RESULT: %d FAILURES\n" : "RESULT: ALL PASS\n", failures);
    return failures ? 1 : 0;
}
