/** Shapes of the files the Python side writes to public/data, and how to load them. */

/** Where a stretch of the record came from. Every chart says which one it is showing. */
export type Kind = "backtest" | "reconstructed" | "live";

export interface StripIndex {
  months: { month: string; start: string; hours: number; kind: Kind }[];
  /** UTC hour-ending of the first hour that had no actual when the site was built. */
  observedThrough: string;
  issue: { at: string; day: string; late: boolean } | null;
}

/** Hundredths of a GW, hour by hour from `start`. Missing values are null. */
export interface StripMonth {
  start: string;
  actual: (number | null)[];
  p50: (number | null)[];
  p10: (number | null)[];
  p90: (number | null)[];
  p2_5: (number | null)[];
  p97_5: (number | null)[];
  ercot: (number | null)[];
}

export interface SeriesForecast {
  p2_5: number[];
  p10: number[];
  p50: number[];
  p90: number[];
  p97_5: number[];
}

export interface Tomorrow {
  day: string;
  issuedAt: string;
  deadline: string;
  late: boolean;
  loadThrough: string;
  loadSource: string;
  weatherRuns: Record<string, string>;
  hours: string[];
  series: Record<string, SeriesForecast>;
  ercot: { published: string; mw: number[] } | null;
  /** Observed MW for the days just before, by series, starting at `recentStart`. */
  recentStart: string;
  recent: Record<string, (number | null)[]>;
}

export interface Scores {
  mape: number;
  mae: number;
  bias: number;
}

export interface RecordDay {
  day: string;
  late: boolean;
  model: Scores;
  ercot: Scores | null;
  weekAgo: number | null;
  inside80: number;
  inside95: number;
  hours: number;
}

export interface LiveRecord {
  began: string | null;
  days: RecordDay[];
  issuedNotScored: string[];
}

export interface Intervals {
  coverage80: number;
  coverage95: number;
  below80: number;
  above80: number;
  width80: number;
  width95: number;
  pinball: number;
}

export interface Summary {
  hours: number;
  points: Record<string, Scores>;
  intervals: Intervals;
  against_ercot?: { difference: number; statistic: number; p_value: number; days: number };
  days_better_than_ercot?: number;
}

export interface Report {
  first: string;
  stop: string;
  overall: Summary;
  year: Record<string, Summary>;
  season: Record<string, Summary>;
  extreme: Record<string, Summary>;
  hour: Record<string, number[]>;
  hour_coverage80: number[];
}

export interface Backtest {
  validation: Report;
  test: Report;
  zones: Record<string, { all_hours: Summary; hours_with_ercot_zone_forecast: Summary }>;
  against_native_load: { overall: Record<string, Scores>; year: Record<string, Record<string, Scores>> };
  monthly: { month: string; model: number; ercot: number }[];
  worst: { day: string; model: number; ercot: number }[];
}

export interface Ablation {
  name: string;
  note: string;
  mape: number;
}

export interface UriCase {
  start: string;
  actual: (number | null)[];
  p50: (number | null)[];
  p10: (number | null)[];
  p90: (number | null)[];
  p2_5: (number | null)[];
  p97_5: (number | null)[];
  ercot: (number | null)[];
  temperature: (number | null)[];
}

export async function load<T>(name: string): Promise<T> {
  const response = await fetch(`${import.meta.env.BASE_URL}data/${name}.json`);
  if (!response.ok) throw new Error(`${name}.json: HTTP ${response.status}`);
  return (await response.json()) as T;
}
