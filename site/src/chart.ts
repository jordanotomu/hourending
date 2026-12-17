/** Fixed-size charts on the same paper: the zone channels and the backtest figures. */

import { h } from "./dom";
import { bandPath, color, el, hatch, label, lines, printed, scale, spread, stepPath, stroke, ticks } from "./paper";

type Values = ArrayLike<number | null>;

export interface Trace {
  name: string;
  values: Values;
  ink: string;
  light?: boolean;
  /** Write the name beside the end of the trace. */
  labelled?: boolean;
}

export interface Band {
  low: Values;
  high: Values;
  hatched: boolean;
}

export interface Chart {
  /** Read by screen readers in place of the drawing. */
  summary: string;
  width: number;
  height: number;
  count: number;
  domain: [number, number];
  minor: number;
  major: number;
  unit: string;
  traces: Trace[];
  bands?: Band[];
  /** Vertical rules: cell index, printed text, and whether it is a major division. */
  divisions: { at: number; text?: string; major?: boolean }[];
  /** Cells from here on are blank stock: nothing has been recorded there yet. */
  blankFrom?: number;
  /** Horizontal reference, such as a nominal coverage. */
  target?: { value: number; text: string };
  /** Event marks: the recorder's second pen, a short tick down from the top edge at a cell. */
  marks?: { at: number; text?: string }[];
  labelWidth?: number;
  title?: string;
}

const FOOT = 20;

export function chart(c: Chart): SVGSVGElement {
  const right = c.labelWidth ?? 0;
  const top = c.title ? 20 : 6;
  const plot = c.width - right;
  const bottom = c.height - FOOT;
  const x = (i: number) => (i / c.count) * plot;
  const y = scale(c.domain, [bottom, top]);
  const { fill, defs } = hatch();
  const blank = x(c.blankFrom ?? c.count);
  const out = el("svg", {
    viewBox: `0 0 ${c.width} ${c.height}`,
    width: c.width,
    height: c.height,
    role: "img",
    "aria-label": c.summary,
  });
  out.append(
    defs,
    el("rect", { x: 0, y: top, width: blank, height: bottom - top, fill: color.paper }),
    el("rect", { x: blank, y: top, width: plot - blank, height: bottom - top, fill: color.paperBlank }),
    lines(ticks(...c.domain, c.minor).map(y), false, 0, blank, color.gridMinor),
    lines(c.divisions.filter((d) => !d.major && x(d.at) < blank).map((d) => x(d.at)), true, top, bottom, color.gridMinor),
    lines(ticks(...c.domain, c.major).map(y), false, 0, plot, color.gridMajor),
    lines(c.divisions.filter((d) => d.major).map((d) => x(d.at)), true, top, bottom, color.gridMajor),
  );
  for (const band of c.bands ?? [])
    out.append(el("path", { d: bandPath(band.low, band.high, x, y), fill: band.hatched ? fill : color.bandWide, class: "tint" }));
  if (c.target) {
    const at = y(c.target.value);
    out.append(
      el("line", { x1: 0, x2: plot, y1: at, y2: at, stroke: color.observed, "stroke-width": 1, "stroke-dasharray": "6 4" }),
      label(c.target.text, plot + 6, at + 4, color.observed),
    );
  }
  for (const m of c.marks ?? []) {
    const at = Math.round(x(m.at + 0.5)) + 0.5;
    out.append(el("path", { d: `M${at} ${top}V${top + 14}`, stroke: color.observed, "stroke-width": 2 }));
    if (m.text) out.append(label(m.text, at + 4, top + 12, color.observed));
  }
  for (const t of c.traces)
    out.append(
      el("path", { d: stepPath(t.values, x, y), fill: "none", stroke: t.ink, "stroke-width": t.light ? stroke.traceLight : stroke.trace }),
    );

  const majors = ticks(...c.domain, c.major);
  majors.forEach((v, i) => {
    if (y(v) < top + 12) return;
    out.append(printed(i === majors.length - 1 || majors.length < 3 ? `${v}${c.unit}` : String(v), 4, y(v) - 4));
  });
  for (const d of c.divisions) if (d.text) out.append(printed(d.text, x(d.at) + (d.major ? 4 : 0), c.height - 5, d.major ? {} : { "text-anchor": "middle" }));
  if (c.title) out.append(el("text", { x: 0, y: 13, class: "strong", fill: color.observed }, c.title));

  const named = c.traces.filter((t) => t.labelled);
  const ends = named.map((t) => {
    const last = Array.from(t.values).findLast((v) => v != null && !Number.isNaN(v));
    return y(last ?? c.domain[0]) + 4;
  });
  if (c.target) ends.push(y(c.target.value) + 4);
  const placed = spread(ends, 16);
  named.forEach((t, i) => out.append(label(t.name, plot + 6, placed[i]!, t.ink)));
  return out;
}

export function figure(drawing: SVGSVGElement, caption: string): HTMLElement {
  return h("figure", {}, h("div", { class: "scroll-x", tabindex: "0", role: "region", "aria-label": "Chart, scrolls sideways on small screens" }, drawing), h("figcaption", {}, caption));
}

/** Text in the margin, its figure beside it. */
export function split(heading: string, words: (string | Node)[], ...content: Node[]): HTMLElement {
  return h(
    "section",
    { class: "split" },
    h("div", { class: "aside" }, h("h2", {}, heading), ...words.map((w) => (typeof w === "string" ? h("p", {}, w) : w))),
    h("div", {}, ...content),
  );
}

/** Width available to a figure beside margin text at the current window size. */
export function figureWidth(least = 300): number {
  const page = document.documentElement.clientWidth;
  return Math.max(least, Math.min(page > 860 ? page - 24 * 2 - 300 - 48 : page - 32, 1080));
}
