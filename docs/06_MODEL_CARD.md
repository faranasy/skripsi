# 06 — Model card

## Tujuan dan cakupan

Model untuk inferensi adalah Random Forest biner berbasis satu rekaman IMU ESP32/MPU6050 yang lengkap dan terkalibrasi. Model menerima 500 sampel pada 50 Hz, mencakup 10 detik, dengan orientasi sensor sesuai rancangan penelitian. Keluaran `NORMAL = 0` atau `BERISIKO = 1` menentukan label rekaman. Empat jenis manuver berisiko digunakan dalam analisis per skenario. [PRD](../PRD.md)

## Data, konfigurasi, dan artefak

- 53 rekaman PASS_KANDIDAT dari `RIDER_01`, terdiri dari 27 NORMAL dan 26 BERISIKO. Set pelatihan menggunakan data asli dan tidak memasukkan 17 rekaman karantina. [Manifest](../configs/approved_recordings.csv)
- Fitur terdiri dari 123 statistik dan turunan enam kanal IMU terkalibrasi. Nama serta urutan prediktor berada di `manifest.json` dalam arsip. [Definisi fitur](02_FEATURE_ENGINEERING.md)
- Random Forest memakai `n_estimators=150`, `max_depth=4`, `min_samples_split=4`, `min_samples_leaf=2`, `max_features="sqrt"`, seed 42, dan threshold BERISIKO 0,50. Parameter didapat dari validasi tiga fold pada data refit per rekaman.
- Bundel menyimpan Random Forest, Decision Tree, dan pipeline KNN beserta scaler dalam format `skops`, serta XGBoost dalam format native UBJSON. Metadata berisi parameter, hasil tuning, urutan fitur, label mapping, threshold, versi library, dan SHA-256 estimator. Seluruh estimator diverifikasi dengan membandingkan probabilitas sebelum dan setelah pemuatan ulang.
- Eksekusi memakai Python 3.12.14, NumPy 2.3.5, scikit-learn 1.8.0, skops 0.16.0, dan XGBoost 3.1.3. [Dependensi](../requirements.txt)

## Kinerja dan keterbatasan

Baseline per rekaman menghasilkan recall BERISIKO 96,15%, F1 BERISIKO 96,15%, balanced accuracy 96,23%, ROC-AUC 0,9886, dan satu false negative pada skenario Sudden Lane Change. Nilai tersebut berasal dari lima fold uji terpisah berdasarkan ID rekaman. Estimator tersimpan merupakan hasil refit atas seluruh 53 rekaman. Uji pada pengendara lain dan kalibrasi probabilitas masih diperlukan. [Evaluasi dan analisis kesalahan](05_FINAL_EVALUATION.md)

Output `confidence` adalah nilai probabilitas dari estimator untuk kelas yang dipilih. Model digunakan untuk evaluasi skripsi pada format rekaman yang didokumentasikan. Inferensi di ESP32 dan penggunaan untuk intervensi berkendara berada di luar cakupan bundel ini.

## Penggunaan

```bash
python -m scripts.finalize_model
python -m scripts.predict "path/rekaman.csv"
```

Gunakan `sample_index` 1 hingga 500, `elapsed_ms` dari 0 hingga 9980 dengan increment 20 ms, `accel_x_mps2`, `accel_y_mps2`, `accel_z_mps2`, dan `gyro_x_cal_rads`, `gyro_y_cal_rads`, `gyro_z_cal_rads`. Kolom tambahan dapat disimpan pada CSV dan tidak diperlukan oleh prediksi. Perintah menghasilkan JSON berisi label, probabilitas untuk kedua kelas, nilai confidence, nama model, dan threshold. [Petunjuk menjalankan](../README.md#evaluasi-dan-inferensi-fase-68)
