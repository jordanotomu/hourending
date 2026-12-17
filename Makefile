.PHONY: help setup check test fetch data backtest results history fourcp site serve daily reproduce

help:            ## Show this list
	@grep -E '^[a-z]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | expand -t 14

setup:           ## Install Python and site dependencies
	uv sync --locked
	cd site && npm ci

check:           ## Lint, format check and type-check
	uv run ruff check . && uv run ruff format --check . && uv run mypy
	cd site && npm run check

test:            ## Unit, leakage and end-to-end tests
	uv run pytest

fetch:           ## Download raw data into data/raw (about an hour when cold: the archive throttles)
	uv run hourending fetch

data: fetch      ## Build the processed tables
	uv run hourending build

backtest:        ## Forecast 2019 to 2026 for every zone (about half an hour on 12 cores)
	uv run hourending predict

results:         ## Score the backtest and run the ablations
	uv run hourending score --reason "$(or $(REASON),make results)"
	uv run hourending ablate

history:         ## Write the compact data the daily job starts from
	uv run hourending history

fourcp:          ## The 4CP study: ERCOT's intervals, daily peaks, validation trials, test summers
	uv run hourending fourcp build
	uv run hourending fourcp tune
	uv run hourending fourcp score --reason "$(or $(REASON),make fourcp)"

reproduce: data backtest results history fourcp  ## Everything above, from raw downloads to results/
	uv run hourending export --static

daily:           ## Score finished days and issue tomorrow's forecast
	uv run hourending daily

site:            ## Build the static site into site/dist
	uv run hourending export
	cd site && npm run build

serve: site      ## Serve the built site at http://127.0.0.1:4173/hourending/
	cd site && npm run preview
