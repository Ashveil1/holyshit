#!/bin/sh
# One rule for which kernels ask for a free framebuffer mode, used by the ISO
# build and by the test that compares its own build with the ISO's kernel.
# The console and xkernel layouts are fixed coordinates and must keep the
# required 640x480x32 tag; only the desktop lays itself out from any mode.
case "$1" in
  kgui|kguidisk|kguiusb|kguitop) echo fb-any ;;
  *) echo "" ;;
esac
