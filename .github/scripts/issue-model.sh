#!/usr/bin/env bash
# BAAI/bge-small-zh-v1.5 (MIT), Xenova's ONNX export. Verify files before loading.
set -euo pipefail
mkdir -p "$1"
cd "$1"
base=https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/75c43b069aac4d136ba6bc1122f995fedcfd2781
cat > SHA256SUMS <<'SUMS'
48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26  tokenizer.json
69a0b846f4f116b5e6aabf9546ea6754d02264f3211a13a1bd69b31b8040749a  model.onnx
SUMS
if ! sha256sum -c --status SHA256SUMS 2>/dev/null; then
    curl -fsSL --retry 3 "$base/tokenizer.json" -o tokenizer.json
    curl -fsSL --retry 3 "$base/onnx/model.onnx" -o model.onnx
fi
sha256sum -c SHA256SUMS
