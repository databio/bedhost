/**
 * The cloud drawn for an uploaded BED file on the UMAP.
 *
 * `POST /bed/umap?cloud=true` returns the file's closest matches on the map (up
 * to 10) and a width. The cloud is one Gaussian of that width (its standard
 * deviation, in map units) on each match, all weighted equally. We shade the
 * smallest area that holds 90% of the cloud's mass, darker toward the middle,
 * with an edge line. The server owns the width rule (bedhost/umap_approx.py).
 * The 90% edge was calibrated together with it: for 400 files already on the
 * map, the edge held the file's true position 91% of the time.
 */
import { contours } from 'd3-contour';
import type { OverlayProxy, ViewportState } from 'embedding-atlas/react';

import type { UmapPlacement } from '../../queries/useBedUmap';

type XY = [number, number];
type Box = [number, number, number, number]; // x0, y0, x1, y1
type Grid = { x0: number; y0: number; h: number; nx: number; ny: number; values: number[] };
type Patch = { x: number; y: number; size: number };

export type Cloud = {
  paths: string[]; // one SVG path per level, in map units, innermost first; the last is the edge
  patches: Patch[]; // separate pieces of the edge level: centre and largest side
  bounds: Box; // of the edge level
};

// Mass inside each shaded level, innermost first. The last one gets the edge line.
const CLOUD_LEVELS = [0.5, 0.6, 0.7, 0.8, 0.9];
// Every level is filled with this opacity, so the stack goes from 0.27 at the
// edge to 0.79 in the middle.
const CLOUD_LAYER_OPACITY = 0.27;
const CLOUD_COLOR = '#2e6f8e';
// Each grid reaches this many widths past its matches. Further out, a Gaussian
// is below 0.04% of its peak.
const CLOUD_PAD = 4;
const CLOUD_CELLS_PER_WIDTH = 6;
const CLOUD_MAX_CELLS = 240; // per side of one grid
// A piece smaller than this on screen also gets a dot of this diameter, so a
// far-away second piece can be seen when the map is zoomed out.
const CLOUD_MIN_PATCH_PX = 10;
// After an upload, the view shows the whole cloud and the point, with this much room.
const CLOUD_FIT_MARGIN = 1.5;
const SVG_NS = 'http://www.w3.org/2000/svg';

/** Boxes around the matches, merged until none overlap, so each area is sampled once. */
function boxesAround(matches: XY[], pad: number): Box[] {
  const boxes: Box[] = matches.map(([x, y]) => [x - pad, y - pad, x + pad, y + pad]);
  for (let i = 0; i < boxes.length; i++) {
    for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i];
      const b = boxes[j];
      if (a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]) {
        boxes[i] = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])];
        boxes.splice(j, 1);
        i = -1; // the grown box may now overlap one already checked: start over
        break;
      }
    }
  }
  return boxes;
}

/** The cloud's density at the centre of each cell. Cell (i, j) is centred at x0 + (i + 0.5) h, y0 + (j + 0.5) h. */
function sample([x0, y0, x1, y1]: Box, matches: XY[], width: number): Grid {
  const h = Math.max(width / CLOUD_CELLS_PER_WIDTH, Math.max(x1 - x0, y1 - y0) / CLOUD_MAX_CELLS);
  const nx = Math.ceil((x1 - x0) / h);
  const ny = Math.ceil((y1 - y0) / h);
  const k = -1 / (2 * width * width);
  const values = new Array<number>(nx * ny);
  for (let j = 0; j < ny; j++) {
    const y = y0 + (j + 0.5) * h;
    for (let i = 0; i < nx; i++) {
      const x = x0 + (i + 0.5) * h;
      let v = 0;
      for (const [mx, my] of matches) v += Math.exp(k * ((x - mx) ** 2 + (y - my) ** 2));
      values[j * nx + i] = v;
    }
  }
  return { x0, y0, h, nx, ny, values };
}

/** For each level, the density above which the cloud holds that share of its mass. Levels must go up. */
function massThresholds(grids: Grid[], levels: number[]): number[] {
  const value: number[] = [];
  const mass: number[] = [];
  for (const g of grids) {
    for (const v of g.values) {
      value.push(v);
      mass.push(v * g.h * g.h);
    }
  }
  const order = value.map((_, i) => i).sort((a, b) => value[b] - value[a]);
  const total = mass.reduce((s, m) => s + m, 0);
  const out: number[] = [];
  let sum = 0;
  for (const i of order) {
    sum += mass[i];
    while (out.length < levels.length && sum >= levels[out.length] * total) out.push(value[i]);
    if (out.length === levels.length) break;
  }
  return out;
}

/** Polygons (lists of rings, in map units) where the grid's density is at least `threshold`. */
function polygons(grid: Grid, threshold: number): XY[][][] {
  // d3-contour puts value (i, j) at (i + 0.5, j + 0.5), the same cell centre as `sample`.
  const shape = contours().size([grid.nx, grid.ny]).contour(grid.values, threshold);
  return shape.coordinates.map((rings) =>
    rings.map((ring) => ring.map(([cx, cy]): XY => [grid.x0 + cx * grid.h, grid.y0 + cy * grid.h])),
  );
}

function toPath(polys: XY[][][]): string {
  return polys
    .flat()
    .map((ring) => 'M' + ring.map(([x, y]) => `${x.toFixed(5)},${y.toFixed(5)}`).join('L') + 'Z')
    .join('');
}

function boundsOf(points: XY[]): Box {
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

/** Build the cloud once per upload. Panning and zooming reuse it. */
export function buildCloud(matches: XY[], width: number): Cloud {
  const grids = boxesAround(matches, CLOUD_PAD * width).map((box) => sample(box, matches, width));
  const levels = massThresholds(grids, CLOUD_LEVELS).map((t) => grids.flatMap((g) => polygons(g, t)));
  const edge = levels[levels.length - 1];
  const patches = edge.map((rings) => {
    const [x0, y0, x1, y1] = boundsOf(rings[0]);
    return { x: (x0 + x1) / 2, y: (y0 + y1) / 2, size: Math.max(x1 - x0, y1 - y0) };
  });
  return { paths: levels.map(toPath), patches, bounds: boundsOf(edge.flatMap((rings) => rings[0])) };
}

/** The cloud for an API answer, or null when it has none (method=umap). */
export function cloudFor(placement: UmapPlacement): Cloud | null {
  const { matches, width } = placement;
  return matches?.length && width ? buildCloud(matches, width) : null;
}

/** A view of the whole cloud and the point, zoomed in no further than `maxScale`. */
export function cloudViewport(cloud: Cloud, point: { x: number; y: number }, viewWidth: number, viewHeight: number, maxScale: number): ViewportState {
  const [x0, y0, x1, y1] = boundsOf([[cloud.bounds[0], cloud.bounds[1]], [cloud.bounds[2], cloud.bounds[3]], [point.x, point.y]]);
  // embedding-atlas draws scale * max(viewWidth, viewHeight) / 2 pixels per map unit.
  const fit = Math.min(viewWidth / (x1 - x0), viewHeight / (y1 - y0)) / CLOUD_FIT_MARGIN;
  return { x: (x0 + x1) / 2, y: (y0 + y1) / 2, scale: Math.min(maxScale, (2 * fit) / Math.max(viewWidth, viewHeight)) };
}

type OverlayProps = { proxy: OverlayProxy; cloud: Cloud | null; point: { x: number; y: number } };

/**
 * Draws the upload's cloud, if there is one, and a ring at the upload's point over the
 * map's points, as embedding-atlas's `customOverlay`. Called again on every pan and zoom.
 */
export class UploadCloudOverlay {
  private svg = document.createElementNS(SVG_NS, 'svg');
  private shapes = document.createElementNS(SVG_NS, 'g');
  private dots = document.createElementNS(SVG_NS, 'g');
  private marker = svgElement('circle', { r: 7, fill: 'none', stroke: '#212529', 'stroke-width': 2 });
  private cloud: Cloud | null = null;

  constructor(node: HTMLDivElement, props: OverlayProps) {
    this.svg.style.cssText = 'position:absolute;left:0;top:0;pointer-events:none';
    this.svg.append(this.shapes, this.dots, this.marker);
    node.append(this.svg);
    this.update(props);
  }

  update({ proxy, cloud, point }: OverlayProps) {
    if (cloud !== this.cloud) {
      this.cloud = cloud;
      const paths = cloud?.paths ?? [];
      this.shapes.replaceChildren(
        ...paths.map((d, i) => {
          const edge = i === paths.length - 1;
          return svgElement('path', {
            d,
            fill: CLOUD_COLOR,
            'fill-opacity': CLOUD_LAYER_OPACITY,
            'fill-rule': 'evenodd',
            ...(edge && { stroke: CLOUD_COLOR, 'stroke-width': 1.5, 'vector-effect': 'non-scaling-stroke' }),
          });
        }),
      );
    }
    this.svg.setAttribute('width', String(proxy.width));
    this.svg.setAttribute('height', String(proxy.height));
    // Map units to pixels. kx > 0; ky < 0 because y points up on the map and down on screen.
    const o = proxy.location(0, 0);
    const kx = proxy.location(1, 0).x - o.x;
    const ky = proxy.location(0, 1).y - o.y;
    this.shapes.setAttribute('transform', `matrix(${kx} 0 0 ${ky} ${o.x} ${o.y})`);
    this.dots.replaceChildren(
      ...(cloud?.patches ?? [])
        .filter((p) => p.size * kx < CLOUD_MIN_PATCH_PX)
        .map((p) => {
          const c = proxy.location(p.x, p.y);
          return svgElement('circle', {
            cx: c.x,
            cy: c.y,
            r: CLOUD_MIN_PATCH_PX / 2,
            fill: CLOUD_COLOR,
            'fill-opacity': 0.5,
            stroke: CLOUD_COLOR,
            'stroke-width': 1.5,
          });
        }),
    );
    const m = proxy.location(point.x, point.y);
    this.marker.setAttribute('cx', String(m.x));
    this.marker.setAttribute('cy', String(m.y));
  }

  destroy() {
    this.svg.remove();
  }
}

function svgElement(tag: string, attrs: Record<string, string | number>) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
  return el;
}
