import "./common";
import { chart, figure, figureWidth, split } from "../chart";
import { load, type UriCase } from "../data";
import { find, gw, h, start } from "../dom";
import { color } from "../paper";
import { central, dayLabel, HOUR } from "../time";

void start(async () => {
  const u = await load<UriCase>("uri");
  const t0 = Date.parse(u.start);
  const n = u.actual.length;
  const index = (iso: string) => Math.round((Date.parse(iso) - t0) / HOUR);
  const at = (values: (number | null)[], i: number) => values[i] ?? NaN;

  // ERCOT ordered the first outages at 01:20 on the 15th and restored the last at about 23:55 on the 18th.
  const first = index("2021-02-15T08:00:00Z");
  const last = index("2021-02-19T06:00:00Z");
  let gap = 0;
  let worst = first;
  for (let i = first; i <= last; i++) {
    const missing = at(u.ercot, i) - at(u.actual, i);
    if (missing > gap) [gap, worst] = [missing, i];
  }
  const shortfall = Array.from({ length: last - first + 1 }, (_, k) => at(u.ercot, first + k) - at(u.actual, first + k));
  const unserved = shortfall.filter((v) => v > 0).reduce((a, b) => a + b, 0);
  const peak = Math.max(...u.ercot.map((v) => v ?? 0));

  const days = Array.from({ length: n }, (_, i) => i).filter((i) => central(t0 + (i - 1) * HOUR).hour % 6 === 0);
  const divisions = days.map((i) => {
    const midnight = central(t0 + (i - 1) * HOUR).hour === 0;
    return { at: i, major: midnight, ...(midnight ? { text: dayLabel(t0 + i * HOUR) } : {}) };
  });
  const page = document.documentElement.clientWidth;
  const wide = Math.max(page - (page > 560 ? 48 : 32), 900);

  const top = h(
    "section",
    {},
    figure(
      chart({
        summary: `Observed load falls far below both forecasts from 15 to 18 February 2021. The largest gap to ERCOT's forecast is ${gw(gap)} GW.`,
        width: wide,
        height: 420,
        count: n,
        domain: [35, 85],
        minor: 1,
        major: 10,
        unit: " GW",
        labelWidth: 84,
        divisions,
        bands: [
          { low: u.p2_5, high: u.p97_5, hatched: false },
          { low: u.p10, high: u.p90, hatched: true },
        ],
        traces: [
          { name: "ERCOT", values: u.ercot, ink: color.operator, light: true, labelled: true },
          { name: "Forecast", values: u.p50, ink: color.forecast, labelled: true },
          { name: "Observed", values: u.actual, ink: color.observed, labelled: true },
        ],
      }),
      "ERCOT system load, GW, Central time. Forecasts are day-ahead: the red one is simulated by this model, the grey one is what ERCOT published. Outages ran from 01:20 on 15 February until late on the 18th.",
    ),
  );

  find("#uri").append(
    top,
    split(
      "The gap is not forecast error",
      [
        `ERCOT forecast a record ${gw(peak)} GW. At the widest, the grid carried ${gw(gap)} GW less than that, in the hour ending ${String(central(t0 + worst * HOUR).hour).padStart(2, "0")}:00 on ${dayLabel(t0 + worst * HOUR)}.`,
      ],
      h(
        "div",
        { class: "prose" },
        h("p", {}, `Generators froze, gas supply failed, and at 01:20 on 15 February ERCOT began ordering cuts to keep the rest of the system from collapsing. From then until late on the 18th the meter shows supply, not demand. Added up, recorded load fell ${(unserved / 1000).toFixed(1)} TWh short of ERCOT's forecast. That is a rough size for the energy people wanted and did not get, not a measurement: nobody knows what demand would have been.`),
        h("p", {}, "A model scored on those hours would be punished for being right. One trained on them would learn that extreme cold lowers demand, and would carry that into the next freeze."),
      ),
    ),
    split(
      "What this project does about it",
      ["The masked days are 14 to 20 February 2021: the outages, the conservation appeals before them and the recovery after."],
      h(
        "div",
        { class: "prose" },
        h("p", {}, "Those seven days are removed from training, from the recent-error features, from interval calibration and from every score on this site except this page. That is a choice, it helps nobody's headline number (the test period starts in 2022), and it was made before any test score was seen."),
        h("p", {}, "It does not make the model good at the next Uri. The model has seen very few days this cold, and on the coldest days of the test period its errors are its largest. An operator planning for a freeze should treat the 95% range here as too narrow."),
      ),
    ),
    split(
      "How cold it was",
      ["Temperature is the day-ahead forecast averaged over the zones, weighted by load."],
      figure(
        chart({
          summary: "Day-ahead forecast temperature for Texas, 10 to 22 February 2021.",
          width: figureWidth(),
          height: 210,
          count: n,
          domain: [0, 80],
          minor: 5,
          major: 20,
          unit: " °F",
          labelWidth: 0,
          divisions: divisions.map((d) => ({ at: d.at, major: d.major, ...(d.text && figureWidth() > 900 ? { text: d.text } : d.text ? { text: d.text.split(" ")[1] ?? "" } : {}) })),
          traces: [{ name: "Temperature", values: u.temperature, ink: color.observed }],
        }),
        "Load-weighted day-ahead temperature from GFS MOS, degrees Fahrenheit.",
      ),
    ),
  );
});
