"""HTTP downloader for NSE F&O bhavcopy archives and the daily index close archive."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

import httpx

# The legacy archive path is only tried (after a UDiFF 404) for days before this date. Legacy
# files stop on 5 July 2024; the margin avoids a hard-coded cut-over (decision 0004) while
# sparing a pointless second GET for recent days.
UDIFF_START = date(2026, 7, 1)

ARCHIVE_BASE = "https://nsearchives.nseindia.com/content"
NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}
_ATTEMPTS = 3
_BACKOFF_SECONDS = (2, 4)
_MIN_BODY_BYTES = 200
_TIMEOUT_SECONDS = 30

_sleep = time.sleep


class _DayUnavailable(Exception):  # noqa: N818 - base for the named exceptions below
    """A per-day archive file could not be obtained (holiday, not published, or server failure)."""

    def __init__(self, what: str, day: date, status: int, detail: str = "") -> None:
        super().__init__(f"{what} for {day.isoformat()} unavailable (status {status})")
        self.day = day
        # HTTP status of the last attempt; 0 when the last attempt was a transport error.
        self.status = status
        self.detail = detail or f"HTTP {status}"


class BhavcopyUnavailable(_DayUnavailable):  # noqa: N818 - name fixed by the plan
    """The bhavcopy for a day could not be obtained."""

    def __init__(self, day: date, status: int, detail: str = "") -> None:
        super().__init__("bhavcopy", day, status, detail)


class IndexCloseUnavailable(_DayUnavailable):  # noqa: N818 - name fixed by the ruling
    """The index close file for a day could not be obtained."""

    def __init__(self, day: date, status: int, detail: str = "") -> None:
        super().__init__("index close file", day, status, detail)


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


def index_close_url(day: date) -> tuple[str, str]:
    """Return (url, filename) of the all-indices daily close CSV for a trading day."""
    name = f"ind_close_all_{day:%d%m%Y}.csv"
    return f"{ARCHIVE_BASE}/indices/{name}", name


def _request_with_retries(
    send: Callable[[httpx.Client], httpx.Response],
    client: httpx.Client | None,
    fail: Callable[[int, str], Exception],
    min_body: int,
) -> bytes:
    """Run a request with retry on 5xx and transport errors; raise fail(status, detail)."""
    own = client is None
    http = client if client is not None else _new_client()
    try:
        status, detail = 0, ""
        for attempt in range(_ATTEMPTS):
            try:
                response = send(http)
                status, detail = response.status_code, f"HTTP {response.status_code}"
            except httpx.TransportError as err:
                status, detail = 0, f"{type(err).__name__}: {err}"
            else:
                if status == 404:
                    raise fail(status, detail)
                if status < 400:
                    if len(response.content) < min_body:
                        raise fail(status, f"{detail} with {len(response.content)}-byte body")
                    return response.content
                if status < 500:
                    raise fail(status, detail)
            if attempt < _ATTEMPTS - 1:
                _sleep(_BACKOFF_SECONDS[attempt])
        raise fail(status, detail)
    finally:
        if own:
            http.close()


def _new_client() -> httpx.Client:
    return httpx.Client(headers=NSE_HEADERS, timeout=_TIMEOUT_SECONDS, follow_redirects=True)


def _get_bhavcopy(day: date, url: str, client: httpx.Client | None) -> bytes:
    return _request_with_retries(
        lambda http: http.get(url),
        client,
        lambda status, detail: BhavcopyUnavailable(day, status, detail),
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


def fetch_index_close(day: date, *, client: httpx.Client | None = None) -> bytes:
    """Download the all-indices daily close CSV for a day; parsing happens elsewhere."""
    url, _ = index_close_url(day)
    return _request_with_retries(
        lambda http: http.get(url),
        client,
        lambda status, detail: IndexCloseUnavailable(day, status, detail),
        _MIN_BODY_BYTES,
    )
