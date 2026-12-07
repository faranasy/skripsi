# Analisis PRD

## Sumber dan tujuan

[PRD.md](../PRD.md) v1.1 bertanggal 7 Desember 2026 adalah satu-satunya PRD di snapshot `f8f0470ec5631e446428bfe0c00904a38344c923` pada branch `main`. Versi v1.0 ada di riwayat Git (`ec8269a`). V1.1 menambahkan mode baseline 53 kandidat, sumber whitelist, aturan overlap kejadian, pembagian fold untuk masing-masing tugas, dan pembobotan XGBoost.

Tujuan penelitian adalah klasifikasi biner perilaku berkendara sepeda motor dari IMU ESP32/MPU6050. Label `NORMAL = 0` dan `BERISIKO = 1`. Pengereman, akselerasi, Sudden Lane Change, dan Zigzag digunakan dalam kurasi dan evaluasi. Analisis ini tidak mencakup perubahan firmware, GPS, estimasi kecepatan absolut, deteksi tabrakan, atau intervensi kendaraan.

## Kebutuhan fungsional dan nonfungsional

| Bagian PRD | Kebutuhan | Implikasi untuk pipeline |
| --- | --- | --- |
| FR-1–FR-2, NFR-2 | Akuisisi terkalibrasi dan deterministik, dengan penolakan perekaman cacat | Periksa 500 sampel pada 50 Hz, indeks 1–500, dan waktu 0–9980 ms dengan selang 20 ms. Gunakan percepatan terkoreksi dan gyro terkalibrasi sesuai skema. |
| FR-3, NFR-1 | Audit kualitas, karantina, dan pelestarian data mentah | Gunakan daftar persetujuan per file. Tolak file cacat, konflik metadata, duplikat, dan entri karantina. Catat penyebabnya. |
| FR-4 | Ekstraksi fitur berjendela dan eksperimen XGBoost | Gunakan enam kanal sensor, magnitudo akselerometer dan giroskop, serta fitur statistik, energi, dan frekuensi sesuai PRD. Pakai bobot kelas biner yang dihitung dari subset pelatihan XGBoost. |
| NFR-3 | Eksperimen dapat diulang | Simpan manifest, checksum snapshot yang dipakai, konfigurasi, versi dependensi, seed, pembagian fold, dan hasil per fold. |

PRD menyebut format CSV 15 kolom. `temp_C`, `temp_valid`, gyro mentah, indeks, dan timestamp berfungsi untuk diagnostik atau validasi. Label, skenario, nama file, sesi, dan pengendara adalah metadata. Fitur berasal dari enam kanal IMU dan turunannya. Pertahankan komponen gravitasi dari pengukuran dan orientasi pemasangan yang tercatat. Lakukan standardisasi KNN di dalam pipeline yang di-fit ulang pada setiap subset training.

## Perbedaan sumber dan keputusan

| Topik | Bukti | Implikasi |
| --- | --- | --- |
| Komposisi kandidat | Lampiran memakai 5 AKSELERASI dan 5 ZIGZAG. PRD v1.1, audit per rekaman, metadata, dan CSV GitHub sepakat pada 7 AKSELERASI dan 3 ZIGZAG. Keduanya berjumlah 53 dengan distribusi biner 27/26. | Peneliti menyetujui daftar per file `PASS_KANDIDAT` pada snapshot GitHub dengan komposisi 7/3. |
| Jenis klasifikasi | PRD mendukung klasifikasi biner dan opsi multi-skenario. Lampiran secara eksplisit menetapkan klasifikasi biner. | Gunakan jalur biner yang sudah diatur PRD. `SUDDEN_TURN` pada delapan file terkonfirmasi dinormalisasi di metadata menjadi `SUDDEN_LANE_CHANGE`. |
| Urutan eksperimen | PRD memprioritaskan XGBoost berjendela dengan overlap 50% dan durasi 2,5–3,0 detik. Lampiran menambahkan baseline per rekaman, Decision Tree, KNN, Random Forest, serta eksperimen augmentation. Contoh window 2 detik di lampiran berlaku bila PRD belum menentukan parameter. | Sediakan baseline per rekaman dan eksperimen berjendela sesuai PRD. Terapkan pembagian yang sama untuk empat model dalam masing-masing eksperimen. |
| Metadata pengendara | Laporan kesiapan mendeskripsikan kondisi lama `UNKNOWN`. PRD dan metadata saat ini mencatat `RIDER_01` untuk semua kandidat. Generator audit juga memakai `RIDER_01` sebagai nilai awal. | Baseline menggunakan `StratifiedGroupKFold` lima fold berbasis `record_id`. LOSO membutuhkan data pengendara berbeda dengan identitas terverifikasi. |
| Ketertelusuran byte | Seluruh CSV kandidat di GitHub lebih pendek satu byte dari inventaris lama dan MD5 berbeda. Audit ulang mereproduksi 161 kolom audit per rekaman pada toleransi numerik serta daftar sampel yang ditandai. | Selisih dicatat dan manifest menyimpan SHA-256 dari berkas pada snapshot yang disetujui. Metadata audit asli tetap sebagai sumber persetujuan, sedangkan hasil audit ulang memberi bukti kualitas. |

## Rencana preprocessing, fitur, dan windowing

1. Validasi skema lengkap kandidat, numeric finite, timestamp, label, skenario, dan kecocokan audit dengan metadata. Gunakan ID stabil dan sidik jari sinyal; jangan memfilter persetujuan hanya dari nama folder atau dari keberhasilan parser.
2. Buat satu vektor fitur tiap rekaman sebagai baseline label tingkat file. Untuk eksperimen PRD, gunakan 125 sampel (2,5 detik) dan langkah awal 62 sampel. Karena 125 ganjil, langkah tersebut menghasilkan overlap aktual 50,4%.
3. Usulan pelabelan window memakai proporsi durasi window yang beririsan dengan estimasi manuver. Window dari rekaman BERISIKO diberi label BERISIKO jika irisannya minimal 50% durasi window. Eksklusi window lain pada rekaman BERISIKO agar periode campuran tidak diberi label spekulatif. Seluruh window dari rekaman NORMAL memiliki label NORMAL. Pisahkan hasil ini dari baseline per rekaman.
4. Pemeriksaan cakupan berdasarkan rentang estimasi tanpa melatih model mendapatkan window positif pada 25 dari 26 rekaman BERISIKO dengan konfigurasi usulan. Estimasi `BERISIKO_PENGEREMAN_006_20261206_173156.csv` hanya 1,20 detik, di bawah syarat 1,25 detik. Laporkan eksklusi rekaman itu dari eksperimen berjendela; sertakan pada baseline per rekaman. Jika pembagi overlap memakai durasi kejadian, tiga rekaman ZIGZAG tidak menghasilkan window positif karena estimasinya lebih dari 8 detik. Hasil window berdasarkan estimasi sinyal memiliki potensi bias karena sinyal berperan dalam pembentukan label dan fitur; diperlukan anotasi kejadian independen untuk evaluasi lebih kuat.
5. Dokumentasikan urutan fitur, satuan, p5/p95, ringkasan moving average 0,5 detik, RMS, SMA, energi, skewness, kurtosis, transisi arah gyro-z, integral yaw, dan energi spektral 0,2–1,5 Hz. Catat resolusi spektral pada window pendek. Selidiki fitur konstan dan redundansi aljabar seperti `range` dengan `peak-to-peak`; keputusan berbasis data dilakukan di dalam training fold.

## Model, evaluasi, dan output

- Latih Decision Tree, KNN, Random Forest, dan XGBoost dengan fold dan fitur yang sepadan. Gunakan validasi berkelompok di dalam tiap training fold untuk tuning terbatas. Threshold awal 0,5; perubahan threshold ditentukan dari validasi. Laporkan ketidaklengkapan kelas pada fold dan metrik yang tidak terdefinisi.
- Jalankan baseline sebelum augmentation. Ukur besaran perubahan yang masuk akal dari data training, pertahankan orientasi serta komponen statis akselerometer, dan catat hubungan setiap rekaman sintetis dengan induk dan fold. Terapkan augmentation setelah pembagian, termasuk pada validasi internal.
- Laporkan accuracy, precision, recall, specificity, F1 BERISIKO dan macro F1, balanced accuracy, ROC-AUC bila terdefinisi, serta confusion matrix. Laporkan hasil per fold, rerata dan variasi, prediksi agregat, false negative, dan recall per skenario. Jika unit evaluasi berbeda antara baseline rekaman dan eksperimen window, bedakan denominator keduanya dan gunakan aturan agregasi yang terdokumentasi ketika membandingkan pada level rekaman.
- Simpan model tiap algoritma, konfigurasi dan urutan fitur, scaler KNN, pemetaan label, threshold, dan versi library. Siapkan inference CSV serta uji urutan fitur dan konsistensi prediksi setelah pemuatan. Susun laporan eksperimen dan model card sesudah hasil aktual tersedia. Target akhir 120 rekaman; hasil mode 53 adalah baseline awal.
