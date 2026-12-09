# 07 — Audit ulang dan pelatihan pada 82 rekaman

## Audit batch baru

Sebanyak 29 dari 30 rekaman baru lolos audit. Lima file berlabel lama `SUDDEN_TURN` lolos setelah skenarionya dikonfirmasi sebagai `SUDDEN_LANE_CHANGE` dan dinilai dengan kriteria perpindahan jalur. Pemetaan berlaku pada metadata pelatihan. Satu rekaman pengereman, `PENGEREMAN_010`, berstatus `REVIEW` karena lonjakan magnitudo percepatan hingga 49,86 m/s² dan magnitudo giroskop hingga 5,46 rad/s.

| Label atau skenario | Lolos dari batch baru | Rekaman gabungan |
| --- | ---: | ---: |
| Normal | 12 | 39 |
| Akselerasi | 5 | 12 |
| Pengereman | 1 | 9 |
| Sudden Lane Change | 5 | 13 |
| Zigzag | 6 | 9 |
| **Total** | **29** | **82** |

## Evaluasi per rekaman

Validasi silang memakai lima fold berbasis `record_id`, threshold 0,50, dan tanpa augmentation. Metrik menggabungkan prediksi *out-of-fold* dari 39 rekaman normal dan 43 rekaman berisiko. [Metrik per fold](results/retrain_82_metrics_per_fold.csv)

| Model | Akurasi | Recall BERISIKO | F1 BERISIKO | TN / FP / FN / TP |
| --- | ---: | ---: | ---: | --- |
| **Random Forest** | **96,34%** | **100%** | **96,63%** | **36 / 3 / 0 / 43** |
| Decision Tree | 95,12% | 97,67% | 95,45% | 36 / 3 / 1 / 42 |
| KNN | 95,12% | 90,70% | 95,12% | 39 / 0 / 4 / 39 |
| XGBoost | 92,68% | 88,37% | 92,68% | 38 / 1 / 5 / 38 |

Random Forest terpilih untuk inferensi per rekaman. Model ini mendeteksi seluruh 43 kasus berisiko, dengan tiga alarm palsu pada rekaman normal. Pada eksperimen terpisah dengan 387 window terpilih, F1 BERISIKO Random Forest adalah 99,12% berdasarkan prediksi *out-of-fold*. Setiap window mengikuti fold rekaman asalnya.

![Confusion matrix Random Forest dan XGBoost pada eksperimen 82 rekaman](figures/confusion_matrices_retrain_82.png)

## Recall per skenario

Setiap sel berisi jumlah rekaman yang diprediksi BERISIKO dibagi total rekaman dalam skenario tersebut. Model mengeluarkan dua label, NORMAL dan BERISIKO.

| Model | Akselerasi | Pengereman | Sudden Lane Change | Zigzag |
| --- | ---: | ---: | ---: | ---: |
| **Random Forest** | **12/12** | **9/9** | **13/13** | **9/9** |
| Decision Tree | 12/12 | 9/9 | 12/13 | 9/9 |
| KNN | 9/12 | 8/9 | 13/13 | 9/9 |
| XGBoost | 12/12 | 9/9 | 8/13 | 9/9 |

## Uji batch baru menggunakan model yang dilatih pada data lama

Untuk uji terpisah ini, pelatihan dan tuning hanya memakai 53 rekaman lama. Evaluasi memakai 29 rekaman baru yang lolos audit.

| Model | Akurasi batch baru | BERISIKO terdeteksi | Sudden Lane Change baru terdeteksi |
| --- | ---: | ---: | ---: |
| Random Forest | 27/29 (93,10%) | 17/17 | 5/5 |
| XGBoost | 25/29 (86,21%) | 14/17 | 2/5 |

Identitas pengendara pada batch baru belum diketahui. Hasil ini mengukur kinerja pada batch baru. Evaluasi lintas pengendara memerlukan identitas pengendara yang terkonfirmasi.
