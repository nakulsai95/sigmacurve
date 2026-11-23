"""Tests for the NSE downloader; httpx.MockTransport only, no network."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

import httpx
import pytest

from sigmacurve.data.nse_download import (
    BhavcopyUnavailable,
    IndexCloseUnavailable,
    bhavcopy_url,
    fetch_bhavcopy,
    fetch_index_close,
    index_close_url,
    legacy_bhavcopy_url,
)


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    recorded: list[float] = []
    monkeypatch.setattr("sigmacurve.data.nse_download._sleep", recorded.append)
    return recorded


def test_legacy_url_shape() -> None:
    url, name = legacy_bhavcopy_url(date(2025, 1, 2))
    assert url.endswith("/DERIVATIVES/2025/JAN/fo02JAN2025bhav.csv.zip")
    assert name == "fo02JAN2025bhav.csv.zip"


def test_bhavcopy_url_is_udiff_for_every_date() -> None:
    url, name = bhavcopy_url(date(2025, 1, 2))
    assert url.endswith("/fo/BhavCopy_NSE_FO_0_0_0_20250102_F_0000.csv.zip")
    assert name == "BhavCopy_NSE_FO_0_0_0_20250102_F_0000.csv.zip"


def test_udiff_url_shape() -> None:
    url, name = bhavcopy_url(date(2026, 7, 3))
    assert url.endswith("/BhavCopy_NSE_FO_0_0_0_20260703_F_0000.csv.zip")
    assert name == "BhavCopy_NSE_FO_0_0_0_20260703_F_0000.csv.zip"


def test_404_raises_unavailable_without_retry(sleeps: list[float]) -> None:
    calls: list[int] = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(404)

    with pytest.raises(BhavcopyUnavailable) as exc:
        fetch_bhavcopy(date(2026, 7, 3), client=_client(handler))
    assert exc.value.day == date(2026, 7, 3)
    assert exc.value.status == 404
    assert len(calls) == 1 and sleeps == []


def test_short_200_body_raises_unavailable(sleeps: list[float]) -> None:
    client = _client(lambda r: httpx.Response(200, content=b"x" * 199))
    with pytest.raises(BhavcopyUnavailable) as exc:
        fetch_bhavcopy(date(2025, 1, 2), client=client)
    assert exc.value.status == 200


def test_retries_then_succeeds(sleeps: list[float]) -> None:
    calls: list[int] = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(503) if len(calls) < 3 else httpx.Response(200, content=b"x" * 300)

    out = fetch_bhavcopy(date(2025, 1, 2), client=_client(handler))
    assert out.content == b"x" * 300
    assert len(calls) == 3
    assert sleeps == [2, 4]


def test_falls_back_to_legacy_on_udiff_404_for_old_day(sleeps: list[float]) -> None:
    urls: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        urls.append(str(r.url))
        if "/historical/" in str(r.url):
            return httpx.Response(200, content=b"x" * 300)
        return httpx.Response(404)

    out = fetch_bhavcopy(date(2025, 1, 2), client=_client(handler))
    assert out.filename == "fo02JAN2025bhav.csv.zip"
    assert out.url == urls[-1] and len(urls) == 2
    assert out.content == b"x" * 300


def test_no_legacy_fallback_for_udiff_era_day(sleeps: list[float]) -> None:
    urls: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        urls.append(str(r.url))
        return httpx.Response(404)

    with pytest.raises(BhavcopyUnavailable):
        fetch_bhavcopy(date(2026, 7, 3), client=_client(handler))
    assert len(urls) == 1 and not any("/historical/" in u for u in urls)


def test_udiff_server_error_does_not_fall_back(sleeps: list[float]) -> None:
    urls: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        urls.append(str(r.url))
        return httpx.Response(503)

    with pytest.raises(BhavcopyUnavailable) as exc:
        fetch_bhavcopy(date(2025, 1, 2), client=_client(handler))
    assert exc.value.status == 503
    assert not any("/historical/" in u for u in urls)


def test_gives_up_after_three_attempts(sleeps: list[float]) -> None:
    calls: list[int] = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ConnectError("boom")

    with pytest.raises(BhavcopyUnavailable) as exc:
        fetch_bhavcopy(date(2025, 1, 2), client=_client(handler))
    assert exc.value.status == 0
    assert len(calls) == 3 and sleeps == [2, 4]


def test_index_close_url_shape() -> None:
    url, name = index_close_url(date(2025, 1, 2))
    assert name == "ind_close_all_02012025.csv"
    assert url == "https://nsearchives.nseindia.com/content/indices/ind_close_all_02012025.csv"


def test_fetch_index_close_returns_body(sleeps: list[float]) -> None:
    body = b"x" * 300
    client = _client(lambda r: httpx.Response(200, content=body))
    assert fetch_index_close(date(2025, 1, 2), client=client) == body


def test_index_close_404_raises_immediately(sleeps: list[float]) -> None:
    calls: list[int] = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(404)

    with pytest.raises(IndexCloseUnavailable) as exc:
        fetch_index_close(date(2025, 1, 4), client=_client(handler))
    assert exc.value.status == 404 and exc.value.day == date(2025, 1, 4)
    assert len(calls) == 1 and sleeps == []


def test_index_close_retries_three_times(sleeps: list[float]) -> None:
    calls: list[int] = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(503)

    with pytest.raises(IndexCloseUnavailable) as exc:
        fetch_index_close(date(2025, 1, 2), client=_client(handler))
    assert exc.value.status == 503
    assert len(calls) == 3 and sleeps == [2, 4]


def test_unavailable_carries_detail_for_http_status(sleeps: list[float]) -> None:
    client = _client(lambda r: httpx.Response(503))
    with pytest.raises(IndexCloseUnavailable) as exc:
        fetch_index_close(date(2025, 1, 2), client=client)
    assert exc.value.detail == "HTTP 503"


def test_unavailable_carries_detail_for_transport_error(sleeps: list[float]) -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    with pytest.raises(BhavcopyUnavailable) as exc:
        fetch_bhavcopy(date(2025, 1, 2), client=_client(handler))
    assert exc.value.status == 0
    assert exc.value.detail == "ConnectError: boom"


def test_short_body_detail_names_the_size(sleeps: list[float]) -> None:
    client = _client(lambda r: httpx.Response(200, content=b"x" * 10))
    with pytest.raises(IndexCloseUnavailable) as exc:
        fetch_index_close(date(2025, 1, 2), client=client)
    assert exc.value.detail == "HTTP 200 with 10-byte body"
