"""
Pembersihan data tiket.com (tabel dwh.tiketcom_flight) -> dataset bersih + agregat dashboard.

Pakai:
    python tiket_clean.py --src insert_table_tiketcom_flight.sql --out clean/
    (atau --src berkas .parquet hasil parse sebelumnya)

Keluaran:
    clean/flight_clean.parquet   data bersih tingkat itinerary
    clean/data_quality.json      ringkasan masalah data (untuk laporan/dashboard)
"""
import argparse, json, re
from pathlib import Path
import pandas as pd

COLS = ("id,schema,origin,destination,cabin_class,airline_code,flight_number,from_airport,to_airport,"
        "departure_date,departure_time,arrival_time,duration_min,price_idr,seat_available,baggage_cabin_kg,"
        "baggage_checkin_kg,aircraft,wifi,meal,ingestion_date,airline_name,origin_city,destination_city,"
        "from_airport_name,to_airport_name").split(",")

AIRLINES = {  # kode IATA -> nama (sama dengan yang dipakai di tabel tiket)
    "GA": "Garuda Indonesia", "QG": "Citilink", "ID": "Batik Air", "JT": "Lion Air",
    "IU": "Super Air Jet", "IP": "Pelita Air", "IW": "Wings Air", "SJ": "Sriwijaya Air",
    "8B": "TransNusa", "IN": "NAM Air", "QZ": "Indonesia AirAsia", "KS": "FlyJaya", "IL": "Trigana Air",
}

def read_sql_inserts(path):
    tok = re.compile(r"N'((?:[^']|'')*)'|(NULL)|(-?\d+(?:\.\d+)?)")
    rows = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if not s.startswith("(N'"):
                continue
            v = [m.group(1).replace("''", "'") if m.group(1) is not None else (None if m.group(2) else m.group(3))
                 for m in tok.finditer(s)]
            if len(v) == len(COLS):
                rows.append(v)
    df = pd.DataFrame(rows, columns=COLS)
    for c in ["duration_min", "price_idr", "seat_available", "baggage_cabin_kg", "baggage_checkin_kg", "wifi", "meal"]:
        df[c] = pd.to_numeric(df[c])
    return df

def route_reference_duration(g):
    """Durasi acuan 'langsung' per rute: durasi terkecil yang didukung >=3 itinerary dalam rentang +15%."""
    d = g.sort_values().to_numpy()
    for i, x in enumerate(d):
        if ((d >= x) & (d <= x * 1.15)).sum() >= 3:
            return x
    return d[0]

def clean(df):
    q = {"rows_raw": int(len(df))}
    df = df.copy()
    df["departure_date"] = pd.to_datetime(df["departure_date"]).dt.date
    df["ingestion_date"] = pd.to_datetime(df["ingestion_date"]).dt.date

    # 1. baris tidak konsisten: kota asal (origin) tidak cocok dengan bandara, atau asal == tujuan
    bad = (df["from_airport"] == df["to_airport"]) | ((df["origin"] == "MESC") & (df["from_airport"] == "CGK"))
    q["dropped_inconsistent_origin"] = int(bad.sum())
    df = df[~bad]

    # 2. durasi tidak valid (<=0) -> NULL, baris tetap dipakai untuk harga
    q["duration_invalid_set_null"] = int((df["duration_min"] <= 0).sum())
    df.loc[df["duration_min"] <= 0, "duration_min"] = pd.NA

    # 3. duplikat logis (hash flight_number berbeda antar run, isinya sama)
    key = ["departure_date", "origin", "destination", "cabin_class", "airline_code",
           "departure_time", "arrival_time", "duration_min", "price_idr"]
    dup = df.duplicated(key, keep="first")
    q["dropped_duplicates"] = int(dup.sum())
    q["duplicates_by_date"] = {str(k): int(v) for k, v in df[dup].groupby("departure_date").size().sort_values(ascending=False).head(5).items()}
    df = df[~dup].copy()

    # 4. maskapai
    codes = df["airline_code"].str.split("+")
    df["n_carriers"] = codes.str.len()
    df["airline_primary_code"] = codes.str[0]
    df["airline_primary"] = df["airline_primary_code"].map(AIRLINES).fillna(df["airline_primary_code"])
    df["airline_group"] = df["airline_primary"].where(df["n_carriers"] == 1, "Multi-maskapai")
    q["multi_carrier_rows"] = int((df["n_carriers"] > 1).sum())

    # 5. transit: pasti (kode ada '+') / diduga (durasi jauh di atas acuan rute) / diduga langsung
    ref = df.dropna(subset=["duration_min"]).groupby(["from_airport", "to_airport"])["duration_min"] \
            .apply(lambda s: route_reference_duration(s.astype(float))).rename("route_ref_min")
    df = df.merge(ref, left_on=["from_airport", "to_airport"], right_index=True, how="left")
    dur = df["duration_min"].astype(float)
    # Uji segitiga: bila durasi acuan A->B lebih panjang daripada A->H + H->B (H = hub lain) + 15 menit,
    # acuan itu pasti sudah termasuk transit (penerbangan langsung selalu lebih cepat dari lewat hub), jadi
    # rute A->B dianggap tidak punya penerbangan langsung.
    refd = ref.to_dict()
    hubs = ["CGK", "DPS", "KNO", "PDG", "YIA", "SUB", "BPN", "PNK", "UPG", "MDC", "AMQ", "DJJ"]
    no_direct = set()
    for (a_, b_), r_ab in refd.items():
        via = [refd[(a_, h)] + refd[(h, b_)] for h in hubs if h not in (a_, b_) and (a_, h) in refd and (h, b_) in refd]
        if via and r_ab > min(via) + 15:
            no_direct.add((a_, b_))
    q["routes_without_direct_by_triangle_test"] = len(no_direct)
    df["route_has_direct"] = [(f, t) not in no_direct for f, t in zip(df["from_airport"], df["to_airport"])]
    df["trip_type"] = "Diduga langsung"
    df.loc[(dur > df["route_ref_min"] * 1.25 + 25) | ~df["route_has_direct"], "trip_type"] = "Diduga transit"
    df.loc[df["n_carriers"] > 1, "trip_type"] = "Transit (pasti)"
    df.loc[dur.isna() & (df["n_carriers"] == 1), "trip_type"] = "Tidak diketahui"
    df["is_transit_est"] = df["trip_type"].isin(["Transit (pasti)", "Diduga transit"])

    # 6. fitur waktu
    dd = pd.to_datetime(df["departure_date"])
    df["dow"] = dd.dt.dayofweek  # 0=Senin
    df["is_weekend"] = df["dow"] >= 5
    df["dep_hour"] = df["departure_time"].str[:2].astype(int)
    df["flight_hash"] = df["flight_number"]

    # 7. kelengkapan kolom (untuk laporan)
    for c in ["seat_available", "baggage_cabin_kg", "baggage_checkin_kg"]:
        q[f"{c}_nonzero_rows"] = int((df[c].fillna(0) > 0).sum())
    q["aircraft_nonnull_rows"] = int(df["aircraft"].notna().sum())
    q["wifi_true_rows"] = int((df["wifi"] == 1).sum())
    q["rows_clean"] = int(len(df))

    # 8. kelengkapan scraping per tanggal keberangkatan
    cov = df.groupby("departure_date").agg(rows=("id", "size"),
            routes=("from_airport", lambda s: 0)).reset_index()
    cov["routes"] = df.groupby("departure_date").apply(
        lambda g: g[["from_airport", "to_airport"]].drop_duplicates().shape[0], include_groups=False).values
    med = cov["routes"].median()
    cov["coverage_vs_median"] = (cov["routes"] / med).round(3)
    cov["complete"] = cov["coverage_vs_median"] >= 0.8
    q["median_routes_per_day"] = float(med)
    q["incomplete_dates"] = cov.loc[~cov["complete"], "departure_date"].astype(str).tolist()
    df = df.merge(cov[["departure_date", "complete"]].rename(columns={"complete": "date_complete"}),
                  on="departure_date", how="left")
    q["coverage_by_date"] = cov.assign(departure_date=cov["departure_date"].astype(str)).to_dict("records")
    return df, q

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", default="clean")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    raw = pd.read_parquet(a.src) if a.src.endswith(".parquet") else read_sql_inserts(a.src)
    df, q = clean(raw)
    df.to_parquet(out / "flight_clean.parquet", index=False)
    (out / "data_quality.json").write_text(json.dumps(q, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: v for k, v in q.items() if k != "coverage_by_date"}, indent=2, default=str))
