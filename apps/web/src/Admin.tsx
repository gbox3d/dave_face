import { type FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, checkId, enroll } from "./api";
import { frameCount, guidance, type Progress, scanFaces, views } from "./scan";
import { ScanSteps, ScanView } from "./ScanView";
import { type PageProps, describe } from "./flow";
import { Icon } from "./Icons";
import { ProfileFields } from "./ProfileFields";
import { Qr } from "./Qr";
import { Recognize } from "./Recognize";

const demoUrl = new URL(".", document.baseURI).href;
const adminUrl = new URL("admin", document.baseURI).href;

function AccessCodes() {
  const [open, setOpen] = useState(false);
  return (
    <details className="panel qr-print" onToggle={e => setOpen(e.currentTarget.open)}>
      <summary>접속 QR</summary>
      {open && (
        <>
          <p>휴대폰 카메라를 사용하려면 HTTPS 주소에서 QR을 만드세요.</p>
          <div className="qr-cards">
            <div>
              <h3>얼굴 인식</h3>
              <Qr url={demoUrl} label="얼굴 인식 접속 QR" />
              <small>{demoUrl}</small>
            </div>
            <div>
              <h3>얼굴 등록</h3>
              <Qr url={adminUrl} label="얼굴 등록 접속 QR" />
              <small>{adminUrl}</small>
            </div>
          </div>
          <button type="button" className="secondary" onClick={() => window.print()}>QR 인쇄</button>
        </>
      )}
    </details>
  );
}

export function Admin({ ready }: PageProps) {
  const [userId, setUserId] = useState("");
  const [introduction, setIntroduction] = useState("");
  const [scan, setScan] = useState<Progress | null>(null);
  const player = useRef<HTMLVideoElement>(null);
  const active = useRef<AbortController | null>(null);
  const [error, setError] = useState("");
  const [check, setCheck] = useState("");
  const workspace = useRef<HTMLDivElement>(null);
  const previous = useRef(check);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (previous.current === check) return;
    previous.current = check;
    workspace.current?.focus({ preventScroll: true });
    workspace.current?.scrollIntoView({ block: "nearest" });
  }, [check]);

  function cancel(message = "") {
    if (!active.current) return;
    active.current.abort();
    active.current = null;
    setScan(null);
    setBusy(false);
    setError(message);
  }

  useEffect(() => {
    const stop = () => cancel("스캔을 중단했습니다. 다시 시작해 주세요.");
    const visibility = () => { if (document.hidden) stop(); };
    window.addEventListener("pagehide", stop);
    document.addEventListener("visibilitychange", visibility);
    return () => {
      active.current?.abort();
      active.current = null;
      window.removeEventListener("pagehide", stop);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || active.current || !ready || !player.current) return;
    const controller = new AbortController();
    active.current = controller;
    const { signal } = controller;
    let timeout = 0;
    let captured = 0;
    function resetTimeout() {
      window.clearTimeout(timeout);
      timeout = window.setTimeout(() => {
        if (active.current === controller) cancel("90초 동안 새 장면이 없어 카메라를 껐습니다.");
      }, 90000);
    }
    resetTimeout();
    setError("");
    setBusy(true);
    try {
      await checkId(userId, signal);
      signal.throwIfAborted();
      setScan({ phase: "opening", count: 0, done: [] });
      workspace.current?.focus({ preventScroll: true });
      workspace.current?.scrollIntoView({ block: "start" });
      const frames = await scanFaces(player.current, signal, progress => {
        if (progress.count > captured) resetTimeout();
        captured = progress.count;
        setScan(progress);
      });
      signal.throwIfAborted();
      // 촬영을 끝내고 카메라를 끈 뒤 한 번만 등록한다.
      active.current = null;
      setScan({ phase: "saving", count: frameCount, done: views });
      const saved = await enroll({ user_id: userId, introduction: introduction.trim() }, frames);
      if (!workspace.current) return;
      setUserId("");
      setIntroduction("");
      setCheck(saved.user_id);
    } catch (e) {
      if (signal.aborted) return;
      if (!active.current && (e instanceof TypeError || (e instanceof DOMException && e.name === "TimeoutError"))) {
        setError("저장 결과를 확인할 수 없습니다. 얼굴 인식 화면에서 등록 여부를 확인하세요.");
      } else {
        setError(e instanceof ApiError && guidance[e.message] ? guidance[e.message] : describe(e));
      }
    } finally {
      window.clearTimeout(timeout);
      if (!signal.aborted) {
        active.current = null;
        setScan(null);
        setBusy(false);
      }
    }
  }

  return (
    <>
      <div ref={workspace} className="enrollment" tabIndex={-1}>
        {check ? (
          <>
            <div className="check-bar">
              <strong className="success" role="status">
                <Icon name="check" /><span>{check} · 얼굴 등록 완료</span>
              </strong>
              <button type="button" className="secondary small" onClick={() => setCheck("")}>
                <Icon name="add" />다른 얼굴 등록
              </button>
            </div>
            <Recognize ready={ready} targetId={check} />
          </>
        ) : (
          <div className="workspace enroll-workspace">
            <ScanView progress={scan} player={player} cancel={() => cancel()} />
            {scan ? <ScanSteps progress={scan} userId={userId} /> : (
              <form className="panel profile" onSubmit={submit}>
                <h2>등록 정보</h2>
                <ProfileFields prefix="enroll" userId={userId} introduction={introduction}
                               disabled={!window.isSecureContext || busy}
                               onId={id => { setUserId(id); setError(""); }}
                               onIntro={text => { setIntroduction(text); setError(""); }} />
                {error && <p className="error" role="alert">{error}</p>}
                <button type="submit" disabled={!ready || busy}>
                  <Icon name="scan" />{busy ? "등록 준비 중" : "등록 시작"}
                </button>
              </form>
            )}
          </div>
        )}
      </div>

      {!scan && <AccessCodes />}
    </>
  );
}
