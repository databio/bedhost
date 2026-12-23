import { useCallback, useMemo, useState, type ReactNode } from 'react';
import { Col, Image, Row } from 'react-bootstrap';
import { components } from '../../../bedbase-types';
import { makePDFImageLink, makeThumbnailImageLink } from '../../utils';
import { VegaChart } from '../common/vega-chart';
import { FigureModal } from '../modals/figure-modal';
import { PlotModal } from '../modals/plot-modal';
import { bedPlots, CARD_HEIGHT, PLOT_TITLES, type BedPlot, type PartitionCount, type PlotNumbers } from './plot-specs';

type BedMetadata = components['schemas']['BedMetadataAll'];

// BEDbase has gene files and sequences for these only
const REFERENCE_GENOMES = ['hg38', 'hg19', 'mm10'];

type CardProps = {
  title: string;
  onClick: () => void;
  children: ReactNode;
};

/** The card has the same size whatever is in it, so the page does not move when a plot arrives. */
const PlotCard = ({ title, onClick, children }: CardProps) => (
  <button
    type='button'
    aria-label={`${title}: show larger`}
    onClick={onClick}
    className='d-flex flex-column justify-content-between w-100 h-100 p-0 border rounded bg-white text-body overflow-hidden embedding-card'
  >
    <div className='p-2 mt-2 w-100'>
      <div
        className='position-relative d-flex flex-column align-items-center justify-content-center overflow-hidden'
        style={{ height: CARD_HEIGHT }}
      >
        {children}
      </div>
    </div>
    <p className='w-100 fw-medium text-xs text-center bg-body-secondary border-top p-2 mb-0'>{title}</p>
  </button>
);

const Spinner = () => (
  <span className='position-absolute top-50 start-50 translate-middle' aria-hidden='true'>
    <span className='d-block spinner-border spinner-border-sm text-primary' />
  </span>
);

const DrawnPlot = ({ plot, bedId }: { plot: BedPlot; bedId: string }) => {
  const [show, setShow] = useState(false);
  const [drawn, setDrawn] = useState(false);
  const spec = useMemo(() => plot.spec(false), [plot]);
  const onReady = useCallback(() => setDrawn(true), []);
  return (
    <>
      <PlotCard title={plot.title} onClick={() => setShow(true)}>
        {!drawn && <Spinner />}
        <VegaChart spec={spec} tooltip={false} onReady={onReady} />
      </PlotCard>
      {show && <PlotModal show plot={plot} fileName={bedId} onHide={() => setShow(false)} />}
    </>
  );
};

/** A picture that was made when the file was added to BEDbase. */
const SavedPicture = ({ name, title, bedId }: { name: string; title: string; bedId: string }) => {
  const [show, setShow] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const src = makeThumbnailImageLink(bedId, name, 'bed');
  return (
    <>
      <PlotCard title={title} onClick={() => setShow(true)}>
        {!loaded && <Spinner />}
        <Image
          height={CARD_HEIGHT}
          src={src}
          alt={title}
          onLoad={() => setLoaded(true)}
          onError={() => setLoaded(true)}
        />
      </PlotCard>
      <FigureModal
        show={show}
        onHide={() => setShow(false)}
        title={title}
        src={src}
        pdf={makePDFImageLink(bedId, name, 'bed')}
        alt={title}
      />
    </>
  );
};

const savedPartitions = (stats: BedMetadata['stats']): PartitionCount[] | undefined => {
  const saved: [string, number | null | undefined][] = [
    ['promoterCore', stats?.promotercore_frequency],
    ['promoterProx', stats?.promoterprox_frequency],
    ['threeUTR', stats?.threeutr_frequency],
    ['fiveUTR', stats?.fiveutr_frequency],
    ['exon', stats?.exon_frequency],
    ['intron', stats?.intron_frequency],
    ['intergenic', stats?.intergenic_frequency],
  ];
  if (!saved.some(([, count]) => count)) return undefined;
  return saved.map(([partition, count]) => ({ partition, count: count ?? 0 }));
};

/** Plots of a BED file, drawn from the numbers that came with its metadata. */
export const Plots = ({ metadata }: { metadata: BedMetadata }) => {
  const { id, stats, genome_alias: genome } = metadata;
  const plots = useMemo(() => {
    const numbers = (stats as { distributions?: PlotNumbers | null } | null | undefined)?.distributions;
    return bedPlots(numbers, savedPartitions(stats), stats?.gc_content, stats?.mean_region_width);
  }, [stats]);

  // A human or mouse file without a GC content may have the wrong genome, and then its pictures are wrong too
  const wrongGenome = !!genome && REFERENCE_GENOMES.includes(genome) && stats?.gc_content == null;
  const pictures = Object.entries((!wrongGenome && metadata.plots) || {}).filter(
    ([name, file]) => file && !plots.some((plot) => plot.id === name),
  );
  const hasGenomePlots = plots.some((plot) => plot.id === 'tss_distance' || plot.id === 'gccontent');

  return (
    <>
      <Row className='g-2'>
        {plots.map((plot) => (
          <Col key={plot.id} xs={12} md={6} lg={4}>
            <DrawnPlot plot={plot} bedId={id} />
          </Col>
        ))}
        {pictures.map(([name, file]) => (
          <Col key={name} xs={12} md={6} lg={4}>
            <SavedPicture
              name={name}
              title={PLOT_TITLES[name as keyof typeof PLOT_TITLES] ?? file?.title ?? name}
              bedId={id}
            />
          </Col>
        ))}
      </Row>
      {!hasGenomePlots && pictures.length === 0 && (
        <p className='text-sm text-body-secondary mt-2 mb-0'>
          Plots of GC content and genes are not available for this file.
        </p>
      )}
    </>
  );
};
