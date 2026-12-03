from __future__ import annotations

from kupon.data.cache import DataError, DiskCache


def test_reader_url_keeps_host_and_path():
    assert (
        DiskCache._reader_url("https://www.football-data.co.uk/fixtures.csv")
        == "https://r.jina.ai/http://www.football-data.co.uk/fixtures.csv"
    )


def test_strip_reader_preamble():
    raw = b"Title: test\n\nMarkdown Content:\ncol1,col2\n1,2\n"
    assert DiskCache._strip_reader_preamble(raw) == b"col1,col2\n1,2\n"


def test_download_falls_back_to_reader(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path, delay_seconds=0, reader_fallback=True)
    calls: list[str] = []

    def fake_download(url: str, *, attempts: int, min_delay: float | None = None) -> bytes:
        calls.append(url)
        if url.startswith("https://r.jina.ai/"):
            return b"Markdown Content:\nok"
        raise DataError("primary blocked")

    monkeypatch.setattr(cache, "_download_once", fake_download)

    assert cache._download("https://example.com/data.csv") == b"ok"
    assert calls[0] == "https://example.com/data.csv"
    assert calls[1] == "https://r.jina.ai/http://example.com/data.csv"
