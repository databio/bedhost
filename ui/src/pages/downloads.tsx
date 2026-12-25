import { Fragment, useState } from 'react';
import { Card, Col, OverlayTrigger, Row, Table, Tooltip } from 'react-bootstrap';
import { useCopyToClipboard } from '@uidotdev/usehooks';

import { Layout } from '../components/layout';
import { CardSkeleton } from '../components/skeletons/card-skeleton';
import { useExports } from '../queries/useExports';
import type { BedSnapshotFileType, BedSnapshotResult } from '../queries/useExports';
import { bytesToSize, formatDateShort, formatNumberWithCommas } from '../utils';

// human-readable labels for each export file type, in the order the page lists them
const FILE_TYPE_LABELS: Record<BedSnapshotFileType, string> = {
  metadata: 'Metadata',
  metadata_tsv: 'Metadata (TSV)',
  bedsets: 'BED sets',
  bedset_membership: 'BED set membership',
  stats: 'Statistics',
  genomes: 'Reference genomes',
  embeddings: 'Embeddings',
  manifest: 'Manifest',
};

const DOCS_URL = 'https://docs.bedbase.org/bedbase/bulk-metadata-exports/';

// The monthly export replaces these files, so the addresses never change.
const LATEST_URL = 'https://data2.bedbase.org/snapshot/latest/';
const LATEST_PARQUET = `${LATEST_URL}bedbase_metadata.parquet`;

const fileTypeLabel = (fileType: string) => FILE_TYPE_LABELS[fileType as BedSnapshotFileType] || fileType;

const fileName = (filePath: string) => filePath.split('/').pop() || filePath;

const FILE_TYPE_ORDER = Object.keys(FILE_TYPE_LABELS);

// a file type this page does not know yet goes last
const fileTypeRank = (fileType: string) => {
  const rank = FILE_TYPE_ORDER.indexOf(fileType);
  return rank === -1 ? FILE_TYPE_ORDER.length : rank;
};

// group export files by their snapshot date and hour. Snapshots stay in the
// newest-first order the API returns; the metadata file comes first in each.
type SnapshotGroup = {
  key: string;
  label: string;
  files: BedSnapshotResult[];
};

// bucket key truncated to the hour, e.g. "2026-08-03 14"
const snapshotKey = (date: string) => {
  const d = new Date(date);
  if (isNaN(d.getTime())) return date;
  const day = formatDateShort(d);
  const hour = String(d.getHours()).padStart(2, '0');
  return `${day} ${hour}`;
};

// human-readable label for a snapshot bucket, e.g. "2026-08-03 · 14:00"
const snapshotLabel = (date: string) => {
  const d = new Date(date);
  if (isNaN(d.getTime())) return date;
  const day = formatDateShort(d);
  const hour = String(d.getHours()).padStart(2, '0');
  return `${day} · ${hour}:00`;
};

const groupBySnapshot = (results: BedSnapshotResult[]): SnapshotGroup[] => {
  const groups: SnapshotGroup[] = [];
  for (const file of results) {
    const key = snapshotKey(file.creation_date);
    const existing = groups.find((group) => group.key === key);
    if (existing) {
      existing.files.push(file);
    } else {
      groups.push({ key, label: snapshotLabel(file.creation_date), files: [file] });
    }
  }
  groups.forEach((group) => group.files.sort((a, b) => fileTypeRank(a.file_type) - fileTypeRank(b.file_type)));
  return groups;
};

// truncated, copy-on-click sha256 checksum
const ChecksumCell = (props: { checksum: string | null }) => {
  const { checksum } = props;
  const [, copyToClipboard] = useCopyToClipboard();
  const [copied, setCopied] = useState(false);

  if (!checksum) {
    return <span className='text-muted'>—</span>;
  }

  return (
    <OverlayTrigger
      placement='top'
      overlay={<Tooltip id={`checksum-${checksum}`}>{copied ? 'Copied!' : 'Click to copy sha256'}</Tooltip>}
    >
      <button
        className='btn btn-sm btn-link text-primary p-0 text-decoration-none font-monospace'
        onClick={() => {
          copyToClipboard(checksum);
          setCopied(true);
          setTimeout(() => setCopied(false), 1000);
        }}
      >
        {checksum.slice(0, 12)}…
        {copied ? <i className='bi bi-check ms-1' /> : <i className='bi bi-clipboard ms-1' />}
      </button>
    </OverlayTrigger>
  );
};

// copyable DuckDB one-liner for the newest metadata export
const DuckDBSnippet = () => {
  const [, copyToClipboard] = useCopyToClipboard();
  const [copied, setCopied] = useState(false);

  const query = `SELECT * FROM read_parquet('${LATEST_PARQUET}') WHERE assay = 'ChIP-seq' AND genome_alias = 'hg38';`;

  return (
    <div className='border border-2 border-dark p-2 rounded w-100 position-relative'>
      <pre className='mb-0 me-5 pe-4 text-wrap text-break'>
        <code>{query}</code>
      </pre>
      <div className='position-absolute top-0 end-0 me-2 mt-2'>
        <button
          className='btn btn-outline-primary btn-sm'
          onClick={() => {
            copyToClipboard(query);
            setCopied(true);
            setTimeout(() => setCopied(false), 2000);
          }}
        >
          {copied ? 'Copied!' : 'Copy'}
        </button>
      </div>
    </div>
  );
};

export const Downloads = () => {
  const { data, isLoading, error } = useExports();

  const groups = groupBySnapshot(data?.results || []);

  return (
    <Layout title='BEDbase | Downloads' footer fullHeight>
      <div className='my-3'>
        <Row className='justify-content-center'>
          <Col xs={12} lg={11} xl={10} xxl={9}>
            <h2 className='fw-light mb-2'>
              <i className='bi bi-download me-2' />
              Downloads
            </h2>
            <Card className='my-3 shadow-sm'>
              <Card.Body>
                <h5 className='fw-bold'>Download everything</h5>
                <p>
                  One file lists every BED file in BEDbase, with its genome, assay, cell type, tissue and download
                  address. It is updated on the 1st of each month. <a href={DOCS_URL}>Columns and examples</a>
                </p>
                <div className='d-flex flex-wrap gap-2 mb-3'>
                  <a className='btn btn-primary' href={`${LATEST_URL}bedbase_metadata.tsv.gz`}>
                    <i className='bi bi-download me-2' />
                    Full list (TSV, 70 MB)
                  </a>
                  <a className='btn btn-outline-primary' href={LATEST_PARQUET}>
                    <i className='bi bi-download me-2' />
                    Full list (Parquet, 65 MB)
                  </a>
                </div>
                <label className='fw-bold mb-1'>Or search it with DuckDB, without downloading it:</label>
                <DuckDBSnippet />
              </Card.Body>
            </Card>

            <h4 className='fw-light mt-4 mb-2'>Files of each month</h4>
            <p>
              These also hold the BEDsets, statistics and embeddings. A dated file never changes, so you can cite it.
            </p>

            {isLoading && (
              <Fragment>
                <CardSkeleton height='300px' />
                <CardSkeleton height='300px' />
              </Fragment>
            )}

            {error && <p>The list of past files could not be loaded.</p>}
          </Col>
        </Row>

        {isLoading || error ? null : groups.length === 0 ? (
          <Row className='justify-content-center'>
            <Col xs={12} lg={11} xl={10} xxl={9}>
              <div className='p-4 border border-primary border-opacity-25 rounded bg-white text-center'>
                <i className='bi bi-inbox fs-1 text-primary d-block mb-2' />
                <p className='mb-0'>No bulk exports have been published yet. Please check back later.</p>
              </div>
            </Col>
          </Row>
        ) : (
          <Fragment>
            {groups.map((group) => (
              <Row key={group.key} className='justify-content-center'>
                <Col xs={12} lg={11} xl={10} xxl={9}>
                  <Card className='mb-4 shadow-sm'>
                    <Card.Header className='bg-white d-flex align-items-center justify-content-between'>
                      <span className='fw-bold'>
                        <i className='bi bi-clock-history me-2' />
                        Snapshot {group.label}
                      </span>
                      <span className='badge bg-primary bg-opacity-25 border border-primary text-primary rounded-pill'>
                        {group.files.length} {group.files.length === 1 ? 'file' : 'files'}
                      </span>
                    </Card.Header>
                    <Card.Body className='p-0'>
                      <div className='table-responsive'>
                        <Table hover className='mb-0 align-middle'>
                          <thead>
                            <tr>
                              <th>Type</th>
                              <th className='text-end'>Rows</th>
                              <th className='text-end'>Size</th>
                              <th>sha256</th>
                              <th className='text-end'>Download</th>
                            </tr>
                          </thead>
                          <tbody>
                            {group.files.map((file) => (
                              <tr key={file.file_path}>
                                <td>
                                  <span className='badge bg-primary'>{fileTypeLabel(file.file_type)}</span>
                                </td>
                                <td className='text-end'>
                                  {file.record_count !== null ? formatNumberWithCommas(file.record_count) : '—'}
                                </td>
                                <td className='text-end'>
                                  {file.file_size !== null ? bytesToSize(file.file_size) : '—'}
                                </td>
                                <td>
                                  <ChecksumCell checksum={file.checksum} />
                                </td>
                                <td className='text-end'>
                                  <a
                                    className='btn btn-sm btn-outline-primary text-nowrap'
                                    href={file.file_path}
                                    download
                                    title={fileName(file.file_path)}
                                  >
                                    <i className='bi bi-download me-1' />
                                    Download
                                  </a>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </Table>
                      </div>
                    </Card.Body>
                  </Card>
                </Col>
              </Row>
            ))}
          </Fragment>
        )}
      </div>
    </Layout>
  );
};
