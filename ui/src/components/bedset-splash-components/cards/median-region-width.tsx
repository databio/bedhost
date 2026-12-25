import { components } from '../../../../bedbase-types';
import { formatNumberWithCommas } from '../../../utils';
import { StatCard } from './stat-card-wrapper';

type BedSetMetadata = components['schemas']['BedSetMetadata'];
type Props = {
  metadata: BedSetMetadata;
};

export const MeanRegionWidthCard = (props: Props) => {
  const { metadata } = props;
  const mean = metadata.statistics?.mean?.mean_region_width;
  const sd = metadata.statistics?.sd?.mean_region_width;

  return (
    <StatCard title='Mean Region Width' tooltip='The average width of the regions in the bed file.'>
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
