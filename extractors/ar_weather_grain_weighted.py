import os
import sys
import time
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Tuple

import requests as rq
import pandas as pd

# Ensure we can import helper utils regardless of execution context
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from import_utils import save_dataset

# Offline compatibility (optional — local generation runs without credentials).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    from offline_io import track_run, record_series  # noqa: E402
    OFFLINE_ENABLED = True
except Exception:  # pragma: no cover - local runs without offline creds
    OFFLINE_ENABLED = False


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ArgentinaWeatherGrainWeightedExtractor:
    """
    Extract daily temperature and precipitation for the agricultural core of
    Argentina's main grain (soy + corn) provinces from NASA POWER and build a
    grain-production-weighted national daily series, plus province-level
    daily series.

    Unlike the Brazil pop-weighted extractor (state capitals), reference
    points here sit inside each province's cropping core (e.g. Pergamino for
    northern Buenos Aires, Marcos Juárez for eastern Córdoba), since the
    target signal is growing-season weather over the grain belt, not urban
    weather.

    Parameters fetched:
    - T2M: 2-meter air temperature (degC)
    - PRECTOTCORR: Precipitation corrected (mm/day)

    History starts 1981-01-01 (NASA POWER earliest) so the series covers the
    strong El Niño events of 1982-83, 1986-87, 1991-92, 1997-98, 2009-10,
    2015-16 and 2023-24.
    """

    def __init__(self) -> None:
        # NASA POWER daily point endpoint
        self.base_url = "https://power.larc.nasa.gov/api/temporal/daily/point"

        # Agricultural reference point per province (cropping core, not capital)
        self.provinces: Dict[str, Dict] = {
            "BA":  {"lat": -33.90, "lon": -60.57, "Province": "Buenos Aires",
                    "RefPoint": "Pergamino"},
            "CBA": {"lat": -32.70, "lon": -62.10, "Province": "Cordoba",
                    "RefPoint": "Marcos Juarez"},
            "SFE": {"lat": -33.05, "lon": -61.17, "Province": "Santa Fe",
                    "RefPoint": "Casilda"},
            "SDE": {"lat": -27.64, "lon": -62.42, "Province": "Santiago del Estero",
                    "RefPoint": "Quimili"},
            "ERI": {"lat": -31.73, "lon": -60.52, "Province": "Entre Rios",
                    "RefPoint": "Parana"},
            "LPA": {"lat": -35.66, "lon": -63.76, "Province": "La Pampa",
                    "RefPoint": "General Pico"},
            "CHA": {"lat": -27.22, "lon": -61.19, "Province": "Chaco",
                    "RefPoint": "Charata"},
            "SAL": {"lat": -24.73, "lon": -64.20, "Province": "Salta",
                    "RefPoint": "Las Lajitas"},
            "SLU": {"lat": -33.68, "lon": -65.46, "Province": "San Luis",
                    "RefPoint": "Villa Mercedes"},
            "TUC": {"lat": -27.03, "lon": -65.35, "Province": "Tucuman",
                    "RefPoint": "Leales"},
        }

        # Approximate share of national soy + corn production (%, recent
        # seasons average, Bolsa de Cereales / MAGyP estimates). Used as the
        # weight for the national grain-weighted series; only relative sizes
        # matter.
        self.grain_weight: Dict[str, float] = {
            "BA":  31.0,
            "CBA": 29.0,
            "SFE": 15.0,
            "SDE": 5.5,
            "ERI": 4.5,
            "LPA": 4.0,
            "CHA": 2.5,
            "SAL": 2.5,
            "SLU": 2.5,
            "TUC": 1.5,
        }

        # Output filenames
        self.province_filename = "AR_WEATHER_GRAIN_WEIGHTED_PROVINCE_DAILY.csv"
        self.national_filename = "AR_WEATHER_GRAIN_WEIGHTED_DAILY.csv"

    @staticmethod
    def _fmt_date(dt: datetime) -> str:
        return dt.strftime("%Y%m%d")

    def _fetch_point_daily(self, lat: float, lon: float, start: str, end: str) -> pd.DataFrame:
        params = {
            "parameters": "T2M,PRECTOTCORR",
            "community": "AG",
            "longitude": lon,
            "latitude": lat,
            "start": start,
            "end": end,
            "format": "JSON",
        }
        for attempt in range(3):
            try:
                resp = rq.get(self.base_url, params=params, timeout=120)
                if resp.status_code != 200:
                    raise ValueError(f"HTTP {resp.status_code}: {resp.text[:200]}")
                data = resp.json()
                param = data.get("properties", {}).get("parameter", {})
                if not param:
                    raise ValueError("Missing 'parameter' in response")

                t2m = param.get("T2M", {})
                precip = param.get("PRECTOTCORR", {})

                df_t = pd.DataFrame(
                    {
                        "Date": pd.to_datetime(pd.Series(list(t2m.keys()))),
                        "Temperature_C": pd.to_numeric(pd.Series(list(t2m.values())), errors="coerce"),
                    }
                )
                df_p = pd.DataFrame(
                    {
                        "Date": pd.to_datetime(pd.Series(list(precip.keys()))),
                        "Precipitation_mm": pd.to_numeric(pd.Series(list(precip.values())), errors="coerce"),
                    }
                )
                df = pd.merge(df_t, df_p, on="Date", how="outer")
                # NASA POWER uses -999 for missing; drop any negative reading.
                for col in ["Temperature_C", "Precipitation_mm"]:
                    if col in df.columns:
                        df.loc[df[col] < (-90 if col == "Temperature_C" else 0), col] = pd.NA
                df = df.sort_values("Date").reset_index(drop=True)
                return df
            except Exception as e:
                wait = 2 ** attempt
                logger.warning(
                    f"Attempt {attempt+1}/3 failed fetching NASA POWER data: {e}. Retrying in {wait}s..."
                )
                time.sleep(wait)
        raise RuntimeError("Failed to fetch NASA POWER data after 3 attempts")

    def _fetch_point_history(self, lat: float, lon: float,
                             start_dt: datetime, end_dt: datetime) -> pd.DataFrame:
        """Fetch the full history in ~15-year chunks to keep responses small."""
        chunks: List[pd.DataFrame] = []
        chunk_start = start_dt
        while chunk_start.date() <= end_dt.date():
            chunk_end = min(datetime(chunk_start.year + 14, 12, 31), end_dt)
            df = self._fetch_point_daily(
                lat, lon, self._fmt_date(chunk_start), chunk_end.strftime("%Y%m%d")
            )
            chunks.append(df)
            chunk_start = datetime(chunk_end.year + 1, 1, 1)
        out = pd.concat(chunks, ignore_index=True)
        out = out.drop_duplicates(subset=["Date"]).sort_values("Date").reset_index(drop=True)
        return out

    def _collect_all_provinces(self, start_dt: datetime, end_dt: datetime) -> pd.DataFrame:
        records: List[pd.DataFrame] = []
        for code, meta in self.provinces.items():
            logger.info(
                f"Fetching daily weather for {meta['Province']} ({code}) at "
                f"{meta['RefPoint']} lat={meta['lat']}, lon={meta['lon']}"
            )
            df = self._fetch_point_history(meta["lat"], meta["lon"], start_dt, end_dt)
            df["Province_Code"] = code
            df["Province"] = meta["Province"]
            df["RefPoint"] = meta["RefPoint"]
            df["GrainWeight"] = self.grain_weight.get(code, pd.NA)
            records.append(df)

        all_provinces = pd.concat(records, ignore_index=True)
        cols = ["Date", "Province_Code", "Province", "RefPoint", "GrainWeight",
                "Temperature_C", "Precipitation_mm"]
        return all_provinces[cols]

    @staticmethod
    def _weighted_average(series: pd.Series, weights: pd.Series) -> float:
        mask = series.notna() & weights.notna()
        if not mask.any():
            return float("nan")
        s = series[mask]
        w = weights[mask]
        denom = w.sum()
        if denom == 0:
            return float("nan")
        return float((s * w).sum() / denom)

    def _build_national_weighted(self, df_provinces: pd.DataFrame) -> pd.DataFrame:
        grouped = df_provinces.groupby("Date").apply(
            lambda g: pd.Series(
                {
                    "Temperature_C": self._weighted_average(g["Temperature_C"], g["GrainWeight"]),
                    "Precipitation_mm": self._weighted_average(g["Precipitation_mm"], g["GrainWeight"]),
                }
            )
        ).reset_index()
        return grouped[["Date", "Temperature_C", "Precipitation_mm"]]

    def _save_outputs(self, df_provinces: pd.DataFrame, df_nat: pd.DataFrame) -> None:
        save_dataset(df_provinces, self.province_filename, index=False, encoding='utf-8-sig')
        logger.info(f"Saved province-level daily series to {self.province_filename}")
        save_dataset(df_nat, self.national_filename, index=False, encoding='utf-8-sig')
        logger.info(f"Saved national grain-weighted daily series to {self.national_filename}")

    def extract(self) -> Tuple[pd.DataFrame, pd.DataFrame]:
        # NASA POWER daily data starts 1981-01-01; stop at yesterday to avoid
        # partial current-day data.
        start_dt = datetime(1981, 1, 1)
        end_dt = datetime.utcnow() - timedelta(days=1)

        logger.info(
            f"Collecting NASA POWER daily data from {start_dt.date()} to {end_dt.date()}"
        )
        df_provinces = self._collect_all_provinces(start_dt, end_dt)
        df_nat = self._build_national_weighted(df_provinces)
        self._save_outputs(df_provinces, df_nat)

        logger.info(
            f"Extraction completed. Dates: {df_provinces['Date'].min().date()} "
            f"to {df_provinces['Date'].max().date()}"
        )
        return df_provinces, df_nat


def run():
    """Entry point with Offline compatibility (skipped when creds unavailable)."""
    if not OFFLINE_ENABLED:
        logger.info("Offline compatibility helpers unavailable — running file-only extraction.")
        extractor = ArgentinaWeatherGrainWeightedExtractor()
        return extractor.extract()

    with track_run("ar_weather_grain_weighted") as stats:
        extractor = ArgentinaWeatherGrainWeightedExtractor()
        df_provinces, df_nat = extractor.extract()

        nat_long = (
            df_nat.melt(
                id_vars=["Date"],
                value_vars=["Temperature_C", "Precipitation_mm"],
                var_name="metric",
                value_name="value",
            )
            .dropna(subset=["value"])
            .assign(
                date=lambda d: pd.to_datetime(d["Date"]).dt.date,
                dims=lambda d: d["metric"].map(lambda m: {"metric": m}),
            )
            [["date", "value", "dims"]]
        )
        nat_res = record_series(nat_long, series_id="AR_WEATHER_GRAIN_WEIGHTED_DAILY",
                                run_id=stats["run_id"])
        stats["rows_written"] += nat_res.rows_written
        stats["rows_added"]   += nat_res.rows_added
        stats["rows_revised"] += nat_res.rows_revised

        prov_long = (
            df_provinces.melt(
                id_vars=["Date", "Province_Code"],
                value_vars=["Temperature_C", "Precipitation_mm"],
                var_name="metric",
                value_name="value",
            )
            .dropna(subset=["value"])
        )
        prov_long["date"] = pd.to_datetime(prov_long["Date"]).dt.date
        prov_long["dims"] = prov_long.apply(
            lambda r: {"province": r["Province_Code"], "metric": r["metric"]}, axis=1
        )
        prov_long = prov_long[["date", "value", "dims"]]
        pr_res = record_series(prov_long, series_id="AR_WEATHER_GRAIN_WEIGHTED_PROVINCE_DAILY",
                               run_id=stats["run_id"])
        stats["rows_written"] += pr_res.rows_written
        stats["rows_added"]   += pr_res.rows_added
        stats["rows_revised"] += pr_res.rows_revised

        logger.info(
            f"Offline: national {nat_res.rows_written}rw / province {pr_res.rows_written}rw"
        )
        return df_provinces, df_nat


def main():
    run()


if __name__ == "__main__":
    main()
