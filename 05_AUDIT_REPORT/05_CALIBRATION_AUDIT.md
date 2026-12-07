# Audit Kalibrasi Accelerometer dan Gyroscope

**Sumber Referensi:**
- Firmware: [kode pengambilan dataset.ino](file:///D:/fara/skripsi/data/kode%20pengambilan%20dataset.ino)
- Rekap Metrik Kalibrasi: [02_PER_RECORD_AUDIT.csv](file:///D:/fara/skripsi/data/05_AUDIT_REPORT/02_PER_RECORD_AUDIT.csv)

---

## 1. Audit Kalibrasi Gyroscope (Pra-Rekaman)

### A. Implementasi pada Firmware
- Firmware mengambil **150 sampel** pada `50 Hz` (~3 detik saat sensor diam) sebelum setiap rekaman melalui `startCalibration()` dan `processCalibration()` ([L1151–1259](file:///D:/fara/skripsi/data/kode%20pengambilan%20dataset.ino#L1151-L1259)).
- Rata-rata bias (`gyroBiasX`, `gyroBiasY`, `gyroBiasZ`) dihitung dalam satuan `rad/s`, bukan LSB ADC mentah.
- Saat menyimpan CSV (`saveDataset()`, [L1465–1467](file:///D:/fara/skripsi/data/kode%20pengambilan%20dataset.ino#L1465-L1467)):
  - Kolom `gyro_*_raw_rads` berisi pembacaan sesudah konversi ke `rad/s` (`raw / 65.5 * pi/180`) sebelum pengurangan bias.
  - Kolom `gyro_*_cal_rads` dihitung sebagai `gyro_*_raw_rads - gyroBias*`.
- Flag `calibrationReady` di-reset menjadi `false` pada `startRecording()` dan `finishRecording()`, memaksa operator melakukan kalibrasi ulang gyroscope sebelum setiap rekaman baru.

### B. Verifikasi Matematis pada 70 File CSV Aktual
Dengan menghitung `bias_est = gyro_*_raw_rads - gyro_*_cal_rads` untuk seluruh 500 baris pada masing-masing dari 70 file CSV:

| Sumbu Gyroscope | Mean Bias (rad/s) | Std Dev Antar-Rekaman | Min (rad/s) | Median (rad/s) | Max (rad/s) | Max Peak-to-Peak Intra-Rekaman |
|---|---:|---:|---:|---:|---:|---:|
| **Gyro X** | `-0.111782` | `0.004101` | `-0.121780` | `-0.111375` | `-0.098410` | `0.000010` |
| **Gyro Y** | `-0.017098` | `0.003913` | `-0.030041` | `-0.017239` | `-0.005271` | `0.000010` |
| **Gyro Z** | `+0.004062` | `0.000592` | `+0.002805` | `+0.003945` | `+0.005251` | `0.000010` |

**Temuan Kunci:**
1. **Konsistensi Matematis 100% (70/70 file):** Selisih `raw - cal` konstan sepanjang 500 baris di setiap rekaman (`max_ptp = 0.000010 rad/s`, yang semata-mata berasal dari pembulatan 5 angka desimal `%.5f` saat penulisan CSV).
2. **Perubahan Bias Antar-Rekaman Konsisten dengan Fisik MEMS:** Nilai bias sedikit bergeser sesuai suhu/sesi (`-0.122` s.d. `-0.098 rad/s` pada X; `-0.030` s.d. `-0.005 rad/s` pada Y; `+0.0028` s.d. `+0.0053 rad/s` pada Z), membuktikan kalibrasi gyroscope **benar-benar dijalankan ulang** secara dinamis antar-rekaman dan bukan konstanta statis.
3. **Peringatan Metodologis:** Jika salah satu rekaman dikalibrasi saat motor/tangan sempat sedikit bergoyang selama 3 detik kalibrasi, bias yang terekam akan menggeser seluruh kurva `gyro_*_cal_rads`. Namun pada seluruh 70 file, variasi bias antar-rekaman sangat kecil (`std <= 0.0041 rad/s`), menandakan tidak ada kalibrasi gagal saat bergerak.

---

## 2. Audit Kalibrasi Accelerometer (Six-Position Calibration)

### A. Implementasi dan Celah Auditabilitas
- Firmware referensi menggunakan model koreksi per sumbu dari NVS (`"mpu6050cal"`):
  $$a_{\text{koreksi}} = \frac{a_{\text{ukur}} - \text{bias}}{\text{faktor\_skala}}$$
- Parameter referensi terakhir yang diketahui:
  - `Bias`: `X = 0.230450 m/s²`, `Y = -0.082959 m/s²`, `Z = -0.481035 m/s²`
  - `Scale`: `X = 1.003755`, `Y = 1.002045`, `Z = 1.003235`
- **Celah Dokumentasi:** Tidak ada kolom atau header pada file CSV (maupun log sesi) yang menuliskan apakah kalibrasi 6 posisi aktif atau nilai bias/skala berapa yang dipakai saat masing-masing dari 70 rekaman diambil.

### B. Pengujian Forensik Gravitasi pada 70 File CSV
Secara fisika, untuk rekaman berkendara di jalan yang relatif datar selama 10 detik, norma vektor rata-rata percepatan `||mean(a)|| = sqrt(mean(ax)² + mean(ay)² + mean(az)²)` harus mendekati percepatan gravitasi standar `g = 9.80665 m/s²` (berbeda dengan rata-rata magnitudo `mean(||a||)` yang ikut naik akibat varians getaran).

Hasil perbandingan antara nilai `accel_*_mps2` pada CSV dengan rekonstruksi apabila kalibrasi 6-posisi referensi dibalikkan (`a_raw = a_cal * scale + bias`):

| Metrik (70 Rekaman) | Nilai Langsung dari CSV (`||mean(a)||`) | Estimasi Jika Tanpa Kalibrasi 6-Posisi | Gravitasi Referensi |
|---|---:|---:|---:|
| **Mean** | `9.7968 m/s²` | `9.3233 m/s²` | `9.80665 m/s²` |
| **Median** | `9.8115 m/s²` | `9.3384 m/s²` | `9.80665 m/s²` |
| **Q1 – Q3** | `9.7663 – 9.8585 m/s²` | `9.2892 – 9.3868 m/s²` | — |
| **Min – Max** | `9.2710 – 9.9878 m/s²` | `8.7870 – 9.5224 m/s²` | — |

**Catatan pada nilai minimum (`9.2710 m/s²`):** Nilai terendah hanya muncul pada `NORMAL_055` (`9.2769 m/s²`) dan `NORMAL_056` (`9.2710 m/s²`) yang mengalami osilasi pitch 4–9 Hz ekstrem (rata-rata `cos(theta) < 1` menurunkan komponen vertikal rata-rata). Di luar kasus tersebut, hampir seluruh rekaman berada di kisaran `9.69 – 9.99 m/s²`.

**Kesimpulan Audit Kalibrasi Accelerometer:**
1. **Indikasi Kuat Aktifnya Kalibrasi:** Secara statistik, nilai `||mean(a)||` berpusat sangat dekat pada `9.81 m/s²` (median `9.8115 m/s²`). Jika kalibrasi 6-posisi tidak aktif (khususnya koreksi bias Z sebesar `-0.481035 m/s²`), maka norma vektor gravitasi akan turun jauh menjadi ~`9.34 m/s²`. Oleh karena itu, sangat kuat terindikasi bahwa **kalibrasi 6-posisi telah aktif** selama akuisisi seluruh 70 file pada tanggal 6–7 Desember 2026.
2. **Keterbatasan Bukti Mutlak:** Karena parameter `accelBias` dan `accelScale` tidak disimpan di CSV atau log WebSerial, kita **tidak dapat memverifikasi secara kriptografis/eksak** apakah parameter NVS tidak pernah dikalibrasi ulang di sela-sela sesi tanpa log tambahan (meskipun kestabilan `||mean(a)||` antar sesi menunjukkan konsistensi).

---

## 3. Audit Orientasi Pemasangan Sensor (Mounting Tilt & Alignment)

Berdasarkan proyeksi gravitasi statis/kuasi-statis pada skenario tanpa manuver longitudinal kuat:

| Skenario | Median `mean(ax)` | Median `mean(ay)` | Median `mean(az)` | Estimasi Sudut Pitch (`atan2(ax, az)`) | Estimasi Sudut Roll (`atan2(ay, az)`) |
|---|---:|---:|---:|---:|---:|
| **NORMAL (`TIDAK_ADA`)** | `-1.331 m/s²` | `+0.019 m/s²` | `+9.716 m/s²` | **`-7.86°`** (`-10.57°` s.d. `-5.65°`) | **`+0.11°`** (`-0.57°` s.d. `+1.44°`) |
| **SUDDEN_LANE_CHANGE** | `-1.187 m/s²` | `+0.195 m/s²` | `+9.765 m/s²` | **`-6.92°`** | **`+1.13°`** |
| **ZIGZAG** | `-1.173 m/s²` | `+0.066 m/s²` | `+9.716 m/s²` | **`-6.84°`** | **`+0.39°`** |
| **AKSELERASI** | `-0.672 m/s²` | `+0.233 m/s²` | `+9.777 m/s²` | `-3.93°` *(bergeser positif)* | `+1.36°` |
| **PENGEREMAN** | `-2.085 m/s²` | `-0.017 m/s²` | `+9.549 m/s²` | `-12.32°` *(bergeser negatif)* | `-0.10°` |

**Implikasi Teknis Penting:**
1. **Offset Kemiringan Pemasangan ~7°–8° pada Sumbu Pitch:** Pada kondisi normal, `accel_x` memiliki rata-rata sekitar `-1.2` hingga `-1.4 m/s²` dan `accel_z` sekitar `+9.7 m/s²`. Ini menunjukkan modul sensor terpasang agak miring ke bawah/belakang sekitar `~7°–8°` terhadap bidang horizontal jalan (atau dipengaruhi posisi suspensi/stang/bodi saat dikendarai).
2. **Konsistensi Orientasi Lintas Sesi:** Kemiringan pitch dasar (`~ -7°` s.d. `-8°`) dan roll dasar (`~0°` s.d. `+1°`) konsisten antara pengambilan data 6 Desember 2026 (`NORMAL`, `ZIGZAG`, `AKSELERASI`, `PENGEREMAN` 001–006) dan 7 Desember 2026 (`PENGEREMAN` 007–009, `SUDDEN_LANE` 004–014).
3. **Verifikasi Konvensi Tanda Sumbu & Posisi Pemasangan:**
   - Pada `PENGEREMAN`, `accel_x` turun tajam menjadi `-7,18` s.d. `-8,75 m/s²` (perlambatan mengarah ke `-X`).
   - Pada `AKSELERASI`, `accel_x` naik menjadi `+1,32` s.d. `+2,56 m/s²` (percepatan maju mengarah ke `+X`).
   - Peneliti telah mengonfirmasi secara langsung bahwa modul terpasang di **jok belakang** dengan orientasi **`+X` ke depan, `+Y` ke kiri, dan `+Z` ke atas** (serta sumber daya `powerbank_USB`). Konvensi tanda pada sinyal accelerometer dan gyroscope (`gyro_z > 0` = yaw ke kiri, `gyro_z < 0` = yaw ke kanan) sepenuhnya selaras dengan orientasi fisik tersebut.
4. **Keterbatasan Kalibrasi Per Sumbu:** Kalibrasi 6-posisi hanya mengoreksi bias dan faktor skala per sumbu, **tidak mengoreksi cross-axis misalignment maupun kemiringan pemasangan 7°–8°**. Jika pada pengambilan data berikutnya posisi/sudut pemasangan sensor berubah drastis, baseline `accel_x` (`-1.3 m/s²`) akan bergeser dan dapat memengaruhi threshold/fitur berbasis nilai mentah `mean(accel_x)`.
