# Changelog

This project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html) and [Keep a Changelog](https://keepachangelog.com/en/1.0.0/) format.

## [0.16.1] - 2026-12-01

### Fixed
- Endpoints that make blocking database or S3 calls are now plain (sync) functions, so FastAPI runs them in its thread pool. Before, they were `async` and blocked the event loop, so one slow request stalled every other request to the server.
- Track hub `trackDb.txt`: the track id is now `bedbase_<bed_id>` (UCSC requires a leading letter), labels are cleaned of newlines and trailing backslashes and cut to UCSC's 17/76 character limits, and fields are tab-separated without a stray space.
- Link preview (OG) cards: a failed font load is no longer cached, so the next request retries instead of every card failing, and a missing logo no longer gets the site's HTML in place of the SVG.
- Text search with a GEO/ENCODE accession now applies the `genome` and `assay` filters (before: they were ignored, so other genomes and assays came back). Exact BED id search still ignores them and returns the named file.
- `/v1/bed/search/text` with an exact BED id reports the same `count` for every page (before: 1 or the catalog size, depending on `limit` and `offset`).
- MCP: `get_regions` rejects negative `start`/`end` as invalid input, `list_bed` refuses hand-built page tokens, `get_bedset` looks up member names in one query, and the stdio server no longer opens two database connections when the first calls arrive together.

### Changed
- Production task definition: the API logs to CloudWatch (`/ecs/bedhost`, non-blocking) and reserves 128 CPU units at the container level.

## [0.16.0] - 2026-11-20

### Added
- MCP server, so chatbots and agents can use BEDbase: 11 read-only tools to search and read BED files and BEDsets, list genomes, assays, and exports, and read regions. It is served at `/mcp` (Streamable HTTP) when the `mcp` extra is installed, and over stdio by the `bedhost-mcp` command (set `BEDBASE_CONFIG`).
- A "Use BEDbase with AI" section on the home page, with the MCP connect command and a starter prompt. New files for AI agents: bedbase.org/llms.txt and bedbase.org/SKILL.md (the API on one page), plus an MCP setup page in the docs.
- A Genome Browser button on BED file pages that have a bigBed file opens the file in the UCSC Genome Browser, through new track hub endpoints (`/v1/bed/{bed_id}/track_hub`).
- A Metrics link in the desktop navigation menu.
- `POST /v1/bed/batch`: metadata for up to 1000 BED files in one request.
- `POST /v1/bed/collection/stats`: distribution statistics aggregated across up to 1000 BED files.
- `GET /v1/bedset/{bedset_id}/metadata/distributions`: a bedset's aggregated distribution statistics.
- `GET /v1/bed/{bed_id}/metadata/stats?distributions=true` also returns the file's distribution arrays (off by default).

### Changed
- `/v1/bed/search/text` answers exact BED ids and GEO/ENCODE accessions even when ML models are off. Only free-text queries return 503 then.
- `/v1/bed/search/text` with an exact BED id: the first page is the file followed by `limit - 1` similar files (before: `limit + 1` rows), and later pages continue the similar files (before: only the file again).
- `/v1/bed/search/text` with an accession honors `limit` and `offset` (before: every matching file at once).
- The text embedding models (dense and sparse) can come from embedding servers instead of being loaded in-process, through bbconf's `embedding_server:` config block. The production configs use servers for both, read from AWS SSM (`EMBEDDING_DENSE_URL`, `EMBEDDING_SPARSE_URL`, `EMBEDDING_API_KEY`). The region model still runs in-process.
- Requires bbconf 0.17.0. The new `local` extra installs the text models for running everything in-process.
- `environment/production.env` reads the embedding server settings from the lab `pass` store, like the other settings.
- New BEDbase logo on the website, favicon, and link previews.

### Fixed
- An embedding server that is down or rejects a request now returns 503 instead of 500.

## [0.15.0] - 2026-10-26

### Changed
- The Docker image preloads jemalloc as the memory allocator. In a replay of 240k production requests it kept memory flat (270 MB lower than glibc malloc at the end) with the same latency and errors.

## [0.14.0] - 2026-10-16

### Added
- `GET /v1/usage`: public per-key usage counts (bed/bedset views, file downloads, searches) for an optional date range, with paging.
- `GET /v1/ready` readiness probe, and `HEAD` on every `GET` route.
- `after=<last id>` keyset paging on `/v1/bed/list`.
- `BEDHOST_LOG_LEVEL` (default `INFO`) sets the log level; `BEDHOST_DISABLE_USAGE_SCHEDULER` turns off the background usage flush.
- The Docker image includes UCSC `bigBedToBed`, so `/v1/bed/{id}/regions/{chr}` works.

### Changed
- **Breaking:** the container runs as non-root user `10001` and serves on port 8000.
- **Breaking:** input limits. `/v1/bed/list` `offset` is capped at 10000 and `count` is `null` after the first page; list `limit` is capped; search and neighbour `limit` is capped at 100; offsets must be `>= 0`; `/regions` `start`/`end` are integers with `end > start`.
- **Breaking:** uploads must send `Content-Length` (411 otherwise). Files over the size limit return 413, including gzip files that decompress past 200 MB; corrupt gzip returns 415; too many regions returns 413.
- Upload and ML routes return 503 when ML models are off.
- `/regions` output is streamed with a 20 MB cap (413) and a timeout (504).
- Deploys build the base image from the checkout and run a container smoke test before pushing.
- Requires bbconf 0.16.0.

### Security
- Uploads are saved safely with size caps checked while streaming.
- bbconf and geniml no longer log at DEBUG level in production.
