# Design

Utilities used to log load on strip-chart recorders: a pen on a roll of pre-printed green paper, one hour at a time. The site borrows three things from that. The grid is printed and is the real axis. The traces are ink. And there is one continuous strip, which you scroll back through.

Only the charts look like paper. Tables, controls and text are plain, on white.

## Tokens

All colours and sizes live in [`site/src/tokens.json`](../site/src/tokens.json). The drawing code imports it directly and the build turns it into CSS variables. Nothing else defines a colour.

| Token | Value | Use |
|---|---|---|
| `paper` | `#EEF5EC` | Chart ground, up to the moment of issue |
| `paperBlank` | `#F8FBF7` | Chart ground after it: nothing has been recorded there |
| `gridMinor`, `gridMajor` | `#CFE3D0`, `#93BF9C` | 1 GW and 1 hour; 10 GW and midnight |
| `print` | `#2E6B3E` | Text printed on the paper: dates, hours, scale (5.8:1 on paper) |
| `observed` | `#14213D` | What happened. Blue-black, heaviest line |
| `forecast` | `#C8102E` | Our forecast, always and only |
| `operator` | `#5A6068` | ERCOT's forecast, lighter line |
| `bandWide`, `bandHatch` | `#EBD9D3`, `#D98C92` | 95% range as flat tint, 80% range as hatching |
| `text`, `muted`, `rule` | `#17201B`, `#56625B`, `#CED6D0` | Page text and table rules |

Type is Public Sans, one family, sizes 13, 14, 15, 16, 20 and 27. Libre Franklin was the first choice, but its web build has no tabular figures. Public Sans is drawn from it and has them, which tables and a live readout need.

Spacing steps: 4, 8, 12, 16, 24, 32, 48, 72. Text lines stop at 640 px.

## Components

**Strip** (`src/strip.ts`). The whole record on one horizontal scroller, so touch, trackpad and keyboard work as usual. Weeks are separate SVGs, drawn when near the viewport and removed after. The vertical scale fits what is on screen, in steps of 5 GW, and the grid is reprinted with it. The error channel below shares the same hours. After the forecast was issued the paper is blank stock: major rules only.

**Chart** (`src/chart.ts`). Fixed figures on the same paper.

**Readout**. A row of values under the strip, in fixed positions so nothing jumps. It is filled by pointing or with the arrow keys.

**Table**. Figures right-aligned and tabular. The row that matters is heavier, not coloured.

`/kit/` shows each component in every state on made-up data, including a gap in the record, a failed load, a disabled button and an empty record.

## Rules

| Do | Don't |
|---|---|
| Draw an hourly value flat across its hour, then step | Join hourly averages with sloped or smoothed lines |
| Leave a gap in the ink where data is missing | Interpolate, or drop to zero |
| Say "Backtest", "Reconstructed" or "Live" on every day of the strip | Let simulated and live days look alike |
| Label a trace where it ends, in its own ink | Put a legend in a corner |
| Put the explanation beside the figure it explains | Stack captions far from their chart |
| Use red for our forecast (and for one thing gone wrong: late, failed, invalid) | Use red as decoration |
| Keep the paper to the charts | Add torn edges, sprocket holes, shadows or handwriting |

## Motion

Nothing moves until asked. The strip's buttons scroll smoothly, or jump if the reader prefers reduced motion.

## Accessibility

- Traces differ in weight as well as colour, and each is labelled in words.
- The strip takes focus. Left and right read hour by hour, with Shift day by day, End returns to the newest hour, Escape clears. The readout is announced.
- Every fixed chart has a text summary, and the forecast, yearly and zone results are also tables.
- Multi-line text over traces has a paper-coloured halo, so it stays readable where ink passes behind it.
- `npm test` runs axe on every page at two sizes and fails on serious or critical findings.

## Small screens

The strip keeps its full height minus 90 px and narrows to 5 px an hour. Margin text moves above its figure. Wide tables scroll inside themselves; the page never scrolls sideways.
