# Argentina · Weather grain weighted

Compare weather across Argentina’s grain-producing regions using production weights. Check the timing against sowing and grain filling.

**Climate and water** · Python 3.11 · [Portfolio index](https://github.com/pedronipalhares/br-slaughter-ibge-extractor/tree/portfolio)

> **Download verified** · The live run produced 2 local file(s) and passed the runner’s output checks. This confirms retrieval at test time. It does not establish that every historical period is complete.

## Data and method

**Source** — `power.larc.nasa.gov`

1. [ar_weather_grain_weighted](extractors/ar_weather_grain_weighted.py) → `AR_WEATHER_GRAIN_WEIGHTED_DAILY.csv`, `AR_WEATHER_GRAIN_WEIGHTED_PROVINCE_DAILY.csv`.

**Implementation guide** — [`_fetch_point_daily()`](extractors/ar_weather_grain_weighted.py#L104) · [`_fetch_point_history()`](extractors/ar_weather_grain_weighted.py#L154) · [`_collect_all_provinces()`](extractors/ar_weather_grain_weighted.py#L170) · [`_build_national_weighted()`](extractors/ar_weather_grain_weighted.py#L201) · [`_save_outputs()`](extractors/ar_weather_grain_weighted.py#L212) · [`extract()`](extractors/ar_weather_grain_weighted.py#L218) · [`run()`](extractors/ar_weather_grain_weighted.py#L238)

## Installation

Use an isolated environment. The commands below use macOS or Linux.

```sh
git clone https://github.com/pedronipalhares/ar-weather-grain-weighted-extractor.git
cd ar-weather-grain-weighted-extractor
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Access and configuration

The code does not require an API key. Access remains subject to the source provider’s terms and availability.

## Run and verify

```sh
python -m unittest -v
python run.py --check
python run.py
```

The tests load the source modules with outbound connections disabled and check local file writes, empty results, path containment and log redaction. The second command prints the [execution plan](source.json) without downloading data. The final command runs the pipeline.

## Outputs

Look under `datasets/`. The runner checks for populated files and reports how many were written during this run. A prior file can remain available when the source has no update. Check observation dates before using it.

| File or pattern | Fields and units |
| --- | --- |
| `AR_WEATHER_GRAIN_WEIGHTED_DAILY.csv` | `Date`, `Temperature_C`, `Precipitation_mm` |
| `AR_WEATHER_GRAIN_WEIGHTED_PROVINCE_DAILY.csv` | `Date`, `Province_Code`, `Province`, `RefPoint`, `GrainWeight`, `Temperature_C`, `Precipitation_mm` |

## Inspect a result

Run this from the repository root after a successful refresh.

```python
from pathlib import Path

import pandas as pd

files = sorted(Path("datasets").glob("AR_WEATHER_GRAIN_WEIGHTED_DAILY.csv"))
if not files:
    raise FileNotFoundError("Check the download summary and available products.")
frame = pd.read_csv(files[0], low_memory=False)
print(files[0].name, frame.shape)
print(frame.columns.tolist())
print(frame.tail(5).to_string(index=False))
```

## Troubleshooting and reproducibility

- **Access error** — Check the provider’s availability and your access rights. For HTTP 429, wait before retrying. Keep certificate verification enabled.
- **Empty or changed output** — Compare the source release with the expected fields above. Review the parser before filling gaps or treating missing values as zero.
- **Revision history** — Archive dated copies outside Git and record the retrieval date and source release. Re-running the same query can revise prior periods.

The repository tracks code and declared reference files. Credentials, local inputs, downloaded data, logs and virtual environments stay out of Git. Review the original provider’s terms before sharing derived data.
