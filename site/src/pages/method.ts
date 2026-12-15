import "./common";
import { find } from "../dom";
import { color, el, label, lines, printed } from "../paper";

/** What exists at 14:30: each input against the moment it became public. */
function known(): SVGSVGElement {
  const width = 760;
  const rows: { name: string; from: number; to: number; text: string; open?: boolean }[] = [
    { name: "Load by zone", from: 0, to: 24, text: "complete through the day before" },
    { name: "Today's load", from: 24, to: 38.5, text: "seen by ERCOT, not used here", open: true },
    { name: "Weather bulletins", from: 36, to: 78, text: "issued 12Z, covers all of tomorrow" },
    { name: "Our forecast", from: 48, to: 72, text: "24 hours, eight zones" },
  ];
  const left = 136;
  const top = 34;
  const row = 40;
  const height = top + rows.length * row + 26;
  const x = (hour: number) => left + (hour / 78) * (width - left);
  const foot = top + rows.length * row;
  const due = x(38.5);
  const out = el("svg", {
    viewBox: `0 0 ${width} ${height}`,
    width,
    height,
    role: "img",
    "aria-label":
      "Timeline of what is known at 14:30 Central. Load is known through yesterday. Today's load is partly visible but not used. Weather bulletins from the morning cover tomorrow. The forecast covers the 24 hours of tomorrow.",
  });
  const every = (step: number) => Array.from({ length: Math.floor(78 / step) + 1 }, (_, i) => x(i * step));
  out.append(
    el("rect", { x: left, y: top, width: due - left, height: foot - top, fill: color.paper }),
    el("rect", { x: due, y: top, width: width - due, height: foot - top, fill: color.paperBlank }),
    lines(every(3).filter((p) => p < due), true, top, foot, color.gridMinor),
    lines([0, 24, 48, 72].map(x), true, top, foot, color.gridMajor),
    lines(rows.map((_, i) => top + i * row).concat(foot), false, left, width, color.gridMajor),
  );
  for (const [i, day] of ["Yesterday", "Today", "Tomorrow"].entries()) out.append(printed(day, x(i * 24) + 5, top - 8, { class: "printed strong" }));
  rows.forEach((r, i) => {
    const mid = top + i * row + row / 2;
    const ink = r.name === "Our forecast" ? color.forecast : color.observed;
    out.append(
      el("text", { x: 0, y: mid + 4, fill: color.observed, class: "ink" }, r.name),
      el("rect", {
        x: x(r.from), y: mid - 2, width: x(Math.min(r.to, 78)) - x(r.from), height: 10,
        fill: r.open ? "none" : ink, stroke: ink, "stroke-width": 1, ...(r.open ? { "stroke-dasharray": "3 3" } : {}),
      }),
      label(r.text, x(r.from) + 5, mid - 7, ink, { "font-weight": 450 }),
    );
  });
  out.append(
    el("line", { x1: due, x2: due, y1: top - 4, y2: foot + 6, stroke: color.observed, "stroke-width": 1.5 }),
    label("Deadline, 14:30", due, foot + 20, color.observed, { "text-anchor": "middle" }),
  );
  return out;
}

find("#known").append(known());
