/* qnx_main.c — QNX layer for InvariantRT.
 *
 * STATUS: UNCOMPILED. Written against verified QNX 8.0 APIs
 * (ClockCycles + SYSPAGE_ENTRY(qtime)->cycles_per_sec, SCHED_FIFO
 * pthreads, clock_nanosleep absolute time) but never built — there is no
 * qcc on this machine until the SDP 8.0 toolchain lands (see DESIGN.md).
 * Do not claim it builds until Dec 10's qcc run says so.
 *
 * What it does: runs the fixed-point MLP as a 1 ms periodic SCHED_FIFO
 * task, records per-period start jitter / work duration / output hash,
 * and prints CSV + a determinism verdict. Two modes: idle and loaded
 * (a low-priority CPU-hog thread is the perturbation).
 */

#include <errno.h>
#include <inttypes.h>
#include <pthread.h>
#include <sched.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/neutrino.h>
#include <sys/syspage.h>

#include "fixedpoint.h"
#include "stats.h"

#define NSEC_PER_SEC 1000000000LL

typedef struct {
    uint64_t start_cycles; /* ClockCycles at period start */
    uint64_t work_cycles;  /* ClockCycles spent inside mlp_infer */
    uint64_t hash;         /* output hash for this period */
    int hash_mismatch;     /* hash != first period's hash */
} period_record_t;

static uint64_t g_cycles_per_sec;
static period_record_t *g_records;
static size_t g_periods;
static volatile int g_stop_load;
static uint64_t g_first_hash;

static double cycles_to_ns(uint64_t c)
{
    return (double)c * 1e9 / (double)g_cycles_per_sec;
}

/* Calibration: an empty ClockCycles() pair, so the report states its own
 * measurement floor. */
static void print_calibration(void)
{
    uint64_t a = ClockCycles();
    uint64_t b = ClockCycles();
    printf("# calibration: empty ClockCycles pair = %.1f ns\n",
           cycles_to_ns(b - a));
}

/* The perturbation: a low-priority busy loop. */
static void *load_thread(void *arg)
{
    volatile uint64_t sink = 0;
    (void)arg;
    while (!g_stop_load)
        sink += 1;
    return (void *)(uintptr_t)sink;
}

static void *worker_thread(void *arg)
{
    const q24_t in[4] = {
        (q24_t)(0.5 * (1 << 24)), (q24_t)(-0.25 * (1 << 24)),
        (q24_t)(0.75 * (1 << 24)), (q24_t)(-1.0 * (1 << 24)),
    };
    struct timespec next;
    size_t i;
    (void)arg;

    clock_gettime(CLOCK_MONOTONIC, &next);
    for (i = 0; i < g_periods; i++) {
        /* Advance to the next absolute deadline (1 ms period). */
        next.tv_nsec += 1000000;
        if (next.tv_nsec >= NSEC_PER_SEC) {
            next.tv_nsec -= NSEC_PER_SEC;
            next.tv_sec += 1;
        }
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);

        uint64_t t0 = ClockCycles();
        q24_t out[2];
        mlp_infer(in, out);
        uint64_t t1 = ClockCycles();

        g_records[i].start_cycles = t0;
        g_records[i].work_cycles = t1 - t0;
        g_records[i].hash = mlp_output_hash(out);
        if (i == 0)
            g_first_hash = g_records[i].hash;
        g_records[i].hash_mismatch = (g_records[i].hash != g_first_hash);
    }
    return NULL;
}

static int set_fifo(pthread_t th, int prio)
{
    struct sched_param sp;
    memset(&sp, 0, sizeof(sp));
    sp.sched_priority = prio;
    return pthread_setschedparam(th, SCHED_FIFO, &sp);
}

int main(int argc, char **argv)
{
    int loaded = 0;
    size_t i;
    pthread_t worker, load;
    double *jitter = NULL;
    jitter_stats_t st;
    size_t misses = 0, mismatches = 0;
    double max_work_ns = 0.0;

    if (argc > 1 && strcmp(argv[1], "loaded") == 0)
        loaded = 1;
    g_periods = (argc > 2) ? (size_t)atol(argv[2]) : 5000;

    g_cycles_per_sec = SYSPAGE_ENTRY(qtime)->cycles_per_sec;
    g_records = calloc(g_periods, sizeof(*g_records));
    jitter = malloc(g_periods * sizeof(*jitter));
    if (!g_records || !jitter) {
        fprintf(stderr, "out of memory\n");
        return 1;
    }

    printf("# invariant-rt: %s mode, %zu periods of 1 ms\n",
           loaded ? "loaded" : "idle", g_periods);
    print_calibration();

    if (pthread_create(&worker, NULL, worker_thread, NULL) != 0) {
        perror("worker create");
        return 1;
    }
    set_fifo(worker, 50);
    if (loaded) {
        if (pthread_create(&load, NULL, load_thread, NULL) != 0) {
            perror("load create");
            return 1;
        }
        set_fifo(load, 10);
    }

    pthread_join(worker, NULL);
    if (loaded) {
        g_stop_load = 1;
        pthread_join(load, NULL);
    }

    /* Jitter = start time minus the nominal 1 ms grid, in ns. */
    for (i = 0; i < g_periods; i++) {
        uint64_t nominal = g_records[0].start_cycles
            + i * (g_cycles_per_sec / 1000);
        jitter[i] = cycles_to_ns(g_records[i].start_cycles) -
                    cycles_to_ns(nominal);
        double w = cycles_to_ns(g_records[i].work_cycles);
        if (w > max_work_ns)
            max_work_ns = w;
        mismatches += (size_t)g_records[i].hash_mismatch;
    }
    if (jitter_stats(jitter, g_periods, 1000000.0, &st) != 0) {
        fprintf(stderr, "stats failed\n");
        return 1;
    }
    misses = st.deadline_misses;

    printf("# csv: period,start_jitter_ns,work_ns,hash,mismatch\n");
    for (i = 0; i < g_periods; i++)
        printf("%zu,%.1f,%.1f,0x%016" PRIx64 ",%d\n", i, jitter[i],
               cycles_to_ns(g_records[i].work_cycles),
               g_records[i].hash, g_records[i].hash_mismatch);

    printf("# summary: mean_jitter_ns=%.1f min=%.1f max=%.1f rms=%.1f\n",
           st.mean_ns, st.min_ns, st.max_ns, st.rms_jitter_ns);
    printf("# summary: max_work_ns=%.1f deadline_misses=%zu hash_mismatches=%zu\n",
           max_work_ns, misses, mismatches);
    printf("# verdict: %s (mismatches==0 && max_jitter<=100us && misses==0)\n",
           (mismatches == 0 && st.max_ns <= 100000.0 && misses == 0)
               ? "PASS" : "FAIL");
    return 0;
}
