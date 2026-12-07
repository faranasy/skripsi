# Audit Firmware ESP32 (`kode pengambilan dataset.ino`)

**File yang diaudit:** [kode pengambilan dataset.ino](file:///D:/fara/skripsi/data/kode%20pengambilan%20dataset.ino) (1.910 baris)  
**Status Modifikasi:** Tidak diubah (read-only sesuai aturan audit).

---

## 1. Ringkasan Konfigurasi Aktual Firmware

Berdasarkan inspeksi langsung terhadap kode sumber `kode pengambilan dataset.ino`, berikut konfigurasi perangkat keras dan akuisisi aktual:

| Parameter | Nilai pada Firmware | Baris Referensi | Kesesuaian dengan Spesifikasi Referensi |
|---|---|---|---|
| **Pin MPU6050** | `SDA_PIN = 32`, `SCL_PIN = 33` | L36–37 | Sesuai |
| **Pin microSD (SPI)** | `CS = 13`, `SCK = 18`, `MISO = 19`, `MOSI = 23` (4 MHz) | L40–43, L753 | Sesuai |
| **I2C Clock & Timeout** | `400000 Hz` (400 kHz), timeout `5 ms` | L61–62, L570–571 | Sesuai |
| **Alamat I2C MPU6050** | Deteksi otomatis `0x68` atau `0x69` | L576–582 | Sesuai |
| **Rentang Accelerometer** | `MPU6050_RANGE_8_G` (±8 G; `4096.0 LSB/g`) | L71, L590 | Sesuai |
| **Rentang Gyroscope** | `MPU6050_RANGE_500_DEG` (±500 °/s; `65.5 LSB/dps`) | L72, L591 | Sesuai |
| **DLPF Bandwidth** | `MPU6050_BAND_21_HZ` (21 Hz) | L592 | Sesuai |
| **Sampling & Durasi** | `50 Hz`, period `20000 µs` (20 ms), durasi `10 s`, target `500` sampel | L49–52 | Sesuai |
| **Buffer RAM** | `SampleData dataBuffer[500]` (~16 KB RAM), tulis SD setelah selesai | L130, L1383–1529 | Sesuai |
| **Kalibrasi Accel 6 Posisi** | NVS namespace `"mpu6050cal"`, 150 sampel/posisi, `a_kor = (a - bias) / scale` | L86–90, L885–1102, L1364–1366 | Sesuai |
| **Kalibrasi Gyroscope** | 150 sampel (~3 s) wajib sebelum setiap rekaman (`calibrationReady` di-reset) | L56, L1151–1259, L1333, L1557 | Sesuai |
| **Log Progres** | Hanya ke `Serial` USB saat `RECORDING` | L1597–1607 | Sesuai |
| **Batas Diagnostik Suhu** | `-40.0 °C` s.d. `+85.0 °C` (bukan fitur model) | L78–79, L552–555 | Sesuai |

---

## 2. Konflik Kritis Antara Firmware di Workspace dan 70 File CSV Aktual

Audit forensik menemukan **tiga bukti kuat** bahwa 70 file CSV yang saat ini ada di workspace **tidak dihasilkan oleh versi persis `kode pengambilan dataset.ino` yang ada di folder**, melainkan oleh versi firmware sebelumnya atau yang telah dimodifikasi sebagian:

1. **Pola Penamaan File Berbeda:**
   - Pada `kode pengambilan dataset.ino` (L863, L1417–1424), `createWaktuTanggalToken()` menghasilkan format `HHMMSS_YYYYMMDD` (misal `NORMAL_160942_20261206.csv`) tanpa nomor urut 3 digit, dan fallback tanpa jam menghasilkan `T0000213000_NO_DATE`.
   - Sebaliknya, seluruh 70 CSV di workspace menggunakan format `PREFIX_NNN_YYYYMMDD_HHMMSS.csv` (contoh: `NORMAL_035_20261206_160942.csv`), dan satu file tanpa jam bernama `NORMAL_054_UPTIME_000213s.csv`.
2. **Timestamp `elapsed_ms` Terkuantisasi Sempurna (Zero Jitter):**
   - Pada `kode pengambilan dataset.ino` (L1361), firmware menghitung `sample.elapsedMs = (nowUs - recordStartUs) / 1000UL;` (pembagian bulat mikrodetik aktual). Karena ada latensi loop/Wi-Fi/I2C, nilai aktual `elapsedMs` pada implementasi ini sesekali akan menghasilkan selisih `19 ms` atau `21 ms`.
   - Namun pada **seluruh 70 file CSV**, kolom `elapsed_ms` bernilai **tepat** `0, 20, 40, ..., 9980` (`dt_min = 20 ms`, `dt_max = 20 ms`, `bad_intervals = 0` di 70/70 file). Hal ini menunjukkan firmware penghasil CSV tersebut kemungkinan menuliskan timestamp nominal terjadwal (`i * 20`), bukan `(nowUs - recordStartUs) / 1000UL`.
3. **Konflik Nomenklatur `SUDDEN_TURN` vs `SUDDEN_LANE`:**
   - Pada `kode pengambilan dataset.ino` (L216, L1256, L1650, L1800–1809), shortcut `[5]` masih menggunakan `scenario = "SUDDEN_TURN"`, folder `"/BERISIKO_SUDDEN_TURN"`, dan prefix `"BERISIKO_SUDDEN_TURN"`.
   - Pada folder `data sudden lane/sudden lane/`, nama file sudah `BERISIKO_SUDDEN_LANE_004..014_*.csv`, **tetapi** isi kolom `scenario` di dalam ke-11 file CSV tersebut masih tertulis `SUDDEN_TURN`.

---

## 3. Evaluasi Teknis Detail Komponen Firmware

### A. Pembacaan Sensor & Validasi I2C (`readMPU6050`, L498–559)
- **Kelebihan:** Menggunakan *single 14-byte burst read* mulai dari register `0x3B` (`ACCEL_XOUT_H`) dengan `Wire.endTransmission(false)` (*repeated-start*), sehingga data accel, temperatur, dan gyro berasal dari satu jendela waktu yang konsisten (*coherent snapshot*).
- **Validasi:** `isMotionRawInRange` (L477–494) menolak pembacaan jika keenam kanal mentah bernilai `0` sekaligus (`hasAnyNonZeroMotionRaw`) atau jika `abs(raw) >= 32760` (`RAW_SATURATION_LIMIT`, mencegah kliping ADC 16-bit ±32768).
- **Catatan Penting:** `setupMPU6050()` memanggil `mpu.begin()` dari library `Adafruit_MPU6050`, lalu `readMPU6050()` membaca register mentah langsung dan mengonversi dengan konstanta `4096.0f` dan `65.5f`. Kedua angka ini konsisten dengan `MPU6050_RANGE_8_G` dan `MPU6050_RANGE_500_DEG`. Namun, firmware belum memverifikasi kembali register `PWR_MGMT_1` atau `ACCEL_CONFIG`/`GYRO_CONFIG` secara eksplisit setelah *power glitch*.

### B. Penjadwalan Sampling & Penanganan `missedSamples` (L1566–1608)
- `processRecording()` memeriksa `(int32_t)(nowUs - recordNextSampleUs) >= 0` (aman terhadap *rollover* `micros()` 32-bit).
- Jika `lateness >= 20000 µs`, firmware menghitung `skipped = lateness / 20000`, menambahkannya ke `missedSamples`, dan memajukan `recordNextSampleUs` agar tidak terjadi akumulasi keterlambatan.
- **Kelebihan:** `saveDataset()` (L1386–1400) **menolak menyimpan file** apabila `sampleCount != 500`, `missedSamples > 0`, `recordingReadErrors > 0`, `recordingRangeErrors > 0`, atau `recordingTempWarnings > 0`. Ini mekanisme *fail-closed* yang baik agar rekaman cacat tidak masuk microSD.
- **Risiko Halus:** Jika terjadi `recordingReadErrors` atau `recordingRangeErrors` tepat pada sampel ke-500 di `9980 ms`, maka `sampleCount` tertahan di 499 dan rekaman dibatalkan saat `elapsedUs >= 10000000UL`. Selain itu, `WebSerial.loop()` dan `ArduinoOTA.handle()` tetap dieksekusi di `loop()` selama `RECORDING`; meskipun umumnya ringan, gangguan jaringan/Wi-Fi berpotensi memicu jitter mikrodetik.

### C. Kalibrasi Accelerometer & Gyroscope
- **Gyroscope:** Kolom `gyro_*_raw_rads` di CSV adalah nilai yang **sudah dikonversi ke satuan `rad/s`**, bukan nilai ADC mentah `int16_t` (L548–550, L1368–1370). Kolom `gyro_*_cal_rads` dihitung saat penyimpanan sebagai `s.gxRaw - gyroBiasX` (L1465–1467).
- **Accelerometer:** Koreksi `(reading.ax - accelBiasX) / accelScaleX` diterapkan langsung di `takeSample()` sebelum masuk ke `dataBuffer` (L1364–1366).
- **Kekurangan Auditabilitas:** Parameter `accelBiasX/Y/Z` dan `accelScaleX/Y/Z` dari NVS **tidak pernah dicatat ke dalam file CSV maupun file metadata pendamping**. Akibatnya, setelah file keluar dari ESP32, tidak ada jejak eksplisit di dalam file mengenai kalibrasi versi mana yang aktif saat rekaman diambil.

### D. Buffer, Penyimpanan CSV, & Keamanan Perintah
- Buffer 500 sampel membutuhkan ~16 KB RAM (aman untuk ESP32), dan penulisan ke SD dilakukan setelah perekaman selesai dengan `file.flush()` tiap 100 baris.
- `onWebSerialMessage()` (L312–344) hanya memiliki satu slot `pendingCommand[80]`; jika dua perintah dikirim sangat cepat sebelum `loop()` memprosesnya, perintah pertama akan tertimpa.

---

## 4. Daftar Rekomendasi & Status Perbaikan Firmware (Sudah Diterapkan)

Atas persetujuan peneliti, seluruh perbaikan berikut telah diterapkan ke [kode pengambilan dataset.ino](file:///D:/fara/skripsi/data/kode%20pengambilan%20dataset.ino):

1. **Pembaruan Nomenklatur Shortcut `[5]` (Selesai):** Mengubah `"SUDDEN_TURN"`, `"/BERISIKO_SUDDEN_TURN"`, dan `"BERISIKO_SUDDEN_TURN"` menjadi `"SUDDEN_LANE_CHANGE"`, `"/BERISIKO_SUDDEN_LANE"`, dan `"BERISIKO_SUDDEN_LANE"`. Perintah lama `"sudden turn"` kini menampilkan peringatan migrasi.
2. **Penyimpanan Jejak Kalibrasi `.meta.json` (Selesai):** `saveDataset()` kini otomatis membuat file pendamping `<prefix>_<NNN>_<waktu>.meta.json` berisi `accel_cal_valid`, `accel_bias_mps2`, `accel_scale`, `gyro_bias_rads`, `i2c_clock_hz`, `missed_samples`, serta error counter tanpa mengubah format 15 kolom CSV.
3. **Konsistensi Format Nama File (Selesai):** `createWaktuTanggalToken()` disesuaikan ke `%Y%m%d_%H%M%S` (fallback `UPTIME_%06lus`) dan dilengkapi `getNextRecordIndex()` agar penomoran `NNN` melanjutkan file yang sudah ada di folder microSD.
4. **Pengurangan Jitter Saat Perekaman (Selesai):** `ArduinoOTA.handle()` pada `loop()` dilewati ketika `systemState == RECORDING`.

*(Catatan: lakukan compile & uji coba di Arduino IDE / ESP32 sebelum pengambilan data lapangan berikutnya.)*
