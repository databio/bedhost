import { components } from '../../../../bedbase-types';
import { formatNumberWithCommas } from '../../../utils';
import { StatCard } from './stat-card-wrapper';

type BedSetMetadata = components['schemas']['BedSetMetadata'];
type Props = {
  metadata: BedSetMetadata;
};

export const MedianTssDistCard = (props: Props) => {
  const { metadata } = props;
  const mean = metadata.statistics?.mean?.median_tss_dist;
  const sd = metadata.statistics?.sd?.median_tss_dist;
  return (
    <StatCard
      title='Median TSS Distance'
      tooltip='The median distance of the regions to the nearest transcription start site.'
    >
      <div className='text-primary w-100'>
        <h4 className='text-primary fw-bolder w-100 mb-0'>
          {mean == null ? 'N/A' : formatNumberWithCommas(Math.round(mean))}
          {mean != null && (
            <span className='fs-5 fw-semibold'>
              {sd != null && ` ± ${formatNumberWithCommas(Math.round(sd))}`} bp
            </span>
          )}
        </h4>
      </div>
    </StatCard>
  );
};
