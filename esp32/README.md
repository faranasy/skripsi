# Inferensi Random Forest di ESP32

Sketch `imu_risk/imu_risk.ino` menjalankan Random Forest per rekaman dari **82 rekaman asli yang lolos audit**. Model menghasilkan label NORMAL atau BERISIKO serta probabilitas BERISIKO. Setiap prediksi memakai 500 pembacaan MPU6050 pada 50 Hz, atau sekitar 10 detik, dengan threshold 0,50. Pertahankan posisi dan orientasi pemasangan sensor yang dipakai saat pengumpulan data. [Evaluasi model 82 rekaman](https://github.com/faranasy/skripsi/blob/c1ee0d34755b670e0d152df2d1eff4afbff22b1e/docs/07_RETRAIN_82_RECORDINGS.md)

## Sambungkan MPU6050 dan microSD

| MPU6050 | ESP32 |
| --- | --- |
| VCC | 3,3 V pada modul yang mendukung catu 3,3 V |
| GND | GND |
| SDA | GPIO 32 |
| SCL | GPIO 33 |

Sketch memeriksa alamat I²C 0x68 dan 0x69. Jika papanmu memakai pin lain, sesuaikan `sda_pin` dan `scl_pin` di sketch.

| Modul microSD SPI | ESP32 |
| --- | --- |
| SCK / CLK | GPIO 18 |
| MISO / DO | GPIO 19 |
| MOSI / DI | GPIO 23 |
| CS / SS | GPIO 13 |
| GND | GND |

Hubungkan VCC sesuai spesifikasi modul microSD. Gunakan sinyal SPI 3,3 V dan kartu berformat FAT32. Pin ini mengikuti firmware akuisisi.

## Unggah dari Arduino IDE

1. Di Arduino IDE, buka **File → Preferences**, lalu masukkan `https://espressif.github.io/arduino-esp32/package_esp32_index.json` pada **Additional Boards Manager URLs**. Buka **Boards Manager** dan pasang **esp32 by Espressif Systems 3.3.5**.
2. Di **Library Manager**, pasang **WebSerial 2.1.2**, **ESP Async WebServer 3.12.1**, dan **Async TCP 3.6.1**. Untuk dua pustaka terakhir, pilih versi dari **ESP32Async**.
3. Jika accelerometer belum pernah dikalibrasi pada papan dan sensor ini, unggah firmware akuisisi terlebih dahulu. Jalankan `uji_sensor`, lalu `0` dan ikuti enam posisi yang ditampilkan. Ketik `ambil` di setiap posisi. Kalibrasi disimpan di NVS ESP32. [Firmware akuisisi](https://github.com/faranasy/skripsi/blob/c1ee0d34755b670e0d152df2d1eff4afbff22b1e/kode%20pengambilan%20dataset.ino)
4. Buka `imu_risk/imu_risk.ino`. Biarkan `ImuInference.h` dan `ModelData.h` berada di folder sketch yang sama.
5. Hubungkan ESP32 dengan kabel USB data. Pilih **Tools → Board → ESP32 Dev Module** untuk ESP32 DevKit klasik, lalu pilih port pada **Tools → Port**.
6. Setel **Erase All Flash Before Sketch Upload** ke **Disabled** agar kalibrasi accelerometer tetap tersimpan. Klik **Upload**. Jika IDE berhenti di `Connecting...`, tahan **BOOT** sampai penulisan dimulai.

## Jalankan pengujian dari WebSerial

1. Sambungkan HP atau laptop ke Wi-Fi **ESP32-Skripsi** dengan sandi `imu2026ok`. Jika muncul pemberitahuan Wi-Fi tanpa internet, pertahankan koneksi itu.
2. Buka `http://192.168.4.1/webserial` di browser. Kirim `s` untuk menampilkan status sensor, kartu SD, dan kalibrasi.
3. Saat sensor diam, kirim `c` dan tunggu `OK gyro siap`. Jalankan lagi setelah ESP32 direset atau sensor dipindahkan.
4. Kirim `p`. ESP32 merekam 500 sampel selama sekitar 10 detik, lalu menampilkan `Label=NORMAL` atau `Label=BERISIKO` beserta probabilitas. Tunggu pesan `OK CSV tersimpan di SD` sebelum memulai pengujian berikutnya.
5. Matikan ESP32 sebelum melepas kartu. Buka folder `hasil_klasifikasi` untuk mengambil CSV, misalnya `uji_000001.csv`. Gunakan `p` untuk setiap pengujian berikutnya. Nomor file dipilih agar file yang sudah ada tetap tersimpan.

Perintah `s`, `c`, dan `p` juga tersedia di **Serial Monitor USB 115200 baud**. Jika SD tidak siap, `p` meminta pengguna memeriksa kartu sebelum memulai. Jika penyimpanan gagal setelah prediksi, antarmuka melaporkan kegagalan penyimpanan. Jika MPU6050 gagal membaca atau waktu sampling terlewat, pengujian berhenti dan dapat diulang.

## Isi CSV pengujian

Setiap CSV berisi 500 baris data. Kolom `sample_index` dimulai dari 1 dan `elapsed_ms` berisi waktu relatif sesuai jadwal sampling, dari 0 hingga 9980 ms. Enam kolom IMU berisi akselerasi X/Y/Z dalam m/s² dan giroskop X/Y/Z dalam rad/s setelah kalibrasi. `predicted_label`, `probability_risk`, dan `threshold` diulang di setiap baris karena satu prediksi berlaku untuk seluruh rekaman.

## Buat ulang header model

Jalankan dari akar repositori setelah memasang dependensi Python proyek.

```bash
python -m scripts.export_esp32 /path/ke/final_bundle.zip --records 82
```

Perintah memeriksa jumlah rekaman, checksum estimator, dan kontrak fitur sebelum mengganti `esp32/imu_risk/ModelData.h`.
