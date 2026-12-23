# BEDbase MCP server

BEDbase runs a public, read-only MCP server at **`https://api.bedbase.org/mcp`** (Streamable HTTP, no key needed). It lets AI agents search BEDbase and read BED files.

To connect your agent to it, see [Use BEDbase with AI agents](/bedbase/user/use-with-ai/). This page lists the tools, and explains how to run the server yourself.

## Tools

Every tool in this table is read-only.

| Tool | What it does |
|---|---|
| `search_bed` | Search BED files by description, BED id, or GEO/ENCODE accession |
| `get_bed` | One BED file: annotation, region count, BEDsets, download links (`view="full"` adds statistics and plots) |
| `get_bed_neighbours` | The BED files most similar to one file, by region content |
| `get_regions` | The regions of one BED file on a chromosome or in a range, as BED text |
| `list_bed` | Browse BED files by genome or BED type, without a query |
| `search_bedset` | Search or list BEDsets (curated collections) |
| `get_bedset` | One BEDset: description, statistics, and members |
| `list_genomes` | Valid genome names for the `genome` filter |
| `list_assays` | Valid assay names for the `assay` filter |
| `get_platform_stats` | Totals of BED files, BEDsets, and genomes |
| `list_exports` | Bulk metadata exports (Parquet) for offline analysis |

A server that takes feedback (see [Feedback and error reports](deployment.md#feedback-and-error-reports)) also has `send_feedback`, the only tool that writes. It sends the maintainers a note about a problem or a missing feature.

Results come in pages. Each page starts with a short summary, and the
agent passes `next_page_token` back to get more.

## Running the MCP server yourself

The MCP server is part of bedhost, in the optional `mcp` extra:

```bash
pip install "bedhost[mcp]"
```

- Running the bedhost API with the extra installed serves MCP at `/mcp`.
- `bedhost-mcp` runs it over stdio instead. Set `BEDBASE_CONFIG` to your
  bbconf config file first:

```bash
claude mcp add bedbase --env BEDBASE_CONFIG=/path/to/bedbase.yaml -- bedhost-mcp
```
