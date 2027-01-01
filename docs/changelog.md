# Changelog

This project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html) and [Keep a Changelog](https://keepachangelog.com/en/1.0.0/) format.

## [0.20.0] - 2026-12-31

### Changed
- **Breaking:** the health checks are `GET /health/live` (the process is up) and `GET /health/ready` (the database answers, through the same connection pool as every request; 503 when it does not), in the shape `{"status": "UP", "checks": [...]}`. `GET /v1/ready` is gone.
- Requires Python 3.11 or newer.
- Requires peppy 0.51, which includes the PEPhub client, instead of pephubclient.

## [0.19.0] - 2026-12-24

### Added
- `/v1/bed/search/exact` finds the files of a GEO or ENCODE accession (GSE, GSM, ENCSR, ENCFF), and files with the accession in their name or description. Before, it searched only the text and usually found nothing for one.
- The production server records errors, slow requests (1 second or more) and dead ends with telltale, in its own file and not in BEDbase's database. Before, telltale was off. The website now shows the Send feedback button (see [Deploying bedbase.org](guide/deployment.md#feedback-and-error-reports)).
- List and search answers have a `notice` (a `message` and a `url`). When a page ends past row 200, when `after` is used, or when a search matches 10,000 files or more, it points to the ready-made file that lists every BED file. When nothing matched, it says where the valid genome and assay names are. In ordinary use it is `null`.
- A 422 for a too large `limit` or `offset` has the same `notice`, next to the usual `detail`.
- The API docs, `/robots.txt`, the website's robots.txt, llms.txt and SKILL.md, and the BED file and BEDset pages point to that file. The website has Downloads in its top menu.
- Requests that scan the database run two at a time in total: `/v1/bed/list`, `/v1/bed/search/exact`, `/v1/bed/missing_plots`, `/v1/bed/collection/stats`, `/v1/detailed-stats`, `/v1/detailed-usage`, `/v1/stats`, `/v1/genomes`, `/v1/assays`, `/v1/bedset/create`, and the MCP tools `list_bed`, `list_genomes` and `list_assays`. So do text search and similar files (`/v1/bed/search/text`, `/v1/bed/{bed_id}/neighbours` and their MCP tools) until the server has counted all files once. Others wait up to 10 seconds, then get a 503 with `Retry-After: 30` and `"code": "busy"`. An answer that is still in memory (counts, metrics, later pages of a search) never waits.
- The production configs set `database.statement_timeout_seconds: 20`: the database stops a query that runs longer, also when the caller has left. The answer is a 503 with `"code": "query_timeout"`.

### Changed
- `/v1/bed/list` and `/v1/bed/search/exact` read far less from the database. A list page costs the same at any depth when you page with `after`, and the later pages of a search cost only their own rows.
- **Breaking:** `/v1/bed/search/exact` returns results in id order. `count` stops at 10,000, and an `offset` over 10,000 is refused with a 422. A query of one or two characters matches only a whole value. Part of a BED id finds nothing, only the full id does. `%` and `_` in a query are plain characters. A file added in the last ten minutes can be missing from a search somebody just made.
- The `count` of `/v1/bed/list`, and the names in `/v1/genomes` and `/v1/assays`, can be up to an hour old.
- Accession results of `/v1/bed/search/text` come in id order.
- **Breaking:** a database that is down or has no free connection gives a 503 with `"code": "database_unavailable"` (before: 500). MCP tools say `timeout` or `unavailable` (before: `internal`).
- telltale is version 0.2.0. It keeps the name of client software it does not know, such as `okhttp`, and can list the recorded requests (`GET /v1/_telltale/events`, `telltale events`).
- Requires FastAPI 0.121.0.
- Requires bbconf 0.20.0, which needs new database indexes: build them before the deploy (see the bbconf changelog). The production server does not run migrations (`run_migrations` is off), so run `alembic upgrade head` by hand as well.
- `/v1/bedset/create` answers with a 503 and saves nothing when the database stops a query of the summary. Before, it saved the BEDset without its summary and answered "success". Each query of the summary may take 35 seconds.
- The `genome` filter ignores upper and lower case: `danRer11` finds the files of `danrer11`.
- The API home page no longer shows how to walk the whole list. It shows how to download it.
- The website's Downloads page no longer turns into an error page when the API is down.

### Fixed
- The pandas example on the API home page failed with a 403.
- Usage counts are kept for the next save when the database is down or too slow. Before, they were lost.
- The page of a BED file without statistics, and `/v1/bed/{bed_id}/metadata?full=true`, work and leave the statistics empty. Before, they failed with a 500.
- The page of a BEDset without saved statistics, `/v1/bedset/{bedset_id}/metadata` and `/v1/bedset/{bedset_id}/metadata/stats` work and leave the statistics empty. Before, they failed with a 500.

## [0.18.0] - 2026-12-23

### Added
- The website draws the plots of a BED file itself, with Vega-Lite, from the summary numbers in `bed_stats.distributions`. They come with the metadata request the page already makes (about 2 KB more). Human and mouse files have up to 8 plots, other files 4. Click a plot for a larger one that can be downloaded.
- Error and feedback reporting with [telltale](https://github.com/databio/telltale), off unless `TELLTALE_DB_URL` is set (see [Deploying bedbase.org](guide/deployment.md#feedback-and-error-reports)). It records errors, slow requests, empty or failed searches and unknown ids in its own tables, and never the text of a search. It takes notes from a Send feedback button on the website, from `POST /v1/feedback`, and from the MCP `send_feedback` tool.
- `/v1/service-info` has a `feedback` field: whether the server takes notes. The website shows the Send feedback button only when it does.

### Changed
- Missing statistics on a BED page say "Not available" instead of 0, and the "Not Processed" badge is gone.
- A BEDset page has no Plots section when the set has no plots.
- Only the Analyzer page downloads the gtars library (1.7 MB). Before, every page did.

## [0.17.1] - 2026-12-22

### Removed
- `dev.Dockerfile`, a byte-for-byte copy of `Dockerfile`. The dev workflows build `Dockerfile`.
- `qdrant.text_collection` from the production and test configs. Only bbconf's bi-vector text search used that collection, and bedhost never called it; from bbconf 0.19.0 that search is off unless the collection is configured. Text search is unchanged.
- `interactive.py`, a scratch script for the old bi-vector search that no longer ran.

### Changed
- Requires bbconf 0.19.0, which moves UMAP (numba, umap-learn, scikit-learn) to an optional extra that the default image leaves out, so the image is about 400 MB smaller.
- UMAP is off by default but not removed. `method=umap` on `/v1/bed/umap` works when bedhost is installed with the new `umap` extra (Docker: `--build-arg WITH_UMAP=true`) and the config sets `path.umap_model`; otherwise it returns 501.

## [0.17.0] - 2026-12-22

### Added
- `/v1/bed/umap` takes `method`: `umap-approx` (default) or `umap`.
- `/v1/bed/umap` takes `cloud=true` and then returns `{x, y, matches, width}`: the file's closest matches on the map and the width of the cloud the website draws around it. Without it, the route still returns `[x, y]`.
- The website draws an uploaded file on the map as a shaded cloud built from its closest matches. A file whose matches sit in two places shows both. After an upload, the map zooms out to show the whole cloud.

### Changed
- The region model (`path.region2vec`) now also comes from an embedding server: the production configs set `embedding_server.region_url` from AWS SSM (`EMBEDDING_REGION_URL`). bedhost no longer loads any embedding model, so it uses much less memory, and the Docker image no longer has torch. BED embeddings and search results stay the same.
- **Breaking:** `/v1/bed/embed`, `/v1/bed/umap`, and `/v1/bed/search/bed` take at most 1,000,000 regions per file (before: 5,000,000). Larger files return 413.
- By default, `/v1/bed/umap` no longer runs a UMAP model. It places a file among its most similar BED files on the published map, and returns 422 when fewer than 3 of them are on the map. The production configs no longer set `path.umap_model`, so bedhost does not load that model.
- The reference genome validator loads on the first `/v1/bed/analyze-genome` request instead of at startup, so bedhost starts with about 130 MB less memory.
- Requires bbconf 0.18.1.
- The search page's map shows files with an UNKNOWN cell line in grey, as /umap does.

### Fixed
- An uploaded BED file now appears in the right place on the website's UMAP. Before, `/v1/bed/umap` used a model made for an older map with a different layout.
- When the Qdrant vector index is off or can't be reached, similar files, embeddings, BED file search, and text search return 503 instead of 500, and the MCP tools report `unavailable`.
- The website says why an uploaded file could not be placed on the map (too few similar files are on it, or the service is down). Before, it showed nothing.
- An uploaded file shows on the website's map again. The website added it to its copy of the map with the wrong columns, so every upload failed.
- When the embedding server refuses an uploaded BED file (for example, one with a region too wide for the model), `/v1/bed/embed`, `/v1/bed/umap`, and `/v1/bed/search/bed` return 422 (413 if the server says the file is too large) with the server's reason, instead of 503 "try again later". The website shows that reason on the map and in BED file search.
- Website map fixes for uploads: the upload's legend entry no longer shares a colour with a real cell line, hover tooltips keep working after an upload, removing an upload with its tooltip open no longer throws an error, and a file name with a quote no longer breaks the upload.
- Clicking points on the website's map no longer drops the uploaded file from the selection list, and removing an upload whose legend row is filtered or pinned no longer leaves the map empty.

## [0.16.1] - 2026-12-01

### Fixed
- The API no longer freezes while one slow request waits on the database or file storage. Before, a single slow request made every other request wait.
- Opening a BED file in the UCSC Genome Browser no longer fails when its BEDbase id starts with a number or its name contains line breaks, and long names are shortened to fit UCSC's label limits.
- Link preview images (shown when a BEDbase link is shared in Slack or social media): a failed font download is no longer remembered, so the next preview tries again instead of every preview failing, and a missing logo no longer puts the site's HTML where the logo image should be.
- Text search with a GEO/ENCODE accession now applies the `genome` and `assay` filters (before: they were ignored, so other genomes and assays came back). Exact BED id search still ignores them and returns the named file.
- `/v1/bed/search/text` with an exact BED id reports the same `count` for every page (before: 1 or the catalog size, depending on `limit` and `offset`).
- MCP tools: `get_regions` rejects negative start and end positions, `list_bed` rejects made-up page tokens, `get_bedset` responds faster, and the command-line server no longer opens an extra database connection at startup.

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
