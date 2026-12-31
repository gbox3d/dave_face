# Dave Face 저장소 안내

## 목차

- [실행 구조](#실행-구조)
- [작업별 파일](#작업별-파일)
- [준비와 실행](#준비와-실행)
- [변경 후 검증](#변경-후-검증)

## 실행 구조

`main`은 NVIDIA GPU에서 동작한다. 브라우저가 nginx의 `/dave-face/`로 접속하면 요청이 `127.0.0.1:3013`으로 전달된다. PM2 앱 `dave-face`가 [run-web.sh](../apps/api/run-web.sh)를 실행한다. Gunicorn 워커 하나에서 Flask `create_app()`이 요청을 받고 `InferenceEngine`의 전용 스레드가 두 ONNX 모델을 공유한다.

기존 Raspberry Pi 5 + Hailo-10H 구현은 `halo` 브랜치에, Jetson 구현은 `jetson` 브랜치에 있다.

## 작업별 파일

| 작업 | 먼저 확인할 파일 |
|---|---|
| 화면 경로·공통 메뉴·API 호출 | [vite.config.ts](../apps/web/vite.config.ts), [flow.tsx](../apps/web/src/flow.tsx), [api.ts](../apps/web/src/api.ts) |
| 얼굴 등록 `/admin` | [Admin.tsx](../apps/web/src/Admin.tsx), [scan.ts](../apps/web/src/scan.ts), [ScanView.tsx](../apps/web/src/ScanView.tsx), [capture.ts](../apps/web/src/capture.ts) |
| 얼굴 인식 `/`과 사진 비교 `/compare` | [Recognize.tsx](../apps/web/src/Recognize.tsx), [Compare.tsx](../apps/web/src/Compare.tsx), [Camera.tsx](../apps/web/src/Camera.tsx) |
| 계정 관리 `/accounts` | [Accounts.tsx](../apps/web/src/Accounts.tsx), [ProfileFields.tsx](../apps/web/src/ProfileFields.tsx) |
| 요청 인증·등록 검증·응답 | [web.py](../apps/api/dave_face/web.py) |
| GPU 추론·얼굴 정렬·촬영 방향 | [gpu.py](../apps/api/dave_face/gpu.py), [pipeline.py](../apps/api/dave_face/pipeline.py) |
| 암호화·저장·등록자 대조 | [db.py](../apps/api/dave_face/db.py) |
| 브라우저 `/help`와 에이전트 `GET /api/help` | 두 화면의 공통 원본 [api-help.md](../apps/api/dave_face/api-help.md) |
| PM2·프록시·WorkGate | [ecosystem.config.cjs](../deploy/ecosystem.config.cjs), [nginx-dave-face.conf](../deploy/nginx-dave-face.conf), [workgate.json](../deploy/workgate.json) |

## 준비와 실행

저장소 루트에서 실행한다. Linux, CUDA 13 호환 GPU와 드라이버, `uv`, Node.js 24, pnpm 11이 필요하다.

```bash
bash scripts/setup-venv.sh
pnpm install --frozen-lockfile
pnpm test
```

`pnpm test`는 TypeScript 검사와 Vite 빌드 후 GPU 없이 Python 테스트를 실행한다. 빌드 결과가 `apps/web/dist/`에 반영된다. API 코드만 검사할 때는 `pnpm test:api`를 쓴다.

```bash
bash scripts/fetch-onnx.sh
apps/api/run-web.sh
```

두 번째 명령은 포그라운드에서 서버를 실행한다. PM2가 이미 같은 포트를 사용하면 [운영 안내](../readme.md)에 따라 해당 앱만 재시작한다. 시작할 때 [SHA256SUMS](../models/onnx/SHA256SUMS)로 모델 파일을 검증한다.

## 변경 후 검증

- [테스트](../apps/api/tests/)에서 인식·등록 API는 `test_web.py`, 저장과 계정 수정은 `test_db.py`, 판정과 GPU 입력은 `test_pipeline.py`와 `test_gpu.py`, 추론 대기는 `test_engine.py`를 확인한다.
- 버전을 바꾸면 루트와 웹의 `package.json`, API의 `pyproject.toml`과 `dave_face.__version__`을 맞추고 `apps/api`에서 `uv lock`을 실행한다. `test_version_sync.py`가 `uv.lock`까지 다섯 곳의 버전을 대조한다.
- 실행 후 `curl -fsS http://127.0.0.1:3013/healthz`로 준비 상태와 버전을 확인한다. nginx를 거친 `/dave-face/healthz`와 WorkGate 카드의 상태도 확인한다.
- 실제 GPU 등록·인식은 [bench-gpu.py](../scripts/bench-gpu.py)로 임시 DB에서 검사한다. 동의받은 입력 18장과 다른 사람의 사진을 쓰는 명령은 [운영 안내](../readme.md)에 있다.
