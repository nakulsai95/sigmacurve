"""Tests for the NSE downloader; httpx.MockTransport only, no network."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date

import httpx
import pytest

from sigmacurve.data.nse_download import (
    BhavcopyUnavailable,
    IndexHistoryUnavailable,
    bhavcopy_url,
    fetch_bhavcopy,
    fetch_index_history,
    index_history_payload,
    index_history_url,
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


def test_index_history_payload_names() -> None:
    body = index_history_payload("NIFTY", date(2025, 1, 2), date(2025, 1, 31))
    assert json.loads(body["cinfo"].replace("'", '"')) == {
        "name": "NIFTY 50",
        "startDate": "02-Jan-2025",
        "endDate": "31-Jan-2025",
        "indexName": "NIFTY 50",
    }
    vix = index_history_payload("INDIAVIX", date(2025, 1, 2), date(2025, 1, 3))
    assert "INDIA VIX" in vix["cinfo"]
    assert index_history_url("NIFTY", date(2025, 1, 2), date(2025, 1, 3)).endswith(
        "/Backpage.aspx/getHistoricaldatatabletoString"
    )


def test_fetch_index_history_posts_and_returns_body(sleeps: list[float]) -> None:
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        return httpx.Response(200, content=b'{"d": "[]"}')

    out = fetch_index_history("NIFTY", date(2025, 1, 2), date(2025, 1, 3), client=_client(handler))
    assert out == b'{"d": "[]"}'
    assert seen[0].method == "POST"
    assert "NIFTY 50" in json.loads(seen[0].content)["cinfo"]


def test_index_history_failure_raises(sleeps: list[float]) -> None:
    client = _client(lambda r: httpx.Response(500))
    with pytest.raises(IndexHistoryUnavailable) as exc:
        fetch_index_history("NIFTY", date(2025, 1, 2), date(2025, 1, 3), client=client)
    assert exc.value.status == 500 and exc.value.symbol == "NIFTY"
    assert sleeps == [2, 4]
