import "./common";
import { chart, figure, figureWidth, split } from "../chart";
import { type Ablation, type Backtest, load, type Report, type Summary } from "../data";
import { type Column, find, gw, h, percent, signed, start, table } from "../dom";
import { shortZone, ZONES } from "../names";
import { color } from "../paper";
import { longDate } from "../time";

type Named = [string, Summary];

const MODELS: [string, string][] = [
  ["naive", "Same hour last week"],
  ["vanilla", "Benchmark regression"],
  ["regression", "Hourly regression"],
  ["model", "Model (boosted)"],
  ["ercot", "ERCOT"],
  ["blend", "Model and ERCOT blended"],
];

void start(async () => {
  const [b, ablations] = await Promise.all([load<Backtest>("backtest"), load<Ablation[]>("ablations")]);
  const all = b.test.overall;
  const ours = all.points.model!.mape;
  const theirs = all.points.ercot!.mape;
  const test = all.against_ercot!;
  const sure = test.p_value < 0.05;
  find("#verdict").textContent =
    `${ours > theirs ? "ERCOT wins." : "The model wins."} Its forecast missed by ${percent(Math.min(ours, theirs))} on average, ` +
    `against ${percent(Math.max(ours, theirs))} for ${ours > theirs ? "this model" : "ERCOT"}, over ${all.hours.toLocaleString("en-US")} hours. ` +
    (sure ? "The gap is too consistent to be luck." : "The gap is small enough that it could be luck.");
  find("#backtest").append(
    byYear(b.test), byMonth(b), compared(b.test), byHour(b.test), intervals(b.test), conditions(b.test), zones(b), ablation(ablations), worst(b), native(b),
  );
});

const score = (head: string, key: string): Column<Named> => ({
  head,
  cell: ([, s]) => (s.points[key] ? percent(s.points[key].mape) : "–"),
});

const pairs = (group: Record<string, Summary>): Named[] => Object.entries(group);

function significance(s: Summary): string {
  const p = s.against_ercot?.p_value;
  if (p === undefined) return "–";
  return p < 0.001 ? "under 0.001" : p.toFixed(3);
}

function byYear(r: Report): HTMLElement {
  const rows: Named[] = [...pairs(r.year), ["All", r.overall]];
  return split(
    "By year",
    [
      "Mean absolute percentage error on ERCOT system load, each hour of the next day, all forecasts scored on the same hours.",
      h("p", { class: "note" }, "The last column is the Diebold-Mariano test on daily errors: the chance of a gap this large if the two were equally good. Errors are averaged by day first, because 24 hours from one forecast are not 24 separate pieces of evidence."),
    ],
    table<Named>(
      "Error by year",
      [
        { head: "Year", text: true, cell: ([y]) => (y === "2026" ? "2026, to November" : y) },
        score("Model", "model"),
        score("ERCOT", "ercot"),
        { head: "Gap, points", cell: ([, s]) => signed(s.points.model!.mape - s.points.ercot!.mape, 2) },
        { head: "Days model was closer", cell: ([, s]) => percent(s.days_better_than_ercot ?? 0, 0) },
        { head: "p-value", cell: ([, s]) => significance(s) },
      ],
      rows,
      ([y]) => y === "All",
    ),
  );
}

function byMonth(b: Backtest): HTMLElement {
  const m = b.monthly;
  const top = Math.ceil(Math.max(...m.flatMap((r) => [r.model, r.ercot])));
  return split(
    "By month",
    ["Red is the model, grey is ERCOT. Lower is better. Spring and autumn are hard for both: a few degrees decide whether the air conditioning runs at all."],
    figure(
      chart({
        summary: `Monthly error of the model and ERCOT from ${m[0]?.month} to ${m.at(-1)?.month}.`,
        width: figureWidth(),
        height: 270,
        count: m.length,
        domain: [0, top],
        minor: 0.5,
        major: 2,
        unit: "%",
        labelWidth: 60,
        divisions: m.map((r, i) => ({ at: i, ...(r.month.endsWith("-01") ? { major: true, text: r.month.slice(0, 4) } : {}) })),
        traces: [
          { name: "ERCOT", values: m.map((r) => r.ercot), ink: color.operator, light: true, labelled: true },
          { name: "Model", values: m.map((r) => r.model), ink: color.forecast, labelled: true },
        ],
      }),
      "Mean absolute percentage error by month, ERCOT system load. Backtest.",
    ),
  );
}

function compared(r: Report): HTMLElement {
  const rows = MODELS.filter(([k]) => r.overall.points[k]).map(([key, name]) => ({ key, name, s: r.overall.points[key]! }));
  return split(
    "From simplest to best",
    [
      "Each step has to earn its place over the one before.",
      h("p", { class: "note" }, "The blend is a separate product. It needs ERCOT's forecast, which appears at the deadline itself, so it could not be issued in time. It shows that the two forecasts make different mistakes."),
    ],
    table(
      "All forecasts, whole test period",
      [
        { head: "Forecast", text: true, cell: (x) => x.name },
        { head: "Error", cell: (x) => percent(x.s.mape) },
        { head: "Mean miss, MW", cell: (x) => x.s.mae.toFixed(0) },
        { head: "Bias, MW", cell: (x) => signed(x.s.bias, 0) },
      ],
      rows,
      (x) => x.key === "model",
    ),
  );
}

const HOURS = Array.from({ length: 24 }, (_, i) => ({
  at: i,
  major: i % 6 === 0,
  ...(i % 6 === 0 ? { text: `${String(i).padStart(2, "0")}:00` } : {}),
}));

function byHour(r: Report): HTMLElement {
  const ours = r.hour.model!;
  const theirs = r.hour.ercot!;
  const top = Math.ceil(Math.max(...ours, ...theirs) + 0.2);
  return split(
    "By hour of the day",
    ["ERCOT issues at 14:30 having seen that morning's load. This model has actual load only through the night before, so it starts the next day with staler information."],
    figure(
      chart({
        summary: `Error by hour of day. Model between ${Math.min(...ours)}% and ${Math.max(...ours)}%, ERCOT between ${Math.min(...theirs)}% and ${Math.max(...theirs)}%.`,
        width: Math.min(figureWidth(), 760),
        height: 250,
        count: 24,
        domain: [0, top],
        minor: 0.5,
        major: 1,
        unit: "%",
        labelWidth: 60,
        divisions: HOURS,
        traces: [
          { name: "ERCOT", values: theirs, ink: color.operator, light: true, labelled: true },
          { name: "Model", values: ours, ink: color.forecast, labelled: true },
        ],
      }),
      "Mean absolute percentage error by hour, Central time, 2022 to 2026.",
    ),
  );
}

function intervals(r: Report): HTMLElement {
  const rows: Named[] = [...pairs(r.year), ["All", r.overall]];
  return split(
    "Are the ranges honest?",
    [
      "An 80% range should hold four hours in five. Too few means overconfidence. Too many means the range is too wide to be useful.",
    ],
    table<Named>(
      "Share of hours inside each range",
      [
        { head: "Year", text: true, cell: ([y]) => y },
        { head: "80% range", cell: ([, s]) => percent(s.intervals.coverage80, 1) },
        { head: "95% range", cell: ([, s]) => percent(s.intervals.coverage95, 1) },
        { head: "Below 80%", cell: ([, s]) => percent(s.intervals.below80, 1) },
        { head: "Above 80%", cell: ([, s]) => percent(s.intervals.above80, 1) },
        { head: "80% width, GW", cell: ([, s]) => gw(s.intervals.width80 / 1000) },
      ],
      rows,
      ([y]) => y === "All",
    ),
    h("div", { class: "gap" }),
    figure(
      chart({
        summary: `Coverage of the 80% range by hour of day, from ${Math.min(...r.hour_coverage80)}% to ${Math.max(...r.hour_coverage80)}%.`,
        width: Math.min(figureWidth(), 760),
        height: 190,
        count: 24,
        domain: [60, 100],
        minor: 5,
        major: 20,
        unit: "%",
        labelWidth: 84,
        divisions: HOURS,
        target: { value: 80, text: "Should be 80" },
        traces: [{ name: "Held", values: r.hour_coverage80, ink: color.forecast }],
      }),
      "Share of hours inside the 80% range, by hour of the day.",
    ),
  );
}

function conditions(r: Report): HTMLElement {
  const title: Record<string, string> = {
    winter: "Winter, Dec to Feb",
    spring: "Spring, Mar to May",
    summer: "Summer, Jun to Sep",
    autumn: "Autumn, Oct and Nov",
    "coldest 5%": "Coldest 5% of days",
    "hottest 5%": "Hottest 5% of days",
  };
  return split(
    "By season, and on the worst weather",
    ["The coldest days are when a miss matters most, and when the model has the fewest examples to learn from."],
    table<Named>(
      "Error by condition",
      [
        { head: "Days", text: true, cell: ([k]) => title[k] ?? k },
        score("Model", "model"),
        score("ERCOT", "ercot"),
        { head: "Model bias, MW", cell: ([, s]) => signed(s.points.model!.bias, 0) },
        { head: "ERCOT bias, MW", cell: ([, s]) => signed(s.points.ercot!.bias, 0) },
        { head: "Inside 80%", cell: ([, s]) => percent(s.intervals.coverage80, 0) },
        { head: "p-value", cell: ([, s]) => significance(s) },
      ],
      [...pairs(r.season), ...pairs(r.extreme)],
    ),
  );
}

function zones(b: Backtest): HTMLElement {
  const rows = ZONES.flatMap(([id]) => (b.zones[id] ? [{ id, z: b.zones[id] }] : []));
  return split(
    "By weather zone",
    [
      "ERCOT's zone forecasts are public only in monthly workbooks, from February 2022 to February 2026 with December 2025 missing, so the comparison covers those hours.",
    ],
    table(
      "Error by zone",
      [
        { head: "Zone", text: true, cell: (r) => shortZone(r.id) },
        { head: "Model", cell: (r) => percent(r.z.hours_with_ercot_zone_forecast.points.model!.mape) },
        { head: "ERCOT", cell: (r) => percent(r.z.hours_with_ercot_zone_forecast.points.ercot!.mape) },
        { head: "Model, all hours", cell: (r) => percent(r.z.all_hours.points.model!.mape) },
        { head: "80% range", cell: (r) => percent(r.z.all_hours.intervals.coverage80, 1) },
        { head: "95% range", cell: (r) => percent(r.z.all_hours.intervals.coverage95, 1) },
      ],
      rows,
    ),
  );
}

function ablation(list: Ablation[]): HTMLElement {
  const base = list[0]!;
  return split(
    "What each part is worth",
    ["The same backtest with one thing changed. The difference is how much that thing was doing."],
    table(
      "Error with one change, test period",
      [
        { head: "Change", text: true, cell: (a) => h("span", {}, a.name, h("span", { class: "why" }, a.note)) },
        { head: "Error", cell: (a) => percent(a.mape) },
        { head: "Difference", cell: (a) => (a === base ? "–" : signed(a.mape - base.mape, 2)) },
      ],
      list,
      (a) => a === base,
    ),
  );
}

function worst(b: Backtest): HTMLElement {
  return split(
    "The ten worst days",
    ["Each links to its place on the strip."],
    table(
      "Largest daily errors by the model",
      [
        { head: "Day", text: true, cell: (d) => h("a", { href: `${import.meta.env.BASE_URL}?at=${d.day}` }, longDate(d.day)) },
        { head: "Model", cell: (d) => percent(d.model) },
        { head: "ERCOT", cell: (d) => percent(d.ercot) },
      ],
      b.worst,
    ),
  );
}

function native(b: Backtest): HTMLElement {
  const n = b.against_native_load;
  const rows = [...Object.entries(n.year), ["All", n.overall] as const];
  return split(
    "Scored on the other load series",
    [
      "ERCOT publishes two versions of history. Its forecast aims at operational load, so that is what the tables above use. Against settled native load ERCOT looks worse from 2023 to 2025, because the two series drift up to 900 MW apart. Quoting this table as the headline would flatter the model.",
    ],
    table(
      "Error against settled native load",
      [
        { head: "Year", text: true, cell: ([y]) => y },
        { head: "Model", cell: ([, s]) => percent(s.model!.mape) },
        { head: "ERCOT", cell: ([, s]) => percent(s.ercot!.mape) },
        { head: "Model bias, MW", cell: ([, s]) => signed(s.model!.bias, 0) },
        { head: "ERCOT bias, MW", cell: ([, s]) => signed(s.ercot!.bias, 0) },
      ],
      rows,
      ([y]) => y === "All",
    ),
  );
}
