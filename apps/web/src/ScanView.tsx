import { type RefObject, useEffect, useState } from "react";
import { FaceGuide, Icon } from "./Icons";
import { frameCount, views, type Progress, type View } from "./scan";
import "./scan.css";

const prompts: Record<View, string> = {
  center: "정면을 바라봐 주세요.",
  left: "왼쪽을 살짝 봐 주세요.",
  right: "오른쪽을 살짝 봐 주세요.",
};

function guide(p: Progress | null) {
  if (!p) return ["정면에서 시작하세요", "고개를 좌우로 살짝 돌리면 자동으로 촬영합니다."];
  if (p.phase === "opening") return ["카메라 연결 중", "카메라 사용 권한을 허용하세요."];
  if (p.phase === "saving") return ["스캔 완료", "같은 사람의 얼굴인지 확인하고 있습니다."];
  if (p.hint) return [p.hint, "확인한 장면은 유지됩니다."];
  if (!p.target) return ["편하게 계세요", "남은 장면을 자동으로 촬영합니다."];
  return [prompts[p.target], p.target === "center" ? "얼굴을 원 안에 맞추고 잠시 멈춰 주세요." :
    "어깨는 그대로 두고 고개만 천천히 돌려 주세요."];
}

function Gauge({ count, target }: { count: number; target?: View }) {
  return (
    <svg className="scan-gauge" viewBox="-160 -160 320 320" fill="none" aria-hidden="true">
      <circle r="118" stroke="#cad6ff" strokeOpacity=".38" strokeWidth="1.5" />
      {Array.from({ length: frameCount }, (_, index) => (
        <g key={index} transform={`rotate(${(index + .5) * 360 / frameCount})`}
           className={index < count ? "captured" : ""}>
          <path d="M-18 -125 A126 126 0 0 1 18 -125" strokeWidth="5" strokeLinecap="round" stroke="currentColor" />
          {[-7.5, -2.5, 2.5, 7.5].map(angle => (
            <path key={angle} transform={`rotate(${angle})`} d="M0 -136v-9"
                  strokeWidth="4.4" strokeLinecap="round" stroke="currentColor" />
          ))}
        </g>
      ))}
      {target && target !== "center" &&
        <g transform={target === "left" ? "scale(-1 1)" : undefined}>
          <circle cx="132" r="25" fill="#fafaff" stroke="#1a2045" strokeWidth="3" />
          <path className="turn-arrow" d="M120 0h23m-10-10 10 10-10 10" stroke="#252d66"
                strokeWidth="4" strokeLinecap="round" strokeLinejoin="round" />
        </g>}
    </svg>
  );
}

interface Props {
  progress: Progress | null;
  player: RefObject<HTMLVideoElement | null>;
  cancel: () => void;
}

// 기기에 설치된 한국어 음성만 사용한다. ID와 소개는 음성으로 읽지 않는다.
function VoiceGuide({ cue }: { cue: string }) {
  const [voice, setVoice] = useState<SpeechSynthesisVoice>();
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) return;
    const load = () => setVoice(speechSynthesis.getVoices().find(v => v.localService && /^ko\b/i.test(v.lang)));
    load();
    speechSynthesis.addEventListener("voiceschanged", load);
    return () => speechSynthesis.removeEventListener("voiceschanged", load);
  }, []);
  function speak(text: string) {
    if (!voice) return;
    const request = new SpeechSynthesisUtterance(text);
    request.voice = voice;
    request.lang = voice.lang;
    speechSynthesis.cancel();
    speechSynthesis.speak(request);
  }
  useEffect(() => {
    if (!enabled || !voice) return;
    if (!cue) { speechSynthesis.cancel(); return; }
    // 빠르게 통과한 방향은 건너뛰고 멈춰 있는 구간만 안내한다.
    const timer = window.setTimeout(() => speak(cue), 750);
    return () => window.clearTimeout(timer);
  }, [enabled, voice, cue]);
  useEffect(() => () => { if (enabled) speechSynthesis.cancel(); }, [enabled]);
  if (!voice) return null;
  return <button type="button" aria-pressed={enabled} aria-label="음성 안내"
                 onClick={() => { if (!enabled) speak("음성 안내를 시작합니다."); setEnabled(!enabled); }}>
    음성 안내 {enabled ? "켬" : "끔"}
  </button>;
}

export function ScanView({ progress: p, player, cancel }: Props) {
  const [title, text] = guide(p);
  const complete = p?.phase === "saving";
  const live = p?.phase === "center" || p?.phase === "turn";
  return (
    <section className="scanner" aria-label="얼굴 스캔" data-phase={p?.phase ?? "idle"}>
      <div className="scan-top">
        <span className="row">{!p && <Icon name="scan" />}{p ? `촬영 ${p.count} / ${frameCount}` : "자동 스캔"}</span>
        <VoiceGuide cue={!p || complete ? "" : title} />
        {p && !complete && <button type="button" onClick={cancel}><Icon name="close" />스캔 취소</button>}
      </div>
      <div className="scan-circle" role="progressbar" aria-label="확인한 장면"
           aria-valuemin={0} aria-valuemax={frameCount} aria-valuenow={p?.count ?? 0}>
        <div className="scan-window">
          <video ref={player} hidden={!live} playsInline muted aria-label="카메라 미리보기" />
          {complete ? <Icon name="check" /> : live ? <span className="scan-light" /> : <FaceGuide />}
        </div>
        <Gauge count={p?.count ?? 0} target={p?.hint ? undefined : p?.target} />
      </div>
      <div className="scan-guide" role="status" aria-atomic="true">
        <h2>{title}</h2>
        <p>{text}</p>
      </div>
    </section>
  );
}

const labels = { center: "정면", left: "왼쪽", right: "오른쪽" };

export function ScanSteps({ progress: p, userId }: { progress: Progress; userId: string }) {
  return (
    <section className="panel scan-steps" aria-label="등록 진행 상황">
      <h2>{userId}</h2>
      <ol>
        {views.map((view, i) => {
          const done = p.done.includes(view);
          const active = p.target === view;
          return <li key={view} className={done ? "done" : active ? "current" : ""} aria-current={active ? "step" : undefined}>
            <span className="step-mark">{done ? <Icon name="check" /> : i + 1}</span>
            <div>
              <strong>{labels[view]}</strong>
              <p>{done ? "확인 완료" : active ? "촬영 중" : "대기 중"}</p>
            </div>
          </li>;
        })}
      </ol>
      <p className="scan-privacy"><Icon name="scan" />세 방향에서 선명한 장면 18개를 모으면 자동으로 등록합니다.</p>
    </section>
  );
}
