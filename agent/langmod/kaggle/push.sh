#!/bin/sh
# Push the hs ai language-module LoRA kernel to Kaggle, or check on it.
#
#   bash agent/langmod/kaggle/push.sh          push a new kernel version
#   bash agent/langmod/kaggle/push.sh status   current status
#   bash agent/langmod/kaggle/push.sh output   download the log and outputs
#
# The token is read from ~/.kaggle/access_token and never printed. The installed
# kaggle CLI ignores kaggle.json for writes and honours KAGGLE_API_TOKEN, so this
# sets that instead of relying on the file it documents.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
kernel=ashnex/hs-ai-langmod-lora

if [ -z "${KAGGLE_API_TOKEN:-}" ]; then
    if [ -r "$HOME/.kaggle/access_token" ]; then
        KAGGLE_API_TOKEN=$(cat "$HOME/.kaggle/access_token")
        export KAGGLE_API_TOKEN
    else
        echo "no Kaggle token: create one at kaggle.com (Settings, API, Create New Token)" >&2
        echo "and save it to ~/.kaggle/access_token" >&2
        exit 1
    fi
fi

PATH="$HOME/.local/bin:$PATH"
export PATH

case "${1:-push}" in
    push)
        kaggle kernels push -p "$here"
        kaggle kernels status "$kernel"
        ;;
    status)
        kaggle kernels status "$kernel"
        ;;
    output)
        out="${2:-/tmp/hs-ai-langmod-out}"
        mkdir -p "$out"
        kaggle kernels output "$kernel" -p "$out"
        echo "log in $out"
        ;;
    *)
        echo "usage: $0 [push|status|output]" >&2
        exit 2
        ;;
esac
