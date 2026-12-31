// 페이지 기준 상대 경로라 /dave-face/ 아래와 API 포트 직접 접속 양쪽에서 동작한다.
const UI_BASE = new URL("ui/", document.baseURI).pathname;
export const LOGIN_REQUIRED = "dave-face-login-required";
const TIMEOUT_MS = 8000;

export interface Health { ok: boolean; version: string }
export interface Analysis { score: number | null; threshold: number; elapsed_ms: number; gpu_ms: number }
export interface RecognizeReply extends Analysis {
  status: "ok" | "no_face" | "multiple_faces" | "ambiguous";
  match: string | null;
  introduction: string | null;
}
export interface CompareReply extends Analysis { status: "ok"; same: boolean; score: number }
export interface Profile { user_id: string; introduction: string }
export interface User extends Profile { created_at: number; version: string; template_mode: "combined" | "multi_angle" }

export class ApiError extends Error {
  constructor(public status: number, public body: Record<string, unknown> | null) {
    super(typeof body?.error === "string" ? body.error : `HTTP ${status}`);
  }
}

async function request(path: string, init: RequestInit = {}) {
  const r = await fetch(UI_BASE + path, {
    cache: "no-store", signal: AbortSignal.timeout(TIMEOUT_MS), ...init,
    mode: "same-origin", credentials: "same-origin",
    headers: { "X-Dave-UI": "1", ...init.headers },
  });
  if (r.status === 401 || r.status === 403) window.dispatchEvent(new Event(LOGIN_REQUIRED));
  if (!r.ok) throw new ApiError(r.status, await r.json().catch(() => null));
  return r;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await request(path, init);
  return r.status === 204 ? null as T : r.json();
}

export async function fetchHelp(): Promise<string> {
  const r = await request("help");
  return r.text();
}

// 카메라를 열기 전과 사용 중에 브라우저 접근 권한과 GPU 상태를 함께 확인한다.
export async function fetchHealth(): Promise<Health> {
  if (window.isSecureContext) return call<Health>("status");
  const r = await fetch(new URL("healthz", document.baseURI), { credentials: "omit", cache: "no-store",
    signal: AbortSignal.timeout(TIMEOUT_MS) });
  return r.json();
}

export const recognize = (jpeg: Blob) =>
  call<RecognizeReply>("recognize", { method: "POST", headers: { "Content-Type": "image/jpeg" }, body: jpeg });

export function compare(reference: Blob, frame: Blob) {
  const form = new FormData();
  form.append("reference", reference, "reference.jpg");
  form.append("frame", frame, "frame.jpg");
  return call<CompareReply>("compare", { method: "POST", body: form });
}

export function checkFrame(frame: Blob, reference: Blob | undefined, signal: AbortSignal) {
  const form = new FormData();
  if (reference) {
    form.append("reference", reference, "center.jpg");
    form.append("frame", frame, "probe.jpg");
  }
  return call<{ status: string; pose?: string }>("enroll/check", {
    method: "POST", body: reference ? form : frame,
    signal: AbortSignal.any([signal, AbortSignal.timeout(TIMEOUT_MS)]),
  });
}

export function checkId(user_id: string, signal: AbortSignal) {
  return call<null>("enroll/id", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ user_id }),
    signal: AbortSignal.any([signal, AbortSignal.timeout(TIMEOUT_MS)]),
  });
}

export function enroll(profile: Profile, frames: Blob[]) {
  const form = new FormData();
  form.append("user_id", profile.user_id);
  form.append("introduction", profile.introduction);
  frames.forEach((frame, i) => form.append("frame", frame, `frame-${i}.jpg`));
  return call<Profile>("enroll", {
    method: "POST", body: form, signal: AbortSignal.timeout(45000),
  });
}

// 관리 요청에는 계정 관리 화면에서 입력받은 토큰만 사용한다.
export function accountApi(token: string) {
  const controller = new AbortController();
  async function send<T>(path: string, init: RequestInit = {}): Promise<T> {
    const r = await fetch(new URL("api/" + path, document.baseURI), {
      ...init, cache: "no-store", mode: "same-origin", credentials: "omit", redirect: "error",
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(TIMEOUT_MS)]),
      headers: { Authorization: `Bearer ${token}`, ...init.headers },
    });
    if (!r.ok) throw new ApiError(r.status, await r.json().catch(() => null));
    return r.status === 204 ? null as T : r.json();
  }
  return {
    close: () => controller.abort(),
    access: () => send<null>("access"),
    users: () => send<User[]>("users"),
    edit: (user: User, profile: Profile) => send<User>(`users/${encodeURIComponent(user.user_id)}`, {
      method: "PATCH", body: JSON.stringify(profile),
      headers: { "Content-Type": "application/json", "If-Match": `"${user.version}"` },
    }),
    remove: (user: User) => send<null>(`users/${encodeURIComponent(user.user_id)}`, {
      method: "DELETE", headers: { "If-Match": `"${user.version}"` },
    }),
  };
}
