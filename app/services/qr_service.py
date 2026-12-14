"""Stateless in-memory QR code generator (qrcode + Pillow -> Base64 PNG)."""

import base64
import io

import qrcode


def generate_ticket_qr_base64(payload: str) -> str:
    """Render a QR code PNG entirely in memory (no ephemeral disk writes)."""
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(payload)
    qr.make(fit=True)

    img = qr.make_image(fill_color="#0B0F19", back_color="#FFFFFF")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    encoded = base64.b64encode(buf.read()).decode("ascii")
    return f"data:image/png;base64,{encoded}"
