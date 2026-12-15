/**
 * Drawing on chart paper. One small SVG toolkit shared by every chart on the site, so a trace or
 * a gridline looks the same on the strip, the zone channels and the backtest figures.
 */

import tokens from "./tokens.json";

export const { color, stroke } = tokens;
const NS = "http://www.w3.org/2000/svg";

type Attributes = Record<string, string | number>;

export function el<K extends keyof SVGElementTagNameMap>(
  name: K,
  attributes: Attributes = {},
  ...children: (Node | string)[]
): SVGElementTagNameMap[K] {
  const node = document.createElementNS(NS, name);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
  node.append(...children);
  return node;
}

/** Linear scale that knows its inverse. */
export interface Scale {
  (value: number): number;
  domain: readonly [number, number];
  range: readonly [number, number];
}

export function scale(domain: [number, number], range: [number, number]): Scale {
  const slope = (range[1] - range[0]) / (domain[1] - domain[0]);
  return Object.assign((v: number) => range[0] + (v - domain[0]) * slope, { domain, range });
}

/** Multiples of `step` inside [low, high]. */
export function ticks(low: number, high: number, step: number): number[] {
  const out: number[] = [];
  for (let k = Math.ceil(low / step - 1e-9); k * step <= high + 1e-9; k++) out.push(k * step);
  return out;
}

type Values = ArrayLike<number | null>;

const known = (v: number | null | undefined): v is number => v != null && !Number.isNaN(v);

/**
 * A step trace. An hourly figure is an average over the hour, so it is drawn flat for that hour
 * and jumps at the boundary. Gaps in the data are gaps in the ink.
 */
export function stepPath(values: Values, x: (i: number) => number, y: Scale): string {
  let d = "";
  let drawing = false;
  for (let i = 0; i < values.length; i++) {
    const v = values[i];
    if (!known(v)) {
      drawing = false;
      continue;
    }
    const at = y(v).toFixed(1);
    d += drawing ? `V${at}` : `M${x(i).toFixed(1)} ${at}`;
    d += `H${x(i + 1).toFixed(1)}`;
    drawing = true;
  }
  return d;
}

/** The stepped area between two edges. */
export function bandPath(low: Values, high: Values, x: (i: number) => number, y: Scale): string {
  let d = "";
  let start = -1;
  const close = (end: number) => {
    if (start < 0) return;
    d += `M${x(start).toFixed(1)} ${y(high[start] as number).toFixed(1)}`;
    for (let i = start; i < end; i++)
      d += `V${y(high[i] as number).toFixed(1)}H${x(i + 1).toFixed(1)}`;
    for (let i = end - 1; i >= start; i--)
      d += `V${y(low[i] as number).toFixed(1)}H${x(i).toFixed(1)}`;
    d += "Z";
    start = -1;
  };
  for (let i = 0; i < low.length; i++) {
    const ok = known(low[i]) && known(high[i]);
    if (ok && start < 0) start = i;
    if (!ok) close(i);
  }
  close(low.length);
  return d;
}

let hatchCount = 0;

/** Diagonal ink hatching for the inner interval. Returns the fill and its definition. */
export function hatch(): { fill: string; defs: SVGDefsElement } {
  const id = `hatch-${hatchCount++}`;
  const pattern = el(
    "pattern",
    { id, width: 5, height: 5, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" },
    el("line", { x1: 0, y1: 0, x2: 0, y2: 5, stroke: color.bandHatch, "stroke-width": 2 * stroke.hatch }),
  );
  return { fill: `url(#${id})`, defs: el("defs", {}, pattern) };
}

export function lines(positions: number[], vertical: boolean, from: number, to: number, ink: string) {
  // Half-pixel positions keep a one-pixel line one pixel wide.
  const d = positions
    .map((p) => Math.round(p) + 0.5)
    .map((p) => (vertical ? `M${p} ${from}V${to}` : `M${from} ${p}H${to}`))
    .join("");
  return el("path", { d, stroke: ink, "stroke-width": stroke.grid, fill: "none" });
}

/** Text printed on the paper itself, in the paper's green. */
export function printed(text: string, x: number, y: number, extra: Attributes = {}) {
  return el("text", { x, y, class: "printed", fill: color.print, ...extra }, text);
}

/** A label written beside a trace, in that trace's ink. */
export function label(text: string, x: number, y: number, ink: string, extra: Attributes = {}) {
  return el("text", { x, y, class: "ink", fill: ink, ...extra }, text);
}

/** Push labels apart vertically until none is closer than `gap`. Returns new positions. */
export function spread(positions: number[], gap: number): number[] {
  const order = positions.map((p, i) => [p, i] as const).sort((a, b) => a[0] - b[0]);
  const placed = order.map(([p]) => p);
  for (let pass = 0; pass < 20; pass++) {
    for (let i = 1; i < placed.length; i++) {
      const overlap = gap - (placed[i]! - placed[i - 1]!);
      if (overlap > 0) {
        placed[i]! += overlap / 2;
        placed[i - 1]! -= overlap / 2;
      }
    }
  }
  const out = positions.slice();
  order.forEach(([, original], i) => (out[original] = placed[i]!));
  return out;
}

/** An axis range covering `values`, widened to whole `step`s and at least `least` wide. */
export function niceRange(values: Iterable<number>, step: number, least: number): [number, number] {
  let low = Infinity;
  let high = -Infinity;
  for (const v of values) {
    if (v < low) low = v;
    if (v > high) high = v;
  }
  if (low > high) return [0, least];
  low = Math.floor((low - step * 0.2) / step) * step;
  high = Math.ceil((high + step * 0.2) / step) * step;
  while (high - low < least) {
    high += step;
    if (high - low < least) low -= step;
  }
  return [low, high];
}
