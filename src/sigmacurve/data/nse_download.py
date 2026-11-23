"""HTTP downloader for NSE F&O bhavcopy archives and niftyindices.com index history."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

import httpx

from sigmacurve.data.nse_bhavcopy import UDIFF_START

ARCHIVE_BASE = "https://nsearchives.nseindia.com/content"
INDEX_HISTORY_URL = "https://www.niftyindices.com/Backpage.aspx/getHistoricaldatatabletoString"
NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}
INDEX_NAMES = {"NIFTY": "NIFTY 50", "INDIAVIX": "INDIA VIX"}
_ATTEMPTS = 3
_BACKOFF_SECONDS = (2, 4)
_MIN_BODY_BYTES = 200
_TIMEOUT_SECONDS = 30

_sleep = time.sleep


class BhavcopyUnavailable(Exception):  # noqa: N818 - name fixed by the plan
    """The bhavcopy for a day could not be obtained (holiday, not published, or server failure)."""

    def __init__(self, day: date, status: int) -> None:
        super().__init__(f"bhavcopy for {day.isoformat()} unavailable (status {status})")
        self.day = day
        self.status = status


class IndexHistoryUnavailable(Exception):  # noqa: N818 - name fixed by the plan
    """Index history for a symbol and range could not be obtained."""

    def __init__(self, symbol: str, start: date, end: date, status: int) -> None:
        super().__init__(
            f"index history {symbol} {start.isoformat()}..{end.isoformat()} "
            f"unavailable (status {status})"
        )
        self.symbol = symbol
        self.start = start
        self.end = end
        self.status = status


@dataclass(frozen=True)
class BhavcopyDownload:
    content: bytes
    filename: str
    url: str


def bhavcopy_url(day: date) -> tuple[str, str]:
    """Return (url, filename) of the UDiFF F&O bhavcopy archive for a trading day."""
    name = f"BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
    return f"{ARCHIVE_BASE}/fo/{name}", name


def legacy_bhavcopy_url(day: date) -> tuple[str, str]:
    """Return (url, filename) of the legacy-format F&O bhavcopy archive for a trading day."""
    mon = day.strftime("%b").upper()
    name = f"fo{day:%d}{mon}{day.year}bhav.csv.zip"
    return f"{ARCHIVE_BASE}/historical/DERIVATIVES/{day.year}/{mon}/{name}", name


def index_history_url(symbol: str, start: date, end: date) -> str:
    """Return the (constant) niftyindices.com history endpoint; the range goes in the body."""
    return INDEX_HISTORY_URL


def index_history_payload(symbol: str, start: date, end: date) -> dict[str, str]:
    """Return the JSON POST body requesting daily history for an index."""
    name = INDEX_NAMES[symbol]
    cinfo = (
        f"{{'name':'{name}','startDate':'{start:%d-%b-%Y}',"
        f"'endDate':'{end:%d-%b-%Y}','indexName':'{name}'}}"
    )
    return {"cinfo": cinfo}


def _request_with_retries(
    send: Callable[[httpx.Client], httpx.Response],
    client: httpx.Client | None,
    fail: Callable[[int], Exception],
    min_body: int,
) -> bytes:
    """Run a request with retry on 5xx and transport errors; raise fail(status) on failure."""
    own = client is None
    http = client if client is not None else _new_client()
    try:
        status = 0
        for attempt in range(_ATTEMPTS):
            try:
                response = send(http)
                status = response.status_code
            except httpx.TransportError:
                status = 0
            else:
                if status == 404:
                    raise fail(status)
                if status < 400:
                    if len(response.content) < min_body:
                        raise fail(status)
                    return response.content
                if status < 500:
                    raise fail(status)
            if attempt < _ATTEMPTS - 1:
                _sleep(_BACKOFF_SECONDS[attempt])
        raise fail(status)
    finally:
        if own:
            http.close()


def _new_client() -> httpx.Client:
    return httpx.Client(headers=NSE_HEADERS, timeout=_TIMEOUT_SECONDS, follow_redirects=True)


def _get_bhavcopy(day: date, url: str, client: httpx.Client | None) -> bytes:
    return _request_with_retries(
        lambda http: http.get(url),
        client,
        lambda status: BhavcopyUnavailable(day, status),
        _MIN_BODY_BYTES,
    )


def fetch_bhavcopy(day: date, *, client: httpx.Client | None = None) -> BhavcopyDownload:
    """Download the bhavcopy zip for a day: UDiFF first, legacy path only for older days on 404."""
    own = client is None
    http = client if client is not None else _new_client()
    try:
        url, name = bhavcopy_url(day)
        try:
            return BhavcopyDownload(_get_bhavcopy(day, url, http), name, url)
        except BhavcopyUnavailable as err:
            if err.status != 404 or day >= UDIFF_START:
                raise
        url, name = legacy_bhavcopy_url(day)
        return BhavcopyDownload(_get_bhavcopy(day, url, http), name, url)
    finally:
        if own:
            http.close()


def fetch_index_history(
    symbol: str, start: date, end: date, *, client: httpx.Client | None = None
) -> bytes:
    """Download raw index history JSON for a symbol and range; parsing happens elsewhere."""
    url = index_history_url(symbol, start, end)
    payload = index_history_payload(symbol, start, end)
    return _request_with_retries(
        lambda http: http.post(url, json=payload),
        client,
        lambda status: IndexHistoryUnavailable(symbol, start, end, status),
        1,
    )
