#!/usr/bin/env python3
"""얼굴 인식과 얼굴 등록용 접속 QR 카드를 A4 PDF로 만들어 IPP 프린터에 보낸다.

  apps/api/.venv/bin/python scripts/print-qr.py              # 터널 주소로 접속 QR을 만들어 인쇄
  apps/api/.venv/bin/python scripts/print-qr.py --no-print   # localfiles/qr/cards.pdf 만 만든다
  apps/api/.venv/bin/python scripts/print-qr.py --only demo  # 인식용만 인쇄. 등록용은 --only admin
  apps/api/.venv/bin/python scripts/print-qr.py --url https://host/dave-face/ --printer ipp://host:631/ipp/print

접속 QR에는 화면 주소만 들어간다. 외부 접속에는 기존 WorkGate 로그인을 사용한다.
터널 주소는 터널이 재시작하면 바뀌므로 카드에 만든 시각을 찍는다. 한글 폰트가 없어 글자는 영문이다.
"""

import argparse
import datetime
import io
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import segno
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
TUNNEL_LOG = Path.home() / "works" / "baro_tunnel" / "localfiles" / "keeper-out.log"
OUT = ROOT / "localfiles" / "qr" / "cards.pdf"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
DPI = 150
PAGE = (round(8.27 * DPI), round(11.69 * DPI))  # A4
CARDS = {  # 이름 -> (제목, 설명, 데모 주소 뒤에 붙는 경로)
    "demo": ("Dave Face - Face Recognition", ["Scan with your phone camera.", "Open with your WorkGate session."], ""),
    "admin": ("Dave Face - Face Registration", ["Register and check a face.", "Open with your WorkGate session."], "admin"),
}


def tunnel_url():
    hosts = re.findall(r"https://[a-z0-9-]+\.trycloudflare\.com", TUNNEL_LOG.read_text(errors="replace"))
    if not hosts:
        sys.exit(f"no tunnel address in {TUNNEL_LOG}")
    return hosts[-1] + "/dave-face/"


def find_printer():
    found = subprocess.run(["ippfind", "-T", "5"], capture_output=True, text=True).stdout.split()
    if not found:
        sys.exit("no IPP printer found (ippfind)")
    return found[0]


def font(size):
    try:
        return ImageFont.truetype(FONT, size)
    except OSError:
        return ImageFont.load_default(size)


def card(title, lines, qr_url, stamp):
    page = Image.new("RGB", PAGE, "white")
    draw = ImageDraw.Draw(page)
    width, height = PAGE
    buffer = io.BytesIO()
    segno.make(qr_url, error="m").save(buffer, kind="png", scale=10, border=2)
    side = round(width * 0.6)
    page.paste(Image.open(buffer).convert("RGB").resize((side, side), Image.NEAREST), ((width - side) // 2, round(height * 0.2)))
    draw.text((width / 2, height * 0.12), title, fill="black", font=font(64), anchor="mm")
    y = height * 0.2 + side + 60
    for line in lines:
        draw.text((width / 2, y), line, fill="black", font=font(34), anchor="mm")
        y += 50
    draw.text((width / 2, y + 30), qr_url, fill="#333333", font=font(26), anchor="mm")
    draw.text((width / 2, height - 80), f"Printed {stamp} - the address changes when the tunnel restarts",
              fill="#666666", font=font(22), anchor="mm")
    return page


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", help="base URL of the demo page (default: latest tunnel address + /dave-face/)")
    parser.add_argument("--only", choices=sorted(CARDS), help="just one card")
    parser.add_argument("--printer", help="IPP URI (default: the first printer ippfind sees)")
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--no-print", action="store_true", help="only write the PDF")
    args = parser.parse_args()

    base = args.url or tunnel_url()
    parsed = urlsplit(base)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None or parsed.query or parsed.fragment:
        parser.error("use a UI address without credentials, query parameters or fragments")
    if not base.endswith("/"):
        base += "/"
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    pages = []
    for name in [args.only] if args.only else list(CARDS):
        title, lines, path = CARDS[name]
        pages.append(card(title, lines, base + path, stamp))

    args.out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        pages[0].save(handle, "PDF", resolution=DPI, save_all=True, append_images=pages[1:])
    print(f"wrote {args.out} ({len(pages)} page(s))")
    if args.no_print:
        return
    printer = args.printer or find_printer()
    print(f"printing to {printer}")
    result = subprocess.run(["ipptool", "-t", "-f", str(args.out), "-d", "filetype=application/pdf", printer,
                             "print-job.test"], capture_output=True, text=True)
    sys.stdout.write(result.stdout)
    if result.returncode != 0:
        sys.exit(result.stderr or f"ipptool exit {result.returncode}")


if __name__ == "__main__":
    main()
