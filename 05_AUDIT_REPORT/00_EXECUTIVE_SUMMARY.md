# Executive Summary — Audit & Kurasi Dataset ESP32 IMU (Pasca-Kurasi)

**Topik Penelitian:** Sistem Deteksi Perilaku Berkendara Berisiko pada Sepeda Motor Menggunakan Sensor IMU Berbasis ESP32 dan Algoritma XGBoost  
**Folder Output Audit:** [05_AUDIT_REPORT/](file:///D:/fara/skripsi/data/05_AUDIT_REPORT/)  
**Folder Karantina File Dieksklusi:** [99_EXCLUDED_HOLD_REVIEW/](file:///D:/fara/skripsi/data/99_EXCLUDED_HOLD_REVIEW/)

---

## 1. Ringkasan Dataset Aktif (Pasca-Kurasi 53 File `PASS_KANDIDAT`)

Dari **70 file CSV** awal (`35.000` sampel), sebanyak **17 file** (`3 HOLD` + `14 REVIEW`) telah dieksklusi dari folder dataset aktif ke [99_EXCLUDED_HOLD_REVIEW/](file:///D:/fara/skripsi/data/99_EXCLUDED_HOLD_REVIEW/) (tercatat di [02B_EXCLUDED_RECORDS_LOG.csv](file:///D:/fara/skripsi/data/05_AUDIT_REPORT/02B_EXCLUDED_RECORDS_LOG.csv)) atas persetujuan peneliti. Selain itu, `NORMAL_001–034` dan `BERISIKO_SUDDEN_LANE_001–003` dikonfirmasi memang tidak dipakai.

Dataset aktif kandidat training saat ini berjumlah **53 file CSV (`26.500` baris sampel)**:

| Kelas | Skenario | Folder Aktif | Kolom `scenario` di CSV | Tersedia (Bersih) | Total Sampel | Target Skripsi | Kekurangan |
|---|---|---|---:|---:|---:|---:|---:|
| `NORMAL` | `TIDAK_ADA` | `data normal/` | `TIDAK_ADA` | **27** | 13.500 | 60 | **-33** |
| `BERISIKO` | `PENGEREMAN` | `data sudden brake/pengereman/` | `PENGEREMAN` | **8** | 4.000 | 15 | **-7** |
| `BERISIKO` | `AKSELERASI` | `data sudden aksel/akselerasi/` | `AKSELERASI` | **7** | 3.500 | 15 | **-8** |
| `BERISIKO` | `SUDDEN_LANE_CHANGE` | `data sudden lane/sudden lane/` | `SUDDEN_TURN` *(legacy)* | **8** | 4.000 | 15 | **-7** |
| `BERISIKO` | `ZIGZAG` | `data zigzag/zigzag/` | `ZIGZAG` | **3** | 1.500 | 15 | **-12** |
| **TOTAL** | — | — | — | **53** | **26.500** | **120** | **-67** |

---

## 2. Kondisi Teknis Dataset Aktif (53/53 Lolos Teknis & Pola Sinyal)

- **Integritas CSV:** 53/53 file memiliki 15 kolom standar, `500` baris, `sample_index` `1`–`500`, `elapsed_ms` `0`–`9980 ms` (`dt = 20 ms`, `0` interval meleset), `0` missing/NaN/Inf/all-zero, `0` lonjakan akselerasi >3G, dan hanya 2 sampel tunggal gyro sedikit di atas 3,5 rad/s (`3,63 rad/s` pada `SUDDEN_LANE_009` dan `3,55 rad/s` pada `ZIGZAG_002`).
- **Kalibrasi Gyroscope:** Selisih `gyro_raw_rads - gyro_cal_rads` konsisten matematis di 53/53 file (`max ptp = 0,00001 rad/s`).
- **Kalibrasi Accelerometer:** Norma vektor rata-rata `||mean(a)||` berpusat di `~9,81 m/s²`, mengindikasikan kuat kalibrasi 6-posisi aktif dengan kemiringan pasang pitch konsisten ~`-7°` s.d. `-8°`.
- **Catatan Nomenklatur `SUDDEN_LANE_CHANGE`:** Ke-8 file `BERISIKO_SUDDEN_LANE_*` aktif memiliki pola fisik perpindahan jalur satu manuver (yaw neto sekitar `0°`), namun kolom `scenario` di dalam CSV lama masih tertulis `SUDDEN_TURN`.

---

## 3. Pembaruan Firmware ESP32 yang Sudah Diterapkan

Berdasarkan persetujuan peneliti, [kode pengambilan dataset.ino](file:///D:/fara/skripsi/data/kode%20pengambilan%20dataset.ino) telah diperbarui:
1. Shortcut `[5]` diubah dari `SUDDEN_TURN` ke **`SUDDEN_LANE_CHANGE`** (`/BERISIKO_SUDDEN_LANE`, prefix `BERISIKO_SUDDEN_LANE`).
2. Format penamaan file diselaraskan ke **`PREFIX_NNN_YYYYMMDD_HHMMSS.csv`** (dan fallback `UPTIME_XXXXXXs`) dengan nomor urut otomatis per folder via `getNextRecordIndex()`.
3. Setiap rekaman kini otomatis menulis file sidecar **`.meta.json`** berisi `accel_bias_mps2`, `accel_scale`, `gyro_bias_rads`, `i2c_clock_hz`, dan `missed_samples` tanpa mengubah skema 15 kolom CSV.
4. `ArduinoOTA.handle()` dinonaktifkan selama `systemState == RECORDING`.

---

## 4. Langkah Berikutnya

1. **Lengkapi [09_METADATA_TEMPLATE.csv](file:///D:/fara/skripsi/data/05_AUDIT_REPORT/09_METADATA_TEMPLATE.csv)** (sekarang berisi tepat 53 baris kandidat training) terutama `rider_id`, `sensor_mount_position`, `sensor_orientation`, `road_condition`, dan `event_time_estimate`.
2. **Compile & upload firmware terbaru** ke ESP32, lalu kumpulkan kekurangan **67 rekaman** dari 3 pengendara (prioritas utama: `ZIGZAG` +12, `AKSELERASI` +8, `PENGEREMAN` +7, `SUDDEN_LANE_CHANGE` +7, `NORMAL` +33).
3. **Jalankan ulang [audit_dataset.py](file:///D:/fara/skripsi/data/05_AUDIT_REPORT/audit_dataset.py)** setiap selesai sesi pengambilan data baru sebelum masuk ke tahap ekstraksi fitur & pelatihan XGBoost.
