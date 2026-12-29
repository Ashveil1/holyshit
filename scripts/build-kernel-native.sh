#!/bin/sh
# Source -> IR kernel ELF using only the verified native toolchain.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
  printf '%s\n' 'usage: scripts/build-kernel-native.sh source.holy kernel.elf [fb-any]' >&2
  exit 2
fi
SOURCE=$1
OUTPUT=$2
# Optional driver argument, passed through verbatim: "fb-any" asks for an
# optional framebuffer request, for a program that lays itself out from
# whatever mode it is given. Without it the tag keeps the required 640x480x32
# the console and xkernel layouts depend on.
DRIVER_ARG=${3:-}
case "$SOURCE" in /*) ;; *) SOURCE="$(pwd)/$SOURCE" ;; esac
if [ ! -f "$SOURCE" ]; then
  printf '%s\n' "source not found: $SOURCE" >&2
  exit 1
fi
(cd "$ROOT/bootstrap" && sha256sum -c SHA256SUMS >&2)
export HSROOT="$ROOT"
export HSPATH="$ROOT:$ROOT/kernel:$ROOT/selfhost:$ROOT/selfhost/be${HSPATH:+:$HSPATH}"
WORK=$(mktemp -d "${TMPDIR:-/tmp}/holyshit-kernel.XXXXXXXX")
trap 'rm -rf -- "$WORK"' EXIT HUP INT TERM
"$ROOT/bootstrap/hs-hosted-x86_64" "$ROOT/selfhost/be/kernel_ir.holy" "$WORK/compiler"
if [ -n "$DRIVER_ARG" ]; then
  "$WORK/compiler" "$SOURCE" "$WORK/kernel.elf" "$DRIVER_ARG"
else
  "$WORK/compiler" "$SOURCE" "$WORK/kernel.elf"
fi
# Leave an existing output untouched if parsing or compilation failed.
mv -- "$WORK/kernel.elf" "$OUTPUT"
