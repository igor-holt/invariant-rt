/* fixedpoint.h — portable Q24 fixed-point core for InvariantRT.
 *
 * Q24: int32_t with 24 fractional bits. Range about [-128, 128).
 * All arithmetic is integer-only: no floating point anywhere in the hot
 * path, so identical inputs give bit-identical outputs on every run,
 * on every platform. That is the determinism claim; the host tests prove it.
 *
 * Portable C11, no QNX headers. Compiles with plain gcc on Linux.
 */

#ifndef INVARIANT_RT_FIXEDPOINT_H
#define INVARIANT_RT_FIXEDPOINT_H

#include <stdint.h>

typedef int32_t q24_t;

#define Q24_ONE   ((q24_t)(1 << 24))
#define Q24_SCALE 24

/* Multiply with round-to-nearest (ties away from zero). Deterministic. */
static inline q24_t q24_mul(q24_t a, q24_t b)
{
    int64_t p = (int64_t)a * (int64_t)b;
    if (p >= 0)
        p += (int64_t)1 << 23;
    else
        p -= (int64_t)1 << 23;
    return (q24_t)(p >> 24);
}

/* Divide: a / b, Q24 result. b must be nonzero. Deterministic. */
static inline q24_t q24_div(q24_t a, q24_t b)
{
    int64_t n = ((int64_t)a) << 24;
    if ((n >= 0) != (b >= 0))
        n -= b / 2;
    else
        n += b / 2;
    return (q24_t)(n / b);
}

/* 2^x for x in Q24, x clamped to [-8, 8]. Degree-5 Taylor on t = f*ln2
 * after range reduction (integer part via shift). Max error is measured
 * by the host test against libm; exactness across runs is exact by
 * construction (integer math only). */
q24_t q24_exp2(q24_t x);

/* Sigmoid via exp2: 1 / (1 + 2^(-x/ln2)). Deterministic. */
q24_t q24_sigmoid(q24_t x);

/* Tiny MLP: 4 inputs -> 8 hidden (sigmoid) -> 2 outputs (linear).
 * Weights are fixed Q24 constants (see fixedpoint.c). out[2] in Q24. */
void mlp_infer(const q24_t in[4], q24_t out[2]);

/* FNV-1a 64-bit hash of the output words. The determinism check compares
 * this hash across runs and under load; it must never change. */
uint64_t mlp_output_hash(const q24_t out[2]);

#endif /* INVARIANT_RT_FIXEDPOINT_H */
