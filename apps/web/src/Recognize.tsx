import { useEffect, useRef, useState } from "react";
import { type RecognizeReply, recognize } from "./api";
import { Camera } from "./Camera";
import { type PageProps, HINT, Metrics } from "./flow";
import { Icon } from "./Icons";

export function Recognize({ ready, targetId }: PageProps & { targetId?: string }) {
  const [photo, setPhoto] = useState<Blob | null>(null);
  const [reply, setReply] = useState<RecognizeReply | null>(null);
  const [pending, setPending] = useState(false);
  const result = useRef<HTMLElement>(null);

  useEffect(() => {
    if (photo && reply) result.current?.scrollIntoView({ block: "nearest" });
  }, [photo, reply]);

  async function identify(frame: Blob, signal?: AbortSignal) {
    if (!signal) setPending(true);
    try {
      const next = await recognize(frame);
      if (signal?.aborted) return;
      // 다른 등록자의 이름, 소개, 그 사람과의 유사도는 확인 결과에서 제외한다.
      setReply(targetId && next.match !== targetId
        ? { ...next, match: null, introduction: null, score: null } : next);
    } finally {
      if (!signal) setPending(false);
    }
  }

  const notFound = reply?.status === "ok" && !reply.match;
  let title = targetId ? "확인할 사진을 준비하세요" : "인식 대기 중";
  let detail = targetId ? "새로 촬영하거나 다른 사진을 선택하세요." : "카메라로 인식을 시작하거나 사진을 선택하세요.";
  if (pending) {
    title = "얼굴 확인 중";
    detail = "등록된 얼굴과 비교하고 있습니다.";
  } else if (reply?.match) {
    title = targetId ? "등록한 얼굴과 일치합니다" : reply.match;
    detail = reply.introduction ?? "";
  } else if (reply && reply.status !== "ok") {
    title = "얼굴 확인 필요";
    detail = HINT[reply.status];
  } else if (notFound) {
    title = targetId ? "얼굴이 일치하지 않습니다" : "일치하는 사람 없음";
    detail = targetId ? "선택한 ID를 확인하고 다시 촬영하세요." : "등록된 얼굴과 일치하지 않습니다.";
  }

  return (
    <div className="workspace">
      <Camera disabled={!ready} startLabel={targetId ? "카메라 켜기" : "인식 시작"} photo={photo}
              onLive={targetId ? undefined : identify} captureLabel="촬영 후 확인"
              onPhoto={frame => { setPhoto(frame); return identify(frame); }}
              clear={() => { setReply(null); setPhoto(null); }} />

      <section ref={result} className="panel result">
        <h2>{targetId ? "등록한 얼굴 확인" : "인식 결과"}</h2>
        <div className="result-body" role="status" aria-atomic="true">
          <div className={`avatar ${reply?.match ? "found" : notFound ? "missed" : ""}`}>
            <Icon name={reply?.match ? "check" : notFound ? "close" : targetId ? "scan" : "user"} />
          </div>
          <h3>{title}</h3>
          {targetId && <strong className="target-id"><small>확인 대상</small> {targetId}</strong>}
          {detail && <p className={reply?.match ? "introduction" : undefined}>{detail}</p>}
          {!targetId && !pending && (!reply || notFound) &&
            <a className="register-link" href="admin"><Icon name="add" />새 얼굴 등록</a>}
        </div>
        <Metrics reply={reply} />
      </section>
    </div>
  );
}
