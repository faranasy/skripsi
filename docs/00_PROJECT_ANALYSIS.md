# 00 — Analisis proyek

Discovery memeriksa branch `main` pada commit `f8f0470ec5631e446428bfe0c00904a38344c923`. Kebutuhan primer berasal dari [PRD v1.1](../PRD.md). Rincian kebutuhan, pilihan metodologi, dan perbedaan sumber ada di [PRD_ANALYSIS.md](PRD_ANALYSIS.md). Temuan empiris untuk CSV ada di [01_DATASET_STATUS.md](01_DATASET_STATUS.md).

## Struktur awal repository

| Lokasi | Isi |
| --- | --- |
| `PRD.md` | Spesifikasi penelitian, akuisisi, audit, dan ML |
| `kode pengambilan dataset.ino` | Firmware ESP32 untuk akuisisi MPU6050 |
| `05_AUDIT_REPORT/` | Script audit, inventaris, hasil per rekaman, log eksklusi, metadata, dan grafik |
| `data normal/`, `data sudden brake/`, `data sudden aksel/`, `data sudden lane/`, `data zigzag/` | CSV aktif menurut kategori pengambilan |
| `99_EXCLUDED_HOLD_REVIEW/` | CSV karantina |

Snapshot awal belum memuat modul ML, pengujian otomatis, atau manifest dependensi Python. Firmware berisi pengaturan I2C 400 kHz dan timeout 5 ms serta penulisan sidecar kalibrasi. Tidak ada sidecar `.meta.json` kandidat yang terlacak di snapshot.

## Lingkungan Cloud

| Komponen | Versi atau status |
| --- | --- |
| Python | 3.12.14 |
| NumPy | 2.3.5 |
| pandas | 2.2.3 |
| scikit-learn | 1.8.0 |
| PyYAML | 6.0.3 |
| joblib | 1.5.3 |
| matplotlib | 3.10.8 |
| XGBoost, pytest | Belum terpasang saat discovery |

Audit ulang dengan script repo berjalan pada 53 CSV aktif di direktori kerja terpisah dan dengan opsi `--skip-plots`. Seluruh laporan lama dan CSV mentah dipertahankan. Tidak ada pelatihan atau instalasi paket pada fase ini.

## Urutan implementasi berikutnya

1. Tetapkan daftar kandidat yang diberi izin untuk training. Fase 2 sudah memvalidasi 53 file yang disetujui dan menyediakan pelaporan file yang ditolak.
2. Implementasikan ekstraksi fitur per rekaman dan pelabelan window berbasis metadata. Tambahkan pengujian skema, normalisasi metadata, fitur, dan pencegahan leakage.
3. Jalankan baseline empat algoritma dan tuning terbatas dengan fold validasi internal. Jalankan augmentation hanya setelah baseline terverifikasi dan split ditetapkan.
4. Evaluasi false negative dan hasil tiap skenario, lalu simpan artefak model dan verifikasi inference. Tulis laporan eksperimen dari angka aktual.

Whitelist yang disetujui berasal dari 53 kandidat di repo, dengan 7 AKSELERASI dan 3 ZIGZAG. Validasi mengikat nama file, path, dan checksum ke snapshot persetujuan.
