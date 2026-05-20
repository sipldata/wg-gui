"""QR code helpers for mobile peer configs."""
from __future__ import annotations

import io


def png_bytes(data: str) -> bytes:
    """Return PNG bytes for a QR code that encodes `data`."""
    import qrcode

    img = qrcode.make(data)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def ascii_art(data: str) -> str:
    """Return a terminal-friendly QR code (for SSH sessions)."""
    import qrcode

    qr = qrcode.QRCode(border=1)
    qr.add_data(data)
    qr.make(fit=True)
    buf = io.StringIO()
    qr.print_ascii(out=buf, invert=True)
    return buf.getvalue()
