import { ApiError, checkFrame } from "./api";
import { captureJpeg, openCamera } from "./capture";

export const frameCount = 18;
export const views = ["center", "left", "right"] as const;
export type View = typeof views[number];
export type Progress = {
  phase: "opening" | "center" | "turn" | "saving";
  count: number;
  done: readonly View[];
  target?: View;
  hint?: string;
};

export const guidance: Record<string, string> = {
  no_face: "얼굴을 원 안에 맞춰 주세요.",
  multiple_faces: "한 사람만 화면에 들어오게 해 주세요.",
  move_closer: "카메라에 조금 더 가까이 오세요.",
  move_back: "카메라에서 조금 멀어지세요.",
  center_face: "얼굴이 잘려요. 조금 뒤로 가 주세요.",
  too_dark: "얼굴 쪽으로 빛이 비치게 해 주세요.",
  too_bright: "강한 빛을 피해 주세요.",
  blurry: "잠깐 멈춰 주세요. 초점을 맞추고 있어요.",
  face_forward: "고개를 조금만 덜 돌려 주세요.",
  face_changed: "처음 촬영한 분이 다시 정면을 봐 주세요.",
  busy: "잠시 기다려 주세요.",
  stalled: "카메라 영상이 멈춰 있습니다.",
};

const pause = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));
const minimum = { center: 2, left: 3, right: 3, tilt: 0 };
const extraCount = frameCount - minimum.center - minimum.left - minimum.right;

// 첫 정면은 모든 판정의 기준이다. 필수 장면을 먼저 확보하고 나머지는 여러 각도에서 고르게 고른다.
class Scan {
  private shots = { center: [] as Blob[], left: [] as Blob[], right: [] as Blob[], tilt: [] as Blob[] };
  private seen = new Set<string>();
  get reference() { return this.shots.center[0]; }

  async add(frame: Blob, pose: string) {
    const view = pose === "center" ? "center" : pose.endsWith("left") ? "left" : pose.endsWith("right") ? "right" : "tilt";
    const group = this.shots[view];
    if (group.length >= minimum[view] + extraCount) return true;
    const digest = await crypto.subtle.digest("SHA-256", await frame.arrayBuffer());
    const key = String.fromCharCode(...new Uint8Array(digest));
    if (this.seen.has(key)) return false;
    this.seen.add(key);
    group.push(frame);
    return true;
  }

  select() {
    const shots = this.shots;
    const frames = views.flatMap(view => shots[view].slice(0, minimum[view]));
    const extras: Blob[] = [];
    for (let i = 0; i < extraCount; i++) {
      for (const view of ["tilt", "left", "right", "center"] as const) {
        const frame = shots[view][minimum[view] + i];
        if (frame) extras.push(frame);
      }
    }
    return frames.concat(extras.slice(0, extraCount));
  }

  progress(hint?: string): Progress {
    const { center, left, right } = this.shots;
    const done = views.filter(v => this.shots[v].length >= minimum[v]);
    // 먼저 돌린 쪽을 계속 안내하고 이미 확인한 쪽은 다시 요구하지 않는다.
    const order: View[] = right.length > left.length ? ["center", "right", "left"] : [...views];
    const target = order.find(view => !done.includes(view));
    const count = Math.min(this.select().length, 6 + Math.min(6, left.length) + Math.min(6, right.length));
    return {
      phase: center.length < minimum.center ? "center" : "turn",
      count: target ? count : this.select().length, done, target, hint,
    };
  }
}

export async function scanFaces(player: HTMLVideoElement, signal: AbortSignal, show: (p: Progress) => void) {
  const stream = await openCamera();
  const stop = () => {
    stream.getTracks().forEach(track => track.stop());
    if (player.srcObject === stream) player.srcObject = null;
  };
  signal.addEventListener("abort", stop, { once: true });
  try {
    signal.throwIfAborted();
    player.srcObject = stream;
    await player.play();
    signal.throwIfAborted();
    const scan = new Scan();
    show(scan.progress());
    let lastGood = performance.now();
    let next = lastGood;
    while (true) {
      // 전송·판정에 걸린 시간을 포함해 간격을 잡는다. 느린 망에서는 응답 직후 다음 장면을 촬영한다.
      if (next > performance.now()) await pause(next - performance.now());
      signal.throwIfAborted();
      next = performance.now() + 110;
      if (!stream.getVideoTracks().some(track => track.readyState === "live")) {
        throw new Error("카메라 연결이 끊겼습니다. 다시 시작하세요.");
      }
      const frame = await captureJpeg(player, true);
      signal.throwIfAborted();
      const result = await checkFrame(frame, scan.reference, signal).catch(error => {
        if (error instanceof ApiError && error.message === "busy") return { status: "busy" };
        if (!signal.aborted && (error instanceof TypeError || error?.name === "TimeoutError")) {
          return { status: "network" };
        }
        throw error;
      });
      signal.throwIfAborted();
      let hint: string | undefined;
      if (result.status !== "ready" || !("pose" in result) || !result.pose) {
        hint = guidance[result.status] ?? "연결을 다시 확인하고 있습니다.";
      } else if (!scan.reference && result.pose !== "center") {
        hint = "카메라를 정면으로 봐 주세요.";
      } else if (!await scan.add(frame, result.pose)) {
        hint = guidance.stalled;
      }
      signal.throwIfAborted();
      if (hint) {
        if (performance.now() - lastGood >= 550) show(scan.progress(hint));
        continue;
      }
      lastGood = performance.now();
      const progress = scan.progress();
      show(progress);
      if (progress.count === frameCount) return scan.select();
    }
  } finally {
    signal.removeEventListener("abort", stop);
    stop();
  }
}
