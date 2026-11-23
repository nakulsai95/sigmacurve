# 0004. NSE data sources for the daily layer

Date: 2026-11-23
Outcome: Proceed
Expert agreed: not required (engineering decision)

## Context

Plan 1 needs free daily NIFTY derivatives and index history from 2015. NSE has
changed file formats and paths over that period, and its servers reject some
request types. The sources below were established while implementing and
backfilling the data layer.

## Decision

**F&O bhavcopy** comes from `nsearchives.nseindia.com`.

- UDiFF files (`BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip`), observed from
  about January 2024, are tried first for every date.
- The legacy path (`content/historical/DERIVATIVES/YYYY/MON/foDDMONYYYYbhav.csv.zip`),
  which serves 2015 to 5 July 2024, is the fallback when UDiFF answers 404.
- The two formats overlap in 2024, so no date range is hard-coded. Trying UDiFF
  first for every date means the cut-over needs no maintained boundary.
- The parser dispatches on filename, so each stored raw file is parsed by the
  parser that matches its format.
- Only GET is used. NSE answers HEAD requests with 503, so existence probes by
  HEAD are not possible.

**Index data** comes from the per-day file
`content/indices/ind_close_all_DDMMYYYY.csv`, from which the Nifty 50 and India
VIX rows are taken. One file per day keeps the same raw-file provenance as
bhavcopy.

**Rejected:** the niftyindices.com historical endpoint. It redirects to its home
page rather than returning data, so it cannot be used unattended.

**Trading calendar:** a trading day is a weekday not listed under `holidays` in
`config/nse_holidays.yaml`, or a weekend day listed under `special_sessions`
there (full weekend sessions such as the Saturday Union Budget sessions).
Muhurat sessions are excluded on purpose: they are a token session on a holiday,
not a full trading day, so they are never fetched and never reported missing.

**Verification:** the holiday list (`config/nse_holidays.yaml`) and lot sizes
(`config/lot_sizes.yaml`) were written from memory and are checked against the
real backfill. An "unavailable" result on a day that is not in the holiday list
means a gap in the YAML. The reverse error (a real trading day wrongly listed as
a holiday) is not detected by the backfill, because listed holidays are never
fetched; it has to be caught by reviewing the YAML against the NSE circulars.
UDiFF `NewBrdLotQty` checks lot sizes from 2024 on (`lot_size_mismatch` rows in
the quality table).

## Consequences

- Every date costs at most two GETs. Downloads are retried and each raw file is
  stored with provenance before parsing.
- If NSE changes either path, the day is reported unavailable by `quality`
  rather than silently skipped.
- Pre-2024 lot sizes cannot be checked against a UDiFF field and rely on the
  YAML.
