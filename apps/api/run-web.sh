#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -x "$HERE/.venv/bin/gunicorn" ]]; then
    echo "먼저 scripts/setup-venv.sh 를 실행하세요" >&2
    exit 2
fi
umask 077
ulimit -c 0
# GPU 세션은 fork 이후 한 워커에서만 생성한다. 요청 URL에는 사용자 ID가 올 수 있다.
(cd "$HERE/../../models/onnx" && sha256sum --check SHA256SUMS)
exec "$HERE/.venv/bin/gunicorn" \
    --chdir "$HERE" \
    --bind "127.0.0.1:${DAVE_FACE_PORT:-3013}" \
    --workers 1 --threads 4 --timeout 60 --graceful-timeout 15 \
    --no-control-socket --error-logfile - \
    'dave_face.web:create_app()'
