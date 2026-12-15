import "./common";
import { chart, figure, split } from "../chart";
import type { StripIndex, StripMonth } from "../data";
import { find, h, percent, start, table } from "../dom";
import { color } from "../paper";
import { Strip } from "../strip";
import tokens from "../tokens.json";
import { render } from "./record-view";

/** Made-up but plausible demand, so the kit never depends on the real record. */
function sample(hours: number, seed: number) {
  let drift = 0;
  let state = seed;
  const random = () => ((state = (state * 16807) % 2147483647) / 2147483647) - 0.5;
  return Array.from({ length: hours }, (_, i) => {
    drift = drift * 0.97 + random() * 0.6;
    return 52 + 8 * Math.sin(((i % 24) - 10) / 24 / 0.159) + 3 * Math.sin(i / 60) + drift;
  });
}

void start(async () => {
  const hours = 14 * 24;
  const truth = sample(hours, 7);
  const error = sample(hours, 11).map((v) => (v - 52) / 8);
  const hundredths = (f: (v: number, i: number) => number | null) =>
    truth.map((v, i) => {
      const out = f(v, i);
      return out === null ? null : Math.round(out * 100);
    });
  const now = hours - 33;
  const month: StripMonth = {
    start: "2026-01-05T07:00:00Z",
    actual: hundredths((v, i) => (i < now - 10 && !(i > 100 && i < 106) ? v : null)),
    p50: hundredths((v, i) => v + error[i]!),
    p10: hundredths((v, i) => v + error[i]! - 1.8),
    p90: hundredths((v, i) => v + error[i]! + 2),
    p2_5: hundredths((v, i) => v + error[i]! - 3.4),
    p97_5: hundredths((v, i) => v + error[i]! + 4),
    ercot: hundredths((v, i) => v - error[(i + 30) % hours]! * 0.8),
  };
  const index: StripIndex = {
    months: [{ month: "kit", start: month.start, hours, kind: "backtest" }],
    observedThrough: "",
    issue: { at: new Date(Date.parse(month.start) + (now - 1) * 3_600_000).toISOString(), day: "", late: false },
  };
  const strip = new Strip(index, () => Promise.resolve(month));
  const broken = new Strip({ ...index, issue: null }, () => Promise.reject(new Error("HTTP 503")));

  const kit = find("#kit");
  kit.append(strip.element);
  await strip.open(null);
  kit.append(
    split("Strip", ["Observed, forecast, ERCOT and both ranges. The gap in the ink is a gap in the data. Blank stock begins where the forecast was issued."], h("p", { class: "note" }, "Above.")),
    split(
      "Ink and paper",
      ["Every colour, from src/tokens.json."],
      h(
        "div",
        { class: "swatches" },
        ...Object.entries(tokens.color).map(([name, value]) => {
          const chip = h("span", { class: "swatch" });
          chip.style.background = value;
          return h("div", {}, chip, h("span", {}, `${name} ${value}`));
        }),
      ),
    ),
    split(
      "Type",
      ["Public Sans throughout, with tabular figures in tables, readouts and axes."],
      h("div", { class: "prose" }, h("p", { class: "kit-title" }, "Title, 27 px, 700"), h("h2", {}, "Heading, 20 px, 680"), h("p", {}, "Body, 16 px, 400. Line length stops at 640 px."), h("p", { class: "note" }, "Note, 15 px, for what qualifies the text above it.")),
    ),
    split(
      "Controls",
      ["Rest, disabled, and a date out of range. Tab through them to see the focus ring."],
      h("div", { class: "strip-controls flush" }, h("button", { type: "button" }, "Back a week"), h("button", { type: "button", disabled: "" }, "Forward a week"), h("label", { for: "kit-date" }, "Go to day"), h("input", { id: "kit-date", type: "date", value: "2026-01-09" }), h("label", { for: "kit-bad" }, "Out of range"), h("input", { id: "kit-bad", type: "date", value: "2031-01-09", max: "2026-12-31" })),
    ),
    split(
      "Table",
      ["Figures align on the right. The row that matters is heavier, not coloured."],
      table("Sample errors", [
        { head: "Year", text: true, cell: (r: [string, number, number]) => r[0] },
        { head: "Model", cell: (r) => percent(r[1]) },
        { head: "ERCOT", cell: (r) => percent(r[2]) },
      ], [["2001", 2.31, 2.2], ["2002", 10.04, 2.45], ["All", 6.18, 2.32]], (r) => r[0] === "All"),
    ),
    split(
      "Chart",
      ["Fixed charts use the same paper, print and ink as the strip."],
      figure(
        chart({
          summary: "Sample chart.", width: 620, height: 220, count: 24, domain: [0, 4], minor: 0.5, major: 2, unit: "%", labelWidth: 84,
          divisions: Array.from({ length: 24 }, (_, i) => ({ at: i, major: i % 6 === 0, ...(i % 6 === 0 ? { text: `${i}:00` } : {}) })),
          target: { value: 3, text: "Target" },
          traces: [
            { name: "ERCOT", values: truth.slice(0, 24).map((v) => (v - 40) / 8), ink: color.operator, light: true, labelled: true },
            { name: "Model", values: truth.slice(24, 48).map((v) => (v - 40) / 9), ink: color.forecast, labelled: true },
          ],
        }),
        "A caption says what is measured, over what, and whether it is live or backtest.",
      ),
    ),
    split("Nothing scored yet", ["The record page on its first day."], ...render({ began: "2026-12-16", days: [], issuedNotScored: ["2026-12-16"] })),
    split("Data that did not load", ["The message says what happened and what to do."], broken.element),
  );
  await broken.open(null);
});
