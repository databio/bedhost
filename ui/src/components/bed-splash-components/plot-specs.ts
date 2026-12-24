/** Vega-Lite charts for the plots of a BED file. */

import type { VisualizationSpec } from 'vega-embed';
import { PRIMARY_COLOR } from '../../const';

type Histogram = { x_min: number; x_max: number; bins: number; counts: number[]; total: number; overflow?: number };
type Curve = { x_min: number; x_max: number; n: number; densities: number[] };
type Enrichment = { partition: string; observed: number; expected: number; log10_oe: number };

/** What BEDbase saves for the plots of a file. bedboss makes it: bedstat/plot_numbers.py */
export type PlotNumbers = {
  gc_histogram?: number[];
  expected_partitions?: { rows: Enrichment[] };
  distributions?: {
    /** Number of chromosomes and other sequences in the file */
    sequences: number;
    chromosome_stats: Record<string, { number_of_regions: number }>;
    widths: Histogram;
    neighbor_distances: Curve | null;
    tss_distances?: Histogram | null;
    /** Regions per bin along each chromosome */
    region_distribution?: Record<string, number[]>;
    /** The same for a file without a reference genome */
    region_distribution_own_bins?: Record<string, number[]>;
    bin_width: number;
  };
};
type Distributions = NonNullable<PlotNumbers['distributions']>;
type Bin = { x1: number; x2: number; count: number };

/** Counts of regions per partition, as saved in BEDbase */
export type PartitionCount = { partition: string; count: number };

/**
 * Every plot, in the order of the page. The key is the API's name for the picture
 * that the plot replaces, if there is one.
 */
export const PLOT_TITLES = {
  chrombins: 'Region distribution over chromosomes',
  chromosomes: 'Regions per chromosome',
  widths_histogram: 'Region widths',
  neighbor_distances: 'Distance between neighboring regions',
  tss_distance: 'Distance to nearest gene start (TSS)',
  partitions: 'Regions in each part of the genome',
  expected_partitions: 'More or fewer regions than expected',
  gccontent: 'GC content',
};
export type PlotId = keyof typeof PLOT_TITLES;

export type BedPlot = {
  id: PlotId;
  title: string;
  description: string;
  /** The small version is for the card, the large one for the window that opens on a click */
  spec: (large: boolean) => VisualizationSpec;
};

const DEPLETED_COLOR = '#c2410c';
const INK = '#212529';
const MUTED = '#6c757d';
export const CARD_HEIGHT = 200;
const LARGE_HEIGHT = 400;
/** A genome can have thousands of small sequences. The plots show the ones with the most regions. */
const MAX_SEQUENCES = 30;

const PARTITION_NAMES: Record<string, string> = {
  promoterCore: 'Promoter core',
  promoterProx: 'Promoter prox',
  threeUTR: "3' UTR",
  fiveUTR: "5' UTR",
  exon: 'Exon',
  intron: 'Intron',
  intergenic: 'Intergenic',
};
const partitionName = (key: string) => PARTITION_NAMES[key] ?? key;

const round = (value: number, digits: number) => Number(value.toFixed(digits));
const percent = (count: number, total: number) => round((100 * count) / total, 3);

/** The parts that all charts share. */
const chart = (large: boolean, rest: object, height = large ? LARGE_HEIGHT : CARD_HEIGHT) =>
  ({
    $schema: 'https://vega.github.io/schema/vega-lite/v6.json',
    width: 'container',
    height,
    autosize: { type: 'fit', contains: 'padding' },
    config: {
      background: 'white',
      font: 'system-ui, sans-serif',
      view: { stroke: null, cursor: 'inherit' },
      axis: {
        grid: false,
        domainColor: '#adb5bd',
        tickColor: '#adb5bd',
        labelColor: MUTED,
        titleColor: INK,
        titleFontWeight: 'normal',
        labelFontSize: large ? 12 : 10,
        titleFontSize: large ? 13 : 11,
      },
      axisY: { grid: true, gridColor: '#e9ecef', domain: false, ticks: false, tickCount: 5 },
    },
    ...rest,
  }) as unknown as VisualizationSpec;

const PERCENT_AXIS = { field: 'percent', type: 'quantitative', title: '% of regions' };

const binBars = (field: string) => ({
  mark: { type: 'bar', color: PRIMARY_COLOR, binSpacing: 0.5 },
  encoding: {
    x: { field: 'x1', type: 'quantitative', bin: { binned: true }, title: field },
    x2: { field: 'x2' },
    y: PERCENT_AXIS,
    tooltip: [
      { field: 'label', type: 'nominal', title: field },
      { field: 'count', type: 'quantitative', title: 'Regions', format: ',' },
      { field: 'percent', type: 'quantitative', title: '% of regions', format: '.2f' },
    ],
  },
});

const bp = (value: number) => Math.round(value).toLocaleString('en-US');

const natural = new Intl.Collator('en', { numeric: true });
const ROMAN = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII', 'XIII', 'XIV', 'XV', 'XVI'];

/** Order of the chromosomes: by number, then X, Y and M, then everything else by name. */
const sortSequences = (names: string[]): string[] => {
  const short = (name: string) => name.replace(/^chr/i, '').toUpperCase();
  // Yeast and worm number their chromosomes I, II, III. Then X is a number too, except in worm, where it is last
  const roman = names.some((name) => short(name) === 'II');
  const rank = (name: string) => {
    if (roman && ROMAN.includes(short(name))) return ROMAN.indexOf(short(name)) + 1;
    const number = short(name).match(/^(\d+)[LRAB]?$/);
    return number ? Number(number[1]) : ({ X: 1001, Y: 1002, M: 1003, MT: 1003 }[short(name)] ?? 2000);
  };
  return [...names].sort((a, b) => rank(a) - rank(b) || natural.compare(a, b));
};

/** The sequences to show, in order, and a note if some are left out. */
const shownSequences = ({ chromosome_stats: stats, sequences }: Distributions, positions: Record<string, number[]>) => {
  // For a known genome, the positions cover only its main chromosomes
  const shown = Object.keys(stats)
    .filter((chr) => positions[chr])
    .sort((a, b) => stats[b].number_of_regions - stats[a].number_of_regions)
    .slice(0, MAX_SEQUENCES);
  const hidden = sequences - shown.length;
  const note = hidden > 0 ? ` ${bp(hidden)} other sequences are not shown.` : '';
  return { shown: sortSequences(shown), note };
};

const histogramBins = ({ x_min, x_max, bins, counts }: Histogram): Bin[] => {
  const width = (x_max - x_min) / bins;
  return counts.map((count, i) => ({ x1: x_min + i * width, x2: x_min + (i + 1) * width, count }));
};

const positionsPlot = (numbers: Distributions, positions: Record<string, number[]>): BedPlot => {
  const { shown, note } = shownSequences(numbers, positions);
  const width = numbers.bin_width;
  // A few very full bins, often on chrM, would make all others too small to see
  const counts = shown.flatMap((chr) => positions[chr].filter((n) => n > 0)).sort((a, b) => a - b);
  const most = counts[Math.ceil(0.99 * (counts.length - 1))] ?? 1;
  const cut = counts.length > 0 && counts[counts.length - 1] > most ? ' The fullest 1% of the places are cut off at the top.' : '';
  // One row per chromosome. A bar stands on the bottom line of its row.
  const values = shown.flatMap((chr, row) =>
    positions[chr].flatMap((n, i) =>
      n === 0
        ? []
        : [
            {
              chr,
              where: `${bp(i * width)} to ${bp((i + 1) * width)}`,
              n,
              x1: i,
              x2: i + 1,
              bottom: row + 1,
              top: row + 1 - 0.9 * Math.min(1, n / most),
            },
          ],
    ),
  );
  const longest = Math.max(...shown.map((chr) => positions[chr].length));
  // Label every row in the large version, and as many as fit in the card
  const labelled = (large: boolean) => {
    const step = large ? 1 : Math.ceil((shown.length * 12) / CARD_HEIGHT);
    return shown.map((_, i) => i + 1).filter((_, i) => i % step === 0);
  };
  return {
    id: 'chrombins',
    title: PLOT_TITLES.chrombins,
    description: `Where the regions are on each chromosome. A taller bar means more regions at that place.${cut}${note}`,
    spec: (large) =>
      chart(
        large,
        {
          data: { values },
          mark: { type: 'rect', color: PRIMARY_COLOR },
          encoding: {
            x: {
              field: 'x1',
              type: 'quantitative',
              title: 'Position on the chromosome',
              scale: { domain: [0, longest], nice: false },
              axis: { labels: false, ticks: false },
            },
            x2: { field: 'x2' },
            y: {
              field: 'bottom',
              type: 'quantitative',
              title: null,
              scale: { domain: [shown.length, 0], nice: false },
              axis: {
                values: labelled(large),
                // Without this, Vega thins out the list to the shared tickCount
                tickCount: shown.length,
                labelExpr: `${JSON.stringify(shown)}[datum.value - 1]`,
                labelBaseline: 'bottom',
                labelOverlap: false,
                grid: large,
              },
            },
            y2: { field: 'top' },
            tooltip: [
              { field: 'chr', type: 'nominal', title: 'Chromosome' },
              { field: 'where', type: 'nominal', title: 'Position' },
              { field: 'n', type: 'quantitative', title: 'Regions', format: ',' },
            ],
          },
        },
        large ? Math.max(shown.length * 24, 150) : CARD_HEIGHT,
      ),
  };
};

const chromosomesPlot = (numbers: Distributions, positions: Record<string, number[]>): BedPlot => {
  const { shown, note } = shownSequences(numbers, positions);
  const values = shown.map((chr) => ({ chr, count: numbers.chromosome_stats[chr].number_of_regions }));
  return {
    id: 'chromosomes',
    title: PLOT_TITLES.chromosomes,
    description: `How many regions are on each chromosome.${note}`,
    spec: (large) =>
      chart(
        large,
        {
          data: { values },
          mark: { type: 'bar', color: PRIMARY_COLOR, cornerRadiusEnd: 2 },
          encoding: {
            y: {
              field: 'chr',
              type: 'nominal',
              title: null,
              sort: shown,
              axis: { grid: false, labelOverlap: 'greedy' },
              scale: { paddingInner: 0.2 },
            },
            x: {
              field: 'count',
              type: 'quantitative',
              title: 'Regions',
              axis: { grid: true, gridColor: '#e9ecef', tickCount: large ? 8 : 4, tickMinStep: 1, format: '~s' },
            },
            tooltip: [
              { field: 'chr', type: 'nominal', title: 'Chromosome' },
              { field: 'count', type: 'quantitative', title: 'Regions', format: ',' },
            ],
          },
        },
        large ? Math.max(shown.length * 20, 150) : CARD_HEIGHT,
      ),
  };
};

const widthsPlot = (widths: Histogram): BedPlot => {
  const { x_max: end, total, overflow = 0 } = widths;
  const values = histogramBins(widths).map((bin) => {
    // Widths are whole numbers: a bin from 100 to 110.5 holds 100 to 110
    const [from, to] = [Math.ceil(bin.x1), Math.ceil(bin.x2) - 1];
    const range = to > from ? `${bp(from)} to ${bp(to)}` : bp(from);
    return { ...bin, percent: percent(bin.count, total), label: `${range} bp` };
  });
  if (overflow > 0) {
    const x2 = end + (end - widths.x_min) / widths.bins;
    values.push({ x1: end, x2, count: overflow, percent: percent(overflow, total), label: `${bp(end)} or more bp` });
  }
  const bars = binBars('Region width (bp)');
  const note = overflow > 0 ? ' The last bar holds the widest 1%.' : '';
  return {
    id: 'widths_histogram',
    title: PLOT_TITLES.widths_histogram,
    description: `How wide the regions are.${note}`,
    spec: (large) =>
      chart(large, {
        data: { values },
        ...bars,
        encoding: { ...bars.encoding, x: { ...bars.encoding.x, axis: { tickMinStep: 1, tickCount: large ? 10 : 5, labelOverlap: true } } },
      }),
  };
};

const neighborsPlot = ({ x_min, x_max, n, densities }: Curve): BedPlot => ({
  id: 'neighbor_distances',
  title: PLOT_TITLES.neighbor_distances,
  description:
    'The gap between each region and the next one on the same chromosome. A peak on the left means the regions sit close together. The scale is logarithmic: each step is 10 times larger.',
  spec: (large) =>
    chart(large, {
      data: {
        values: densities.map((density, i) => {
          const x = x_min + (i * (x_max - x_min)) / (n - 1);
          return { x, density, bp: Math.round(10 ** x) };
        }),
      },
      mark: { type: 'area', color: PRIMARY_COLOR, fillOpacity: 0.15, line: { color: PRIMARY_COLOR, strokeWidth: 2 } },
      encoding: {
        x: {
          field: 'x',
          type: 'quantitative',
          title: 'Distance (bp)',
          scale: { nice: false },
          axis: { tickMinStep: 1, tickCount: 8, labelExpr: "datum.value < 0 ? '' : format(pow(10, datum.value), '~s')" },
        },
        y: { field: 'density', type: 'quantitative', title: 'Density' },
        tooltip: [
          { field: 'bp', type: 'quantitative', title: 'Distance (bp)', format: ',' },
          { field: 'density', type: 'quantitative', title: 'Density', format: '.3f' },
        ],
      },
    }),
});

const tssPlot = (distances: Histogram): BedPlot => {
  const { x_min: start, x_max: end, total } = distances;
  const bins = histogramBins(distances);
  const kb = (value: number) => `${value > 0 ? '+' : ''}${Math.round(value / 1000)} kb`;
  const inRange = bins.reduce((sum, bin) => sum + bin.count, 0);
  const values = bins.map((bin) => ({
    ...bin,
    percent: percent(bin.count, total),
    label: `${kb(bin.x1)} to ${kb(bin.x2)}`,
  }));
  const bars = binBars('Distance to nearest TSS');
  return {
    id: 'tss_distance',
    title: PLOT_TITLES.tss_distance,
    description: `How far each region is from the nearest transcription start site. Left of the line is upstream of the gene. ${percent(inRange, total).toFixed(0)}% of the regions are within ${end / 1000} kb and shown here.`,
    spec: (large) =>
      chart(large, {
        data: { values },
        layer: [
          {
            ...bars,
            encoding: {
              ...bars.encoding,
              x: {
                ...bars.encoding.x,
                scale: { domain: [start, end], nice: false },
                axis: {
                  values: [-100_000, -50_000, 0, 50_000, 100_000],
                  labelExpr: "datum.value == 0 ? 'TSS' : (datum.value > 0 ? '+' : '') + datum.value / 1000 + ' kb'",
                },
              },
            },
          },
          { mark: { type: 'rule', color: INK, strokeDash: [4, 4] }, encoding: { x: { datum: 0 } } },
        ],
      }),
  };
};

const partitionsPlot = (partitions: PartitionCount[]): BedPlot => {
  const total = partitions.reduce((sum, p) => sum + p.count, 0);
  const values = partitions.map((p) => ({
    partition: partitionName(p.partition),
    count: p.count,
    percent: percent(p.count, total),
  }));
  return {
    id: 'partitions',
    title: PLOT_TITLES.partitions,
    description: 'The share of regions in promoters, exons, introns and so on. Each region is counted once.',
    spec: (large) =>
      chart(large, {
        data: { values },
        mark: { type: 'bar', color: PRIMARY_COLOR, cornerRadiusEnd: 3 },
        encoding: {
          x: { field: 'partition', type: 'nominal', title: null, sort: null, axis: { labelAngle: -33 }, scale: { padding: 0.2 } },
          y: PERCENT_AXIS,
          tooltip: [
            { field: 'partition', type: 'nominal', title: 'Part' },
            { field: 'count', type: 'quantitative', title: 'Regions', format: ',' },
            { field: 'percent', type: 'quantitative', title: '% of regions', format: '.2f' },
          ],
        },
      }),
  };
};

const enrichmentPlot = (rows: Enrichment[]): BedPlot => ({
  id: 'expected_partitions',
  title: PLOT_TITLES.expected_partitions,
  description:
    'Compares the regions in each part of the genome with what you would expect if they were placed at random. Bars to the right mean more than expected, bars to the left mean fewer. 1 means 10 times more.',
  spec: (large) =>
    chart(large, {
      data: {
        values: rows.map((row) => ({ ...row, partition: partitionName(row.partition) })),
      },
      layer: [
        {
          mark: { type: 'bar', cornerRadiusEnd: 3 },
          encoding: {
            x: {
              field: 'log10_oe',
              type: 'quantitative',
              title: 'log10(observed / expected)',
              axis: { grid: true, gridColor: '#e9ecef', tickCount: large ? 8 : 5 },
            },
            color: { condition: { test: 'datum.log10_oe < 0', value: DEPLETED_COLOR }, value: PRIMARY_COLOR },
            tooltip: [
              { field: 'partition', type: 'nominal', title: 'Part' },
              { field: 'observed', type: 'quantitative', title: 'Regions', format: ',' },
              { field: 'expected', type: 'quantitative', title: 'Expected', format: ',.0f' },
              { field: 'log10_oe', type: 'quantitative', title: 'log10(observed / expected)', format: '.2f' },
            ],
          },
        },
        { mark: { type: 'rule', color: INK }, encoding: { x: { datum: 0 } } },
      ],
      encoding: {
        y: { field: 'partition', type: 'nominal', title: null, sort: null, axis: { grid: false }, scale: { padding: 0.2 } },
      },
    }),
});

/**
 * GC content of the regions.
 *
 * @param counts - regions per slot. Slot i holds GC from i/n up to (i+1)/n.
 */
const gcPlot = (counts: number[], meanGc: number, meanWidth: number): BedPlot => {
  const total = counts.reduce((sum, count) => sum + count, 0);
  // A region of 10 bp can only have a GC of 0, 0.1, 0.2 and so on. Narrower bars
  // than that would show gaps that mean nothing, so join slots.
  const size = [1, 2, 5, 10].find((s) => s / counts.length >= 1 / meanWidth) ?? 10;
  const values: (Bin & { percent: number; label: string })[] = [];
  for (let i = 0; i < counts.length; i += size) {
    const count = counts.slice(i, i + size).reduce((sum, c) => sum + c, 0);
    const [x1, x2] = [i / counts.length, (i + size) / counts.length];
    values.push({ x1, x2, count, percent: percent(count, total), label: `${x1.toFixed(2)} to ${x2.toFixed(2)}` });
  }
  const bars = binBars('GC content');
  return {
    id: 'gccontent',
    title: PLOT_TITLES.gccontent,
    description: `The share of G and C bases in each region. The line marks the mean, ${meanGc.toFixed(2)}.`,
    spec: (large) =>
      chart(large, {
        data: { values },
        layer: [
          {
            ...bars,
            encoding: { ...bars.encoding, x: { ...bars.encoding.x, scale: { domain: [0, 1] }, axis: { tickCount: 5 } } },
          },
          { mark: { type: 'rule', color: INK, strokeDash: [4, 4] }, encoding: { x: { datum: meanGc } } },
        ],
      }),
  };
};

/** Every plot that can be drawn from the saved numbers of a file, in the order of the page. */
export const bedPlots = (
  numbers: PlotNumbers | null | undefined,
  partitions: PartitionCount[] | undefined,
  meanGc: number | null | undefined,
  meanWidth: number | null | undefined,
): BedPlot[] => {
  const plots: BedPlot[] = [];
  const { distributions, expected_partitions: expected, gc_histogram: gc } = numbers ?? {};
  if (distributions) {
    const { widths, neighbor_distances: neighbors, tss_distances: tss } = distributions;
    const positions = distributions.region_distribution ?? distributions.region_distribution_own_bins ?? {};
    if (Object.keys(positions).length > 0) {
      plots.push(positionsPlot(distributions, positions), chromosomesPlot(distributions, positions));
    }
    plots.push(widthsPlot(widths));
    if (neighbors) plots.push(neighborsPlot(neighbors));
    if (tss?.counts.some((count) => count > 0)) plots.push(tssPlot(tss));
  }
  if (partitions) plots.push(partitionsPlot(partitions));
  if (expected?.rows.length) plots.push(enrichmentPlot(expected.rows));
  if (gc && meanGc != null) plots.push(gcPlot(gc, meanGc, meanWidth || 1));
  return plots;
};
