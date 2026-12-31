import { useState } from "react";
import { ApiError, type CompareReply, compare } from "./api";
import { Camera, Preview } from "./Camera";
import { type PageProps, describe, Metrics } from "./flow";
import { Icon } from "./Icons";

export function Compare({ ready }: PageProps) {
  const [reference, setReference] = useState<Blob | null>(null);
  const [photo, setPhoto] = useState<Blob | null>(null);
  const [reply, setReply] = useState<CompareReply | null>(null);
  const [hint, setHint] = useState("");

  function clear() {
    setPhoto(null);
    setReply(null);
    setHint("");
  }

  async function check(frame: Blob, signal?: AbortSignal) {
    try {
      const next = await compare(reference!, frame);
      if (signal?.aborted) return;
      setReply(next);
      setHint("");
    } catch (e) {
      if (signal?.aborted) return;
      setReply(null);
      if (signal && e instanceof ApiError && e.status === 422 && e.body?.field === "frame") {
        setHint(describe(e));
      } else throw e;
    }
  }

  return (
    <div className="workspace">
      <Camera key={reference ? "compare" : "reference"} disabled={!ready} photo={photo}
              startLabel={reference ? "실시간 비교" : "카메라 켜기"}
              onLive={reference ? check : undefined} clear={clear}
              onPhoto={frame => {
                if (!reference) { setReference(frame); return; }
                setPhoto(frame);
                return check(frame);
              }} />

      <section className="panel result">
        <div className="row spread">
          <h2>기준 사진</h2>
          {reference && <button type="button" className="link" onClick={() => { setReference(null); clear(); }}>
            <Icon name="refresh" />사진 변경
          </button>}
        </div>
        <div className="result-body" role="status">
          {reference ? (
            <>
              <Preview photo={reference} alt="기준 사진" />
              {reply ? <h3>{reply.same ? "일치" : "불일치"} · {reply.score.toFixed(3)}</h3>
                : <p>{hint || "카메라를 켜거나 비교할 사진을 선택하세요."}</p>}
            </>
          ) : (
            <>
              <div className="avatar"><Icon name="image" /></div>
              <h3>기준 사진 없음</h3>
              <p>먼저 기준 사진을 촬영하거나 선택하세요.</p>
            </>
          )}
        </div>
        <Metrics reply={reply} />
      </section>
    </div>
  );
}
