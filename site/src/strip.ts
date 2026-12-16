/**
 * The continuous strip: the whole record on one roll of paper, newest at the right.
 *
 * The roll is an ordinary horizontally scrolling element, so touch, trackpad and scrollbar all
 * work as they do anywhere else. Only the weeks near the viewport exist as SVG; they are drawn
 * when they come into view and redrawn if the load range on screen changes.
 */

import { type Kind, load, type StripIndex, type StripMonth } from "./data";
import { gw, h, signed } from "./dom";
import {
  bandPath, color, el, hatch, label, lines, niceRange, printed, scale, spread, stepPath, stroke, ticks,
} from "./paper";
import { central, dayLabel, dayStart, HOUR, hourSpan } from "./time";
import tokens from "./tokens.json";

const FIELDS = ["actual", "p50", "p10", "p90", "p2_5", "p97_5", "ercot"] as const;
type Field = (typeof FIELDS)[number];

const WEEK = 168;
const MARGIN = 104; // blank paper at the end of the roll, for the trace labels
const GAP = 12;
const TOP = 30;
const FOOT = 22;

const KIND: Record<Kind, string> = {
  backtest: "Backtest",
  reconstructed: "Reconstructed",
  live: "Live",
};

export const KIND_NOTE: Record<Kind, string> = {
  backtest: "Simulated afterwards, using only what was public at the time",
  reconstructed: "Made after the fact to bridge the backtest and the live record; not scored",
  live: "Issued before the day began",
};

let strips = 0;

export class Strip {
  readonly element: HTMLElement;
  private readonly scroller: HTMLElement;
  private readonly roll: HTMLElement;
  private readonly readout: HTMLElement;
  private readonly cursor: HTMLElement;
  private readonly start: number;
  private readonly total: number;
  private readonly values: Record<Field, Float32Array>;
  private readonly kinds: Uint8Array;
  private readonly loading = new Map<string, Promise<void>>();
  private readonly tiles = new Map<number, HTMLElement>();
  private hourWidth: number;
  private range: [number, number] = [30, 70];
  private errorLimit = 4;
  private reading = -1;

  constructor(
    private readonly index: StripIndex,
    private readonly fetchMonth = (m: StripIndex["months"][number]): Promise<StripMonth> =>
      load<StripMonth>(`strip/${m.month}-${m.kind}`),
  ) {
    const first = index.months[0];
    const last = index.months.at(-1);
    if (!first || !last) throw new Error("the record is empty");
    this.start = Date.parse(first.start);
    this.total = (Date.parse(last.start) - this.start) / HOUR + last.hours;
    this.values = Object.fromEntries(
      FIELDS.map((f) => [f, new Float32Array(this.total).fill(NaN)]),
    ) as Record<Field, Float32Array>;
    this.kinds = new Uint8Array(this.total);
    for (const m of index.months) {
      const at = this.at(Date.parse(m.start));
      this.kinds.fill(Object.keys(KIND).indexOf(m.kind), at, at + m.hours);
    }
    this.hourWidth = this.pickHourWidth();

    this.cursor = h("div", { class: "strip-cursor", hidden: "" });
    this.roll = h("div", { class: "strip-roll" }, this.cursor);
    this.scroller = h(
      "div",
      {
        class: "strip-scroll",
        tabindex: "0",
        role: "application",
        "aria-roledescription": "strip chart",
        "aria-label":
          "Hourly demand, forecast and ERCOT forecast. Left and right arrows read hour by hour, with shift day by day. End returns to the latest.",
      },
      this.roll,
    );
    this.readout = h("dl", { class: "readout", "aria-live": "polite" });
    this.element = h("div", { class: "strip" }, this.scroller, this.readout, this.controls());
    this.size();
    this.listen();
    this.read(-1);
  }

  /** Call once the element is in the document. */
  async open(day: string | null): Promise<void> {
    this.size();
    if (day) this.goTo(day);
    else this.scroller.scrollLeft = this.roll.offsetWidth;
    await this.draw();
  }

  private at(instant: number): number {
    return Math.round((instant - this.start) / HOUR);
  }

  private pickHourWidth(): number {
    return innerWidth < 700 ? tokens.strip.hourNarrow : tokens.strip.hour;
  }

  private get height(): number {
    return innerWidth < 700 ? tokens.strip.height - 90 : tokens.strip.height;
  }

  private size(): void {
    const full = TOP + this.height + GAP + tokens.strip.errorHeight + FOOT;
    this.roll.style.width = `${this.total * this.hourWidth + MARGIN}px`;
    this.roll.style.height = `${full}px`;
  }

  // --- Moving along the roll ---------------------------------------------------------------

  private controls(): HTMLElement {
    const lastDay = new Date(this.start + (this.total - 1) * HOUR - 6 * HOUR).toISOString().slice(0, 10);
    const id = `strip-date-${++strips}`;
    const date = h("input", {
      type: "date",
      id,
      min: new Date(this.start).toISOString().slice(0, 10),
      max: lastDay,
    });
    date.addEventListener("change", () => {
      if (date.value && date.checkValidity()) this.goTo(date.value);
    });
    const button = (text: string, act: () => void) => {
      const b = h("button", { type: "button" }, text);
      b.addEventListener("click", act);
      return b;
    };
    const by = (days: number) => () =>
      this.scroller.scrollBy({ left: days * 24 * this.hourWidth, behavior: motion() });
    return h(
      "div",
      { class: "strip-controls" },
      button("Back a week", by(-7)),
      button("Forward a week", by(7)),
      button("Latest", () => this.scroller.scrollTo({ left: this.roll.offsetWidth, behavior: motion() })),
      h("label", { for: id }, "Go to day"),
      date,
    );
  }

  goTo(day: string): void {
    const hour = this.at(dayStart(day));
    const centre = (this.scroller.clientWidth - 24 * this.hourWidth) / 2;
    this.scroller.scrollLeft = hour * this.hourWidth - Math.max(centre, 0);
  }

  private listen(): void {
    let queued = false;
    this.scroller.addEventListener("scroll", () => {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => {
        queued = false;
        void this.draw();
      });
    });
    addEventListener("resize", () => {
      const left = this.scroller.scrollLeft / this.hourWidth;
      this.hourWidth = this.pickHourWidth();
      this.size();
      this.scroller.scrollLeft = left * this.hourWidth;
      this.clear();
      void this.draw();
    });
    this.roll.addEventListener("pointermove", (event) => {
      const x = event.clientX - this.roll.getBoundingClientRect().left;
      this.read(Math.floor(x / this.hourWidth));
    });
    this.roll.addEventListener("pointerleave", () => this.read(-1));
    this.scroller.addEventListener("blur", () => this.read(-1));
    this.scroller.addEventListener("keydown", (event) => {
      const step = event.shiftKey ? 24 : 1;
      const now = this.reading >= 0 ? this.reading : this.middle();
      const to = { ArrowLeft: now - step, ArrowRight: now + step, Home: 0, End: this.total - 1 }[
        event.key
      ];
      if (to === undefined) {
        if (event.key === "Escape") this.read(-1);
        return;
      }
      event.preventDefault();
      this.read(Math.min(Math.max(to, 0), this.total - 1));
      const x = this.reading * this.hourWidth;
      const { scrollLeft, clientWidth } = this.scroller;
      if (x < scrollLeft + 40 || x > scrollLeft + clientWidth - 40)
        this.scroller.scrollLeft = x - clientWidth / 2;
    });
  }

  private middle(): number {
    const { scrollLeft, clientWidth } = this.scroller;
    return Math.min(Math.floor((scrollLeft + clientWidth / 2) / this.hourWidth), this.total - 1);
  }

  // --- Reading a value ---------------------------------------------------------------------

  private read(hour: number): void {
    this.reading = hour >= 0 && hour < this.total ? hour : -1;
    this.cursor.hidden = this.reading < 0;
    const shown = this.reading >= 0 ? this.reading : null;
    const v = (f: Field) => (shown === null ? NaN : (this.values[f][shown] ?? NaN));
    if (shown !== null) {
      this.cursor.style.left = `${shown * this.hourWidth}px`;
      this.cursor.style.width = `${this.hourWidth}px`;
    }
    const instant = this.start + (shown ?? 0) * HOUR;
    const kind = Object.values(KIND)[this.kinds[shown ?? 0] ?? 0] ?? "";
    const pair = (a: Field, b: Field) =>
      Number.isNaN(v(a)) ? "" : `${gw(v(a))} to ${gw(v(b))}`;
    const one = (f: Field) => (Number.isNaN(v(f)) ? "" : gw(v(f)));
    const error = v("p50") - v("actual");
    const rows: [string, string, string][] = [
      ["Hour, Central", shown === null ? "" : `${dayLabel(instant, true)}, ${hourSpan(instant)}`, "wide"],
      ["Observed", one("actual"), "observed"],
      [shown === null ? "Forecast" : `Forecast (${kind.toLowerCase()})`, one("p50"), "forecast"],
      ["80% range", pair("p10", "p90"), "range"],
      ["95% range", pair("p2_5", "p97_5"), "range"],
      ["ERCOT", one("ercot"), "operator"],
      ["Our error", Number.isNaN(error) ? "" : signed(error), ""],
    ];
    this.readout.replaceChildren(
      ...rows.map(([name, value, cls]) =>
        h("div", { class: cls }, h("dt", {}, name), h("dd", {}, value || "–")),
      ),
    );
  }

  // --- Drawing -------------------------------------------------------------------------------

  private clear(): void {
    for (const tile of this.tiles.values()) tile.remove();
    this.tiles.clear();
  }

  private async draw(): Promise<void> {
    const { scrollLeft, clientWidth } = this.scroller;
    const from = Math.max(Math.floor(scrollLeft / this.hourWidth), 0);
    const to = Math.min(Math.ceil((scrollLeft + clientWidth) / this.hourWidth), this.total);
    const first = Math.max(Math.floor((from - 48) / WEEK), 0);
    const last = Math.min(Math.floor((to + 48) / WEEK), Math.floor((this.total - 1) / WEEK));
    for (let t = first; t <= last; t++) if (!this.tiles.has(t)) this.place(t);
    try {
      await this.ensure(first * WEEK, (last + 1) * WEEK);
    } catch (error) {
      this.fail(error);
      return;
    }
    if (this.rescale(from, to)) this.clear();
    for (let t = first; t <= last; t++)
      if (!this.tiles.get(t)?.classList.contains("drawn")) this.place(t).replaceChildren(this.tile(t));
    for (const [t, tile] of this.tiles)
      if (t < first - 2 || t > last + 2) {
        tile.remove();
        this.tiles.delete(t);
      }
    for (let t = first; t <= last; t++) this.tiles.get(t)?.classList.add("drawn");
  }

  private place(t: number): HTMLElement {
    const old = this.tiles.get(t);
    if (old) return old;
    const tile = h("div", { class: "strip-tile" });
    tile.style.left = `${t * WEEK * this.hourWidth}px`;
    tile.style.width = `${Math.min(WEEK, this.total - t * WEEK) * this.hourWidth}px`;
    tile.style.height = `${TOP + this.height}px`;
    this.roll.append(tile);
    this.tiles.set(t, tile);
    return tile;
  }

  private fail(error: unknown): void {
    const note = h(
      "p",
      { class: "problem", role: "alert" },
      `This stretch of the record did not load (${error instanceof Error ? error.message : "unknown error"}). Scroll away and back to try again.`,
    );
    this.element.querySelector(".problem")?.remove();
    this.element.append(note);
  }

  /** Load every month that overlaps [from, to). */
  private async ensure(from: number, to: number): Promise<void> {
    const wanted = this.index.months.filter((m) => {
      const at = this.at(Date.parse(m.start));
      return at < to && at + m.hours > from;
    });
    await Promise.all(
      wanted.map((m) => {
        let pending = this.loading.get(m.month + m.kind);
        if (!pending) {
          pending = this.fetchMonth(m).then((body) => {
            const at = this.at(Date.parse(body.start));
            for (const f of FIELDS)
              body[f].forEach((v, i) => {
                if (v !== null) this.values[f][at + i] = v / 100;
              });
          });
          pending.catch(() => this.loading.delete(m.month + m.kind));
          this.loading.set(m.month + m.kind, pending);
        }
        return pending;
      }),
    );
    this.element.querySelector(".problem")?.remove();
  }

  /** Fit the printed scale to what is on screen. Returns true if it changed. */
  private rescale(from: number, to: number): boolean {
    const seen: number[] = [];
    let error = 0;
    for (let i = from; i < to; i++) {
      for (const f of ["actual", "p10", "p90", "ercot"] as const) {
        const v = this.values[f][i]!;
        if (!Number.isNaN(v)) seen.push(v);
      }
      for (const f of ["p50", "ercot"] as const) {
        const e = Math.abs(this.values[f][i]! - this.values.actual[i]!);
        if (e > error) error = e;
      }
    }
    const range = niceRange(seen, 5, 25);
    const limit = [2, 4, 6, 10, 15, 25].find((l) => l >= error) ?? 40;
    const same = range[0] === this.range[0] && range[1] === this.range[1] && limit === this.errorLimit;
    this.range = range;
    this.errorLimit = limit;
    return !same;
  }

  private tile(t: number): SVGSVGElement {
    const from = t * WEEK;
    const n = Math.min(WEEK, this.total - from);
    const w = this.hourWidth;
    const width = n * w;
    const isLast = from + n >= this.total;
    const bottom = TOP + this.height;
    const errorTop = bottom + GAP;
    const errorBottom = errorTop + tokens.strip.errorHeight;
    const y = scale(this.range, [bottom, TOP]);
    const e = scale([-this.errorLimit, this.errorLimit], [errorBottom, errorTop]);
    const x = (i: number) => i * w;
    const part = (f: Field) => this.values[f].subarray(from, from + n);
    const { fill, defs } = hatch();

    const out = el("svg", {
      width: width + (isLast ? MARGIN : 0),
      height: errorBottom + FOOT,
      "aria-hidden": "true",
    });
    out.append(defs);

    // Beyond the issue time the roll has not been through the recorder: blank stock, major rules only.
    const issued = this.index.issue ? (Date.parse(this.index.issue.at) - this.start) / HOUR + 1 : Infinity;
    const blank = Math.min(Math.max(issued - from, 0), n) * w;
    for (const [top, foot] of [[TOP, bottom], [errorTop, errorBottom]] as const) {
      out.append(
        el("rect", { x: 0, y: top, width: blank, height: foot - top, fill: color.paper }),
        el("rect", { x: blank, y: top, width: width - blank, height: foot - top, fill: color.paperBlank }),
      );
    }

    const hours = Array.from({ length: n }, (_, i) => central(this.start + (from + i - 1) * HOUR).hour);
    const at = (test: (hour: number) => boolean) => hours.flatMap((hour, i) => (test(hour) ? [x(i)] : []));
    const printedHours = at((hour) => hour % (w < 6 ? 3 : 1) === 0).filter((p) => p < blank);
    const sixes = at((hour) => hour % 6 === 0 && hour !== 0);
    const midnights = at((hour) => hour === 0);
    const unit = this.range[1] - this.range[0] > 40 ? 2 : 1;
    const minor = ticks(...this.range, unit).map(y);
    const major = ticks(...this.range, 10).map(y);
    const errorUnit = this.errorLimit / 2;
    const errorLines = ticks(-this.errorLimit, this.errorLimit, errorUnit);
    for (const [top, foot] of [[TOP, bottom], [errorTop, errorBottom]] as const) {
      out.append(
        lines(printedHours, true, top, foot, color.gridMinor),
        lines(sixes.filter((p) => p < blank), true, top, foot, color.gridMinor),
      );
      if (top === TOP) out.append(lines(minor, false, 0, blank, color.gridMinor));
    }
    out.append(
      lines(major, false, 0, width, color.gridMajor),
      lines(errorLines.map(e), false, 0, width, color.gridMinor),
      lines([e(0)], false, 0, width, color.gridMajor),
      lines(midnights, true, TOP, bottom, color.gridMajor),
      lines(midnights, true, errorTop, errorBottom, color.gridMajor),
    );

    // Ranges first, so that the print and the traces stay legible over them.
    out.append(
      el("path", { d: bandPath(part("p2_5"), part("p97_5"), x, y), fill: color.bandWide, class: "tint" }),
      el("path", { d: bandPath(part("p10"), part("p90"), x, y), fill, class: "tint" }),
    );
    // Print: the date on every midnight, hours along the foot, the scale repeated every other day
    // (every day on a phone, where one screen holds only about three days).
    midnights.forEach((p, k) => {
      const i = Math.round(p / w);
      const instant = this.start + (from + i) * HOUR;
      out.append(printed(dayLabel(instant), p + 5, 12, { class: "printed strong" }));
      const kind = Object.values(KIND)[this.kinds[from + i] ?? 0] ?? "";
      out.append(printed(kind, p + 5, TOP - 5));
      if (k % 2 === 0 || w < 6) {
        for (const v of ticks(...this.range, 10))
          if (y(v) > TOP + 14) out.append(printed(`${v} GW`, p + 5, y(v) - 4));
        out.append(
          printed(`+${errorUnit}`, p + 5, e(errorUnit) - 3),
          printed(`−${errorUnit}`, p + 5, e(-errorUnit) + 11),
        );
      }
    });
    for (const p of sixes) {
      const hour = hours[Math.round(p / w)] ?? 0;
      if (w >= 6 || hour === 12)
        out.append(printed(String(hour), p, errorBottom + 15, { "text-anchor": "middle" }));
    }

    const trace = (values: Float32Array, ink: string, to: typeof y, width_ = stroke.trace) =>
      el("path", { d: stepPath(values, x, to), fill: "none", stroke: ink, "stroke-width": width_ });
    const error = (f: Field) => part(f).map((v, i) => v - part("actual")[i]!);
    out.append(
      trace(part("ercot"), color.operator, y, stroke.traceLight),
      trace(part("p50"), color.forecast, y),
      trace(part("actual"), color.observed, y, stroke.trace + 0.25),
      trace(error("ercot"), color.operator, e, stroke.traceLight),
      trace(error("p50"), color.forecast, e),
    );

    if (blank > 0 && blank < width) this.markIssue(out, blank, TOP, errorBottom);
    if (isLast) this.labelEnds(out, width, y, e, part);
    return out;
  }

  private markIssue(out: SVGSVGElement, x: number, top: number, bottom: number): void {
    const issue = this.index.issue;
    if (!issue) return;
    const c = central(Date.parse(issue.at));
    const text = `Issued ${String(c.hour).padStart(2, "0")}:${String(c.minute).padStart(2, "0")}`;
    out.append(
      el("line", { x1: x, x2: x, y1: top, y2: bottom, stroke: color.observed, "stroke-width": 1 }),
      label(text, x + 6, top + this.height - 10, color.observed),
    );
  }

  private labelEnds(
    out: SVGSVGElement, width: number, y: (v: number) => number, e: (v: number) => number,
    part: (f: Field) => Float32Array,
  ): void {
    const end = (f: Field) => part(f).findLast((v) => !Number.isNaN(v)) ?? NaN;
    const marks = [
      { text: "95% range", v: end("p97_5"), ink: color.print },
      { text: "80% range", v: end("p90"), ink: color.forecast },
      { text: "Forecast", v: end("p50"), ink: color.forecast },
      { text: "ERCOT", v: end("ercot"), ink: color.operator },
    ].filter((m) => !Number.isNaN(m.v));
    const placed = spread(marks.map((m) => y(m.v) + 4), 16);
    marks.forEach((m, i) => out.append(label(m.text, width + 8, placed[i]!, m.ink)));
    out.append(label("Error, GW", width + 8, e(0) + 4, color.print));

    const actual = part("actual");
    const lastSeen = actual.findLastIndex((v) => !Number.isNaN(v));
    if (lastSeen >= 0) {
      // Write it on whichever side the forecast is not about to pass through.
      const next = part("p50")[Math.min(lastSeen + 6, actual.length - 1)] ?? NaN;
      const rises = next > actual[lastSeen]!;
      out.append(
        label("Observed", lastSeen * this.hourWidth + 12, y(actual[lastSeen]!) + (rises ? 24 : -14), color.observed),
      );
    }
  }
}

function motion(): ScrollBehavior {
  return matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
}
