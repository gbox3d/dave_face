// 전면 카메라 미리보기만 CSS로 뒤집고, 서버에는 원래 방향의 JPEG를 보낸다.
const LONG_SIDE = 1280;

export async function openCamera(): Promise<MediaStream> {
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) throw new Error("insecure");
  return navigator.mediaDevices.getUserMedia({
    video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } },
    audio: false,
  });
}

// 일부 브라우저는 화면 변화가 적을 때 toBlob을 1초까지 미룬다.
// 방향을 놓치지 않도록 스캔용 작은 프레임만 즉시 인코딩한다.
function scanJpeg(canvas: HTMLCanvasElement, quality: number) {
  const url = canvas.toDataURL("image/jpeg", quality);
  const binary = atob(url.slice(url.indexOf(",") + 1));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return new Blob([bytes], { type: "image/jpeg" });
}

export async function captureJpeg(source: HTMLVideoElement | ImageBitmap, scan = false): Promise<Blob> {
  const [width, height] = source instanceof HTMLVideoElement
    ? [source.videoWidth, source.videoHeight] : [source.width, source.height];
  // 스캔 18장과 폼 필드가 3 MiB 안에 들어가게 한다.
  const maxBytes = scan ? 160 * 1024 : 1024 * 1024;
  const cropWidth = scan ? Math.min(width, height) : width;
  const cropHeight = scan ? cropWidth : height;
  const scale = Math.min(1, (scan ? 640 : LONG_SIDE) / Math.max(cropWidth, cropHeight));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(cropWidth * scale);
  canvas.height = Math.round(cropHeight * scale);
  if (Math.max(canvas.width, canvas.height) < 240 || Math.min(canvas.width, canvas.height) < 120) {
    throw new Error("사진이 너무 작습니다. 긴 변이 240px 이상, 짧은 변이 120px 이상인 사진을 선택하세요.");
  }
  const ctx = canvas.getContext("2d", { alpha: false })!;
  if (scan) {
    // 원형 미리보기 바깥에 있는 사람과 배경은 전송하지 않는다.
    const r = canvas.width / 2;
    ctx.arc(r, r, r, 0, Math.PI * 2);
    ctx.clip();
  }
  ctx.drawImage(source, (width - cropWidth) / 2, (height - cropHeight) / 2,
    cropWidth, cropHeight, 0, 0, canvas.width, canvas.height);
  for (const quality of [0.85, 0.7, 0.5]) {
    const jpeg = scan
      ? scanJpeg(canvas, quality)
      : await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", quality));
    if (jpeg?.size && jpeg.size <= maxBytes) return jpeg;
  }
  throw new Error("사진을 변환하지 못했습니다. 다른 사진을 선택하세요.");
}

export async function fileJpeg(file: File) {
  const bitmap = await createImageBitmap(file).catch(() => {
    throw new Error("사진을 열 수 없습니다. JPEG, PNG, WebP 파일을 선택하세요.");
  });
  try { return await captureJpeg(bitmap); } finally { bitmap.close(); }
}
