# Dave Face · GPU 얼굴 등록과 인식

## 목차

[시작하기](#시작하기) · [얼굴 등록](#얼굴-등록) · [인식 원리](#인식-원리) · [계정 관리](#계정-관리) · [데이터 보관](#데이터-보관) · [설치와 실행](#설치와-실행) · [WorkGate와 API](#workgate와-api) · [문제 해결](#문제-해결) · [검증](#검증)

## 시작하기

**WorkGate → Dave Face → UI**를 연다. 등록한 사람이 카메라를 보면 사용자 ID와 자기소개가 표시된다. 카메라는 일반 RGB 카메라를 사용한다. 원본 사진과 영상은 저장하지 않는다.

| 하려는 일 | 화면 | 필요한 권한 |
|---|---|---|
| 처음 등록하고 바로 확인하기 | [얼굴 등록](http://127.0.0.1:3013/admin) | 일반 UI |
| 카메라나 사진으로 등록된 사람 찾기 | [얼굴 인식](http://127.0.0.1:3013/) | 일반 UI |
| 등록 없이 사진 두 장 또는 사진과 카메라 화면 비교하기 | [사진 비교](http://127.0.0.1:3013/compare) | 일반 UI |
| ID 검색, 등록 방식 확인, 정보 수정, 삭제 | [계정 관리](http://127.0.0.1:3013/accounts) | 관리자 API 토큰 |
| 에이전트나 앱에 연결하기 | [API 안내서](apps/api/dave_face/api-help.md) | 모든 `/api/*` 호출에 토큰 필요 |

표의 화면 링크는 서버가 실행 중인 기기에서 열린다. 다른 기기에서는 HTTPS로 WorkGate에 로그인해 카드의 **UI**를 누른다. 일반 UI에는 Dave Face 토큰을 입력하지 않는다. 공용 기기에서는 사용 후 WorkGate에서 로그아웃한다.

## 얼굴 등록

1. **얼굴 등록**에서 새 ID와 자기소개를 입력하고 **등록 시작**을 누른다. 자기소개는 선택 사항이며 200자까지 쓸 수 있다.
2. 정면을 잠시 보고 고개만 좌우로 살짝 돌린다. 양쪽 중 어느 쪽부터 움직여도 된다. 화살표는 아직 장면이 부족한 쪽을 가리킨다. 기기에 설치된 한국어 음성을 브라우저가 지원하면 **음성 안내**를 켤 수 있다.
3. 원형 표시가 가득 차면 카메라가 꺼지고 자동으로 등록된다. 등록 직후 **카메라 켜기 → 촬영 후 확인**을 누르면 방금 등록한 ID와 일치하는지 확인할 수 있다.

**등록에는 서로 다른 장면 18개가 필요하다.** 첫 장은 정면이다. 정면은 첫 장을 포함해 최소 2장, 좌우는 각각 최소 3장이다. 대각선은 해당 좌우 방향으로 인정한다. 나머지 10장은 촬영 중 확인한 모습에서 고른다. 사진 한 장으로 할 수 있는 일은 인식과 비교다.

미리보기 원 안에서 눈·코·입이 보이면 얼굴이 중앙에서 조금 벗어나도 촬영한다. 서버가 밝기·거리·선명도와 얼굴 수를 확인하고 첫 정면과 같은 사람인지 대조한다. 촬영이 잠깐 끊겨도 확인한 장면은 유지한다. 취소하거나 탭을 벗어나거나 90초 동안 진행이 없으면 촬영을 중단하고 임시 장면을 버린다.

ID는 영문 대소문자를 구분한다. 카메라를 열기 전에 중복을 확인하며, 촬영 도중 다른 사람이 같은 ID를 먼저 등록해도 기존 정보는 유지된다. 관리자도 등록 요청으로 기존 ID를 덮어쓸 수 없다.

## 인식 원리

### 어느 사진으로 비교하나

새로 등록하면 장면마다 512차원 특징 벡터를 추출하고 아래 네 묶음의 평균을 각각 L2 정규화한다. 같은 장면은 통합과 해당 방향에 모두 기여할 수 있다.

| 저장하는 대표 특징값 | 평균에 포함하는 장면 |
|---|---|
| 통합 | 18장 전부. 위·아래로만 기울인 장면도 포함 |
| 정면 | 정면으로 판정된 장면 |
| 왼쪽 | 왼쪽, 왼쪽 위, 왼쪽 아래 |
| 오른쪽 | 오른쪽, 오른쪽 위, 오른쪽 아래 |

인식할 때는 새 사진 한 장에서 추출한 벡터를 각 계정의 네 벡터와 모두 비교한다. 사진의 방향을 미리 선택할 필요가 없다. 비교에는 코사인 유사도를 사용한다.

**계정 점수 = (통합 유사도 + 네 유사도 중 최고값) ÷ 2**

예를 들어 왼쪽을 보고 있는 사람의 점수가 다음과 같다면 A만 일치한다. 아래 숫자는 계산을 설명하기 위한 예시다.

| 계정 | 통합 | 정면 | 왼쪽 | 오른쪽 | 계정 점수 | 판정 |
|---|---:|---:|---:|---:|---:|---|
| A | 0.46 | 0.40 | 0.74 | 0.30 | **0.60** | 일치 |
| B | 0.22 | 0.18 | 0.62 | 0.16 | 0.42 | 미달 |

B는 왼쪽 유사도만 보면 0.62지만 통합 유사도를 함께 반영하면 0.42다. 반올림 전 계정 점수가 0.5 이상인 ID가 정확히 하나일 때만 ID와 소개를 반환한다. 두 개 이상이면 `ambiguous`, 없으면 `match: null`이다. **사진 비교**는 등록 DB를 조회하지 않고 두 사진의 코사인 유사도를 직접 비교한다.

### 기존 계정과의 호환성

| 계정 관리 표시 | API의 `template_mode` | 동작 |
|---|---|---|
| 방향별 | `multi_angle` | 0.3.0부터 신규 등록에 네 특징값을 사용한다. |
| 통합 | `combined` | 이전 GPU 계정이다. 기존 통합 벡터 하나의 유사도를 그대로 사용한다. |

기존 계정은 다시 등록하지 않아도 인식된다. 원본과 개별 장면의 벡터를 보관하지 않아 기존 통합 벡터에서 좌우 특징값을 복원할 수 없다. ID나 소개를 수정해도 등록 방식은 그대로다. 이전 버전으로 되돌릴 때는 신규 형식이 들어간 DB를 구버전 서버가 읽을 수 없다는 점에 유의한다.

### 모델과 해석

- [OpenCV YuNet 2023mar](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)으로 얼굴과 기준점 5개를 검출하고, 112×112 RGB로 정렬한다. 검출 가중치는 [MIT](https://raw.githubusercontent.com/opencv/opencv_zoo/main/models/face_detection_yunet/LICENSE)로 공개됐다.
- [fal AuraFace-v1](https://huggingface.co/fal/AuraFace-v1)의 `glintr100.onnx`로 512차원 특징 벡터를 추출하고 L2 정규화한다. ArcFace 기반 ResNet100 모델로 [Apache 2.0](https://huggingface.co/fal/AuraFace-v1/blob/main/LICENSE.md) 가중치만 사용한다. [InsightFace Model Zoo](https://raw.githubusercontent.com/deepinsight/insightface/master/model_zoo/README.md)의 기본 가중치는 비상업 연구 용도로 제한돼 제외했다.
- 두 추론 모두 ONNX Runtime의 `CUDAExecutionProvider`에서 실행한다. CUDA 초기화에 실패하면 `/api/health`가 503을 반환한다. 정렬, 후처리와 DB 대조는 CPU에서 실행한다.
- `MATCH_THRESHOLD = 0.5`는 [서버](apps/api/dave_face/web.py)의 초기 기준이다. 0.60을 일치 확률 60%로 해석하지 않는다. 방향별 점수 결합과 기준값은 실제 카메라·조명·등록 인원별로 검증해야 한다.
- 깊이 측정이나 라이브니스 판별 기능이 없어 사진을 비춰도 일치할 수 있다. 출입 통제나 로그인용 단독 인증 수단으로 사용하지 않는다.

## 계정 관리

WorkGate의 Dave Face 카드에서 **토큰 복사**를 누르고 **UI → 계정 관리**에 붙여넣은 뒤 **목록 열기**를 누른다. localhost에서도 계정 관리는 관리자 API 토큰이 필요하다. 계정 관리 권한이 있는 사람에게만 토큰과 WorkGate의 토큰 복사 권한을 제공한다.

- **얼굴 확인**은 선택한 ID 하나만 일치할 때 성공한다. 다른 사람이 인식되면 그 사람의 ID·소개·유사도를 결과에서 숨긴다.
- **정보 수정**에서 ID와 자기소개를 바꿀 수 있다. 등록한 얼굴 특징값과 최초 등록 시각은 그대로 유지한다. 다른 계정이 사용 중인 ID로는 변경할 수 없다.
- **삭제**를 누르고 대상 ID를 확인하면 계정과 함께 얼굴 특징값과 소개를 삭제한다. 되돌릴 수 없다. 조회한 뒤 다른 관리자가 수정하거나 삭제한 계정은 목록을 다시 확인해야 수정·삭제할 수 있다.
- **잠그기**를 누르거나 탭을 벗어나면 토큰과 목록을 화면에서 지운다. 토큰은 브라우저 저장소나 주소에 남기지 않는다.

## 데이터 보관

| 위치 | 내용 |
|---|---|
| `localfiles/auraface-v1.db` | SQLite. 사용자 ID와 등록 시각은 평문, 특징 벡터와 자기소개는 한 레코드로 AES-256-GCM 암호화 |
| `~/.config/dave-face/template.key` | 첫 실행 때 생성하는 DB 암호화 키. 별도 보관하며 분실하면 등록 데이터를 복원할 수 없다. |
| `localfiles/admin-token` | 첫 실행 때 발급하는 관리자 API 토큰. 모든 계정의 조회·수정·삭제 권한을 갖는다. |

세 파일은 권한 `0600`으로 생성한다. [AES-GCM](https://cryptography.io/en/latest/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM)으로 레코드를 암호화할 때 모델과 사용자 ID를 함께 검증한다. DB와 키를 모두 읽을 수 있는 계정은 복호화가 가능하다. 특징값은 개인을 다시 구분할 수 있는 생체정보다. 동의한 사람만 등록하고 목적이 끝나면 해당 ID를 삭제한다.

사진은 브라우저에서 JPEG로 변환하고 서버에서 메모리로 처리한다. 브라우저의 미리보기와 비교 기준 사진은 화면을 비우거나 닫으면 해제한다. 등록이 끝나면 등록 사진도 해제한다. API에서 사진이나 특징 벡터를 반환하지 않는다. [Werkzeug 업로드 스트림](https://werkzeug.palletsprojects.com/en/stable/wrappers/#werkzeug.wrappers.Request._get_file_stream)을 메모리로 고정하고 [nginx 요청 버퍼링](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_request_buffering)을 껐다. 앞단에 프록시를 추가할 때도 요청 본문 기록과 임시 파일 저장을 차단한다.

## 설치와 실행

Linux, CUDA 13 호환 NVIDIA GPU 및 드라이버, `uv`, Node.js 24와 pnpm 11을 사용한다. `apps/api/uv.lock`에 Linux x86_64와 ARM64용 패키지를 고정했다. 가중치는 버전을 고정한 원본에서 내려받아 SHA-256으로 검증한다.

```bash
bash scripts/setup-venv.sh
bash scripts/fetch-onnx.sh
pnpm install --frozen-lockfile
pnpm build
apps/api/run-web.sh
```

기본 주소는 `127.0.0.1:3013`이다. PM2로 관리할 때는 위 마지막 줄을 생략하고 처음 한 번만 아래 명령으로 등록한다. 단일 Gunicorn 워커와 추론 스레드 하나가 두 모델을 공유한다.

```bash
env -i HOME="$HOME" USER="$USER" LANG="$LANG" PATH="$NVM_BIN:/usr/bin:/bin" pm2 start deploy/ecosystem.config.cjs --only dave-face
```

이미 실행 중인 서버를 갱신할 때는 의존성과 빌드를 확인하고 `pm2 restart dave-face`를 실행한다. `curl -fsS http://127.0.0.1:3013/healthz`가 `ok: true`와 새 버전을 반환하는지 확인한다.

다른 기기에서 브라우저로 접속하려면 HTTPS 또는 SSH 포트 포워딩으로 연결한 localhost를 사용한다. nginx 경로 예시는 `deploy/nginx-dave-face.conf`이며 접두사는 `/dave-face/`다. 토큰과 입력 사진을 평문 HTTP로 전송하지 않는다. 외부 접속 경로는 설치할 때 자동으로 열리지 않는다.

기존 Raspberry Pi 5 + Hailo-10H 코드는 `halo` 브랜치, Jetson 코드는 `jetson` 브랜치에 있다. 모델이 달라 과거 `dave_face.db`의 특징 벡터는 사용하지 않는다. 기존 파일을 유지하고 GPU 서비스에 새로 등록한다.

## WorkGate와 API

WorkGate 카드에는 **UI**, **API**, **토큰 복사**, **토큰 갱신**을 둔다. 다른 호스트에 설치할 때는 [등록 설정](deploy/workgate.json)의 `checkout`과 `ui.token.file`을 해당 호스트의 실제 절대 경로로 변경한다. 운영용 QR에는 토큰을 넣지 않는다.

일반 화면은 같은 출처의 `/ui/*` 경로를 사용한다. 원격 UI 요청에는 nginx가 WorkGate 세션 쿠키만 전달한다. Dave Face는 이 호스트의 `127.0.0.1:3008/api/auth`로 로그인 상태를 확인한다. 세션을 확인할 수 없으면 접근을 거부한다. 이 호스트에서 실행되는 프로그램과 SSH 포트 포워딩 사용자는 로컬 UI 접근 권한을 가진다. 계정 목록 조회·수정·삭제는 쿠키 없이 Bearer 토큰으로 `/api/users`와 `/api/users/<user_id>`를 호출한다.

이 DGX의 nginx는 브랜치를 바꿔도 프록시 대상이 바뀌지 않도록 `deploy/nginx-dave-face.conf`의 사본인 `localfiles/deploy/nginx-dave-face.conf`를 읽는다. 설정을 변경하면 사본을 갱신하고 `sudo nginx -t`로 검증한 뒤 nginx를 다시 로드한다. 평문 외부 포트 22030에서는 `/dave-face/healthz`만 허용한다.

- **토큰 갱신**을 확인하면 기존 API 토큰은 즉시 만료된다. 계정 관리 화면은 다음 요청이나 15초 간격의 권한 확인에서 인증이 거부되면 잠긴다. 일반 UI 사용, 등록 정보, DB 암호화 키에는 영향을 주지 않는다. WorkGate는 로컬 포트로만 갱신을 요청하고 교체된 파일을 다시 읽는다.
- 모든 `/api/*` 요청에 `Authorization: Bearer <token>` 또는 `X-Admin-Token: <token>` 중 하나가 필요하다. WorkGate의 상태 점검에는 `/healthz`를 사용한다.
- 카드의 **API** 버튼은 브라우저용 [API 안내](http://127.0.0.1:3013/help)를 연다. 에이전트는 `GET /api/help` 또는 프록시 경로 `GET /dave-face/api/help`에서 토큰으로 [같은 Markdown 문서](apps/api/dave_face/api-help.md)를 가져온다.

```bash
printf 'Authorization: Bearer %s\n' "$(cat localfiles/admin-token)" | curl --fail-with-body -sS -H @- http://127.0.0.1:3013/api/help
```

## 문제 해결

| 증상 | 확인할 내용 |
|---|---|
| 등록 원이 멈춘다 | 화살표가 가리키는 쪽으로 고개만 살짝 돌리고 잠시 멈춘다. 양쪽 눈과 입이 원 안에 들어오도록 한다. |
| 카메라가 열리지 않는다 | HTTPS 또는 localhost 접속과 브라우저 카메라 권한을 확인한다. |
| 이미 사용 중인 ID가 나온다 | 기존 계정 확인은 얼굴 인식에서, ID·소개 변경은 계정 관리에서 한다. |
| 여러 ID와 일치한다 | 관리자가 중복된 등록이 있는지 확인한다. 임의로 높은 점수의 ID를 선택하지 않는다. |
| API가 401을 반환한다 | Dave Face 카드의 현재 토큰을 한 종류의 인증 헤더로만 보낸다. 토큰을 자동 갱신하지 않는다. |
| 준비 상태가 계속 503이다 | `curl -i http://127.0.0.1:3013/healthz`와 `pm2 logs dave-face --lines 40 --nostream`으로 가중치 검증과 CUDA 초기화 결과를 확인한다. |

## 검증

`pnpm test`는 TypeScript 검사, Vite 빌드, GPU가 필요 없는 Python 테스트를 실행한다. 실제 GPU 검증은 임시 DB를 사용한다. 촬영에 동의한 한 사람의 사진 18장과 다른 사람의 사진 한 장을 준비한다. 등록 사진은 첫 장이 정면이고, 정면이 최소 2장, 좌우가 각각 최소 3장이어야 한다. 첫 정면의 80% 축소본으로 일치를 확인하고 다른 사람과 삭제 후 불일치를 확인한다.

```bash
apps/api/.venv/bin/python scripts/bench-gpu.py --scan scan-{01..18}.jpg --other other.jpg
```

인물별 실제 오인식률, 회전 각도 판정과 처리 속도는 운영 카메라와 조명에서 별도 측정이 필요하다.

화면·서버·배포 파일을 찾거나 작업을 이어갈 때는 [개발 인수인계](_forAI/README.md)를 참고한다.
