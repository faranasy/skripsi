# Product Requirements Document (PRD)
## Sistem Deteksi Perilaku Berkendara Berisiko pada Sepeda Motor Menggunakan Sensor IMU Berbasis ESP32 dan Algoritma XGBoost

**Versi Dokumen:** 1.1  
**Tanggal:** 7 Desember 2026  
**Repositori:** `https://github.com/faranasy/skripsi`  
**Status Proyek:** Tahap 1 (Audit & Kurasi 53 File `PASS_KANDIDAT`) Selesai — Memulai Uji Coba Training XGBoost Mode 53 File Layak

---

## 1. Ringkasan Eksekutif & Tujuan Produk

Penelitian skripsi ini membangun sistem akuisisi data gerak sepeda motor berbasis mikrokontroler **ESP32** dan sensor Inertial Measurement Unit (**MPU6050**) untuk mengklasifikasikan perilaku berkendara **NORMAL** dan **BERISIKO** menggunakan algoritma **XGBoost**.

Sistem dirancang murni berbasis sensor inersia (**IMU-only**: accelerometer 3-sumbu dan gyroscope 3-sumbu) tanpa bergantung pada sensor kecepatan eksternal maupun GPS, sehingga fokus klasifikasi berada pada dinamika percepatan dan rotasi kendaraan saat bermanuver.

### Tujuan Utama
1. Menyediakan perangkat keras & firmware akuisisi data IMU yang sinkron, terkalibrasi, deterministik (`50 Hz`, `10 detik`, `500 sampel`), dan memiliki mekanisme penolakan data cacat (*fail-closed*).
2. Membangun dataset berlabel yang teraudit secara teknis dan perilaku untuk 2 kelas utama dan 4 sub-skenario berisiko.
3. Menghasilkan pipeline ekstraksi fitur deret waktu dan model klasifikasi **XGBoost** yang bebas dari *data leakage* dan *label noise*.

### Di Luar Ruang Lingkup (*Out of Scope*)
- Estimasi kecepatan kendaraan absolut (`km/h`) atau pelacakan lokasi GPS.
- Penggunaan nilai temperatur sensor (`temp_C`) sebagai fitur klasifikasi (temperatur hanya untuk diagnostik kesehatan sensor).
- Deteksi tabrakan (*crash detection*) atau intervensi aktif pada sistem kendali motor.

---

## 2. Taksonomi Kelas & Definisi Operasional Perilaku

Sistem mengklasifikasikan dua kelas utama (**NORMAL** dan **BERISIKO**), dengan empat skenario perilaku pada kelas **BERISIKO**:

| Kelas | Kode Skenario | Definisi Operasional | Karakteristik Sinyal Fisik (`+X` depan, `+Y` kiri, `+Z` atas) |
|---|---|---|---|
| `NORMAL` | `TIDAK_ADA` | Berkendara wajar dan stabil tanpa manuver mendadak | `accel_x` relatif stabil di sekitar baseline pemasangan (`~ -1,3 m/s²`), `gyro_z` tenang (`std <= 0,11 rad/s`) |
| `BERISIKO` | `PENGEREMAN` | Pengereman mendadak (*Sudden Braking*) — perlambatan longitudinal cepat dan kuat | Pulsa negatif tajam pada `accel_x` (terukur hingga `-7,18` s.d. `-8,75 m/s²` pada data teraudit) |
| `BERISIKO` | `AKSELERASI` | Akselerasi mendadak (*Sudden Acceleration*) — peningkatan laju maju cepat | Kenaikan positif tajam pada `accel_x` (terukur `+1,32` s.d. `+2,56 m/s²` pada data teraudit) |
| `BERISIKO` | `SUDDEN_LANE_CHANGE` | Perpindahan jalur mendadak (*Sudden Lane Change*) — pindah dari jalur awal ke jalur lain dalam satu manuver | Satu pulsa S-curve pada `gyro_z` (`ptp 0,94–1,72 rad/s`) & `gyro_x`, percepatan lateral `accel_y`, namun sudut yaw neto tetap mendekati `0°` (`-5,5°` s.d. `+6,6°`) |
| `BERISIKO` | `ZIGZAG` | Gerakan zig-zag — perubahan arah kiri-kanan secara bergantian dan berulang | Osilasi periodik `gyro_z` (`ptp 2,49–2,98 rad/s`), `gyro_x`, dan `accel_y` dengan `5–8` transisi arah dalam 10 detik |

### Aturan Penamaan Konsisten
- `SUDDEN_LANE_CHANGE` **tidak sama** dengan `SUDDEN_TURN` (belok persimpangan ~90°) dan **tidak sama** dengan `ZIGZAG`.
- Seluruh akuisisi baru wajib menggunakan label skenario `SUDDEN_LANE_CHANGE` dan folder `/BERISIKO_SUDDEN_LANE` (nomenklatur lama `SUDDEN_TURN` telah dihentikan di firmware).

---

## 3. Arsitektur Sistem & Spesifikasi Hardware–Firmware

### 3.1 Konfigurasi Perangkat Keras
- **Mikrokontroler:** ESP32.
- **Sensor IMU:** MPU6050 (`SDA = GPIO32`, `SCL = GPIO33`), bus I2C `400 kHz`, timeout `5 ms`.
- **Konfigurasi MPU6050:** Accelerometer `±8 G` (`4096 LSB/g`), Gyroscope `±500 °/s` (`65,5 LSB/dps`), DLPF `21 Hz`.
- **Penyimpanan:** Modul microSD via SPI (`CS = GPIO13`, `SCK = GPIO18`, `MISO = GPIO19`, `MOSI = GPIO23`, clock `4 MHz`).
- **Catu Daya & Pemasangan Aktual:** Powerbank USB (`powerbank_USB`), modul terpasang pada **jok belakang** dengan orientasi **`+X` ke depan, `+Y` ke kiri, `+Z` ke atas** (memiliki kemiringan pitch alami sekitar `-7°` s.d. `-8°`).
- **Antarmuka Kendali:** Wi-Fi Access Point (`ESP32-Skripsi`), WebSerial (`/webserial`), Web OTA (`/update`), dan USB Serial (`115200 baud`).

### 3.2 Arsitektur Akuisisi Firmware (`kode pengambilan dataset.ino`)
1. **Pra-Pemeriksaan (`uji_sensor`):** 100 pembacaan diam untuk memastikan komunikasi I2C 14-byte *burst read*, bebas saturasi ADC (`|raw| < 32760`), bebas nilai 6-kanal nol simultan, dan temperatur berada pada `-40..+85 °C`.
2. **Kalibrasi Accelerometer 6 Posisi (`[0]`):** Dilakukan saat awal/perubahan modul pada 6 orientasi (`+X, -X, +Y, -Y, +Z, -Z` menghadap ke atas, masing-masing 150 sampel). Model koreksi $a_{\text{kor}} = (a_{\text{ukur}} - \text{bias}) / \text{skala}$ disimpan permanen di NVS ESP32 (`mpu6050cal`).
3. **Kalibrasi Gyroscope Pra-Rekaman (`[1]`):** Wajib dijalankan sebelum setiap rekaman (150 sampel / ~3 detik saat sensor diam) untuk menghitung `gyroBiasX/Y/Z`.
4. **Perekaman Non-Blocking (`50 Hz` / `20 ms` / `10 s`):** 500 sampel ditampung di buffer RAM (`SampleData dataBuffer[500]`) tanpa lalu lintas WebSerial selama perekaman berlangsung.
5. **Validasi Fail-Closed & Penyimpanan:** File hanya ditulis ke microSD jika `sampleCount == 500`, `missedSamples == 0`, `readErrors == 0`, `rangeErrors == 0`, dan `tempWarnings == 0`. Setiap file CSV disertai file sidecar `.meta.json` yang mencatat parameter kalibrasi NVS dan bias gyroscope.

---

## 4. Persyaratan Data, Audit Kualitas, & Status Dataset

### 4.1 Skema Data CSV (15 Kolom)
| Kolom | Satuan | Peran dalam Sistem |
|---|---|---|
| `sample_index`, `elapsed_ms` | —, ms | Validasi urutan (`1..500`) & interval (`0..9980 ms`, Δt `20 ms`). **Bukan fitur model.** |
| `label`, `scenario` | — | Target klasifikasi biner & multi-skenario. **Bukan fitur model.** |
| `accel_x_mps2`, `accel_y_mps2`, `accel_z_mps2` | m/s² | **Fitur utama** percepatan 3-sumbu (sudah terkoreksi 6-posisi). |
| `gyro_x_raw_rads`, `gyro_y_raw_rads`, `gyro_z_raw_rads` | rad/s | Kecepatan sudut dalam rad/s sebelum pengurangan bias (diagnostik kalibrasi). |
| `gyro_x_cal_rads`, `gyro_y_cal_rads`, `gyro_z_cal_rads` | rad/s | **Fitur utama** kecepatan sudut 3-sumbu setelah pengurangan bias. |
| `temp_C`, `temp_valid` | °C, bool | Diagnostik kesehatan sensor saja. **Dilarang masuk ke fitur XGBoost.** |

### 4.2 Status Kurasi Dataset Saat Ini
Dari 70 rekaman awal yang diaudit oleh `05_AUDIT_REPORT/audit_dataset.py`, **17 rekaman** (`3 HOLD` akibat osilasi pitch ekstrem 4–9 Hz pada sesi `2026-12-06 22:54–22:56`, dan `14 REVIEW` akibat lonjakan jalan/gangguan) telah dipindahkan ke `99_EXCLUDED_HOLD_REVIEW/`. Sisa **53 rekaman bersih (`PASS_KANDIDAT`)** siap menjadi kandidat dataset:

| Skenario | Tersedia (Bersih) | Sampel (50 Hz) | Target Rancangan | Kekurangan |
|---|---:|---:|---:|---:|
| `NORMAL` (`TIDAK_ADA`) | 27 | 13.500 | 60 | -33 |
| `PENGEREMAN` | 8 | 4.000 | 15 | -7 |
| `AKSELERASI` | 7 | 3.500 | 15 | -8 |
| `SUDDEN_LANE_CHANGE` | 8 | 4.000 | 15 | -7 |
| `ZIGZAG` | 3 | 1.500 | 15 | -12 |
| **TOTAL** | **53** | **26.500** | **120** | **-67** |

Seluruh metadata rekaman bersih terdokumentasi di `05_AUDIT_REPORT/09_METADATA_TEMPLATE.csv` (termasuk `rider_id = RIDER_01`, `sensor_mount_position = jok_belakang`, `power_source = powerbank_USB`, dan estimasi waktu kejadian berbasis sinyal).

---

## 5. Persyaratan Pipeline Machine Learning (XGBoost)

### 5.1 Mode Training Awal: Uji Coba 53 File `PASS_KANDIDAT`
Sebelum pengambilan sisa 67 rekaman selesai, sistem menjalankan **Mode Training Baseline 53 File** dengan ketentuan ketat berikut:
- **Sumber Data Tunggal:** Hanya menggunakan 53 file yang berstatus `PASS_KANDIDAT` pada `05_AUDIT_REPORT/02_PER_RECORD_AUDIT.csv` (`NORMAL=27`, `PENGEREMAN=8`, `AKSELERASI=7`, `SUDDEN_LANE_CHANGE=8`, `ZIGZAG=3`). Seluruh 17 file di `99_EXCLUDED_HOLD_REVIEW/` wajib dikecualikan.
- **Pelabelan Window Berbasis `event_time_estimate`:** Membaca kolom `event_time_estimate` dari `05_AUDIT_REPORT/09_METADATA_TEMPLATE.csv` agar window pra-manuver yang tenang pada file `BERISIKO` tidak salah dilabeli `BERISIKO` (minimal overlap `>= 50%` dengan rentang kejadian untuk mendapat label skenario berisiko; window tenang pra-kejadian diberi label `NORMAL` atau dieksklusi sesuai mode).
- **Validasi Silang Anti-Leakage:** Seluruh 53 file berasal dari `RIDER_01`, sehingga pembagian fold wajib berbasis `record_id` menggunakan **`StratifiedGroupKFold`**:
  - Klasifikasi multi-skenario (5 kelas): `n_splits = 3` (mengikuti batas `ZIGZAG = 3` rekaman agar setiap *test fold* memuat minimal 1 rekaman `ZIGZAG`).
  - Klasifikasi biner (`NORMAL` vs `BERISIKO`): `n_splits = 5`.
- **Penanganan Ketimpangan Kelas:** Menggunakan pembobotan sampel seimbang (`sample_weight`) saat training XGBoost karena distribusi belum merata (`NORMAL=27` vs `ZIGZAG=3`).
- **Status Ilmiah Hasil:** Metrik pada mode 53 file diposisikan sebagai **baseline awal (*proof-of-concept*)**, bukan hasil final skripsi sebelum dataset mendekati target 120 rekaman.

### 5.2 Spesifikasi Pipeline Fitur & Evaluasi XGBoost
1. **Ekstraksi Fitur:** Ekstraksi fitur statistik, distribusi, energi, dan frekuensi dari 6 kanal IMU (`accel_x/y/z`, `gyro_x/y/z_cal`) serta magnitudo `accel_mag` dan `gyro_mag`:
   - Longitudinal: `mean`, `min`, `max`, `p5`, `p95`, `range` (termasuk nilai terhalus MA 0,5 s).
   - Lateral & Rotasi: `std`, `rms`, `peak-to-peak`, `Signal Magnitude Area (SMA)`, `energy`, `skewness`, `kurtosis`.
   - Pembeda `SUDDEN_LANE_CHANGE` vs `ZIGZAG`: jumlah transisi arah `gyro_z`, integral yaw neto, energi spektral `gyro_z` pada pita manuver (`0,2–1,5 Hz`).
2. **Strategi Sliding Window & Anti-Label Noise:**
   - Panjang window yang direkomendasikan: **`2,5–3,0 detik` (`125–150 sampel`)** dengan **overlap `50%`**.
   - Pada rekaman `PENGEREMAN`, `AKSELERASI`, dan `SUDDEN_LANE_CHANGE`, 40%–60% detik awal adalah berkendara stabil sebelum manuver dimulai. Window pra-manuver **tidak boleh** otomatis dilabeli `BERISIKO`; pelabelan window harus mengacu pada `event_time_estimate`.
3. **Pembagian Data Anti-Leakage:**
   - Seluruh window dari satu file wajib tetap berada pada satu kelompok (`record_id`) menggunakan **`StratifiedGroupKFold`** (atau **Leave-One-Subject-Out / `GroupKFold(groups=rider_id)`** apabila data multi-pengendara ditambahkan).
4. **Kriteria Evaluasi Model:**
   - Evaluasi menggunakan **Accuracy**, **Precision**, **Recall**, **F1-score (macro dan per-kelas)**, serta **Confusion Matrix** pada test fold yang terpisah penuh di level rekaman/pengendara.

---

## 6. Kebutuhan Fungsional & Non-Fungsional

### Kebutuhan Fungsional (FR)
- **FR-1:** Firmware mampu mengkalibrasi accelerometer (6-posisi NVS) dan gyroscope (pra-rekaman 3 detik) serta menolak perekaman jika kalibrasi belum dilakukan.
- **FR-2:** Firmware mampu merekam 500 sampel pada 50 Hz ke buffer RAM, menuliskannya dalam format CSV standar 15 kolom beserta sidecar `.meta.json` dengan penomoran otomatis `PREFIX_NNN_YYYYMMDD_HHMMSS`.
- **FR-3:** Script `audit_dataset.py` mampu mengaudit CSV secara rekursif (termasuk ZIP bersarang), mendeteksi pelanggaran batas fisik/timestamp, menghasilkan grafik diagnostik, dan memelihara isian metadata yang sudah ada.
- **FR-4:** Pipeline ML (tahap selanjutnya) mampu memproses dataset terkurasi menjadi fitur berjendela dan melatih model klasifikasi XGBoost (biner `NORMAL` vs `BERISIKO` dan/atau multi-kelas 5 skenario).

### Kebutuhan Non-Fungsional (NFR)
- **NFR-1 (Integritas Data):** Data mentah teraudit tidak boleh dimodifikasi/diinterpolasi diam-diam; seluruh file bermasalah harus dipisahkan ke karantina berjejak.
- **NFR-2 (Determinisme Sampling):** Jitter sampling dikendalikan oleh timer mikrodetik dan penonaktifan `ArduinoOTA.handle()` selama status `RECORDING`.
- **NFR-3 (Reproduksibilitas):** Seluruh proses audit, kurasi, dan parameter kalibrasi terdokumentasi di repositori GitHub.

---

## 7. Roadmap & Manajemen Risiko

| Fase | Aktivitas | Status |
|---|---|---|
| **Fase 1: Akuisisi Awal & Audit** | Audit 70 file awal, karantina 17 file `HOLD`/`REVIEW`, pengisian metadata 53 file bersih, pembaruan firmware `.ino` | **Selesai** |
| **Fase 2: Uji Coba Training XGBoost (Mode 53 File)** | Implementasi ekstraksi fitur, windowing berbasis `event_time_estimate`, dan training baseline XGBoost pada 53 file `PASS_KANDIDAT` | **Berjalan** |
| **Fase 3: Pelengkapan Dataset & Re-Training** | Compile/upload firmware baru ke ESP32; ambil sisa 67 rekaman (prioritas `ZIGZAG` +12, `AKSELERASI` +8, `PENGEREMAN` +7, `SUDDEN_LANE_CHANGE` +7, `NORMAL` +33); audit ulang dan latih ulang XGBoost | **Berikutnya** |
| **Fase 4: Evaluasi Final & Penulisan Skripsi** | Analisis confusion matrix, feature importance, batasan penelitian, dan penyusunan laporan akhir | **Terjadwal** |

### Risiko Utama & Mitigasi
- **Risiko Getaran Dudukan / Jalan Rusak (seperti kasus `NORMAL_054–056`):** Pastikan modul di jok belakang terikat kencang dan bebas goyangan pitch sebelum setiap sesi pengambilan data; jalankan `audit_dataset.py` segera setelah mengambil data.
- **Risiko Ketimpangan Kelas (`ZIGZAG` baru 3 rekaman bersih):** Prioritaskan pengambilan data `ZIGZAG` dan skenario `BERISIKO` lainnya pada sesi berikutnya sebelum pelatihan model dimulai.
- **Risiko *Shortcut Learning* oleh Sesi/Suhu:** Pastikan kolom `temp_C`, `elapsed_ms`, dan ID file tidak pernah masuk ke matriks fitur pelatihan.
