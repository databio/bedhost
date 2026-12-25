import { components } from '../../../../bedbase-types';
import { formatNumberWithCommas } from '../../../utils';
import { StatCard } from './stat-card-wrapper';

type BedSetMetadata = components['schemas']['BedSetMetadata'];
type Props = {
  metadata: BedSetMetadata;
};

export const GCContentCard = (props: Props) => {
  const { metadata } = props;
  const mean = metadata.statistics?.mean?.gc_content;
  const sd = metadata.statistics?.sd?.gc_content;

  return (
    <StatCard title='GC Content' tooltip='The percentage of guanine and cytosine nucleotides in the sequence.'>
      <div className='text-primary w-100'>
        <h4 className='text-primary fw-bolder w-100 mb-0'>
          {mean == null ? 'N/A' : formatNumberWithCommas(Math.round(mean * 100) / 100)}
          {sd != null && (
            <span className='fs-5 fw-semibold'>
              {' '}
              ± {formatNumberWithCommas(Math.round(sd * 100) / 100)}
            </span>
          )}
        </h4>
      </div>
    </StatCard>
  );
};
