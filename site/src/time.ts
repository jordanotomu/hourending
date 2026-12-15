/** Central-time formatting. An hour is identified everywhere by the UTC instant it ends. */

export const HOUR = 3_600_000;
const ZONE = "America/Chicago";

const parts = new Intl.DateTimeFormat("en-US", {
  timeZone: ZONE,
  hourCycle: "h23",
  year: "numeric",
  month: "numeric",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
  weekday: "short",
});

export interface Central {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
  weekday: string;
}

export function central(instant: number): Central {
  const out: Record<string, string> = {};
  for (const { type, value } of parts.formatToParts(instant)) out[type] = value;
  return {
    year: Number(out.year),
    month: Number(out.month),
    day: Number(out.day),
    hour: Number(out.hour),
    minute: Number(out.minute),
    weekday: out.weekday ?? "",
  };
}

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
] as const;

/** "Wed 16 Dec" for the day an hour belongs to. */
export function dayLabel(hourEnding: number, withYear = false): string {
  const c = central(hourEnding - HOUR);
  const text = `${c.weekday} ${c.day} ${(MONTHS[c.month - 1] ?? "").slice(0, 3)}`;
  return withYear ? `${text} ${c.year}` : text;
}

/** "16 December 2026" from "2026-12-16". */
export function longDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return `${d} ${MONTHS[(m ?? 1) - 1]} ${y}`;
}

export function weekday(iso: string): string {
  return new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-US", { weekday: "long", timeZone: "UTC" });
}

/** "14:00 to 15:00": the span an hour-ending covers, in Central time. */
export function hourSpan(hourEnding: number): string {
  const end = central(hourEnding).hour;
  const start = central(hourEnding - HOUR).hour;
  const two = (h: number) => `${String(h).padStart(2, "0")}:00`;
  return `${two(start)} to ${end === 0 ? "24:00" : two(end)}`;
}

/** "12:31 on 15 December". */
export function clockAndDate(iso: string): string {
  const c = central(Date.parse(iso));
  return `${String(c.hour).padStart(2, "0")}:${String(c.minute).padStart(2, "0")} on ${c.day} ${MONTHS[c.month - 1]}`;
}

/** First hour-ending instant of a Central day. */
export function dayStart(iso: string): number {
  for (const offset of [5, 6]) {
    const midnight = Date.parse(`${iso}T0${offset}:00:00Z`);
    if (central(midnight).hour === 0) return midnight + HOUR;
  }
  throw new Error(`no midnight found for ${iso}`);
}
