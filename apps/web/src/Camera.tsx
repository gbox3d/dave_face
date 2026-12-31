import { useEffect, useEffectEvent, useRef, useState } from "react";
import { ApiError } from "./api";
import { captureJpeg, fileJpeg, openCamera } from "./capture";
import { describe } from "./flow";
import { FaceGuide, Icon } from "./Icons";

export function Preview({ photo, alt }: { photo: Blob; alt: string }) {
  const [url, setUrl] = useState<string>();
  useEffect(() => {
    const src = URL.createObjectURL(photo);
    setUrl(src);
    return () => URL.revokeObjectURL(src);
  }, [photo]);
  return <img src={url} alt={alt} />;
}

interface CameraProps {
  disabled: boolean;
  photo: Blob | null;
  onPhoto: (photo: Blob) => void | Promise<void>;
  clear: () => void;
  onLive?: (frame: Blob, signal: AbortSignal) => Promise<void>;
  startLabel?: string;
  captureLabel?: string;
}

const wait = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));

export function Camera({ disabled, photo, onPhoto, clear, onLive, startLabel = "카메라 켜기",
                         captureLabel = "사진 촬영" }: CameraProps) {
  const video = useRef<HTMLVideoElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [running, setRunning] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const live = !!onLive;
  const sendFrame = useEffectEvent((frame: Blob, signal: AbortSignal) => onLive?.(frame, signal));

  useEffect(() => {
    if (!running) return;
    const { current: element } = video;
    if (!element) return;
    const controller = new AbortController();
    const { signal } = controller;
    let stream: MediaStream | undefined;
    function stop() {
      controller.abort();
      stream?.getTracks().forEach(track => track.stop());
      setRunning(false);
    }
    const onVisibility = () => { if (document.hidden) stop(); };

    async function run(player: HTMLVideoElement) {
      stream = await openCamera();
      if (signal.aborted) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      player.srcObject = stream;
      await player.play();
      if (signal.aborted) return;
      setPlaying(true);
      while (live && !signal.aborted) {
        const frame = await captureJpeg(player);
        if (signal.aborted) return;
        try {
          await sendFrame(frame, signal);
          await wait(100);
        } catch (e) {
          if (!(e instanceof ApiError && e.message === "busy")) throw e;
          await wait(250);
        }
      }
    }

    window.addEventListener("pagehide", stop);
    document.addEventListener("visibilitychange", onVisibility);
    run(element).catch(e => {
      if (!signal.aborted) { setError(describe(e)); stop(); }
    });
    return () => {
      controller.abort();
      window.removeEventListener("pagehide", stop);
      document.removeEventListener("visibilitychange", onVisibility);
      stream?.getTracks().forEach(track => track.stop());
      element.srcObject = null;
      setPlaying(false);
    };
  }, [running, live]);

  async function take(file?: File) {
    setError("");
    setBusy(true);
    clear();
    try {
      const frame = file ? await fileJpeg(file) : await captureJpeg(video.current!);
      // 변환 도중 로그아웃하거나 확인 대상을 바꾸면 이전 사진을 보내지 않는다.
      if (!video.current) return;
      setRunning(false);
      await onPhoto(frame);
    } catch (e) {
      setError(describe(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="camera" aria-label="얼굴 사진">
      <div className="stage">
        <video ref={video} hidden={!playing} playsInline muted aria-label="카메라 미리보기" />
        {photo && <Preview photo={photo} alt="선택한 얼굴 사진" />}
        {!photo && !playing && <FaceGuide />}
        <span className={`stage-state ${playing ? "live" : ""}`}>
          {photo ? "사진 미리보기" : playing ? "카메라 켜짐" : running ? "카메라 연결 중" : "카메라 꺼짐"}
        </span>
        {photo && (
          <button type="button" className="dismiss" disabled={busy} aria-label="사진 지우기"
                  onClick={() => { setError(""); clear(); }}>
            <Icon name="close" />
          </button>
        )}
        {!photo && <p className="guide">{playing ? "한 사람만 화면에 맞추세요." : "정면을 향한 얼굴이 잘 보이도록 준비하세요."}</p>}
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="row actions">
        {running ? (
          <>
            {!live && <button type="button" disabled={!playing || busy} onClick={() => take()}>
              <Icon name="camera" />{captureLabel}
            </button>}
            <button type="button" className="secondary" disabled={busy} onClick={() => setRunning(false)}>
              <Icon name="stop" />카메라 끄기
            </button>
          </>
        ) : (
          <>
            <button type="button" className={photo && !live ? "secondary" : undefined} disabled={disabled || busy} onClick={() => {
              clear(); setError(""); setRunning(true);
            }}>
              <Icon name="camera" />{startLabel}
            </button>
            <button type="button" disabled={disabled || busy} className="secondary" onClick={() => input.current?.click()}>
              <Icon name="image" />사진 선택
            </button>
            <input ref={input} hidden type="file" accept="image/jpeg,image/png,image/webp" aria-label="사진 파일 선택"
                   disabled={disabled || busy} onChange={e => {
                     const file = e.target.files?.[0];
                     e.target.value = "";
                     if (file) void take(file);
                   }} />
          </>
        )}
      </div>
    </section>
  );
}
