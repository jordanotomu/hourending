import "./common";
import { chart, figure, figureWidth, split } from "../chart";
import { type Alerts, type Fourcp, type FourcpBrief, type FourcpScores, load } from "../data";
import { find, gw, h, percent, start, table } from "../dom";
import { color } from "../paper";
import { longDate, weekday } from "../time";

const MONTHS = ["June", "July", "August", "September"];
const pct = (p: number) => `${Math.round(p * 100)}%`;
const hourSpan = (he: number) => `${String(he - 1).padStart(2, "0")}:00 to ${String(he).padStart(2, "0")}:00`;

void start(async () => {
  const data = await load<Fourcp>("4cp");
  find("#status").append(...status(data));
  const out = find("#fourcp");
  if (data.season && data.today.probability != null) out.append(readout(data.today));
  if (data.days.length) out.append(thisSeason(data));
  if (data.backtest) out.append(...backtest(data.backtest));
});

function status(d: Fourcp): (string | Node)[] {
  const t = d.today;
  if (!d.season) {
    const next = d.nextSeason ?? "";
    const eve = new Date(Date.parse(`${next}T12:00:00Z`) - 86_400_000).toISOString().slice(0, 10);
    return [
      `The 4CP season is off. ERCOT takes its four coincident peaks from June to September, so the next chance will be issued by 14:30 on ${longDate(eve)}, for ${longDate(next)}. `,
      "Until then, this is how the chance did on the summers of 2022 to 2026, scored once after its settings were fixed on earlier summers.",
    ];
  }
  if (t.probability == null) return [`No 4CP chance was issued for ${longDate(d.day)}. ${t.reason}`];
  const month = MONTHS[Number(d.day.slice(5, 7)) - 6] ?? "";
  return [
    `Chance that ${weekday(d.day)} ${longDate(d.day)} holds ${month}'s coincident peak: `,
    h("b", { class: "forecast" }, pct(t.probability)),
    `. ${t.reason}`,
    ...(t.late ? [" ", h("span", { class: "late" }, "Issued late, after the 14:30 deadline.")] : []),
  ];
}

function readout(t: FourcpBrief): HTMLElement {
  const item = (term: string, value: string, kind = "") =>
    h("div", kind ? { class: kind } : {}, h("dt", {}, term), h("dd", {}, value));
  return h(
    "dl",
    { class: "readout", "aria-label": "Tomorrow's 4CP outlook" },
    item("Chance", pct(t.probability ?? 0), "forecast"),
    item("Likely hour", t.hourEnding ? hourSpan(t.hourEnding) : "–"),
    item("Forecast peak, GW", t.forecastPeak ? gw(t.forecastPeak / 1000) : "–", "forecast"),
    item("Month so far, GW", t.monthMax ? gw(t.monthMax.mw / 1000) : "–", "observed"),
    item("Days left after it", String(t.daysLeft ?? "–")),
  );
}

/** Index of a day within its season, June 1 = 0, for a chart of the 122 days. */
function seasonIndex(iso: string): number {
  const y = Number(iso.slice(0, 4));
  return Math.round((Date.parse(`${iso}T12:00:00Z`) - Date.parse(`${y}-06-01T12:00:00Z`)) / 86_400_000);
}

const DIVISIONS = (() => {
  const out: { at: number; major?: boolean; text?: string }[] = [];
  const starts = [0, 30, 61, 92];
  for (let i = 0; i < 122; i++) {
    const m = starts.indexOf(i);
    out.push(m >= 0 ? { at: i, major: true, text: MONTHS[m]!.slice(0, 3) } : { at: i });
  }
  return out.filter((d) => d.major || d.at % 7 === 0);
})();

function summer(year: number, values: (number | null)[], peaks: number[], recorded = 122): SVGSVGElement {
  const given = peaks.map((i) => values[i]).filter((v): v is number => v != null);
  const high = Math.max(...values.filter((v): v is number => v != null), 0);
  return chart({
    summary: `Summer ${year}: daily chance from 0% to ${Math.round(high)}%. ${
      given.length ? `On ERCOT's 4CP days it was ${given.map((v) => `${Math.round(v)}%`).join(", ")}.` : "ERCOT has not yet published its 4CP days."
    }`,
    title: String(year),
    width: figureWidth(),
    height: 150,
    count: 122,
    domain: [0, Math.max(60, Math.ceil(high / 20) * 20)],
    minor: 10,
    major: 20,
    unit: "%",
    divisions: DIVISIONS,
    blankFrom: recorded,
    marks: peaks.map((at) => ({ at })),
    traces: [{ name: "Chance", values, ink: color.forecast }],
  });
}

function thisSeason(d: Fourcp): HTMLElement {
  const values: (number | null)[] = Array.from({ length: 122 }, () => null);
  for (const day of d.days) values[seasonIndex(day.day)] = day.probability * 100;
  const peaks = d.official.map((o) => seasonIndex(o.day));
  const recorded = Math.max(...d.days.map((x) => seasonIndex(x.day))) + 1;
  return split(
    `This season, ${d.seasonYear}`,
    [
      "Each day's chance as issued the afternoon before. ERCOT names the official peaks after the season, in late November; they are marked along the top once it has.",
    ],
    figure(summer(d.seasonYear, values, peaks, recorded), "Chance that each day holds its month's coincident peak, issued by 14:30 the day before."),
  );
}

type Rule = { name: string; a: Alerts; strong?: boolean };

function backtest(b: NonNullable<Fourcp["backtest"]>): HTMLElement[] {
  const t = b.test;
  const every = t.thresholds["0.1"]!;
  const ercot = t.rules.ercot;
  const byYear = new Map<number, { values: (number | null)[]; peaks: number[] }>();
  for (const [day, p, hit] of b.test_days) {
    const y = Number(day.slice(0, 4));
    if (!byYear.has(y)) byYear.set(y, { values: Array.from({ length: 122 }, () => null), peaks: [] });
    const entry = byYear.get(y)!;
    entry.values[seasonIndex(day)] = p * 100;
    if (hit) entry.peaks.push(seasonIndex(day));
  }
  const sheet = h("div", { class: "channels" }, ...[...byYear].map(([y, e]) => summer(y, e.values, e.peaks)));

  const rules: Rule[] = [
    ...Object.entries(t.thresholds).map(([k, a]) => ({ name: `Chance of ${pct(Number(k))} or more`, a, strong: k === "0.1" })),
    { name: "ERCOT's forecast tops the month so far", a: ercot },
    { name: "This model's forecast tops the month so far", a: t.rules.model },
  ];
  const alerts = table<Rule>(
    "Alerts per summer, 2022 to 2026",
    [
      { head: "Alert when", text: true, cell: (r) => r.name },
      { head: "Days alerted", cell: (r) => r.a.days_per_summer.toFixed(1) },
      { head: "Peaks caught, of 4", cell: (r) => r.a.caught_per_summer.toFixed(1) },
      { head: "All five summers", cell: (r) => `${r.a.caught} of ${r.a.of}` },
    ],
    rules,
    (r) => r.strong === true,
  );

  const v = b.validation;
  type Row = [string, (s: FourcpScores) => string];
  const brier = table<Row>(
    "Brier score, lower is better",
    [
      { head: "Forecast", text: true, cell: ([n]) => n },
      { head: "2016 to 2021", cell: ([, f]) => f(v) },
      { head: "2022 to 2026", cell: ([, f]) => f(t) },
    ],
    [
      ["This chance", (s) => s.brier.model.toFixed(4)],
      ["Climatology, 1 in days of the month", (s) => s.brier.climatology.toFixed(4)],
      ["Skill against climatology", (s) => percent(100 * s.brier.skill, 1)],
      ["ERCOT's forecast tops the month, as 0 or 1", (s) => s.brier.ercot_rule.toFixed(4)],
    ],
    ([n]) => n === "This chance",
  );
  const reliability = table(
    "Days by the chance given, 2022 to 2026",
    [
      { head: "Chance given", text: true, cell: (r: FourcpScores["reliability"][number]) => `${pct(r.from)} to ${pct(r.to)}` },
      { head: "Days", cell: (r) => String(r.days) },
      { head: "Average chance", cell: (r) => percent(100 * r.mean_probability, 1) },
      { head: "Were the 4CP", cell: (r) => `${r.peaks} (${percent(100 * r.observed, 1)})` },
    ],
    t.reliability,
  );
  type Hour = [keyof FourcpScores["peak_hour"], string];
  const hours = table<Hour>(
    "Peak hour on the 4CP days, 2022 to 2026",
    [
      { head: "Hour from", text: true, cell: ([, n]) => n },
      { head: "Right hour", cell: ([k]) => percent(100 * t.peak_hour[k].exact, 0) },
      { head: "Within an hour", cell: ([k]) => percent(100 * t.peak_hour[k].within_one, 0) },
    ],
    [
      ["model", "This model's forecast"],
      ["ercot", "ERCOT's forecast"],
      ["actual_hourly_peak", "Hourly load, after the fact"],
    ],
  );
  const high = t.reliability.filter((r) => r.from >= 0.2);
  const highDays = high.reduce((n, r) => n + r.days, 0);
  const highPeaks = high.reduce((n, r) => n + r.peaks, 0);
  const highMean = high.reduce((n, r) => n + r.days * r.mean_probability, 0) / Math.max(highDays, 1);
  const s = b.hourly_stand_in;

  return [
    split(
      "Backtest, summers 2022 to 2026",
      [
        `Alerting on every day given ${pct(0.1)} or more would have meant ${every.days_per_summer.toFixed(0)} days a summer and caught ${every.caught} of the ${every.of} coincident peaks. Alerting whenever ERCOT's own forecast topped the month so far caught ${ercot.caught}, but on ${ercot.days_per_summer.toFixed(0)} days a summer.`,
        h("p", { class: "note" }, "Red is the chance given the afternoon before. Dark ticks along the top are ERCOT's official 4CP days."),
      ],
      h(
        "figure",
        {},
        sheet,
        h("figcaption", {}, "Chance that each day holds its month's coincident peak, June to September. Settings were fixed on 2016 to 2021 and these summers were scored once."),
      ),
      h("div", { class: "gap" }),
      alerts,
    ),
    split(
      "Is the chance honest?",
      [
        "A chance of 20% should come true about one time in five. The Brier score is the mean squared gap between chance and outcome.",
        h(
          "p",
          { class: "note" },
          `On the test summers the chance beats climatology by ${percent(100 * t.brier.skill, 1)}, against ${percent(100 * v.brier.skill, 1)} on the summers its settings were chosen on. ` +
            `The ${highDays} days given 20% or more averaged ${pct(highMean)}, and ${highPeaks} of them were the 4CP (${pct(highPeaks / Math.max(highDays, 1))}).`,
        ),
      ],
      brier,
      h("div", { class: "gap" }),
      reliability,
    ),
    split(
      "Which hour, and which load",
      [
        `ERCOT names a 15-minute interval from settlement data. This works in hours of operational load. Over the ${s.months} months from 2015 to 2026, the day of the highest hour was ERCOT's 4CP day ${s.same_day} times, and the hour matched too ${s.same_day_and_hour} times.`,
        h("p", { class: "note" }, "The forecast's peak hour is often an hour off. It is still within an hour almost every time."),
      ],
      hours,
    ),
    h(
      "section",
      { class: "split" },
      h("div", { class: "aside" }, h("h2", {}, "Use the numbers")),
      h(
        "div",
        { class: "prose" },
        h(
          "p",
          {},
          "Each day's chance is in ",
          h("a", { href: `${import.meta.env.BASE_URL}data/latest.json` }, "latest.json"),
          " and the season so far in ",
          h("a", { href: `${import.meta.env.BASE_URL}data/4cp.json` }, "4cp.json"),
          ". The fields are described in ",
          h("a", { href: "https://github.com/jordanotomu/hourending/blob/main/docs/FEED.md" }, "the feed's documentation"),
          ", and the method in ",
          h("a", { href: "https://github.com/jordanotomu/hourending/blob/main/docs/FOURCP.md" }, "the 4CP write-up"),
          ".",
        ),
      ),
    ),
  ];
}
