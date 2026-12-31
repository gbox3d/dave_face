import { type FormEvent, useEffect, useRef, useState } from "react";
import { accountApi, ApiError, type Profile, type User } from "./api";
import { describe, type PageProps } from "./flow";
import { Icon } from "./Icons";
import { ProfileFields } from "./ProfileFields";
import { Recognize } from "./Recognize";

type AccountApi = ReturnType<typeof accountApi>;

function unauthorized(error: unknown) {
  return error instanceof ApiError && (error.status === 401 || error.status === 403);
}

const tokenError = "토큰을 확인할 수 없습니다. WorkGate에서 현재 토큰을 복사해 다시 입력하세요.";

export function Accounts({ ready }: PageProps) {
  const input = useRef<HTMLInputElement>(null);
  const active = useRef<AccountApi | null>(null);
  const [session, setSession] = useState<{ api: AccountApi; users: User[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function lock(message = "") {
    active.current?.close();
    active.current = null;
    if (input.current) input.current.value = "";
    setSession(null);
    setBusy(false);
    setError(message);
  }

  useEffect(() => {
    const hide = () => lock();
    const visibility = () => { if (document.hidden) hide(); };
    window.addEventListener("pagehide", hide);
    document.addEventListener("visibilitychange", visibility);
    return () => {
      active.current?.close();
      window.removeEventListener("pagehide", hide);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, []);

  useEffect(() => {
    if (!session) return;
    const timer = window.setInterval(async () => {
      try { await session.api.access(); }
      catch (e) {
        if (active.current === session.api && unauthorized(e)) lock(tokenError);
      }
    }, 15000);
    return () => window.clearInterval(timer);
  }, [session]);

  async function unlock(event: FormEvent) {
    event.preventDefault();
    if (!window.isSecureContext || !input.current || active.current) return;
    const token = input.current.value.trim();
    input.current.value = "";
    if (!/^[!-~]+$/.test(token)) return setError(tokenError);
    const api = accountApi(token);
    active.current = api;
    setBusy(true);
    setError("");
    try {
      const users = await api.users();
      if (api === active.current) setSession({ api, users });
    } catch (e) {
      if (api === active.current) lock(unauthorized(e) ? tokenError : describe(e));
    } finally {
      if (api === active.current) setBusy(false);
    }
  }

  if (!window.isSecureContext) return null;
  if (session) return <Directory ready={ready} api={session.api} users={session.users} lock={lock}
    setUsers={users => { if (active.current === session.api) setSession({ api: session.api, users }); }} />;
  return (
    <form className="panel profile account-login" onSubmit={unlock} autoComplete="off">
      <h2 className="row"><Icon name="lock" />관리자 인증</h2>
      <div className="field">
        <label htmlFor="account-token">관리자 API 토큰</label>
        <input ref={input} id="account-token" type="password" required autoComplete="off" spellCheck={false}
               disabled={busy} placeholder="토큰 붙여넣기" aria-describedby="token-guide" onChange={() => setError("")} />
        <small id="token-guide">WorkGate의 Dave Face 카드에서 ‘토큰 복사’를 누르세요.</small>
      </div>
      {error && <p role="alert" className="error">{error}</p>}
      <button disabled={busy}>{busy ? "확인 중" : "목록 열기"}</button>
      <small>탭을 벗어나면 목록을 잠그고 입력한 토큰을 지웁니다.</small>
    </form>
  );
}

function Directory({ ready, api, users, setUsers, lock }: PageProps & {
  api: AccountApi; users: User[]; setUsers: (users: User[]) => void; lock: (message?: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [edit, setEdit] = useState<User | null>(null);
  const [check, setCheck] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const filter = query.trim().toLowerCase();
  const visible = users.filter(u => u.user_id.toLowerCase().includes(filter));

  function resetMessages() { setError(""); setNotice(""); }

  async function run(action: () => Promise<void>) {
    if (busy) return;
    resetMessages();
    setBusy(true);
    try { await action(); }
    catch (e) {
      if (unauthorized(e)) return lock(tokenError);
      if (e instanceof ApiError && (e.status === 412 || e.status === 404)) setEdit(null);
      setError(describe(e));
    } finally { setBusy(false); }
  }

  function save(user: User, profile: Profile) {
    void run(async () => {
      const updated = await api.edit(user, profile);
      setUsers(users.map(u => u === user ? updated : u));
      setEdit(null);
      if (user.user_id !== updated.user_id) setQuery("");
      setNotice(updated.user_id + " 계정 정보를 수정했습니다.");
    });
  }

  function remove(user: User) {
    if (!window.confirm(user.user_id + " 계정을 삭제하시겠습니까?\n\n얼굴 특징값과 자기소개가 함께 삭제되며 복구할 수 없습니다.")) return;
    void run(async () => {
      await api.remove(user);
      setUsers(users.filter(u => u !== user));
      setNotice(user.user_id + " 계정을 삭제했습니다.");
    });
  }

  return (
    <section className="account-area">
      <div className="row spread account-top">
        <h2>등록 계정 <span>{users.length}명</span></h2>
        <div className="row">
          {!check && !edit && <button type="button" className="link" disabled={busy}
            onClick={() => run(async () => setUsers(await api.users()))}><Icon name="refresh" />새로고침</button>}
          <button type="button" className="secondary small" onClick={() => lock()}><Icon name="lock" />잠그기</button>
        </div>
      </div>
      {check ? (
        <>
          <div className="check-bar">
            <strong>{check} · 얼굴 확인</strong>
            <button type="button" className="secondary small" onClick={() => setCheck("")}>목록으로</button>
          </div>
          <Recognize ready={ready} targetId={check} />
        </>
      ) : edit ? (
        <EditAccount user={edit} busy={busy} error={error} save={save} clearError={resetMessages}
                     cancel={() => { setEdit(null); resetMessages(); }} />
      ) : (
        <div className="panel directory">
          <div className="row spread account-tools">
            <label className="account-search">
              <Icon name="search" />
              <input id="account-search" type="search" placeholder="사용자 ID 검색" aria-label="사용자 ID 검색"
                     autoComplete="off" spellCheck={false} value={query} disabled={busy}
                     onChange={e => { setQuery(e.target.value); resetMessages(); }} />
            </label>
            {filter && <small>검색 결과 {visible.length}명</small>}
          </div>
          {error && <p className="error" role="alert">{error}</p>}
          {notice && <p className="success" role="status">{notice}</p>}
          {!users.length ? <p>등록된 계정이 없습니다.</p> : !visible.length ? <p>검색 결과가 없습니다.</p> : (
            <ul className="users">
              {visible.map(u => (
                <li key={u.user_id}>
                  <span className="initial" aria-hidden="true">{u.user_id[0]}</span>
                  <div>
                    <strong>{u.user_id}</strong>
                    <small>{new Date(u.created_at * 1000).toLocaleString("ko-KR")} 등록 · {u.template_mode === "multi_angle" ? "방향별" : "통합"}</small>
                    {u.introduction && <p className="introduction">{u.introduction}</p>}
                  </div>
                  <div className="user-actions">
                    <button type="button" className="small secondary" disabled={busy || !ready}
                            aria-label={u.user_id + " 얼굴 확인"} onClick={() => { resetMessages(); setCheck(u.user_id); }}>
                      <Icon name="scan" />얼굴 확인
                    </button>
                    <button type="button" className="small secondary" disabled={busy}
                            aria-label={u.user_id + " 정보 수정"} onClick={() => { resetMessages(); setEdit(u); }}>
                      <Icon name="edit" />정보 수정
                    </button>
                    <button type="button" className="link danger" disabled={busy} onClick={() => remove(u)}
                            aria-label={u.user_id + " 계정 삭제"}><Icon name="trash" />삭제</button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}

function EditAccount({ user, busy, error, save, cancel, clearError }: {
  user: User; busy: boolean; error: string; save: (user: User, profile: Profile) => void; cancel: () => void;
  clearError: () => void;
}) {
  const [id, setId] = useState(user.user_id);
  const [intro, setIntro] = useState(user.introduction);
  const unchanged = id === user.user_id && intro.trim() === user.introduction;
  return (
    <form className="panel profile account-edit" onSubmit={e => {
      e.preventDefault();
      if (!busy && !unchanged) save(user, { user_id: id, introduction: intro.trim() });
    }}>
      <div>
        <h2>{user.user_id} 정보 수정</h2>
        <p>등록한 얼굴과 최초 등록일은 유지됩니다.</p>
      </div>
      <ProfileFields prefix="account" userId={id} introduction={intro} disabled={busy}
                     onId={next => { setId(next); clearError(); }} onIntro={setIntro} />
      {error && <p role="alert" className="error">{error}</p>}
      <div className="row">
        <button className="secondary" type="button" disabled={busy} onClick={cancel}>취소</button>
        <button type="submit" disabled={busy || unchanged}>{busy ? "저장 중" : "변경 저장"}</button>
      </div>
    </form>
  );
}
