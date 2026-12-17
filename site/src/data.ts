/** Shapes of the files the Python side writes to public/data, and how to load them. */

/** Where a stretch of the record came from. Every chart says which one it is showing. */
export type Kind = "backtest" | "reconstructed" | "live";

export interface StripIndex {
  months: { month: string; start: string; hours: number; kind: Kind }[];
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

/** One day's 4CP outlook, as the feed writes it. Outside June to September, `season` is false. */
export interface FourcpBrief {
  season: boolean;
  probability?: number | null;
  hourEnding?: number;
  forecastPeak?: number;
  monthMax?: { mw: number; day: string } | null;
  daysLeft?: number;
  late?: boolean;
  nextSeason?: string;
  reason: string;
}

export interface Alerts {
  days_per_summer: number;
  caught_per_summer: number;
  caught: number;
  of: number;
  by_year: Record<string, { days: number; caught: number }>;
}

export interface FourcpScores {
  summers: number[];
  days: number;
  peaks: number;
  brier: { model: number; climatology: number; skill: number; model_rule: number; ercot_rule: number };
  reliability: { from: number; to: number; days: number; mean_probability: number; observed: number; peaks: number }[];
  thresholds: Record<string, Alerts>;
  rules: { model: Alerts; ercot: Alerts };
  peak_hour: Record<"model" | "ercot" | "actual_hourly_peak", { exact: number; within_one: number }>;
  mean_probability_on_4cp_days: number;
}

export interface Fourcp {
  day: string;
  season: boolean;
  seasonYear: number;
  nextSeason: string | null;
  today: FourcpBrief;
  days: { day: string; probability: number; hourEnding: number; late: boolean }[];
  official: { month: string; day: string; intervalEnd: string; hourEnding: number }[];
  backtest: {
    settings: string;
    validation: FourcpScores;
    test: FourcpScores;
    test_days: [string, number, number][];
    hourly_stand_in: { months: number; same_day: number; same_day_and_hour: number };
  } | null;
}

export async function load<T>(name: string): Promise<T> {
  const response = await fetch(`${import.meta.env.BASE_URL}data/${name}.json`);
  if (!response.ok) throw new Error(`${name}.json: HTTP ${response.status}`);
  return (await response.json()) as T;
}
