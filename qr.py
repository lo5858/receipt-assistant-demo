"""Fast decoder for Taiwan e-invoice QR codes (電子發票證明聯).

Left QR : invoice no, date, random code, total, seller ID, first items.
Right QR: starts with '**', remaining items.
Item fields are name:qty:price; encoding 0=Big5, 1=UTF-8, 2=Base64.
Tries cheap passes first and stops as soon as both QR codes are found.
"""
import base64
import re
from io import BytesIO

import cv2
import numpy as np
import zxingcpp

LEFT = re.compile(rb"^[A-Z]{2}\d{8}\d{7}")


def _dec(raw: bytes, enc: str) -> str:
    """Decode an item field. Some stores declare the wrong encoding, so try strict
    UTF-8 and Big5 first, then fall back to the declared one."""
    if enc == "2":
        try:
            raw = base64.b64decode(raw)
        except Exception:
            pass
    for codec in ("utf-8", "big5"):
        try:
            return raw.decode(codec).strip()
        except UnicodeDecodeError:
            continue
    return raw.decode("big5" if enc == "0" else "utf-8", "replace").strip()


def _passes(gray):
    h, w = gray.shape
    s = 1600 / max(h, w)
    small = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else gray
    yield small                                    # 1. fast: downscaled
    yield gray                                     # 2. full resolution
    hs, ws = small.shape                           # 3. middle band where QR codes sit, enlarged
    band = small[int(hs * 0.3):int(hs * 0.85), :]
    yield cv2.resize(band, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    yield cv2.createCLAHE(2.0, (8, 8)).apply(band)  # 4. contrast boost
    blur = cv2.GaussianBlur(band, (0, 0), 3)        # 5. sharpen for blurry photos
    yield cv2.resize(cv2.addWeighted(band, 1.8, blur, -0.8, 0), None, fx=2, fy=2)
    yield cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,  # 6. uneven light
                                cv2.THRESH_BINARY, 51, 10)


def decode(image_bytes: bytes) -> dict:
    """Return {} if no left QR was found, else invoice fields and items."""
    arr = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_GRAYSCALE)
    if arr is None:
        return {}
    left = right = None
    for img in _passes(arr):
        for r in zxingcpp.read_barcodes(img, formats=zxingcpp.BarcodeFormat.QRCode,
                                        try_rotate=True, try_downscale=True):
            b = r.bytes
            if b.startswith(b"**"):
                right = right or b
            elif LEFT.match(b):
                left = left or b
        if left and right:
            break
    if not left:
        return {}
    t = left.decode("latin-1")
    parts = left.split(b":")
    enc = parts[4].decode(errors="replace") if len(parts) > 4 else "1"
    vals = [_dec(x, enc) for x in parts[5:]]
    if right and len(right) > 2:
        vals += [_dec(x, enc) for x in right[2:].split(b":") if x.strip(b"* ")]
    items = []
    for i in range(0, len(vals) - 2, 3):
        try:
            items.append({"name": vals[i], "quantity": float(vals[i + 1]), "price": float(vals[i + 2])})
        except ValueError:
            break
    return {
        "invoice_no": f"{t[:2]}-{t[2:10]}",
        "date": f"{int(t[10:13]) + 1911}-{t[13:15]}-{t[15:17]}",
        "total": float(int(t[29:37], 16)),
        "seller_id": t[45:53],
        "items": items,
        "right_qr_found": bool(right),
    }
