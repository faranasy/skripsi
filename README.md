# Deteksi perilaku berkendara berisiko berbasis IMU

Penelitian ini menggunakan rekaman IMU ESP32/MPU6050 untuk klasifikasi biner perilaku berkendara sepeda motor. Label target penelitian adalah `NORMAL = 0` dan `BERISIKO = 1`. Kebutuhan penelitian dan temuan dataset tersedia di [PRD](PRD.md) dan [laporan status dataset](docs/01_DATASET_STATUS.md).

## Validasi dataset (Fase 2)

Dari akar repository, gunakan Python 3.12. Untuk lingkungan yang belum memiliki dependensi, instal di virtual environment proyek.

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

Jalankan validasi dan unit test.

```bash
python -m scripts.validate_dataset
python -m unittest discover -s tests -v
```

Hasil validasi ada di `reports/dataset_audit/validation.json`. Program mengembalikan kode keluar 1 jika ada kandidat yang ditolak atau laporan gagal ditulis. Dataset untuk tahap berikutnya dapat diakses melalui `Validation.validated_recordings()` setelah semua kandidat dalam whitelist lolos.

## Memperbarui daftar kandidat

Edit [konfigurasi dataset](configs/dataset.yaml) untuk menetapkan skema sampling dan sumber laporan audit. Saat ada rekaman baru, audit terlebih dahulu. Tambahkan hanya file `PASS_KANDIDAT` yang sudah disetujui ke [manifest](configs/approved_recordings.csv). Gunakan `record_id` unik dan stabil, path relatif terhadap akar repository, dan SHA-256 dari berkas yang disetujui. Isi `rider_id`, `session_id`, dan `event_time_estimate` berdasarkan informasi yang tersedia. Untuk delapan file dengan nama skenario lama, kolom `raw_scenario` menyimpan nilai asli dan kolom `scenario` menyimpan nama yang telah dikonfirmasi.

Jalankan ulang validasi sebelum ekstraksi fitur. Penerimaan file bergantung pada kesesuaian audit, manifest, checksum, skema CSV, dan log eksklusi. Validator membaca CSV mentah tanpa menulisinya.

## Ekstraksi fitur (Fase 3)

Jalankan dari akar repository.

```bash
python -m scripts.build_features
python -m unittest discover -s tests -v
```

Skrip memvalidasi whitelist saat dijalankan, lalu membuat `data/processed/features.zip`. Jika validasi gagal, build keluar dengan kode 1 dan arsip terakhir yang berhasil tetap tersedia.

| Isi arsip | Kegunaan |
| --- | --- |
| `features_per_record.csv`, `metadata_per_record.csv` | Baseline satu vektor fitur per rekaman |
| `features_per_window.csv`, `metadata_per_window.csv` | Eksperimen window yang memenuhi aturan label |
| `window_audit.csv` | Seluruh window yang diperiksa, besar overlap, dan alasan eksklusi |
| `feature_schema.json`, `summary.json` | Nama dan urutan fitur, satuan, konfigurasi, statistik dataset, dan checksum |

CSV fitur hanya memuat prediktor. Cocokkan barisnya ke CSV metadata yang sesuai untuk mengambil `label` dan `record_id`. Gunakan `record_id` sebagai kelompok saat membuat split. Untuk melihat isi arsip dengan Python, jalankan `python -m zipfile -l data/processed/features.zip`. [Definisi fitur dan hasil build](docs/02_FEATURE_ENGINEERING.md)

## Pelatihan baseline (Fase 4)

Aktifkan lingkungan Python proyek dan instal dependensi terbaru dari `requirements.txt`, lalu jalankan kedua perintah ini.

```bash
python -m scripts.build_features
python -m scripts.train_models
```

Konfigurasi seed, fold, threshold, dan kandidat parameter ada di [configs/models.yaml](configs/models.yaml). Opsi `--mode record` dan `--mode window` menjalankan satu jenis baseline. Mode window tetap menggunakan tabel per rekaman untuk menentukan pembagian kelompok yang sama. Arsip hasil berada di `reports/experiments/baseline.zip` untuk kedua mode dan `baseline_record.zip` atau `baseline_window.zip` untuk mode tunggal.

| Isi arsip | Kegunaan |
| --- | --- |
| `run.json`, `tuning.json` | Seed, versi library, daftar kelompok train/validation/test, dan parameter tiap kandidat |
| `metrics_per_fold.csv`, `model_comparison.csv` | Metrik tiap fold, variasi antar-fold, dan metrik gabungan |
| `predictions.csv`, `false_negatives.csv`, `scenario_recall.csv` | Prediksi uji, kasus BERISIKO yang terlewat, dan recall menurut skenario |

Lihat [hasil pelatihan baseline](docs/03_MODEL_COMPARISON.md) untuk interpretasi hasil.

## Evaluasi dan inferensi (Fase 6–8)

Fase 5 ditunda. Perintah berikut menyelesaikan evaluasi baseline, membandingkan keempat model, dan membangun bundel inferensi. Jalankan dari akar repo di virtual environment setelah memasang dependensi.

```bash
python -m scripts.build_features
python -m scripts.train_models
python -m scripts.finalize_model
python -m unittest discover -s tests -v
```

`scripts.finalize_model` membaca `reports/experiments/baseline.zip` yang dihasilkan dari kedua mode. Hasilnya tersedia dalam `models/final_bundle.zip`, berisi laporan evaluasi, confusion matrix PNG, kesalahan per prediksi, konfigurasi, dan empat estimator. Model bawaan untuk inferensi adalah Random Forest per rekaman.

```bash
python -m scripts.predict "path/rekaman.csv"
```

Inferensi memerlukan satu rekaman dengan enam kanal terkalibrasi dan kolom `sample_index` serta `elapsed_ms` sesuai sampling. Proses ini memakai urutan fitur dan threshold dari bundel. [Evaluasi model](docs/05_FINAL_EVALUATION.md) · [Model card](docs/06_MODEL_CARD.md)
