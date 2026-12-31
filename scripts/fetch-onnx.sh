#!/usr/bin/env bash
# 필요한 가중치 두 개만 고정된 리비전에서 받아 해시가 일치할 때 교체한다.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../models/onnx"

fetch_model() {
    local url="$1" name="${1##*/}" checksum
    checksum=$(awk -v name="$name" '$2 == name { print $1 }' SHA256SUMS)
    if [[ -f "$name" ]] && echo "$checksum  $name" | sha256sum --check --status; then
        return
    fi
    curl -fLsS --retry 3 "$url" -o "$name.tmp"
    echo "$checksum  $name.tmp" | sha256sum --check
    mv "$name.tmp" "$name"
}

fetch_model https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_detection_yunet/face_detection_yunet_2023mar.onnx
fetch_model https://huggingface.co/fal/AuraFace-v1/resolve/af6d057c9b0ec4071d4c49c80e3539258798b609/glintr100.onnx
sha256sum --check SHA256SUMS
