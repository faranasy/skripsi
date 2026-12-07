# 01 — Status dataset

Pemeriksaan membaca CSV di commit `f8f0470ec5631e446428bfe0c00904a38344c923`. Daftar 53 CSV aktif persis cocok dengan seluruh entri `PASS_KANDIDAT` pada [audit per rekaman](../05_AUDIT_REPORT/02_PER_RECORD_AUDIT.csv) dan seluruh nama file pada [metadata](../05_AUDIT_REPORT/09_METADATA_TEMPLATE.csv). Sebanyak 17 file karantina cocok dengan [log eksklusi](../05_AUDIT_REPORT/02B_EXCLUDED_RECORDS_LOG.csv).

| Label | Skenario | Kandidat | Baris sensor |
| --- | --- | ---: | ---: |
| NORMAL | TIDAK_ADA | 27 | 13.500 |
| BERISIKO | PENGEREMAN | 8 | 4.000 |
| BERISIKO | AKSELERASI | 7 | 3.500 |
| BERISIKO | SUDDEN_LANE_CHANGE | 8 | 4.000 |
| BERISIKO | ZIGZAG | 3 | 1.500 |
| Total | | 53 | 26.500 |

- Distribusi biner adalah 27 NORMAL dan 26 BERISIKO. Dari 70 rekaman yang ada, 14 berstatus REVIEW dan 3 berstatus HOLD. Tidak ditemukan duplikat persis berdasarkan sinyal enam kanal pada 70 rekaman.
- Seluruh kandidat memiliki header 15 kolom yang sama, 500 baris, indeks 1–500, dan timestamp 0–9980 ms dengan selisih 20 ms. Tidak terdeteksi nilai kosong atau tak hingga pada kandidat.
- Delapan file Sudden Lane Change memakai `SUDDEN_TURN` di CSV dan `SUDDEN_LANE_CHANGE` di audit serta metadata. Persetujuan pemetaan berlaku hanya bagi delapan nama file ini.
- Metadata memuat 53 ID rekaman unik. Seluruhnya tercatat sebagai `RIDER_01`. Dua nilai `session_id` mengikuti tanggal pengambilan. Sebanyak 26 rekaman BERISIKO memiliki `event_time_estimate` berbasis sinyal, dan 27 rekaman NORMAL menggunakan `NONE`.
- Audit ulang 53 file menghasilkan status `PASS_KANDIDAT` untuk seluruhnya. Dua sampel ditandai karena magnitudo gyro di atas 3,5 rad/s, sama dengan [laporan sampel tertandai](../05_AUDIT_REPORT/03_FLAGGED_SAMPLES.csv) pada snapshot. Ukuran file aktif konsisten satu byte lebih pendek dari [inventaris awal](../05_AUDIT_REPORT/01_FILE_INVENTORY.csv) dan MD5 mentah berbeda untuk 53 file. Pemeriksaan terhadap 161 kolom audit per rekaman menghasilkan kesetaraan dalam toleransi numerik (`rtol=1e-7`, `atol=1e-10`). Penyebab selisih byte belum teridentifikasi.

## Hasil validasi Fase 2

Validator menggunakan [manifest 53 file yang disetujui](../configs/approved_recordings.csv) dengan SHA-256 dari snapshot yang diperiksa. Eksekusi `python -m scripts.validate_dataset` pada checkout tersebut menghasilkan **53 lolos, 0 ditolak, 26.500 sampel lolos**, dan **17 eksklusi tercatat**. Delapan normalisasi nama skenario eksplisit tersimpan di manifest. Validator mengekspor laporan per ID rekaman beserta path, skenario sebelum dan sesudah normalisasi, jumlah sampel, SHA-256, serta penyebab penolakan jika ada.

Persetujuan hanya berlaku pada entri yang tercantum. File tambahan memerlukan hasil audit `PASS_KANDIDAT` dan entri manifest yang disetujui. File REVIEW atau HOLD tetap dikecualikan meskipun dipindahkan keluar folder karantina dengan nama yang sama.
