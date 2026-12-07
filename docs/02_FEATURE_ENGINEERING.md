# 02 — Ekstraksi fitur IMU

Fase 3 membangun dua dataset fitur dari whitelist yang sudah disetujui. Satu baris baseline mewakili satu rekaman 10 detik. Satu baris eksperimen berjendela mewakili satu window dengan label yang lolos aturan di bawah. Keduanya memakai skema fitur yang sama dan menyimpan label biner, skenario, serta ID rekaman di tabel metadata tersendiri. [PRD](../PRD.md)

## Input dan preprocessing

Skrip memvalidasi ulang whitelist sebelum ekstraksi. Inputnya adalah `accel_x_mps2`, `accel_y_mps2`, `accel_z_mps2`, `gyro_x_cal_rads`, `gyro_y_cal_rads`, dan `gyro_z_cal_rads`. Magnitudo masing-masing sensor dihitung sebagai norma Euclidean dari tiga sumbunya. Komponen gravitasi tetap ada. Moving average dipakai untuk sebagian fitur turunan dan dihitung dalam batas setiap segmen, agar sampel di luar window tidak ikut dihitung.

Matriks prediktor hanya berisi fitur sinyal dan turunannya. Label, skenario, nama file, timestamp, suhu, gyro mentah, sesi, dan pengendara tersedia untuk validasi atau metadata sesuai perannya. Fase ini tidak melakukan standardisasi. KNN akan memakai scaler yang di-fit pada data pelatihan tiap fold.

## Definisi 123 fitur

| Kelompok | Jumlah | Definisi dan satuan |
| --- | ---: | --- |
| Enam kanal IMU dan dua magnitudo | 112 | Empat belas statistik per kanal meliputi mean, simpangan baku populasi, varians populasi, RMS, min, maks, range, median, IQR, p5, p95, energi, skewness, dan excess kurtosis. Statistik tingkat menggunakan satuan kanal, yaitu m/s² atau rad/s. Varians memakai satuan kuadrat dan energi memakai satuan kuadrat dikali detik. Skewness dan excess kurtosis tidak berdimensi dan bernilai nol untuk sinyal konstan. |
| Rata-rata bergerak akselerasi longitudinal | 6 | Mean, min, maks, p5, p95, dan range dari rata-rata bergerak terpusat 0,5 detik atau 25 sampel. Gunakan sampel yang tersedia saja di tepi segmen. Satuan m/s². |
| Signal Magnitude Area (SMA) | 2 | Rerata dari jumlah nilai absolut tiga sumbu per sampel, masing-masing bagi accelerometer dan gyroscope. Satuan m/s² dan rad/s. |
| Transisi arah gyro-z | 1 | Hitung perubahan tanda antarsampel yang melampaui pita mati ±0,15 rad/s setelah moving average 0,5 detik. Transisi dihitung saat sinyal mencapai sisi berlawanan. |
| Integral yaw gyro-z | 1 | Jumlah sampel gyro-z dikali interval sampling. Satuan radian, sebagai pendekatan rotasi pada sumbu-z sensor. |
| Energi pita gyro-z | 1 | Energi satu sisi pada bin FFT dalam 0,2–1,5 Hz setelah pengurangan mean dan taper Hann, dengan normalisasi daya taper. Satuan (rad/s)²·s. Pada baseline 10 detik resolusinya 0,1 Hz. Pada window 2,5 detik resolusinya 0,4 Hz sehingga pita ini hanya memuat bin 0,4, 0,8, dan 1,2 Hz. |

Energi tiap kanal adalah jumlah kuadrat sampel dikali interval sampling. `range` sudah merepresentasikan peak-to-peak karena keduanya sama dengan maksimum dikurangi minimum. Urutan nama dan satuan tersedia di `feature_schema.json`.

## Aturan window dan cakupan data

- Window berisi 125 sampel pada 50 Hz, dengan stride 62 sampel atau 1,24 detik. Overlap antarwindow aktual adalah 50,4%. Setiap rekaman memberi tujuh window penuh. Tiga sampel terakhir berada di luar window terakhir dengan pengaturan ini.
- Rentang window dan kejadian dibaca sebagai interval [awal, akhir). Window dari rekaman NORMAL menggunakan label 0. Window dari rekaman BERISIKO memperoleh label 1 jika durasi irisan dengan `event_time_estimate` minimal 50% panjang window, yaitu 1,25 detik. Jika rentang tidak valid atau irisannya terlalu kecil, audit mencatat alasannya dan kolom label window dibiarkan kosong.
- `record_id` tetap sama untuk semua window dari sumber yang sama. Gunakan ID tersebut sebagai kelompok saat membagi data training, validation, dan test. Label window saat ini bergantung pada estimasi dari sinyal, sehingga interpretasi hasil perlu mempertimbangkan ketidakpastian waktu kejadian dan potensi bias label. [Konfigurasi fitur](../configs/features.yaml)

| Skenario | Baris baseline per rekaman | Window diperiksa | Window terpilih |
| --- | ---: | ---: | ---: |
| NORMAL | 27 | 189 | 189 |
| PENGEREMAN | 8 | 56 | 11 |
| AKSELERASI | 7 | 49 | 17 |
| SUDDEN_LANE_CHANGE | 8 | 56 | 12 |
| ZIGZAG | 3 | 21 | 19 |
| **Total** | **53** | **371** | **248** |

Sebanyak 123 window dikeluarkan karena overlap di bawah ambang. Semua 8 rekaman pengereman masuk baseline. Sebanyak 7 rekaman pengereman menghasilkan 11 window terpilih. Satu rekaman, `REC_040` (`BERISIKO_PENGEREMAN_006_20261206_173156.csv`), memiliki interval estimasi 5,44–6,64 detik. Durasi 1,20 detik membuatnya tidak bisa memenuhi ambang 1,25 detik untuk window. Total 52 rekaman terwakili pada dataset berjendela.

Kedua dataset tidak memiliki fitur konstan. Pada ambang korelasi Pearson absolut 0,98, ringkasan mencatat 47 pasangan per rekaman dan 32 pasangan per window. Duplikasi aljabar dan korelasi tinggi, misalnya hubungan varians dengan simpangan baku atau energi dengan RMS pada panjang segmen tetap, dilaporkan untuk analisis. Audit ini bersifat deskriptif. Seleksi fitur berdasarkan data, jika dilakukan, harus menggunakan training fold.

## Artefak

Hasil build ada di `data/processed/features.zip`. Untuk tiap pasangan CSV, baris fitur ke-i bersesuaian dengan baris metadata ke-i setelah header. `window_audit.csv` mencatat seluruh window yang diperiksa. `feature_schema.json` memuat urutan kolom dan konfigurasi, sedangkan `summary.json` mencatat ukuran dataset, alasan eksklusi, korelasi, dan SHA-256 tabel. [Perintah build](../README.md#ekstraksi-fitur-fase-3)
