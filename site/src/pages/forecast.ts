import "./common";
import { chart, split } from "../chart";
import { load, type StripIndex, type Tomorrow } from "../data";
import { find, gw, h, start, table } from "../dom";
import { shortZone, ZONES } from "../names";
import { color, niceRange } from "../paper";
import { Strip } from "../strip";
import { central, clockAndDate, HOUR, hourSpan, longDate, weekday } from "../time";

const SOURCE: Record<string, string> = {
  ercot_np6_345: "ERCOT's daily zone actuals",
  eia930: "EIA-930, because ERCOT's site did not answer",
  history: "the stored history",
};

void start(async () => {
  const [index, tomorrow] = await Promise.all([
    load<StripIndex>("strip/index"),
    load<Tomorrow>("tomorrow"),
  ]);
  const day = `${weekday(tomorrow.day)} ${longDate(tomorrow.day)}`;
  find("#title").textContent = `Texas electricity demand, hour by hour, into ${day}`;
  const status = find("#status");
  status.append(
    `ERCOT system load in GW, Central time. Forecast issued at ${clockAndDate(tomorrow.issuedAt)}. `,
  );
  if (tomorrow.late) status.append(h("span", { class: "late" }, "Late: this was after the 14:30 deadline."));

  const strip = new Strip(index);
  find("#strip").append(strip.element);
  const asked = new URLSearchParams(location.search).get("at");
  await strip.open(asked && /^\d{4}-\d\d-\d\d$/.test(asked) ? asked : null);

  summarise(tomorrow, day);
  zones(tomorrow);
});

function summarise(t: Tomorrow, day: string): void {
  const s = t.series.ERCOT;
  if (!s) throw new Error("no system forecast");
  const peak = s.p50.indexOf(Math.max(...s.p50));
  const low = s.p50.indexOf(Math.min(...s.p50));
  const at = (i: number) => Date.parse(t.hours[i] ?? "");
  const k = (mw: number | undefined) => gw((mw ?? 0) / 1000);

  const runs = Object.entries(t.weatherRuns)
    .map(([model, run]) => `${model === "GFS" ? "GFS MOS" : "National Blend"} ${new Date(run).getUTCHours()}Z`)
    .join(" and ");
  const aside = [
    `Demand should peak at ${k(s.p50[peak])} GW between ${hourSpan(at(peak))}, most likely somewhere from ${k(s.p10[peak])} to ${k(s.p90[peak])} GW. The low is ${k(s.p50[low])} GW between ${hourSpan(at(low))}.`,
    h(
      "p",
      { class: "note" },
      `Made from load through ${longDate(t.loadThrough)} (${SOURCE[t.loadSource] ?? t.loadSource}) and weather from the ${runs} runs. Four times in five the hour should land inside the 80% range, and 19 times in 20 inside the 95% range.`,
    ),
  ];
  const rows = t.hours.map((iso, i) => ({ iso, i }));
  const columns = [
    { head: "Hour, Central", text: true, cell: (r: { iso: string; i: number }) => hourSpan(Date.parse(r.iso)) },
    { head: "Forecast", cell: (r: { i: number }) => k(s.p50[r.i]) },
    { head: "80% range", cell: (r: { i: number }) => `${k(s.p10[r.i])} to ${k(s.p90[r.i])}` },
    { head: "95% range", cell: (r: { i: number }) => `${k(s.p2_5[r.i])} to ${k(s.p97_5[r.i])}` },
    ...(t.ercot ? [{ head: "ERCOT when issued", cell: (r: { i: number }) => k(t.ercot?.mw[r.i]) }] : []),
  ];
  const half = Math.ceil(rows.length / 2);
  find("#summary").replaceWith(
    split(
      day,
      aside,
      h(
        "div",
        { class: "pair" },
        table("Forecast in GW, first half of the day", columns, rows.slice(0, half), (r) => r.i === low),
        table("Second half", columns, rows.slice(half), (r) => r.i === peak),
      ),
    ),
  );
}

/** Eight channels on one sheet, each on its own scale, two observed days running into tomorrow. */
function zones(t: Tomorrow): void {
  const start = Date.parse(t.recentStart);
  const issue = (Date.parse(t.issuedAt) - start) / HOUR + 1;
  const total = (Date.parse(t.hours.at(-1) ?? "") - start) / HOUR + 1;
  const first = total - t.hours.length;
  const pad = (values: number[]) => [...Array<null>(first).fill(null), ...values.map((v) => v / 1000)];
  const hour = (i: number) => central(start + (i - 1) * HOUR).hour;
  const page = document.documentElement.clientWidth;
  const across = page > 1180 ? 4 : page > 720 ? 2 : 1;
  const width = Math.floor((page - (page > 560 ? 48 : 32) - (across - 1) * 16) / across);

  const sheet = h("div", { class: "channels" });
  sheet.style.gridTemplateColumns = `repeat(${across}, ${width}px)`;
  for (const [id] of ZONES) {
    const s = t.series[id];
    if (!s) continue;
    const seen = (t.recent[id] ?? []).map((v) => (v === null ? null : v / 1000));
    const all = [...seen.filter((v) => v !== null), ...s.p2_5.map((v) => v / 1000), ...s.p97_5.map((v) => v / 1000)];
    const spanOf = Math.max(...all) - Math.min(...all);
    const major = spanOf > 8 ? 5 : spanOf > 3 ? 2 : spanOf > 1.2 ? 1 : 0.5;
    const top = Math.max(...s.p50) / 1000;
    const when = s.p50.indexOf(Math.max(...s.p50));
    sheet.append(
      h(
        "div",
        {},
        h("h3", {}, shortZone(id)),
        h("p", { class: "note" }, `Peak ${top.toFixed(top < 3 ? 2 : 1)} GW, ${hourSpan(Date.parse(t.hours[when] ?? ""))}`),
        chart({
          summary: `${shortZone(id)}: forecast for ${longDate(t.day)} peaks at ${top.toFixed(2)} GW.`,
          width,
          height: 190,
          count: total,
          domain: niceRange(all, major, major * 2),
          minor: major / 5,
          major,
          unit: " GW",
          blankFrom: issue,
          divisions: Array.from({ length: total }, (_, i) => i)
            .filter((i) => hour(i) % 6 === 0)
            .map((i) => ({
              at: i,
              major: hour(i) === 0,
              text: hour(i) === 0 ? central(start + i * HOUR).weekday : "",
            })),
          bands: [
            { low: pad(s.p2_5), high: pad(s.p97_5), hatched: false },
            { low: pad(s.p10), high: pad(s.p90), hatched: true },
          ],
          traces: [
            { name: "Forecast", values: pad(s.p50), ink: color.forecast },
            { name: "Observed", values: seen, ink: color.observed },
          ],
        }),
      ),
    );
  }
  find("#zones").append(
    h("h2", {}, "The eight weather zones"),
    h("p", { class: "intro" }, `Observed load in blue-black, forecast for ${longDate(t.day)} in red. Each zone has its own scale.`),
    sheet,
  );
}
