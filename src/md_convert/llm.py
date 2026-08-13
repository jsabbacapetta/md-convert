"""Client OpenRouter (API compatibile OpenAI) per testo e vision.

Ogni chiamata degrada a None invece di sollevare: la conversione non deve mai
fallire per colpa del fallback cloud, al massimo produce meno metadati.
"""

from __future__ import annotations

import base64
import json
import logging
import time
from pathlib import Path

import httpx

from .config import LLMConfig

log = logging.getLogger(__name__)

HEADERS_EXTRA = {
    "HTTP-Referer": "https://github.com/local/md-convert",
    "X-Title": "md-convert",
}


def extract_json(raw: str) -> dict | None:
    """Primo oggetto JSON completo dentro la risposta, ignorando quel che lo circonda."""
    text = raw.strip()
    if text.startswith("```"):
        parts = text.split("```")
        if len(parts) > 1:
            text = parts[1].removeprefix("json").strip()

    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    if start < 0:
        return None
    depth, in_string, escaped = 0, False, False
    for i, char in enumerate(text[start:], start):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    parsed = json.loads(text[start : i + 1])
                    return parsed if isinstance(parsed, dict) else None
                except json.JSONDecodeError:
                    return None
    return None


class LLM:
    def __init__(self, cfg: LLMConfig):
        self.cfg = cfg
        self.calls = 0

    @property
    def usable(self) -> bool:
        return self.cfg.usable

    def _post(self, payload: dict) -> str | None:
        if not self.usable:
            return None
        headers = {"Authorization": f"Bearer {self.cfg.api_key}", **HEADERS_EXTRA}
        url = f"{self.cfg.base_url.rstrip('/')}/chat/completions"
        for attempt in range(self.cfg.max_retries):
            try:
                r = httpx.post(url, headers=headers, json=payload, timeout=self.cfg.timeout_s)
                if r.status_code == 429 or r.status_code >= 500:
                    raise httpx.HTTPError(f"HTTP {r.status_code}: {r.text[:200]}")
                r.raise_for_status()
                self.calls += 1
                return r.json()["choices"][0]["message"]["content"]
            except (httpx.HTTPError, KeyError, IndexError, json.JSONDecodeError) as e:
                wait = 2**attempt
                log.warning("LLM tentativo %d fallito (%s), riprovo tra %ds", attempt + 1, e, wait)
                if attempt == self.cfg.max_retries - 1:
                    log.error("LLM non disponibile, proseguo senza: %s", e)
                    return None
                time.sleep(wait)
        return None

    def text(self, prompt: str, *, system: str | None = None, model: str | None = None,
             max_tokens: int = 2000, json_mode: bool = False) -> str | None:
        messages = ([{"role": "system", "content": system}] if system else []) + [
            {"role": "user", "content": prompt}
        ]
        payload = {
            "model": model or self.cfg.text_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0.1,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        return self._post(payload)

    def vision(self, prompt: str, images: list[Path | bytes], *, model: str | None = None,
               max_tokens: int = 4000, mime: str = "image/png") -> str | None:
        parts: list[dict] = [{"type": "text", "text": prompt}]
        for img in images:
            data = img.read_bytes() if isinstance(img, Path) else img
            b64 = base64.b64encode(data).decode()
            parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
        return self._post(
            {
                "model": model or self.cfg.vision_model,
                "messages": [{"role": "user", "content": parts}],
                "max_tokens": max_tokens,
                "temperature": 0.1,
            }
        )

    def json(self, prompt: str, *, system: str | None = None, model: str | None = None,
             attempts: int = 2) -> dict | None:
        """JSON con estrazione tollerante e un secondo tentativo.

        Anche in json_mode capita che il modello incornici la risposta o ci
        appiccichi del testo attorno: succede di rado ma abbastanza da lasciare
        note senza titolo ne' tag, e senza traccia del perche'.
        """
        for attempt in range(1, attempts + 1):
            raw = self.text(prompt, system=system, model=model, json_mode=True, max_tokens=3000)
            if not raw:
                return None
            parsed = extract_json(raw)
            if parsed is not None:
                return parsed
            log.warning(
                "risposta LLM non e' JSON valido (tentativo %d/%d): %r",
                attempt, attempts, raw[:300],
            )
        return None
