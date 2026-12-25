import os

PKG_NAME: str = "bedhost"

# Environment variables checked (in order) for the path to the bedhost config file.
CFG_ENV_VARS: list[str] = ["BEDBASE_CONFIG"]

TEMPLATES_DIRNAME: str = "templates"
STATIC_DIRNAME: str = "../docs"
STATIC_PATH: str = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), STATIC_DIRNAME
)

EXAMPLE_BED: str = "bbad85f21962bb8d972444f7f9a3a932"
EXAMPLE_BEDSET: str = "gse218680"

# how often to save usage data (in hours)
USAGE_SAVE_HOURS: int = 1
# For how many days record usage data (every month this will be reset)
USAGE_RECORD_DAYS: int = 30


MAX_FILE_SIZE: int = 1024 * 1024 * 20
# Decompressed size cap for gzip uploads, so a small gzip cannot expand without bound.
MAX_UNCOMPRESSED_SIZE: int = 1024 * 1024 * 200
# Region embedding servers take at most this many regions per file.
MAX_REGION_NUMBER: int = 1_000_000
MAX_BATCH_IDS: int = (
    1000  # /bed/batch and /bed/collection/stats (bbconf's get_batch limit)
)
MIN_REGION_WIDTH: int = 10
# Chunk size used when copying an uploaded file to disk.
UPLOAD_CHUNK_SIZE: int = 1024 * 1024
# Slack for multipart boundaries and headers in the Content-Length pre-check.
MULTIPART_OVERHEAD: int = 64 * 1024
# Routes that accept BED file uploads (guarded by upload_size_guard).
UPLOAD_ROUTES: frozenset[str] = frozenset(
    {"/v1/bed/embed", "/v1/bed/umap", "/v1/bed/search/bed"}
)

# Upper bounds for request inputs (security review finding O1).
MAX_LIST_LIMIT: int = 10000  # paged list endpoints
MAX_SEARCH_LIMIT: int = 100  # search + neighbour endpoints (UI max is 100)
# hg38 with alts/decoys/unplaced is under 3,500 contigs (hs38DH ~3,366);
# mm10/mm39 are under 100. The UI only sends chromosomes that actually
# appear in the uploaded BED file, so 10,000 is a generous ceiling that
# still bounds the work.
MAX_CHROM_ENTRIES: int = 10000  # /analyze-genome dict size
MAX_CHROM_NAME_LENGTH: int = 256  # /analyze-genome dict key length
BIGBED_TIMEOUT_SECONDS: int = 60  # /regions bigBedToBed wall-clock cap
MAX_REGIONS_OUTPUT_BYTES: int = 1024 * 1024 * 20  # /regions response size cap

# Public CDN base for bulk metadata export artifacts. These live directly on the
# storage CDN (Backblaze B2 fronted by Cloudflare), NOT behind the API's
# /v1/files/ redirect proxy — so export URLs must use this base rather than the
# config's http access-method prefix (which points at api.bedbase.org/v1/files/
# and, notably, 405s on HEAD, breaking DuckDB range probing).
EXPORTS_URL_BASE: str = "https://data2.bedbase.org/"

# The ready-made file that lists every BED file, and where the docs explain it.
# Callers who page far, find nothing, or are refused get these texts (core.py).
BULK_DOCS_URL: str = "https://docs.bedbase.org/bedbase/bulk-metadata-exports/"
# The monthly export replaces the files here, so these addresses never change.
LATEST_EXPORTS_URL: str = f"{EXPORTS_URL_BASE}snapshot/latest/"
BULK_FILE_URL: str = f"{LATEST_EXPORTS_URL}bedbase_metadata.tsv.gz"
# databio/ecs-config has a copy of this text in nginx's 429 answer. Change both,
# and use no single quote or dollar sign (nginx could not hold them).
BULK_MESSAGE: str = (
    "Need many records? Please download them instead of paging through this API. "
    "One file lists every BED file, with its metadata and a download address: "
    f"{BULK_FILE_URL} (gzipped TSV, about 70 MB, updated monthly). "
    f"How to use it: {BULK_DOCS_URL}"
)
NO_MATCH_MESSAGE: str = (
    "No BED file matched. genome and assay must be names from "
    "https://api.bedbase.org/v1/genomes and https://api.bedbase.org/v1/assays. "
    f"The full list is also a file you can download: {BULK_FILE_URL}"
)
# A list or search page that ends past this row carries the notice. The website's
# largest page is 100 rows.
BULK_NOTICE_ROWS: int = 200

# Database scans (whole-table reads and counts) that may run at the same time.
# One list crawl alone read about 1,000 blocks a second from a disk that stops
# at 3,000, so two leaves room for everything else (2026-12-15 and 2026-12-24
# outages). Beside them, bbconf may repeat one hourly count. The wait plus one scan
# that runs into the database time limit (deployment/config) must stay well under
# nginx's 60 s.
HEAVY_SLOTS: int = 2
HEAVY_WAIT_SECONDS: float = 10
RETRY_AFTER_SECONDS: int = 30
# One query of a new BEDset's summary passes the database time limit at several
# thousand files, so these queries get more. Same rule: well under 60 s with the wait.
BEDSET_SUMMARY_SECONDS: int = 35
