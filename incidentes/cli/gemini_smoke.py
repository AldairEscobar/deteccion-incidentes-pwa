"""Prueba directa del verificador Gemini con un frame de un video.

Uso: GEMINI_API_KEY=... python -m incidentes.cli.gemini_smoke video.mp4
"""

from __future__ import annotations

import os
import sys

import cv2

from incidentes.domain.entities import IncidentType, Suspicion
from incidentes.infrastructure.verification.gemini_verifier import (
    GeminiViolenceVerifier,
)


def main() -> int:
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key or len(sys.argv) < 2:
        print("uso: GEMINI_API_KEY=... python -m incidentes.cli.gemini_smoke video.mp4")
        return 2
    verifier = GeminiViolenceVerifier(key)
    print("ping:", verifier.ping())
    cap = cv2.VideoCapture(sys.argv[1])
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
    for pos in (0.2, 0.5, 0.8):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * pos))
        ok, frame = cap.read()
        if not ok:
            continue
        _, buf = cv2.imencode(".jpg", frame)
        suspicion = Suspicion(0, 0.0, IncidentType.FIGHT, "prueba manual")
        verdict = verifier.verify(buf.tobytes(), suspicion)
        print(f"frame@{pos:.0%}:", verdict)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
