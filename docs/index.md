# BEDbase API

Welcome to the BEDbase API. You might be looking for:

- [API OpenAPI documentation](/v1/docs)
- [BEDbase API changelog](https://docs.bedbase.org/bedhost/changelog)
- [Developer Guide and FAQ](https://docs.bedbase.org/bedhost)
- [bedbase.org user interface](https://bedbase.org)
- [Sheffield lab of computational biology](https://databio.org)

## Bulk metadata export

Need many records? Do not page through this API. One file lists every BED file,
with its metadata and a download address:

<https://data2.bedbase.org/snapshot/latest/bedbase_metadata.tsv.gz>

It is a gzipped TSV file of about 70 MB, updated on the 1st of each month. The
address never changes. For example, this finds every ATAC-seq file for the fly
genome dm6:

    import io, pandas as pd, requests
    url = "https://data2.bedbase.org/snapshot/latest/bedbase_metadata.tsv.gz"
    beds = pd.read_csv(io.BytesIO(requests.get(url).content), sep="\t", compression="gzip", low_memory=False)
    hits = beds[(beds.genome_alias == "dm6") & (beds.assay == "ATAC-seq")]
    print(len(hits), "files, for example", hits.bed_url.iloc[0])

The same folder has:

- `bedbase_metadata.parquet`: the same table as Parquet.
- `bedbase_bedsets.parquet`: one row per BEDset.
- `bedbase_bedset_membership.parquet`: one row per (bedset, bed) pair.
- `bedbase_stats.parquet`: the statistics of each BED file, and the reference
  genomes it fits.
- `bedbase_genomes.parquet`: the name and digest of those genomes.
- `bedbase_embeddings.parquet`: region2vec embeddings of hg38 files.
- `manifest.json`: the build date, row counts, sizes, and sha256 sums.

To cite or repeat a result, use a dated copy, which never changes. `/v1/exports`
lists them, newest first, and so does
[bedbase.org/downloads](https://bedbase.org/downloads). `/v1/objects/exports`
lists the same files as GA4GH DRS objects. The
[docs](https://docs.bedbase.org/bedbase/bulk-metadata-exports/) describe the
columns.

## Paging

`/v1/bed/list` returns records ordered by id. `offset` skips that many records,
up to 10,000. `after=<id>` starts after that id instead: pass the last id of a page
to get the next one.

The `count` field (the total number of matching records) is only filled in on
the first page (`offset=0` and no `after`), and can be up to an hour old. On
every other page it is `null`.

A list or search answer has a `notice` (a `message` and a `url`) when you page far
or when nothing matched. In ordinary use it is `null`.

`/v1/bedset/list` is also ordered by id, and pages with `limit` (max 10000)
and `offset`.

## When the database is busy

Large requests, such as lists, searches and new BEDsets, run two at a time, for all
callers together. Others wait up to 10 seconds, then get a 503. A query that needs
more than 20 seconds (35 for the summary of a new BEDset) is stopped, also with a 503. The `Retry-After` header says how long to wait, and the
`code` field says what happened: `busy`, `query_timeout` or `database_unavailable`.
