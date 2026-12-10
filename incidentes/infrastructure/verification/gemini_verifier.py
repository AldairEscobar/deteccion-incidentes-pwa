"""Verificación de violencia con un modelo de visión de la API de Gemini.

Alternativa a Ollama para entornos sin GPU ni memoria (por ejemplo, un
contenedor en la nube). Solo usa la librería estándar (``urllib``). La clave
se lee de la variable de entorno ``GEMINI_API_KEY`` y nunca se registra.
Contrato **fail-closed**: ante error, timeout, límite de cuota o respuesta
inválida devuelve ``Verdict(violent=False)``.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
import urllib.error
import urllib.request

from incidentes.domain.entities import IncidentType, Suspicion, Verdict
from incidentes.domain.ports import ViolenceVerifier
from incidentes.infrastructure.verification.ollama_verifier import (
    PROMPT_TEMPLATE,
    OllamaViolenceVerifier,
)

log = logging.getLogger(__name__)

API_BASE = "https://generativelanguage.googleapis.com/v1beta"


class GeminiViolenceVerifier(ViolenceVerifier):
    """Cliente de ``generateContent`` de Gemini con una imagen JPEG."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        timeout_sec: int = 60,
        min_interval_sec: float = 4.5,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._timeout = timeout_sec
        # El nivel gratuito permite ~15 peticiones por minuto: se espacian.
        self._min_interval = min_interval_sec
        self._lock = threading.Lock()
        self._last_call = 0.0

    @property
    def name(self) -> str:
        return f"gemini/{self._model}"

    def ping(self) -> bool:
        """Comprueba que la clave y el modelo responden. Nunca lanza."""
        try:
            request = urllib.request.Request(
                f"{API_BASE}/models/{self._model}",
                headers={"x-goog-api-key": self._api_key},
            )
            with urllib.request.urlopen(request, timeout=10) as response:
                ok = response.status == 200
            log.warning("gemini ping %s: %s", self._model, "OK" if ok else "fallo")
            return ok
        except Exception as exc:
            detail = ""
            if isinstance(exc, urllib.error.HTTPError):
                try:
                    detail = f" HTTP {exc.code}: {exc.read().decode()[:300]}"
                except Exception:
                    detail = f" HTTP {exc.code}"
            else:
                detail = f" {exc}"
            log.warning(
                "gemini ping %s falló: %s%s",
                self._model,
                type(exc).__name__,
                detail.replace(self._api_key, "***"),
            )
            return False

    def _throttle(self) -> None:
        with self._lock:
            wait = self._min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()

    def verify(self, jpeg_bytes: bytes, suspicion: Suspicion) -> Verdict:
        """Envía el JPEG y el contexto; parsea un veredicto JSON."""
        suspicion_type = getattr(suspicion, "type", IncidentType.NOTHING)
        suspicion_label = getattr(suspicion, "label", "")
        try:
            self._throttle()
            payload = {
                "contents": [
                    {
                        "parts": [
                            {
                                "text": PROMPT_TEMPLATE.format(
                                    stype=suspicion_type, slabel=suspicion_label
                                )
                            },
                            {
                                "inline_data": {
                                    "mime_type": "image/jpeg",
                                    "data": base64.b64encode(jpeg_bytes).decode(),
                                }
                            },
                        ]
                    }
                ],
                "generationConfig": {
                    "temperature": 0.1,
                    "maxOutputTokens": 1024,
                    "responseMimeType": "application/json",
                },
            }
            request = urllib.request.Request(
                f"{API_BASE}/models/{self._model}:generateContent",
                data=json.dumps(payload).encode(),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": self._api_key,
                },
            )
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                body = json.loads(response.read().decode())
            text = "".join(
                part.get("text", "")
                for part in body["candidates"][0]["content"]["parts"]
            )
            verdict = OllamaViolenceVerifier.parse_verdict(
                text, fallback_type=suspicion_type
            )
            log.warning(
                "gemini respondió: violento=%s conf=%.2f tipo=%s :: %s",
                verdict.violent,
                verdict.confidence,
                verdict.type,
                str(verdict.reason)[:120],
            )
            return verdict
        except Exception as exc:
            detail = ""
            if isinstance(exc, urllib.error.HTTPError):
                try:
                    detail = f" HTTP {exc.code}: {exc.read().decode()[:200]}"
                except Exception:
                    detail = f" HTTP {exc.code}"
            log.warning(
                "verificador %s falló (fail-closed, sin alarma): %s%s",
                self._model,
                type(exc).__name__,
                detail.replace(self._api_key, "***"),
            )
            return Verdict(
                False, 0.0, IncidentType.NOTHING, f"verifier-error: {type(exc).__name__}"
            )
