/* stats.c — portable jitter statistics for InvariantRT. */

#include "stats.h"
#include <math.h>

int jitter_stats(const double *samples, size_t count, double period_ns,
                 jitter_stats_t *out)
{
    size_t i;
    double sum = 0.0, sumsq = 0.0;

    if (count == 0 || samples == NULL || out == NULL)
        return -1;

    out->count = count;
    out->min_ns = samples[0];
    out->max_ns = samples[0];
    out->deadline_misses = 0;

    for (i = 0; i < count; i++) {
        double s = samples[i];
        if (s < out->min_ns)
            out->min_ns = s;
        if (s > out->max_ns)
            out->max_ns = s;
        sum += s;
        sumsq += s * s;
        if (s > period_ns) /* started more than one full period late */
            out->deadline_misses++;
    }
    out->mean_ns = sum / (double)count;
    out->rms_jitter_ns = sqrt(sumsq / (double)count);
    return 0;
}
