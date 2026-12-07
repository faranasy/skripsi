# Evaluasi Kesiapan Dataset untuk Ekstraksi Fitur & XGBoost

**Catatan Kepatuhan:** Belum dilakukan pelatihan model XGBoost pada tahap ini sebelum seluruh hasil audit dan daftar data yang disetujui dikonfirmasi oleh peneliti.

---

## 1. Data Dictionary Format CSV Aktual

Seluruh 70 file CSV memiliki skema seragam **15 kolom** dengan 500 baris sampel per file:

| No | Nama Kolom | Tipe | Satuan | Makna & Asal pada Firmware | Fungsi dalam Pipeline ML |
|---:|---|---|---|---|---|
| 1 | `sample_index` | Integer | — | Indeks sampel berurutan `1` s.d. `500` | Validasi urutan & integritas; **BUKAN fitur** |
| 2 | `elapsed_ms` | Integer | ms | Waktu relatif sejak mulai rekam (`0` s.d. `9980`, interval `20 ms`) | Validasi frekuensi sampling & windowing; **BUKAN fitur** |
| 3 | `label` | String | — | Kelas utama (`NORMAL` atau `BERISIKO`) | Target klasifikasi biner; **BUKAN fitur** |
| 4 | `scenario` | String | — | Sub-skenario (`TIDAK_ADA`, `PENGEREMAN`, `AKSELERASI`, `SUDDEN_TURN` [legacy], `ZIGZAG`) | Target klasifikasi multi-kelas; **BUKAN fitur** |
| 5 | `accel_x_mps2` | Float | m/s² | Percepatan sumbu X (rencana: longitudinal depan) setelah koreksi 6-posisi | **FITUR UTAMA** |
| 6 | `accel_y_mps2` | Float | m/s² | Percepatan sumbu Y (rencana: lateral kiri) setelah koreksi 6-posisi | **FITUR UTAMA** |
| 7 | `accel_z_mps2` | Float | m/s² | Percepatan sumbu Z (rencana: vertikal atas) setelah koreksi 6-posisi | **FITUR UTAMA** |
| 8 | `gyro_x_raw_rads` | Float | rad/s | Kecepatan sudut X dalam `rad/s` sebelum pengurangan bias pra-rekaman | Diagnostik kalibrasi saja; **jangan digandakan** dengan versi `cal` |
| 9 | `gyro_y_raw_rads` | Float | rad/s | Kecepatan sudut Y dalam `rad/s` sebelum pengurangan bias pra-rekaman | Diagnostik kalibrasi saja |
| 10 | `gyro_z_raw_rads` | Float | rad/s | Kecepatan sudut Z dalam `rad/s` sebelum pengurangan bias pra-rekaman | Diagnostik kalibrasi saja |
| 11 | `gyro_x_cal_rads` | Float | rad/s | Kecepatan sudut X (roll) setelah pengurangan bias | **FITUR UTAMA** |
| 12 | `gyro_y_cal_rads` | Float | rad/s | Kecepatan sudut Y (pitch) setelah pengurangan bias | **FITUR UTAMA** |
| 13 | `gyro_z_cal_rads` | Float | rad/s | Kecepatan sudut Z (yaw) setelah pengurangan bias | **FITUR UTAMA** |
| 14 | `temp_C` | Float | °C | Temperatur internal chip MPU6050 | Diagnostik sensor & sesi saja; **DILARANG menjadi fitur XGBoost** |
| 15 | `temp_valid` | Integer | Boolean (0/1) | Penanda apakah `temp_C` berada pada rentang `-40..+85 °C` | Diagnostik sensor saja; **BUKAN fitur** |

---

## 2. Evaluasi Kecukupan & Keseimbangan Dataset Saat Ini (Pasca-Kurasi 53 File)

Setiap file berisi 500 baris yang merupakan **satu seri waktu berkorelasi (1 rekaman independen)**, bukan 500 sampel independen. Sebanyak 17 file bermasalah (`3 HOLD` + `14 REVIEW`) telah dikarantina ke `99_EXCLUDED_HOLD_REVIEW/`, sehingga tersisa **53 file `PASS_KANDIDAT`**:

| Kelas / Skenario | Target Rancangan | Tersedia (`PASS_KANDIDAT`) | Total Sampel | Kekurangan vs Target |
|---|---:|---:|---:|---:|
| **NORMAL (`TIDAK_ADA`)** | 60 | **27** | 13.500 | **-33** rekaman |
| **Sudden Braking (`PENGEREMAN`)** | 15 | **8** | 4.000 | **-7** rekaman |
| **Sudden Acceleration (`AKSELERASI`)** | 15 | **7** | 3.500 | **-8** rekaman |
| **Sudden Lane Change (`SUDDEN_LANE_CHANGE`)** | 15 | **8** | 4.000 | **-7** rekaman |
| **Zigzag (`ZIGZAG`)** | 15 | **3** | 1.500 | **-12** rekaman |
| **TOTAL** | **120** | **53** | **26.500** | **-67 rekaman** |

### Masalah Metodologis Utama yang Teridentifikasi:
1. **Identitas Pengendara & Sesi Tidak Tercatat (`UNKNOWN`):**
   - Rancangan awal melibatkan **3 pengendara** (masing-masing 40 rekaman: 20 NORMAL, 5 per skenario BERISIKO).
   - Pada data saat ini, `rider_id` belum tercatat sama sekali. Selain itu, berdasarkan timestamp:
     - `SUDDEN_LANE_CHANGE` (004–014) hanya diambil dalam **1 sesi singkat** (`2026-12-07 12:54–13:02`, suhu sensor `37.3–40.2 °C`).
     - `ZIGZAG` hanya tersedia **6 rekaman** dalam **1 malam** (`2026-12-06 22:56–23:35`), dan 3 di antaranya mengalami gangguan getaran pitch (`001, 003, 004`).
   - **Risiko Domain Shift / Confounding Suhu & Sesi:** Karena `SUDDEN_LANE_CHANGE` semuanya terekam di siang hari yang panas sementara `ZIGZAG` & `AKSELERASI` di malam/sore hari, memasukkan `temp_C` atau pola sesi akan menyebabkan model "curang" (*shortcut learning*). Penolakan `temp_C` sebagai fitur mutlak wajib ditegakkan.
2. **File Nomor Urut Awal Tidak Digunakan:**
   - `NORMAL_001` s.d. `NORMAL_034` dan `BERISIKO_SUDDEN_LANE_001` s.d. `003` dikonfirmasi peneliti memang tidak dipakai, dan 17 file `HOLD`/`REVIEW` telah dipindahkan ke `99_EXCLUDED_HOLD_REVIEW/`.
3. **Risiko Label Noise pada Sliding Window:**
   - Pada `PENGEREMAN`, `AKSELERASI`, dan `SUDDEN_LANE_CHANGE`, manuver berisiko hanya berlangsung **1,5–3,5 detik** di paruh kedua rekaman, sedangkan **4–5,5 detik awal adalah berkendara normal**.

---

## 3. Rancangan Ekstraksi Fitur dari Keenam Sumbu Sensor

Untuk membedakan `NORMAL` dan keempat skenario `BERISIKO` secara fisik (bukan mengandalkan noise atau suhu), fitur dirancang dari 6 kanal (`accel_x, accel_y, accel_z, gyro_x_cal, gyro_y_cal, gyro_z_cal`) serta magnitudo `accel_mag` dan `gyro_mag`:

| Kelompok Fitur | Fitur yang Direkomendasikan | Relevansi Fisik terhadap Perilaku Motor |
|---|---|---|
| **Tendensi Sentral & Ekstrem Longitudinal** | `mean`, `min`, `max`, `p5`, `p95`, `range` pada `accel_x` (dan versi *moving average* 0.5 s) | Menangkap perlambatan kuat (`PENGEREMAN`: `ax_ma_min < -7 m/s²`) dan dorongan maju (`AKSELERASI`: `ax_ma_max > +1.3 m/s²`). |
| **Dinamika Lateral & Rotasi Yaw/Roll** | `std`, `rms`, `min`, `max`, `peak-to-peak`, `p5`, `p95` pada `accel_y`, `gyro_x_cal`, `gyro_z_cal` | Memisahkan manuver lateral (`SUDDEN_LANE_CHANGE` dan `ZIGZAG`) dari gerak lurus (`NORMAL`, `PENGEREMAN`, `AKSELERASI`). |
| **Pembeda Khusus Lane Change vs Zigzag** | `zero_crossing_rate` / jumlah pembalikan tanda `gyro_z_ma`, `net_yaw_integral` (`sum(gz)*dt`), energi spektral `gyro_z` (`0.2–1.5 Hz`), `gyro_z_rms` | `ZIGZAG` memiliki banyak pembalikan arah berulang (5–8 transisi dalam 10 s) dan energi periodik tinggi, sedangkan `SUDDEN_LANE_CHANGE` berpola satu gelombang S-curve dengan durasi terbatas. |
| **Bentuk Distribusi & Energi Gerak** | `skewness`, `kurtosis`, `Signal Magnitude Area (SMA)`, `energy` pada `accel` & `gyro` | Membedakan pulsa tajam terlokalisasi (`PENGEREMAN`, `SUDDEN_LANE_CHANGE`) dari kondisi stasioner (`NORMAL`) atau osilasi kontinu (`ZIGZAG`). |
| **Kontrol Gangguan Jalan (Opsional)** | Rasio energi frekuensi tinggi (`> 4 Hz`) pada `gyro_y` dan `accel_z` | Membantu model atau tahap pra-filter membedakan getaran jalan/polisi tidur pada sumbu pitch/vertikal dari manuver pengendara. |

---

## 4. Rancangan Sliding Window & Strategi Pelabelan

Apabila model nantinya digunakan untuk deteksi *near real-time* berbasis jendela waktu (bukan hanya klasifikasi 10 detik penuh):

- **Panjang Window yang Disarankan:** **`2.5 detik` (`125 sampel` @ 50 Hz)** atau **`3.0 detik` (`150 sampel`)** dengan **overlap `50%` (geser `1.25–1.5 detik` / `62–75 sampel`)**.
  - *Alasan:* Satu manuver `PENGEREMAN`, `AKSELERASI`, maupun `SUDDEN_LANE_CHANGE` berdurasi ~1,5–3,0 detik, dan pada `ZIGZAG` jendela 2,5–3,0 detik cukup menangkap minimal 1,5–2 siklus bolak-balik sehingga masih dapat dibedakan dari `SUDDEN_LANE_CHANGE`. (Window terlalu pendek seperti 0.5–1.0 detik akan membuat 1 ayunan `ZIGZAG` tampak identik dengan `SUDDEN_LANE_CHANGE`).
- **Strategi Pelabelan Window (Wajib Anti-Noise):**
  - **DILARANG** memberi label `BERISIKO` secara otomatis ke seluruh window dari file `BERISIKO`.
  - Window pada file `PENGEREMAN`, `AKSELERASI`, dan `SUDDEN_LANE_CHANGE` yang berada sepenuhnya pada segmen tenang pra-manuver (misal `t = 0–3.5 s` sebelum kejadian) harus diberi anotasi `NORMAL` atau dieksklusi dari kelas `BERISIKO` berdasarkan `event_time_estimate` / deteksi jendela kejadian tervalidasi.
  - Seluruh window yang berasal dari satu file rekaman (`record_id`) harus selalu terikat ke `record_id` asalnya.

---

## 5. Strategi Pembagian Training & Testing (Anti Data Leakage)

1. **Aturan Mutlak Grouping:** Pembagian `train/validation/test` **HARUS dilakukan pada level rekaman (`GroupKFold` / `StratifiedGroupKFold` berdasarkan `record_id`)** — atau lebih ideal pada **level pengendara (`Leave-One-Subject-Out / GroupKFold(groups=rider_id)`)** setelah metadata `rider_id` dilengkapi.
2. **Kondisi Saat Ini:** Karena `rider_id` masih `UNKNOWN` dan `ZIGZAG` bersih baru memiliki **3 rekaman** (`PASS_KANDIDAT`), **LOSO belum dapat dijalankan saat ini**.
3. **Rekomendasi Sebelum Training XGBoost:**
   - Lengkapi `09_METADATA_TEMPLATE.csv` (minimal `rider_id`, `session_id`, `road_condition`, `event_time_estimate`).
   - Tambah pengambilan data hingga mendekati target 120 rekaman dari 3 pengendara (kekurangan pasca-kurasi: `ZIGZAG` +12, `AKSELERASI` +8, `PENGEREMAN` +7, `SUDDEN_LANE_CHANGE` +7, `NORMAL` +33).
   - Evaluasi baseline dengan `StratifiedGroupKFold(n_splits=5)` berbasis `record_id` terlebih dahulu, lalu validasi akhir lintas-pengendara (`LOSO`) setelah 3 pengendara lengkap.
