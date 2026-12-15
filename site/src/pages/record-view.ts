import { chart, figure, figureWidth, split } from "../chart";
import type { LiveRecord, RecordDay } from "../data";
import { h, percent, signed, table } from "../dom";
import { color } from "../paper";
import { longDate } from "../time";

const mean = (values: number[]) => values.reduce((a, b) => a + b, 0) / values.length;

export function render(record: LiveRecord): HTMLElement[] {
  const { days, issuedNotScored: waiting } = record;
  const pending = waiting.length
    ? `Waiting for actuals: ${waiting.map(longDate).join(", ")}. ERCOT posts each day's load at about 05:50 the next morning.`
    : "Every issued day has been scored.";
  if (days.length === 0)
    return [
      h(
        "section",
        { class: "empty" },
        h("h2", {}, "No day has been scored yet"),
        h("p", {}, record.began ? `The record began with the forecast for ${longDate(record.began)}.` : "The first forecast has not been issued."),
        h("p", {}, waiting.length ? pending : "The daily job issues one at about 12:30 Central."),
      ),
    ];

  const fair = days.filter((d): d is RecordDay & { ercot: NonNullable<RecordDay["ercot"]> } => d.ercot !== null && !d.late);
  const hours = days.reduce((n, d) => n + d.hours, 0);
  const inside = (k: "inside80" | "inside95") => (100 * days.reduce((n, d) => n + d[k], 0)) / hours;
  const ours = mean(fair.map((d) => d.model.mape));
  const theirs = mean(fair.map((d) => d.ercot.mape));
  const wins = fair.filter((d) => d.model.mape < d.ercot.mape).length;
  const small = fair.length < 30;

  const aside: (string | Node)[] = fair.length
    ? [
        `Over ${fair.length} ${fair.length === 1 ? "day" : "days"}, the model's mean absolute error is ${percent(ours)} and ERCOT's is ${percent(theirs)}. The model was closer on ${wins} of them.`,
        `The 80% range held ${percent(inside("inside80"), 0)} of hours and the 95% range ${percent(inside("inside95"), 0)}.`,
        ...(small ? [h("p", { class: "note" }, "That is too few days to say who is better. The backtest covers almost five years.")] : []),
        h("p", { class: "note" }, pending),
      ]
    : [pending];

  const newest = days.toReversed();
  const list = table<RecordDay>(
    "Mean absolute percentage error by day",
    [
      { head: "Day", text: true, cell: (d) => h("a", { href: `${import.meta.env.BASE_URL}?at=${d.day}` }, longDate(d.day)) },
      { head: "Model", cell: (d) => percent(d.model.mape) },
      { head: "ERCOT", cell: (d) => (d.ercot ? percent(d.ercot.mape) : "–") },
      { head: "Same hour last week", cell: (d) => (d.weekAgo === null ? "–" : percent(d.weekAgo)) },
      { head: "Model bias, MW", cell: (d) => signed(d.model.bias, 0) },
      { head: "Hours in 80%", cell: (d) => `${d.inside80} of ${d.hours}` },
      { head: "Hours in 95%", cell: (d) => `${d.inside95} of ${d.hours}` },
      { head: "Issued", text: true, cell: (d) => (d.late ? h("span", { class: "late" }, "late") : "on time") },
    ],
    newest,
  );
  const out = [split("So far", aside, list)];
  if (days.length >= 7) {
    const most = Math.max(...days.flatMap((d) => [d.model.mape, d.ercot?.mape ?? 0]));
    const high = Math.ceil(most / 2) * 2;
    out.push(
      split(
        "Error by day",
        ["Lower is better. Late forecasts are drawn but left out of the averages."],
        figure(
          chart({
            summary: `Daily error of the model and of ERCOT over ${days.length} days.`,
            width: figureWidth(),
            height: 260,
            count: days.length,
            domain: [0, high],
            minor: high > 8 ? 1 : 0.5,
            major: high > 8 ? 4 : 2,
            unit: "%",
            labelWidth: 64,
            divisions: days.flatMap((d, i) =>
              d.day.endsWith("-01") || i === 0 ? [{ at: i, major: true, text: longDate(d.day).split(" ").slice(0, 2).join(" ") }] : [{ at: i }],
            ),
            traces: [
              { name: "ERCOT", values: days.map((d) => d.ercot?.mape ?? null), ink: color.operator, light: true, labelled: true },
              { name: "Model", values: days.map((d) => d.model.mape), ink: color.forecast, labelled: true },
            ],
          }),
          "Mean absolute percentage error of each day's 24 hours, ERCOT system load.",
        ),
      ),
    );
  }
  return out;
}
