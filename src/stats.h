/* stats.h — portable jitter statistics for InvariantRT.
 * Reporting only (double precision); the determinism claim lives in the
 * output hash, not here. Portable C11, no QNX headers.
 */

#ifndef INVARIANT_RT_STATS_H
#define INVARIANT_RT_STATS_H

#include <stddef.h>
#include <stdint.h>

typedef struct {
    size_t count;
    double min_ns;
    double max_ns;
    double mean_ns;
    double rms_jitter_ns; /* RMS deviation from the nominal period */
    size_t deadline_misses;
} jitter_stats_t;

/* samples: per-period start-time jitter in ns (signed: actual - nominal).
 * period_ns: nominal period. Returns 0 on success, -1 if count == 0. */
int jitter_stats(const double *samples, size_t count, double period_ns,
                 jitter_stats_t *out);

#endif /* INVARIANT_RT_STATS_H */
