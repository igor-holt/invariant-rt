/* fixedpoint.c — portable Q24 fixed-point core for InvariantRT.
 * See fixedpoint.h. Integer arithmetic only.
 */

#include "fixedpoint.h"

/* ln(2) and Taylor coefficients, Q24. Computed once in Python from
 * math.log(2): round(c * 2^24). Never recomputed at runtime. */
#define LN2_Q24   ((q24_t)11629080)
#define INV2_Q24  ((q24_t)8388608)   /* 1/2  */
#define INV6_Q24  ((q24_t)2796203)   /* 1/6  */
#define INV24_Q24 ((q24_t)699051)    /* 1/24 */
#define INV120_Q24 ((q24_t)139810)   /* 1/120 */
#define INV720_Q24 ((q24_t)23301)    /* 1/720  */
#define INV5040_Q24 ((q24_t)3329)    /* 1/5040 */

q24_t q24_exp2(q24_t x)
{
    /* Clamp to [-8, 7): 2^7 = 128 is the Q24 ceiling (int32 max / 2^24),
     * so 2^8 = 256 is unrepresentable. Saturation handles the edge. */
    const q24_t lo = -(8 * Q24_ONE);
    const q24_t hi = 7 * Q24_ONE;
    if (x < lo)
        x = lo;
    if (x > hi)
        x = hi;

    /* Split x = n + f, n integer, f in [0, 1). */
    int32_t n = x >> 24; /* arithmetic shift; x may be negative */
    q24_t f = x - (n << 24); /* f in [0, 1) even for negative x */

    /* t = f * ln2 in [0, ln2). e^t = 1 + t + t^2/2 + ... + t^7/5040.
     * Degree 7 keeps max rel err < 1e-5 across [-8, 7) (measured). */
    q24_t t = q24_mul(f, LN2_Q24);
    q24_t t2 = q24_mul(t, t);
    q24_t t3 = q24_mul(t2, t);
    q24_t t4 = q24_mul(t2, t2);
    q24_t t5 = q24_mul(t4, t);
    q24_t t6 = q24_mul(t3, t3);
    q24_t t7 = q24_mul(t6, t);
    q24_t e = Q24_ONE
        + t
        + q24_mul(t2, INV2_Q24)
        + q24_mul(t3, INV6_Q24)
        + q24_mul(t4, INV24_Q24)
        + q24_mul(t5, INV120_Q24)
        + q24_mul(t6, INV720_Q24)
        + q24_mul(t7, INV5040_Q24);

    /* 2^x = 2^n * e. n in [-8, 8]; shift, saturating on the high side. */
    if (n >= 0) {
        int64_t r = (int64_t)e << n;
        if (r > 0x7FFFFFFFLL)
            return 0x7FFFFFFF;
        return (q24_t)r;
    }
    return (q24_t)(e >> (-n));
}

q24_t q24_sigmoid(q24_t x)
{
    /* sigmoid(x) = 1 / (1 + exp(-x)) = 1 / (1 + 2^(-x/ln2)).
     * -x/ln2 = -x * (1/ln2); 1/ln2 = 1.4426950408889634. */
    const q24_t inv_ln2 = (q24_t)24197919; /* round(1.4426950408889634 * 2^24) */
    q24_t neg = q24_mul(-x, inv_ln2);
    q24_t denom = Q24_ONE + q24_exp2(neg);
    return q24_div(Q24_ONE, denom);
}

/* Fixed weights, Q24, generated once from a seeded LCG in [-1, 1).
 * They never change: the kernel is a fixed function, not a trained model. */
static const q24_t W1[8][4] = {
    {5206106, -6549345, 5870705, -13194660},
    {556146, -346740, 3438396, -4363594},
    {-8164899, -4221745, 10924819, -10981697},
    {-6784308, 4816090, 9719205, 16368231},
    {10085485, -1199333, 1308577, 4210846},
    {-8388879, 6841348, 7257273, 16089940},
    {-5737080, -1830141, 6992796, 8049528},
    {-10979742, -16250230, 9481722, -15394564},
};
static const q24_t B1[8] = {
    1634648, -4266493, 947265, 255336, -1720496, -5324810, 2448755, 3633009,
};
static const q24_t W2[2][8] = {
    {-6545053, 15820199, 11225045, -3687902, 6874409, -12565591, 3615998, 1646722},
    {6706978, 13555555, -3460333, 11150577, 3975038, -16235197, -4194877, -13100705},
};
static const q24_t B2[2] = {1010871, -2177955};

void mlp_infer(const q24_t in[4], q24_t out[2])
{
    q24_t h[8];
    int i, j;
    for (i = 0; i < 8; i++) {
        int64_t acc = B1[i]; /* Q24 accumulator, int64 to avoid overflow */
        for (j = 0; j < 4; j++)
            acc += (int64_t)q24_mul(W1[i][j], in[j]);
        h[i] = q24_sigmoid((q24_t)acc);
    }
    for (i = 0; i < 2; i++) {
        int64_t acc = B2[i];
        for (j = 0; j < 8; j++)
            acc += (int64_t)q24_mul(W2[i][j], h[j]);
        out[i] = (q24_t)acc;
    }
}

uint64_t mlp_output_hash(const q24_t out[2])
{
    uint64_t h = 1469598103934665603ULL; /* FNV-1a offset basis */
    int i;
    for (i = 0; i < 2; i++) {
        uint32_t w = (uint32_t)out[i];
        int k;
        for (k = 0; k < 4; k++) {
            h ^= (uint64_t)((w >> (8 * k)) & 0xFF);
            h *= 1099511628211ULL; /* FNV-1a prime */
        }
    }
    return h;
}
