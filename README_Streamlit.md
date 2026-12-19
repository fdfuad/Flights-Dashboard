# Dashboard tiket pesawat (Streamlit)

## Isi folder
- `app.py`  aplikasinya
- `requirements.txt`  daftar paket
- `data/flight_clean_slim.parquet`  data tiket.com yang sudah dibersihkan (sekitar 4 MB)
- `data/airports.csv`  koordinat, provinsi, dan zona waktu bandara (paket airportsdata; SQG diisi manual, perkiraan)
- `data/libur_nasional_2026.csv`  libur nasional 2026 (paket holidays; cuti bersama tidak termasuk)
- `.streamlit/config.toml`  warna tema (opsional)
- `tiket_clean.py`  cara data dibersihkan

## Isi dashboard
Tab Ringkasan (temuan otomatis), Peta (rute atau bandara, warna menurut harga atau jumlah itinerary, fokus ke satu bandara), Pasokan, Harga (termasuk harga vs jarak), Rute (cari, bandingkan dua rute, unduh CSV), Kalender & libur, Data & kursi. Filter di sisi kiri: periode, kabin, jenis perjalanan, kota asal dan tujuan, maskapai, 12 hub, jam, hari, rentang harga, jarak.

## Jalan di laptop
    pip install -r requirements.txt
    streamlit run app.py

## Satu link untuk kelompok (Streamlit Community Cloud)
1. Unggah SELURUH isi folder ini ke GitHub, termasuk folder `data/` dengan ketiga file di dalamnya dan folder `.streamlit/`. Pastikan `app.py` tetap sejajar dengan folder `data/`.
2. Di share.streamlit.io pilih repositori dan file `app.py`, lalu Deploy. Jika aplikasi sudah ada, cukup commit file baru; aplikasi memuat ulang sendiri.
3. Jika tema tidak berubah, salin folder `.streamlit/` ke akar repositori.
Pastikan klien mengizinkan data ini dibagikan sebelum diunggah.

## Memperbarui data
Jalankan `tiket_clean.py` pada data baru, lalu ganti file parquet di folder `data/`.

## Keterbatasan
- Kursi terjual belum bisa dihitung (seat_available kosong).
- Langsung/transit adalah dugaan.
- Jarak = garis lurus antar bandara; peta dasar membutuhkan internet.
