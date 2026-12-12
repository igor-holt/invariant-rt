#!/bin/sh
# build-qnx.sh — cross-compile InvariantRT for QNX 8.0 x86_64.
# Requires: SDP 8.0 installed (see the Colab notebook), qnxsdp-env.sh sourced.
# NOT YET RUN: no qcc exists on this machine until the toolchain lands.
set -eu
: "${QNX_TARGET:-$HOME/qnx800}"
# shellcheck disable=SC1091
. "$QNX_TARGET/qnxsdp-env.sh"
qcc -Vgcc_ntox86_64 -O2 -std=c11 -Wall -Wextra -Isrc \
    -o invariant-rt src/qnx_main.c src/fixedpoint.c src/stats.c -lm
ls -lh invariant-rt
file invariant-rt
