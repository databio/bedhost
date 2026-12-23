import { useEffect, useRef } from 'react';
import embed, { type Result, type VisualizationSpec } from 'vega-embed';

type Props = {
  spec: VisualizationSpec;
  tooltip?: boolean;
  /** Called with the drawn chart, for example to export it */
  onReady?: (result: Result) => void;
};

export const VegaChart = ({ spec, tooltip = true, onReady }: Props) => {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // Each run draws in its own element, so an old chart can never land on a new one
    const element = document.createElement('div');
    element.className = 'w-100';
    ref.current?.appendChild(element);
    let stopped = false;
    let chart: Result | undefined;

    embed(element, spec, { actions: false, renderer: 'svg', tooltip })
      .then((result) => {
        if (stopped) return result.finalize();
        chart = result;
        onReady?.(result);
      })
      .catch((error) => console.error('Failed to draw chart:', error));

    return () => {
      stopped = true;
      chart?.finalize();
      element.remove();
    };
  }, [spec, tooltip, onReady]);

  return <div className='w-100' ref={ref} />;
};
