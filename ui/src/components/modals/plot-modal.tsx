import { useMemo, useState } from 'react';
import { Modal } from 'react-bootstrap';
import type { Result } from 'vega-embed';
import type { BedPlot } from '../bed-splash-components/plot-specs';
import { VegaChart } from '../common/vega-chart';

type Props = {
  plot: BedPlot;
  /** Start of the name of a downloaded picture */
  fileName: string;
  show: boolean;
  onHide: () => void;
};

export const PlotModal = ({ plot, fileName, show, onHide }: Props) => {
  const [chart, setChart] = useState<Result>();
  const spec = useMemo(() => plot.spec(true), [plot]);

  const download = async (type: 'png' | 'svg') => {
    const link = document.createElement('a');
    link.href = await chart!.view.toImageURL(type, 2);
    link.download = `${fileName}_${plot.id}.${type}`;
    link.click();
  };

  return (
    <Modal animation={false} show={show} onHide={onHide} size='lg' aria-labelledby={`plot-${plot.id}`} centered>
      <Modal.Header closeButton id={`plot-${plot.id}`}>
        {plot.title}
      </Modal.Header>
      <Modal.Body>
        <p className='text-sm text-body-secondary'>{plot.description}</p>
        <VegaChart spec={spec} onReady={setChart} />
      </Modal.Body>
      <Modal.Footer>
        {(['png', 'svg'] as const).map((type) => (
          <button key={type} className='btn btn-outline-primary' disabled={!chart} onClick={() => download(type)}>
            <i className='bi bi-download me-1' /> Download {type.toUpperCase()}
          </button>
        ))}
        <button onClick={onHide} className='btn btn-primary'>
          Close
        </button>
      </Modal.Footer>
    </Modal>
  );
};
