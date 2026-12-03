"""Nazik HTTP istemcisi + disk cache.

Amac: ucretsiz CSV kaynagini yormadan, gereksiz indirme yapmadan calismak.
- Ayni dosya TTL suresi dolmadan tekrar indirilmez.
- Host basina hafif rate limit uygulanir; dosyalar paralel indirilebilir.
- ETag / If-Modified-Since ile 304 donen dosya yeniden yazilmaz.
- Gecici hata olursa eski cache kullanilir.
- Birincil kaynak engellendiginde anahtarsiz okuyucu yedegi devreye girer.
"""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import requests


class DataError(RuntimeError):
    """Veri indirme/okuma hatasi."""


class Cancelled(RuntimeError):
    """Kullanici islemi iptal etti; kismi sonuclar kullanilmaz."""


class NotModified(DataError):
    """Sunucu 304 dondurdu; mevcut cache gecerli."""


READER_PREFIX = "https://r.jina.ai/http://"

BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


class DiskCache:
    def __init__(
        self,
        root: Path,
        *,
        delay_seconds: float = 0.1,
        timeout_seconds: int = 30,
        logger: logging.Logger | None = None,
        reader_fallback: bool = True,
        retries: int = 2,
        cancel_event=None,
    ) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.delay_seconds = max(0.0, float(delay_seconds))
        self.timeout_seconds = int(timeout_seconds)
        self.logger = logger or logging.getLogger("kuponbot.cache")
        self.reader_fallback = bool(reader_fallback)
        self.retries = max(0, int(retries))
        self.cancel_event = cancel_event
        self._primary_disabled = False
        self._last_request_at: dict[str, float] = {}
        self._validators: dict[str, tuple[str | None, str | None]] = {}
        self._session = requests.Session()
        self._session.headers.update(
            {
                "User-Agent": BROWSER_USER_AGENT,
                "Accept": "text/csv,text/plain,application/csv,*/*",
                "Accept-Language": "en-US,en;q=0.9,tr;q=0.8",
            }
        )

    def _safe_key(self, key: str) -> str:
        return re.sub(r"[^A-Za-z0-9._-]", "_", key)

    def _check_cancel(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise Cancelled("Islem iptal edildi")

    def _wait_for_rate_limit(self, url: str, delay: float | None = None) -> None:
        wait = self.delay_seconds if delay is None else max(0.0, float(delay))
        host = urlparse(url).netloc or url
        last = self._last_request_at.get(host, 0.0)
        remaining = wait - (time.monotonic() - last)
        if remaining > 0:
            time.sleep(remaining)

    @staticmethod
    def _reader_url(url: str) -> str:
        if "://" not in url:
            return READER_PREFIX + url
        return READER_PREFIX + url.split("://", 1)[1]

    @staticmethod
    def _strip_reader_preamble(content: bytes) -> bytes:
        marker = b"Markdown Content:"
        if marker in content:
            return content.split(marker, 1)[1].lstrip(b"\r\n")
        return content

    def _download_once(
        self,
        url: str,
        *,
        attempts: int,
        min_delay: float | None = None,
    ) -> bytes:
        last_error: Exception | None = None
        etag, modified = self._validators.get(url, (None, None))
        headers: dict[str, str] = {}
        if etag:
            headers["If-None-Match"] = etag
        if modified:
            headers["If-Modified-Since"] = modified

        for attempt in range(attempts):
            self._check_cancel()
            self._wait_for_rate_limit(url, min_delay)
            try:
                response = self._session.get(
                    url,
                    timeout=self.timeout_seconds,
                    headers=headers or None,
                )
                self._last_request_at[urlparse(url).netloc or url] = time.monotonic()
                if response.status_code == 200:
                    self._validators[url] = (
                        response.headers.get("ETag"),
                        response.headers.get("Last-Modified"),
                    )
                    return response.content
                if response.status_code == 304:
                    raise NotModified(url)
                if response.status_code == 404:
                    raise DataError(f"Dosya bulunamadi (404): {url}")
                if response.status_code in {429, 500, 502, 503, 504}:
                    last_error = DataError(f"HTTP {response.status_code}: {url}")
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise DataError(f"HTTP {response.status_code}: {url}")
            except requests.RequestException as exc:
                self._last_request_at[urlparse(url).netloc or url] = time.monotonic()
                last_error = exc
                if attempt + 1 < attempts:
                    time.sleep(1.5 * (attempt + 1))
        raise DataError(f"Indirme basarisiz: {url} ({last_error})")

    def _download(self, url: str) -> bytes:
        if not self._primary_disabled:
            try:
                return self._download_once(url, attempts=1 + self.retries)
            except NotModified:
                raise
            except DataError as primary_error:
                if not self.reader_fallback or "404" in str(primary_error):
                    raise
                self._primary_disabled = True
                reader_url = self._reader_url(url)
                self.logger.warning(
                    "Birincil kaynak basarisiz, anahtarsiz yedek okuyucuya gecildi: %s (%s)",
                    reader_url,
                    primary_error,
                )
        else:
            reader_url = self._reader_url(url)

        try:
            content = self._download_once(
                reader_url,
                attempts=2 + self.retries,
                min_delay=max(3.0, self.delay_seconds),
            )
        except DataError as fallback_error:
            raise DataError(
                f"Indirme basarisiz: {url}; yedek okuyucu da basarisiz: {fallback_error}"
            ) from fallback_error
        return self._strip_reader_preamble(content)

    def get(self, key: str, url: str, ttl_hours: float) -> bytes:
        """Cache'te taze dosya varsa onu, yoksa indirip cache'leyip dondurur."""
        self._check_cancel()
        path = self.root / self._safe_key(key)
        ttl_seconds = max(0.0, float(ttl_hours)) * 3600.0

        if path.exists():
            age = time.time() - path.stat().st_mtime
            if age <= ttl_seconds:
                return path.read_bytes()

        try:
            content = self._download(url)
        except NotModified:
            if path.exists():
                path.touch()
                self.logger.info("Degismedi (304): %s", url)
                return path.read_bytes()
            raise DataError(f"304 alindi ama cache yok: {url}")
        except DataError as exc:
            if path.exists():
                self.logger.warning("Indirme basarisiz, eski cache kullaniliyor: %s", exc)
                return path.read_bytes()
            raise

        temp_path = path.with_suffix(path.suffix + ".tmp")
        temp_path.write_bytes(content)
        temp_path.replace(path)
        self.logger.info("Indirildi: %s (%d bayt)", url, len(content))
        return content
