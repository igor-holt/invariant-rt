/* test_stats.c — host harness for jitter statistics.
 * Synthetic samples with known answers. Exit 0 = pass, 1 = fail. */

#include <math.h>
#include <stdio.h>
#include "stats.h"

static int failures = 0;

#define CHECK(cond, ...) do { \
    if (!(cond)) { failures++; printf("FAIL: "); printf(__VA_ARGS__); printf("\n"); } \
} while (0)

int main(void)
{
    /* Samples: jitter ns around a 1,000,000 ns (1 ms) period. */
    double s[] = { -500.0, 0.0, 500.0, 1000.0, -1000.0, 2000000.0 };
    jitter_stats_t st;
    int rc = jitter_stats(s, 6, 1000000.0, &st);
    printf("stats: rc=%d count=%zu min=%.0f max=%.0f mean=%.1f rms=%.1f misses=%zu\n",
           rc, st.count, st.min_ns, st.max_ns, st.mean_ns,
           st.rms_jitter_ns, st.deadline_misses);
    CHECK(rc == 0, "jitter_stats returned %d", rc);
    CHECK(st.min_ns == -1000.0, "min %.0f, want -1000", st.min_ns);
    CHECK(st.max_ns == 2000000.0, "max %.0f, want 2000000", st.max_ns);
    CHECK(fabs(st.mean_ns - 333333.333) < 1.0, "mean %.1f", st.mean_ns);
    CHECK(st.deadline_misses == 1, "misses %zu, want 1", st.deadline_misses);
    CHECK(jitter_stats(NULL, 0, 1000000.0, &st) == -1, "empty input not rejected");

    printf(failures ? "RESULT: %d FAILURES\n" : "RESULT: ALL PASS\n", failures);
    return failures ? 1 : 0;
}
