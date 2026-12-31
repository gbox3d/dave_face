import { type ComponentType, useEffect, useState } from "react";
import { ApiError, type Analysis, type Health, fetchHealth, LOGIN_REQUIRED } from "./api";
import { Icon } from "./Icons";
import logo from "./logo.svg";

export const HINT = {
  ambiguous: "여러 ID와 일치합니다. 관리자에게 중복 등록 여부를 확인해 달라고 요청하세요.",
  no_face: "얼굴이 보이지 않습니다. 정면을 향한 얼굴을 화면에 맞추세요.",
  multiple_faces: "얼굴이 여러 개 보입니다. 한 사람만 나오도록 해 주세요.",
};

export function describe(error: unknown): string {
  if (error instanceof ApiError) {
    const reference = error.body?.field === "reference";
    switch (error.message) {
      case "no_face": return reference ? "기준 사진에서 얼굴을 찾지 못했습니다. 기준 사진을 바꾸세요." : HINT.no_face;
      case "multiple_faces": return reference ? "기준 사진에 여러 명이 있습니다. 기준 사진을 바꾸세요." : HINT.multiple_faces;
      case "frame_missing": return "사진이 없습니다.";
      case "invalid_frame": return "사진 형식이나 크기를 확인하세요.";
      case "invalid_user_id": return "ID는 한글, 영문, 숫자, _ 또는 -로 1~32자까지 입력하세요.";
      case "invalid_introduction": return "자기소개는 200자 이내로 입력하세요.";
      case "user_id_taken": return "이미 사용 중인 ID입니다. 다른 ID를 입력하세요.";
      case "unknown_user": case "profile_changed": return "계정이 변경되었거나 삭제되었습니다. 목록을 새로고침하고 다시 확인하세요.";
      case "face_changed": return "촬영한 얼굴이 서로 일치하지 않습니다. 한 사람만 화면에 들어오도록 다시 스캔하세요.";
      case "incomplete_scan": case "invalid_frame_count": return "확인하지 못한 방향이 있습니다. 고개를 천천히 돌려 다시 스캔하세요.";
      case "duplicate_frame": return "같은 장면이 반복됐습니다. 카메라가 멈추지 않았는지 확인하고 다시 시작하세요.";
      case "unavailable": case "busy": return "얼굴 인식 엔진 준비 중입니다. 잠시 후 다시 시도하세요.";
    }
    return `요청이 실패했습니다 (HTTP ${error.status}).`;
  }
  if (error instanceof DOMException) {
    if (error.name === "NotAllowedError") return "카메라 사용 권한을 허용하세요.";
    if (error.name === "NotFoundError") return "카메라를 찾지 못했습니다. 카메라를 연결하거나 사진 한 장을 선택하세요.";
    if (error.name === "NotReadableError") return "카메라를 사용할 수 없습니다. 다른 앱에서 카메라를 닫고 다시 시도하세요.";
    if (error.name === "TimeoutError") return "서버 응답이 없습니다.";
    return "카메라를 열지 못했습니다. 기기 연결을 확인하거나 사진을 선택하세요.";
  }
  if (error instanceof Error && error.message === "insecure") return "카메라를 사용하려면 HTTPS나 localhost로 접속하세요.";
  if (error instanceof TypeError) return "서버에 연결할 수 없습니다.";
  return error instanceof Error ? error.message : String(error);
}

function useHealth() {
  const [health, setHealth] = useState<Health | null>(null);
  useEffect(() => {
    let timer = 0;
    let alive = true;
    const tick = async () => {
      const next = await fetchHealth().catch(() => null);
      if (!alive) return;
      setHealth(next);
      timer = window.setTimeout(tick, next?.ok ? 10000 : 2000);
    };
    void tick();
    return () => { alive = false; clearTimeout(timer); };
  }, []);
  return health;
}

// 기존 QR을 열어도 주소와 이 탭에 이전 인증 정보를 남기지 않는다.
function clearLegacyHash() {
  if (new URLSearchParams(location.hash.slice(1)).has("t")) {
    history.replaceState(null, "", location.pathname + location.search);
  }
}
clearLegacyHash();
try { sessionStorage.removeItem("dave-face-admin-token"); } catch { /* 탭 저장소가 차단된 경우 */ }

const pages = {
  scan: ["./", "얼굴 인식", "카메라나 사진으로 등록된 사람을 확인합니다."],
  add: ["admin", "얼굴 등록", "ID를 입력하고 등록을 시작하면 카메라가 자동으로 촬영합니다."],
  compare: ["compare", "사진 비교", "등록하지 않고 기준 사진과 다른 얼굴의 유사도를 확인합니다."],
  accounts: ["accounts", "계정 관리", "ID로 계정을 찾아 정보를 수정하거나 삭제합니다."],
  help: ["help", "API 안내", "에이전트와 앱에서 Dave Face를 연동하는 방법입니다."],
};
type PageName = keyof typeof pages;
export interface PageProps { ready: boolean }

export function Page({ page, Content }: { page: PageName; Content: ComponentType<PageProps> }) {
  const health = useHealth();
  const [loginRequired, setLoginRequired] = useState(false);

  useEffect(() => {
    // 세션이 만료되면 카메라를 닫고 목록과 사진을 화면에서 지운다.
    const login = () => setLoginRequired(true);
    const restore = (event: PageTransitionEvent) => { if (event.persisted) location.reload(); };
    window.addEventListener(LOGIN_REQUIRED, login);
    window.addEventListener("pageshow", restore);
    window.addEventListener("hashchange", clearLegacyHash);
    return () => {
      window.removeEventListener(LOGIN_REQUIRED, login);
      window.removeEventListener("pageshow", restore);
      window.removeEventListener("hashchange", clearLegacyHash);
    };
  }, []);

  return (
    <>
      <header>
        <div className="wrap top">
          <a className="brand" href="./"><img width="34" height="34" src={logo} alt="" />Dave Face</a>
          <nav aria-label="주 메뉴">
            {(["scan", "add", "compare", "accounts"] as const).map(key =>
              <a key={key} href={pages[key][0]} aria-current={key === page ? "page" : undefined}>
                <Icon name={key} />{pages[key][1]}
              </a>)}
          </nav>
          <span className={`health ${health?.ok ? "ok" : ""}`} role="status">
            {health?.ok ? "GPU 연결됨" : !health ? "서버 연결 중" : "GPU 사용 불가"}
          </span>
        </div>
      </header>
      <main className="wrap">
        <div className="heading">
          <h1>{pages[page][1]}</h1>
          <p>{pages[page][2]}</p>
          {page !== "help" && !window.isSecureContext && (
            <p className="error" role="alert">이 기능을 사용하려면 HTTPS나 localhost로 접속하세요.</p>
          )}
        </div>
        {loginRequired ? (
          <p role="alert" className="panel login-required">
            <a href="/gate/">WorkGate</a>에서 로그인한 뒤 UI를 다시 여세요.
          </p>
        ) : <Content ready={window.isSecureContext && !!health?.ok} />}
      </main>
      <footer className="wrap">
        <span><Icon name="shield" />얼굴 사진은 저장하지 않습니다. 등록한 얼굴의 특징값은 암호화해 보관합니다.</span>
        <span>
          <a href={pages.help[0]} aria-current={page === "help" ? "page" : undefined}>{pages.help[1]}</a>
          {health && `Dave Face v${health.version}`}
        </span>
      </footer>
    </>
  );
}

export function Metrics({ reply }: { reply: Analysis | null }) {
  return (
    <dl className="metrics">
      <div><dt>유사도</dt><dd>{reply?.score?.toFixed(3) ?? "—"}</dd></div>
      <div><dt>일치 기준</dt><dd>{reply?.threshold ?? "—"}</dd></div>
      <div><dt>GPU 처리</dt><dd>{reply ? `${reply.gpu_ms} ms` : "—"}</dd></div>
    </dl>
  );
}
