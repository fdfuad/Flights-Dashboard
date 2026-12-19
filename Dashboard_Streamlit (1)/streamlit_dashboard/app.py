"""Dashboard tiket pesawat (tiket.com) - Streamlit, versi interaktif.

Jalankan lokal:   pip install -r requirements.txt   lalu   streamlit run app.py
Data utama : data/flight_clean_slim.parquet (hasil tiket_clean.py)
Data tambahan:
  - data/airports.csv               koordinat dan provinsi bandara (paket `airportsdata`; SQG diisi manual, perkiraan)
  - data/libur_nasional_2026.csv    libur nasional (paket `holidays`; cuti bersama tidak termasuk)
Kolom kursi (seat_available) kosong di data sumber, jadi kursi terjual belum bisa dihitung.
"""
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import pydeck as pdk
import streamlit as st

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"

st.set_page_config(page_title="Dashboard Tiket Pesawat", page_icon="✈️", layout="wide")
st.markdown(
    """
<style>
.block-container {padding-top: 1.6rem; max-width: 1400px;}
h1 {font-weight: 700; letter-spacing: -0.015em; margin-bottom: 0.1rem;}
h2, h3 {letter-spacing: -0.01em;}
[data-testid="stMetricValue"] {font-size: 1.55rem;}
[data-testid="stMetricLabel"] p {font-size: 0.82rem; color: #5b6472;}
.insight {border-left: 4px solid #2563eb; background: #f4f7fd; padding: 0.55rem 0.9rem; margin: 0.35rem 0; border-radius: 0 8px 8px 0; font-size: 0.95rem;}
.small {color: #5b6472; font-size: 0.85rem;}
</style>
""",
    unsafe_allow_html=True,
)

HUBS = ["CGK", "DPS", "KNO", "PDG", "YIA", "SUB", "BPN", "PNK", "UPG", "MDC", "AMQ", "DJJ"]
CAB = {"economy": "Ekonomi", "business": "Bisnis"}
DOW = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]
TRIP = ["Diduga langsung", "Diduga transit", "Transit (pasti)"]
COL = {"Diduga langsung": "#2563eb", "Diduga transit": "#f97316", "Transit (pasti)": "#14b8a6"}
TRIP_SCALE = alt.Scale(domain=TRIP, range=[COL[t] for t in TRIP])


# ------------------------------------------------------------------ util
def rp(v, short=True):
    if v is None or pd.isna(v):
        return "—"
    s = f"{v/1e6:,.2f} jt" if short else f"{v:,.0f}"
    return "Rp" + s.replace(",", "X").replace(".", ",").replace("X", ".")


def n(v):
    return f"{v:,.0f}".replace(",", ".")


def pct(v):
    return f"{v:,.1f}%".replace(".", ",")


def haversine(lat1, lon1, lat2, lon2):
    p = np.pi / 180
    a = np.sin((lat2 - lat1) * p / 2) ** 2 + np.cos(lat1 * p) * np.cos(lat2 * p) * np.sin((lon2 - lon1) * p / 2) ** 2
    return 12742 * np.arcsin(np.sqrt(a))


def lerp_color(t, c0=(37, 99, 235), c1=(220, 38, 38)):
    t = float(np.clip(t, 0, 1))
    return [int(c0[i] + (c1[i] - c0[i]) * t) for i in range(3)] + [200]


CFG = {
    "rute_kota": st.column_config.TextColumn("Rute"), "rute": st.column_config.TextColumn("Kode"),
    "itinerary": st.column_config.NumberColumn("Itinerary", format="localized"),
    "itinerary_per_hari": st.column_config.NumberColumn("Itinerary/hari", format="localized"),
    "langsung": st.column_config.NumberColumn("Langsung", format="localized"),
    "median_harga": st.column_config.NumberColumn("Median harga (Rp)", format="localized"),
    "termurah": st.column_config.NumberColumn("Termurah (Rp)", format="localized"),
    "jarak_km": st.column_config.NumberColumn("Jarak (km)", format="localized"),
    "rp_per_km": st.column_config.NumberColumn("Rp per km", format="localized"),
    "median_durasi_menit": st.column_config.NumberColumn("Median durasi (menit)", format="localized"),
    "porsi_%": st.column_config.NumberColumn("Porsi (%)"), "trip_type": st.column_config.TextColumn("Jenis perjalanan"),
}


# ------------------------------------------------------------------ data
@st.cache_data(show_spinner="Memuat data...")
def load():
    f = DATA / "flight_clean_slim.parquet"
    if not f.exists():
        return None, None, None
    df = pd.read_parquet(f)
    df = df[df["trip_type"] != "Tidak diketahui"].copy()
    df["trip_type"] = df["trip_type"].astype(str)
    df["from_airport"] = df["from_airport"].astype(str)
    df["to_airport"] = df["to_airport"].astype(str)
    df["origin_city"] = df["origin_city"].astype(str)
    df["destination_city"] = df["destination_city"].astype(str)
    df["rute"] = df["from_airport"] + " – " + df["to_airport"]
    df["is_direct"] = (df["trip_type"] == "Diduga langsung").astype("int8")
    ap = pd.read_csv(DATA / "airports.csv")
    a = ap.set_index("iata")
    pairs = df[["from_airport", "to_airport"]].drop_duplicates().copy()
    pairs["jarak_km"] = haversine(
        a.loc[pairs["from_airport"], "lat"].values, a.loc[pairs["from_airport"], "lon"].values,
        a.loc[pairs["to_airport"], "lat"].values, a.loc[pairs["to_airport"], "lon"].values,
    )
    df = df.merge(pairs, on=["from_airport", "to_airport"], how="left")
    lib = pd.read_csv(DATA / "libur_nasional_2026.csv", parse_dates=["tanggal"])
    df["libur"] = df["departure_date"].isin(set(lib["tanggal"]))
    return df, ap, lib


df, AP, LIB = load()
if df is None:
    st.error(f"File data tidak ditemukan di {DATA}. Pastikan folder data/ ikut diunggah ke GitHub bersama app.py.")
    st.stop()

# ------------------------------------------------------------------ sidebar
sb = st.sidebar
sb.title("Filter")
dmin, dmax = df["departure_date"].min().date(), df["departure_date"].max().date()
periode = sb.date_input("Periode keberangkatan", (dmin, dmax), min_value=dmin, max_value=dmax)
cab = sb.radio("Kelas kabin", list(CAB), format_func=CAB.get, horizontal=True)
jenis = sb.multiselect("Jenis perjalanan", TRIP, default=TRIP)
with sb.expander("Rute dan maskapai", expanded=True):
    kota_asal = st.multiselect("Kota asal", sorted(df["origin_city"].unique()))
    kota_tujuan = st.multiselect("Kota tujuan", sorted(df["destination_city"].unique()))
    maskapai = st.multiselect(
        "Maskapai (satu maskapai)", sorted(a for a in df["airline_group"].dropna().unique() if a != "Multi-maskapai"),
        help="Itinerary multi-maskapai tidak ikut jika filter ini diisi.")
    hub_saja = st.checkbox("Hanya rute antar 12 hub", help="Asal dan tujuan sama-sama salah satu dari 12 hub kota klien.")
with sb.expander("Waktu dan harga"):
    jam = st.slider("Jam keberangkatan", 0, 23, (0, 23))
    hari = st.multiselect("Hari keberangkatan", DOW, default=DOW)
    pmax = float(np.ceil(df.loc[df["cabin_class"] == cab, "price_idr"].max() / 1e5) / 10)
    harga = st.slider("Rentang harga (juta Rp)", 0.0, pmax, (0.0, pmax), step=0.1)
    jarak = st.slider("Jarak rute (km)", 0, int(df["jarak_km"].max()) + 1, (0, int(df["jarak_km"].max()) + 1), step=50)
sb.caption("Semua grafik dan angka mengikuti filter ini.")

f = df[df["cabin_class"] == cab]
if isinstance(periode, tuple) and len(periode) == 2:
    f = f[(f["departure_date"].dt.date >= periode[0]) & (f["departure_date"].dt.date <= periode[1])]
if jenis:
    f = f[f["trip_type"].isin(jenis)]
if kota_asal:
    f = f[f["origin_city"].isin(kota_asal)]
if kota_tujuan:
    f = f[f["destination_city"].isin(kota_tujuan)]
if maskapai:
    f = f[f["airline_group"].isin(maskapai)]
if hub_saja:
    f = f[f["from_airport"].isin(HUBS) & f["to_airport"].isin(HUBS)]
f = f[f["dep_hour"].between(jam[0], jam[1]) & f["dow"].isin([DOW.index(h) for h in hari])]
f = f[f["price_idr"].between(harga[0] * 1e6, harga[1] * 1e6) & f["jarak_km"].between(jarak[0], jarak[1])]

# ------------------------------------------------------------------ header
st.title("✈️ Dashboard Tiket Pesawat")
st.caption("Sumber: tiket.com, tanggal keberangkatan 4 Agu – 4 Sep 2026, diambil H-1. "
           "Satu itinerary = satu kombinasi tiket di hasil pencarian (bisa lebih dari satu penerbangan). "
           "Langsung/transit adalah dugaan dari durasi dan jumlah maskapai.")

if f.empty:
    st.warning("Tidak ada data untuk kombinasi filter ini. Longgarkan filter di sisi kiri.")
    st.stop()

direct = f["is_direct"] == 1
k = st.columns(6)
k[0].metric("Itinerary", n(len(f)), border=True)
k[1].metric("Diduga langsung", pct(direct.mean() * 100), border=True)
k[2].metric("Median harga", rp(f["price_idr"].median()), border=True)
k[3].metric("Median harga langsung", rp(f.loc[direct, "price_idr"].median()), border=True)
k[4].metric("Rute", n(f["rute"].nunique()), border=True)
k[5].metric("Bandara", n(len(set(f["from_airport"]) | set(f["to_airport"]))), border=True)

tabs = st.tabs(["Ringkasan", "Peta", "Pasokan", "Harga", "Rute", "Kalender & libur", "Data & kursi"])


# ------------------------------------------------------------------ helpers for route table
def route_table(x):
    g = x.groupby(["rute", "origin_city", "destination_city", "from_airport", "to_airport"], observed=True).agg(
        itinerary=("price_idr", "size"), langsung=("is_direct", "sum"), median_harga=("price_idr", "median"),
        hari=("departure_date", "nunique"), jarak_km=("jarak_km", "first")).reset_index()
    g["itinerary_per_hari"] = (g["itinerary"] / g["hari"]).round(1)
    g["rute_kota"] = g["origin_city"] + " – " + g["destination_city"]
    g["rp_per_km"] = (g["median_harga"] / g["jarak_km"]).round(0)
    return g


RT = route_table(f)

# ================================================================== RINGKASAN
with tabs[0]:
    st.subheader("Temuan utama")
    ins = []
    d = f[direct]
    if not d.empty:
        rd = d.groupby("rute").agg(n=("price_idr", "size"), m=("price_idr", "median")).query("n >= 30")
        if len(rd) >= 2:
            lo, hi = rd["m"].idxmin(), rd["m"].idxmax()
            ins.append(f"Rute langsung termurah (median): <b>{lo}</b> {rp(rd.loc[lo, 'm'])}; termahal: <b>{hi}</b> {rp(rd.loc[hi, 'm'])}.")
        ad = d[d["airline_group"] != "Multi-maskapai"].groupby("airline_group", observed=True).agg(n=("price_idr", "size"), m=("price_idr", "median")).query("n >= 30")
        if len(ad) >= 2:
            ins.append(f"Maskapai langsung dengan median termurah: <b>{ad['m'].idxmin()}</b> ({rp(ad['m'].min())}); termahal: <b>{ad['m'].idxmax()}</b> ({rp(ad['m'].max())}).")
    if direct.any() and (~direct).any():
        ins.append(f"Median harga langsung {rp(f.loc[direct, 'price_idr'].median())} vs transit {rp(f.loc[~direct, 'price_idr'].median())}. "
                   f"Hanya {pct(direct.mean() * 100)} itinerary yang diduga langsung.")
    wd = f.groupby("dow")["price_idr"].median()
    if len(wd) >= 3:
        ins.append(f"Hari keberangkatan dengan median termurah: <b>{DOW[int(wd.idxmin())]}</b> ({rp(wd.min())}); termahal: <b>{DOW[int(wd.idxmax())]}</b> ({rp(wd.max())}).")
    hj = f.groupby("dep_hour").size()
    ins.append(f"Jam keberangkatan paling padat: <b>{int(hj.idxmax()):02d}:00</b> ({pct(hj.max() / hj.sum() * 100)} itinerary).")
    nd = RT[RT["langsung"] == 0]
    ins.append(f"<b>{n(len(nd))}</b> dari {n(len(RT))} rute ({pct(len(nd) / len(RT) * 100)}) hanya punya itinerary transit.")
    for t in ins:
        st.markdown(f'<div class="insight">{t}</div>', unsafe_allow_html=True)
    st.write("")

    a, b = st.columns([3, 2])
    daily = f.groupby("departure_date").agg(itinerary=("price_idr", "size"), median=("price_idr", "median")).reset_index()
    sel = alt.selection_interval(encodings=["x"])
    top = alt.Chart(daily).mark_area(color="#93b4f5", opacity=0.6, line={"color": "#2563eb"}).encode(
        x=alt.X("departure_date:T", title=None, axis=alt.Axis(format="%d %b")), y=alt.Y("median:Q", title="Median harga (Rp)"),
        tooltip=["departure_date:T", alt.Tooltip("median:Q", format=",.0f", title="Median"), "itinerary:Q"]).properties(height=240, title="Median harga harian")
    a.altair_chart(top, width="stretch")
    comp = f.groupby("trip_type").size().reset_index(name="itinerary")
    b.altair_chart(alt.Chart(comp).mark_arc(innerRadius=60).encode(
        theta="itinerary:Q", color=alt.Color("trip_type:N", scale=TRIP_SCALE, title=None),
        tooltip=["trip_type:N", "itinerary:Q"]).properties(height=240, title="Komposisi jenis perjalanan"), width="stretch")

# ================================================================== PETA
with tabs[1]:
    c1, c2, c3, c4 = st.columns([1.2, 1.2, 1.2, 1.4])
    mode = c1.radio("Tampilan", ["Rute (garis)", "Bandara (titik)"], horizontal=False)
    metrik = c2.radio("Warna menurut", ["Median harga", "Jumlah itinerary"])
    topn = c3.slider("Jumlah rute ditampilkan", 10, 300, 80, step=10)
    fokus = c4.selectbox("Fokus bandara", ["Semua"] + sorted(set(f["from_airport"]) | set(f["to_airport"])),
                         help="Tampilkan hanya rute yang berangkat dari atau tiba di bandara ini.")
    apx = AP.set_index("iata")
    view = pdk.ViewState(latitude=-2.5, longitude=118, zoom=3.4, pitch=0)
    layers = []
    rr = RT.copy()
    if fokus != "Semua":
        rr = rr[(rr["from_airport"] == fokus) | (rr["to_airport"] == fokus)]
    if mode.startswith("Rute"):
        rr = rr.sort_values("itinerary", ascending=False).head(topn).copy()
        if rr.empty:
            st.info("Tidak ada rute untuk pilihan ini.")
        else:
            val = rr["median_harga"] if metrik == "Median harga" else rr["itinerary"]
            lo, hi = val.min(), val.max()
            rr["color"] = [lerp_color((v - lo) / (hi - lo + 1e-9)) for v in val]
            rr["slon"] = apx.loc[rr["from_airport"], "lon"].values; rr["slat"] = apx.loc[rr["from_airport"], "lat"].values
            rr["tlon"] = apx.loc[rr["to_airport"], "lon"].values; rr["tlat"] = apx.loc[rr["to_airport"], "lat"].values
            rr["w"] = 1 + 5 * np.sqrt(rr["itinerary"] / rr["itinerary"].max())
            rr["harga_txt"] = rr["median_harga"].map(rp)
            layers.append(pdk.Layer("ScatterplotLayer", AP, get_position="[lon, lat]", get_radius=9000, get_fill_color=[90, 98, 114, 140]))
            layers.append(pdk.Layer("ArcLayer", rr, get_source_position="[slon, slat]", get_target_position="[tlon, tlat]",
                                    get_source_color="color", get_target_color="color", get_width="w", pickable=True, auto_highlight=True))
            tip = {"html": "<b>{rute_kota}</b> ({rute})<br/>Itinerary: {itinerary}<br/>Langsung: {langsung}<br/>Median: {harga_txt}<br/>Jarak: {jarak_km} km"}
    else:
        ag = f.groupby("from_airport").agg(itinerary=("price_idr", "size"), median_harga=("price_idr", "median"), langsung=("is_direct", "sum")).reset_index()
        ag = ag.merge(AP, left_on="from_airport", right_on="iata", how="left")
        if fokus != "Semua":
            ag = ag[ag["from_airport"] == fokus]
        val = ag["median_harga"] if metrik == "Median harga" else ag["itinerary"]
        lo, hi = val.min(), val.max()
        ag["color"] = [lerp_color((v - lo) / (hi - lo + 1e-9)) for v in val]
        ag["r"] = 12000 + 60000 * np.sqrt(ag["itinerary"] / ag["itinerary"].max())
        ag["harga_txt"] = ag["median_harga"].map(rp)
        layers.append(pdk.Layer("ScatterplotLayer", ag, get_position="[lon, lat]", get_radius="r", get_fill_color="color", pickable=True, auto_highlight=True))
        tip = {"html": "<b>{kota}</b> ({iata})<br/>{nama}<br/>Itinerary berangkat: {itinerary}<br/>Langsung: {langsung}<br/>Median: {harga_txt}"}
    if layers:
        st.pydeck_chart(pdk.Deck(layers=layers, initial_view_state=view, map_style="light", tooltip=tip), height=560)
        st.caption("Biru = rendah, merah = tinggi. Tebal garis dan ukuran titik mengikuti jumlah itinerary. Arahkan kursor untuk detail. "
                   "Koordinat bandara dari paket airportsdata (SQG diisi manual, perkiraan). Peta dasar membutuhkan internet.")

# ================================================================== PASOKAN
with tabs[2]:
    daily = f.groupby(["departure_date", "trip_type"]).size().reset_index(name="itinerary")
    leg = alt.selection_point(fields=["trip_type"], bind="legend")
    st.altair_chart(alt.Chart(daily).mark_bar().encode(
        x=alt.X("departure_date:T", title=None, axis=alt.Axis(format="%d %b")), y=alt.Y("itinerary:Q", title="Itinerary"),
        color=alt.Color("trip_type:N", scale=TRIP_SCALE, title=None),
        opacity=alt.condition(leg, alt.value(1), alt.value(0.2)),
        tooltip=["departure_date:T", "trip_type:N", "itinerary:Q"]).add_params(leg).properties(height=300, title="Itinerary per tanggal keberangkatan (klik legenda untuk menyorot)"), width="stretch")
    a, b = st.columns(2)
    nd_ = f["departure_date"].nunique()
    hm = f.groupby(["dow", "dep_hour"]).size().reset_index(name="itinerary")
    hm["hari"] = hm["dow"].map(lambda i: DOW[int(i)]); hm["itinerary"] = hm["itinerary"] / max(1, nd_ / 7)
    a.altair_chart(alt.Chart(hm).mark_rect().encode(
        x=alt.X("dep_hour:O", title="Jam"), y=alt.Y("hari:N", sort=DOW, title=None),
        color=alt.Color("itinerary:Q", scale=alt.Scale(scheme="blues"), title="Itinerary"),
        tooltip=["hari:N", "dep_hour:O", alt.Tooltip("itinerary:Q", format=".0f")]).properties(height=340, title="Kepadatan: hari × jam (rata-rata per minggu)"), width="stretch")
    ah = f[f["airline_group"] != "Multi-maskapai"].groupby("airline_group", observed=True).size().reset_index(name="itinerary").sort_values("itinerary", ascending=False).head(15)
    b.altair_chart(alt.Chart(ah).mark_bar(color="#2563eb").encode(
        y=alt.Y("airline_group:N", sort="-x", title=None, axis=alt.Axis(labelOverlap=False)), x=alt.X("itinerary:Q", title="Itinerary"),
        tooltip=["airline_group:N", "itinerary:Q"]).properties(height=340, title="Maskapai tunggal dengan itinerary terbanyak"), width="stretch")
    top_o = f.groupby("origin_city").size().reset_index(name="itinerary").sort_values("itinerary", ascending=False).head(15)
    st.altair_chart(alt.Chart(top_o).mark_bar(color="#14b8a6").encode(
        x=alt.X("origin_city:N", sort="-y", title=None), y=alt.Y("itinerary:Q", title="Itinerary"),
        tooltip=["origin_city:N", "itinerary:Q"]).properties(height=240, title="15 kota asal dengan itinerary terbanyak"), width="stretch")

# ================================================================== HARGA
with tabs[3]:
    g = f.groupby(["departure_date", "trip_type"]).agg(median=("price_idr", "median"), p25=("price_idr", lambda s: s.quantile(.25)), p75=("price_idr", lambda s: s.quantile(.75))).reset_index()
    leg2 = alt.selection_point(fields=["trip_type"], bind="legend")
    base = alt.Chart(g).encode(x=alt.X("departure_date:T", title=None, axis=alt.Axis(format="%d %b")), color=alt.Color("trip_type:N", scale=TRIP_SCALE, title=None))
    dim = alt.condition(leg2, alt.value(1), alt.value(0.15))
    band_op = alt.condition(leg2, alt.value(0.16), alt.value(0.03))
    hov = alt.selection_point(fields=["departure_date"], nearest=True, on="mouseover", empty=False)
    line = base.mark_line().encode(y=alt.Y("median:Q", title="Harga (Rp)"), opacity=dim)
    pts = base.mark_point(size=60).encode(y="median:Q", opacity=alt.condition(hov, alt.value(1), alt.value(0))).add_params(hov)
    tipc = base.mark_rule(color="#999").encode(x="departure_date:T", opacity=alt.condition(hov, alt.value(.5), alt.value(0)),
                                               tooltip=["departure_date:T", "trip_type:N", alt.Tooltip("median:Q", format=",.0f"), alt.Tooltip("p25:Q", format=",.0f"), alt.Tooltip("p75:Q", format=",.0f")])
    st.altair_chart((base.mark_area().encode(y=alt.Y("p25:Q", stack=None), y2="p75:Q", opacity=band_op) + line + pts + tipc).add_params(leg2).properties(height=320, title="Harga harian: median dan rentang antarkuartil"), width="stretch")
    a, b = st.columns(2)
    dd = f[(f["is_direct"] == 1) & (f["airline_group"] != "Multi-maskapai")]
    air = dd.groupby("airline_group", observed=True)["price_idr"].agg(median="median", n="size", p25=lambda s: s.quantile(.25), p75=lambda s: s.quantile(.75)).reset_index().query("n >= 30").sort_values("median")
    if air.empty:
        a.info("Tidak ada maskapai dengan sampel cukup (minimal 30 itinerary langsung).")
    else:
        bar = alt.Chart(air).encode(y=alt.Y("airline_group:N", sort="x", title=None, axis=alt.Axis(labelOverlap=False)))
        a.altair_chart((bar.mark_rule(color="#93b4f5", strokeWidth=3).encode(x=alt.X("p25:Q", title="Harga (Rp)"), x2="p75:Q") +
                        bar.mark_point(filled=True, size=90, color="#2563eb").encode(x="median:Q", tooltip=["airline_group:N", alt.Tooltip("median:Q", format=",.0f"), alt.Tooltip("p25:Q", format=",.0f"), alt.Tooltip("p75:Q", format=",.0f"), "n:Q"]))
                       .properties(height=max(140, 30 * len(air)), title="Per maskapai (langsung): median dan rentang antarkuartil"), width="stretch")
    hist = f[f["price_idr"] <= f["price_idr"].quantile(.99)]
    b.altair_chart(alt.Chart(hist.sample(min(len(hist), 60000), random_state=1)).transform_density("price_idr", groupby=["trip_type"], as_=["price_idr", "density"], extent=[0, float(hist["price_idr"].max())]).mark_area(opacity=.45).encode(
        x=alt.X("price_idr:Q", title="Harga (Rp)"), y=alt.Y("density:Q", title="Kepadatan", axis=alt.Axis(labels=False)),
        color=alt.Color("trip_type:N", scale=TRIP_SCALE, title=None)).properties(height=max(140, 28 * max(len(air), 1)), title="Sebaran harga menurut jenis perjalanan"), width="stretch")

    st.subheader("Harga vs jarak rute")
    sc = RT[RT["itinerary"] >= 20].copy()
    sc["median_harga_jt"] = sc["median_harga"] / 1e6
    if len(sc) >= 5:
        pts = alt.Chart(sc).mark_circle(opacity=.45, color="#2563eb").encode(
            x=alt.X("jarak_km:Q", title="Jarak (km, garis lurus)"), y=alt.Y("median_harga_jt:Q", title="Median harga (juta Rp)"),
            size=alt.Size("itinerary:Q", legend=None, scale=alt.Scale(range=[20, 400])),
            tooltip=["rute_kota:N", "rute:N", alt.Tooltip("jarak_km:Q", format=",.0f"), alt.Tooltip("median_harga:Q", format=",.0f"), "itinerary:Q", "langsung:Q"])
        trend = alt.Chart(sc).transform_regression("jarak_km", "median_harga_jt").mark_line(color="#dc2626", strokeWidth=2).encode(x="jarak_km:Q", y="median_harga_jt:Q")
        st.altair_chart(pts + trend, width="stretch")
        st.caption("Tiap titik = satu rute (minimal 20 itinerary). Garis merah = tren linear. Jarak dihitung dari koordinat bandara, bukan jarak terbang. Median memakai semua itinerary termasuk transit, jadi rute pendek yang tidak punya penerbangan langsung (mis. Surabaya – Malang) tampak sangat mahal per km; pilih jenis perjalanan 'Diduga langsung' di filter untuk membandingkan penerbangan langsung saja.")
        cm = st.columns(2)
        cm[0].markdown("**Termurah per km**")
        cm[0].dataframe(sc.sort_values("rp_per_km").head(8)[["rute_kota", "jarak_km", "rp_per_km"]].round(0), hide_index=True, width="stretch", column_config=CFG)
        cm[1].markdown("**Termahal per km**")
        cm[1].dataframe(sc.sort_values("rp_per_km", ascending=False).head(8)[["rute_kota", "jarak_km", "rp_per_km"]].round(0), hide_index=True, width="stretch", column_config=CFG)
    ring = f.groupby("trip_type").agg(itinerary=("price_idr", "size"), median_harga=("price_idr", "median"), median_durasi_menit=("duration_min", "median")).reset_index()
    ring["porsi_%"] = (ring["itinerary"] / ring["itinerary"].sum() * 100).round(1)
    st.markdown("**Ringkasan menurut jenis perjalanan**")
    st.dataframe(ring, hide_index=True, width="stretch", column_config=CFG)

# ================================================================== RUTE
with tabs[4]:
    q = st.text_input("Cari rute", placeholder="Ketik kota atau kode bandara, mis. Medan, SUB, Denpasar").strip().lower()
    r = RT
    if q:
        r = r[(r["rute_kota"] + " " + r["rute"]).str.lower().str.contains(q, regex=False)]
    r = r.sort_values("itinerary", ascending=False)
    st.caption(f"{n(len(r))} rute cocok. Menampilkan 100 teratas. 'langsung' = jumlah itinerary diduga langsung (0 = hanya lewat transit).")
    st.dataframe(r.head(100)[["rute_kota", "rute", "itinerary_per_hari", "langsung", "median_harga", "jarak_km"]].round(0), hide_index=True, width="stretch", column_config=CFG)
    st.download_button("Unduh ringkasan rute (CSV)", RT.drop(columns=["rute_kota"]).to_csv(index=False).encode("utf-8"), "ringkasan_rute.csv", "text/csv")

    st.subheader("Bandingkan dua rute")
    opts = RT.sort_values("itinerary", ascending=False)["rute"].tolist()
    if len(opts) >= 2:
        cA, cB = st.columns(2)
        ra = cA.selectbox("Rute A", opts, index=0)
        rb = cB.selectbox("Rute B", opts, index=1)
        cmp_ = f[f["rute"].isin([ra, rb])].groupby(["departure_date", "rute"])["price_idr"].median().reset_index()
        st.altair_chart(alt.Chart(cmp_).mark_line(point=True).encode(
            x=alt.X("departure_date:T", title=None, axis=alt.Axis(format="%d %b")), y=alt.Y("price_idr:Q", title="Median harga (Rp)"),
            color=alt.Color("rute:N", title=None), tooltip=["departure_date:T", "rute:N", alt.Tooltip("price_idr:Q", format=",.0f")]).properties(height=300), width="stretch")
        det = f[f["rute"].isin([ra, rb])].groupby(["rute", "trip_type"]).agg(itinerary=("price_idr", "size"), median_harga=("price_idr", "median"), termurah=("price_idr", "min"), median_durasi_menit=("duration_min", "median")).reset_index()
        st.dataframe(det, hide_index=True, width="stretch", column_config=CFG)

    st.subheader("Peta harga antar 12 hub (median, penerbangan langsung)")
    h = f[f["from_airport"].isin(HUBS) & f["to_airport"].isin(HUBS) & (f["is_direct"] == 1)]
    if h.empty:
        st.info("Tidak ada itinerary langsung antar hub untuk filter ini.")
    else:
        m = h.groupby(["from_airport", "to_airport"])["price_idr"].agg(median="median", n="size").reset_index()
        st.altair_chart(alt.Chart(m).mark_rect().encode(
            x=alt.X("to_airport:N", sort=HUBS, title="Tujuan"), y=alt.Y("from_airport:N", sort=HUBS, title="Asal"),
            color=alt.Color("median:Q", scale=alt.Scale(scheme="blues"), title="Median (Rp)"),
            tooltip=["from_airport:N", "to_airport:N", alt.Tooltip("median:Q", format=",.0f"), "n:Q"]).properties(height=420), width="stretch")

# ================================================================== KALENDER
with tabs[5]:
    st.markdown('<p class="small">Libur nasional 2026 dari paket <code>holidays</code>. Cuti bersama tidak termasuk, dan hanya ada dua libur nasional pada periode data, sehingga kesimpulannya hanya indikasi.</p>', unsafe_allow_html=True)
    cd = f.groupby("departure_date").agg(median=("price_idr", "median"), itinerary=("price_idr", "size")).reset_index()
    cd["hari"] = cd["departure_date"].dt.dayofweek.map(lambda i: DOW[i])
    lib_in = LIB[(LIB["tanggal"] >= cd["departure_date"].min()) & (LIB["tanggal"] <= cd["departure_date"].max())]
    line = alt.Chart(cd).mark_line(point=True, color="#2563eb").encode(
        x=alt.X("departure_date:T", title=None, axis=alt.Axis(format="%d %b")), y=alt.Y("median:Q", title="Median harga (Rp)"),
        tooltip=["departure_date:T", "hari:N", alt.Tooltip("median:Q", format=",.0f"), "itinerary:Q"])
    layers_c = line
    if not lib_in.empty:
        rules = alt.Chart(lib_in).mark_rule(color="#dc2626", strokeDash=[4, 3]).encode(x="tanggal:T", tooltip=["tanggal:T", "libur:N"])
        txt = alt.Chart(lib_in).mark_text(color="#dc2626", dy=-6, align="left", dx=4, angle=0).encode(x="tanggal:T", y=alt.value(10), text="libur:N")
        layers_c = line + rules + txt
    st.altair_chart(layers_c.properties(height=320, title="Median harga harian dan hari libur nasional"), width="stretch")
    wk = cd.assign(akhir_pekan=cd["departure_date"].dt.dayofweek >= 5)
    rows = []
    for _, lr in lib_in.iterrows():
        dday = lr["tanggal"]
        if dday not in set(cd["departure_date"]):
            continue
        dow_ = dday.dayofweek
        same = cd[(cd["departure_date"].dt.dayofweek == dow_) & (cd["departure_date"] != dday) & ~cd["departure_date"].isin(set(lib_in["tanggal"]))]
        if same.empty:
            continue
        v = float(cd.loc[cd["departure_date"] == dday, "median"].iloc[0]); base_ = float(same["median"].mean())
        rows.append({"tanggal": dday.date(), "libur": lr["libur"], "hari": DOW[dow_], "median_hari_itu": round(v), "rata2_median_hari_sama": round(base_), "selisih_%": round((v / base_ - 1) * 100, 1)})
    if rows:
        st.markdown("**Hari libur dibanding hari biasa dengan nama hari yang sama**")
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={"median_hari_itu": st.column_config.NumberColumn("Median hari itu (Rp)", format="localized"), "rata2_median_hari_sama": st.column_config.NumberColumn("Rata-rata median hari sama (Rp)", format="localized"), "selisih_%": st.column_config.NumberColumn("Selisih (%)")})
    c1, c2 = st.columns(2)
    wdm = f.assign(jenis_hari=np.where(f["dow"] >= 5, "Akhir pekan", "Hari kerja")).groupby("jenis_hari")["price_idr"].median().reset_index()
    c1.altair_chart(alt.Chart(wdm).mark_bar(color="#2563eb").encode(x=alt.X("jenis_hari:N", title=None), y=alt.Y("price_idr:Q", title="Median harga (Rp)"),
                    tooltip=["jenis_hari:N", alt.Tooltip("price_idr:Q", format=",.0f")]).properties(height=240, title="Akhir pekan vs hari kerja"), width="stretch")
    wk2 = f.assign(minggu=f["departure_date"].dt.to_period("W-SUN").dt.start_time).groupby("minggu")["price_idr"].median().reset_index()
    c2.altair_chart(alt.Chart(wk2).mark_bar(color="#14b8a6").encode(x=alt.X("minggu:T", title="Awal minggu", axis=alt.Axis(format="%d %b")), y=alt.Y("price_idr:Q", title="Median harga (Rp)"),
                    tooltip=["minggu:T", alt.Tooltip("price_idr:Q", format=",.0f")]).properties(height=240, title="Median harga per minggu"), width="stretch")

# ================================================================== DATA & KURSI
with tabs[6]:
    st.error("Kursi terjual belum bisa dihitung.")
    st.markdown("""
- Kolom `seat_available` bernilai 0 di semua baris, bagasi 0, tipe pesawat kosong.
- Tiap tanggal keberangkatan hanya diambil sekali (H-1), jadi selisih antarwaktu tidak bisa dihitung.
- Nomor penerbangan berupa hash, bukan nomor asli.

**Yang harus dibereskan:** (1) perbaiki pengambilan `seat_available` di scraper tiket.com, (2) ambil tiap tanggal beberapa kali (mis. H-30, H-14, H-7, H-3, H-1) dengan nomor penerbangan asli, (3) isi tipe pesawat dan tabel kapasitas kursi.

**Rumus saat data ada:** terjual dalam selang waktu = sisa kursi awal − sisa kursi akhir (batas bawah); tingkat keterisian = terjual ÷ kapasitas.
""")
    cov = df.groupby("departure_date").size().reset_index(name="baris")
    st.altair_chart(alt.Chart(cov).mark_bar(color="#2563eb").encode(x=alt.X("departure_date:T", title=None, axis=alt.Axis(format="%d %b")), y=alt.Y("baris:Q", title="Baris"),
                    tooltip=["departure_date:T", "baris:Q"]).properties(height=220, title="Cakupan data per tanggal keberangkatan (semua filter dilepas)"), width="stretch")
    st.caption("Tanggal dengan cakupan di bawah 80% median (23 dan 27 Sep) serta bisnis 4 Sep (volume anomali) sudah dikeluarkan.")
    st.markdown("**Data tambahan yang dipakai**")
    st.markdown("- Koordinat dan provinsi bandara: paket `airportsdata` (`data/airports.csv`); SQG diisi manual, perkiraan.\n"
                "- Libur nasional 2026: paket `holidays` (`data/libur_nasional_2026.csv`); cuti bersama tidak termasuk.\n"
                "- Jarak rute dihitung garis lurus antar bandara, bukan jarak terbang.")
    st.download_button("Unduh data yang sedang difilter (CSV)", f.drop(columns=["rute", "is_direct", "libur"]).to_csv(index=False).encode("utf-8"), "data_terfilter.csv", "text/csv",
                       help="Bisa besar bila filter longgar.")
