# 08 — Eksperimen augmentasi dengan 120 rekaman

Eksperimen menambahkan 38 rekaman sintetis pada 82 rekaman yang lolos audit. Model tetap memprediksi label biner NORMAL atau BERISIKO. Empat skenario risiko digunakan dalam komposisi data dan analisis recall. [Audit dan baseline 82 rekaman](07_RETRAIN_82_RECORDINGS.md)

| Label atau skenario | Asli | Sintetis | Total |
| --- | ---: | ---: | ---: |
| Normal | 39 | 21 | 60 |
| Akselerasi | 12 | 3 | 15 |
| Pengereman | 9 | 6 | 15 |
| Sudden Lane Change | 13 | 2 | 15 |
| Zigzag | 9 | 6 | 15 |
| **Total** | **82** | **38** | **120** |

## Metode dan evaluasi

Augmentasi diterapkan pada enam kanal sinyal IMU. Setiap kanal diberi faktor skala acak 0,95–1,05 di sekitar mediannya. Ditambahkan noise halus yang berpusat di nol, dengan simpangan baku 1% dari simpangan baku kanal sumber. Ekstraksi fitur menggunakan pipeline yang sama seperti baseline.

Perbandingan memakai lima fold berbasis ID rekaman yang sama dengan baseline 82 rekaman. Data sintetis hanya dibuat dari rekaman di bagian pelatihan pada fold luar dan bagian pelatihan saat tuning di fold dalam. Semua prediksi uji dihasilkan dari 82 rekaman asli. Jumlah sampel sintetis pada bagian pelatihan tiap fold mengikuti proporsi kebutuhan tiap skenario. Threshold klasifikasi tetap 0,50. Setelah evaluasi, keempat model dilatih ulang pada seluruh 120 rekaman.

| Model | Akurasi dengan augmentasi | F1 BERISIKO tanpa augmentasi | F1 BERISIKO dengan augmentasi |
| --- | ---: | ---: | ---: |
| **Random Forest** | **97,56%** | **96,63%** | **97,73%** |
| Decision Tree | 90,24% | 95,45% | 90,24% |
| KNN | 96,34% | 95,12% | 96,39% |
| XGBoost | 92,68% | 92,68% | 92,68% |

Random Forest terpilih untuk inferensi per rekaman. Model mendeteksi 43 dari 43 rekaman berisiko. Seluruh rekaman akselerasi (12/12), pengereman (9/9), Sudden Lane Change (13/13), dan zigzag (9/9) terdeteksi. Pada 39 rekaman normal, alarm palsu turun dari tiga menjadi dua. Kenaikan akurasi setara dengan satu prediksi tambahan yang benar pada kumpulan uji yang sama. Identitas pengendara pada batch baru belum diketahui, sehingga generalisasi lintas pengendara masih perlu diukur.

![Confusion matrix Random Forest sebelum dan sesudah augmentasi](figures/confusion_matrix_augmentasi_120.png)

- [Metrik augmentasi per fold](results/augmentasi_120_metrics_per_fold.csv)
- [Perbandingan lengkap dan recall menurut skenario dalam JSON](results/augmentasi_120_comparison.json)
