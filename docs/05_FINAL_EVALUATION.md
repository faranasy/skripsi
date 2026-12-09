# 05 — Evaluasi dan pemilihan model

Lihat [audit ulang dan evaluasi pada 82 rekaman](07_RETRAIN_82_RECORDINGS.md) untuk hasil setelah batch baru ditambahkan.

Evaluasi ini menguji baseline dari 53 rekaman (`27 NORMAL`, `26 BERISIKO`) tanpa augmentation. Setiap prediksi *out-of-fold* (OOF) diperiksa ulang terhadap label, `record_id`, dan fold uji dalam snapshot fitur yang tervalidasi. Lima fold luar menguji kelompok rekaman terpisah, sedangkan tuning dilakukan pada tiga fold internal di dalam bagian training. Threshold tetap 0,50. [Desain dan tabel metrik lengkap](03_MODEL_COMPARISON.md)

## Pemilihan untuk inferensi per rekaman

| Model | Recall BERISIKO | F1 BERISIKO | Balanced accuracy | F1 antar-fold mean ± SD | False negative |
| --- | ---: | ---: | ---: | ---: | ---: |
| Random Forest | 96,15% | 96,15% | 96,23% | 0,962 ± 0,053 | 1 |
| XGBoost | 92,31% | 96,00% | 96,15% | 0,956 ± 0,061 | 2 |
| Decision Tree | 92,31% | 92,31% | 92,45% | 0,922 ± 0,046 | 2 |
| KNN | 65,38% | 79,07% | 82,69% | 0,789 ± 0,097 | 9 |

Random Forest dipilih untuk inferensi karena memberikan recall BERISIKO dan F1 tertinggi pada unit per rekaman yang digunakan saat prediksi. Urutan seleksi memakai recall, F1, balanced accuracy, simpangan baku F1 terendah, lalu jumlah false negative terendah. XGBoost tetap menjadi algoritma utama yang dievaluasi dalam penelitian dan memperoleh ROC-AUC per rekaman tertinggi, 0,9915. Pada threshold yang digunakan, Random Forest mendeteksi satu kejadian berisiko lebih banyak dengan satu tambahan false positive.

![Confusion matrix Random Forest dan XGBoost per rekaman dan per window](figures/confusion_matrices.png)

### Confusion matrix Random Forest per rekaman

| Label aktual | Prediksi NORMAL | Prediksi BERISIKO |
| --- | ---: | ---: |
| NORMAL | 26 | 1 |
| BERISIKO | 1 | 25 |

Accuracy 96,23%, precision BERISIKO 96,15%, specificity 96,30%, macro F1 96,23%, dan ROC-AUC 0,9886.

| Fold uji | Recall BERISIKO | F1 BERISIKO | False negative | False positive |
| --- | ---: | ---: | ---: | ---: |
| 1 | 100% | 92,31% | 0 | 1 |
| 2 | 100% | 100% | 0 | 0 |
| 3 | 80% | 88,89% | 1 | 0 |
| 4 | 100% | 100% | 0 | 0 |
| 5 | 100% | 100% | 0 | 0 |

### Analisis kesalahan

- `REC_048` adalah satu false negative Random Forest. Fold 3 menilai probabilitas BERISIKO 0,140 pada kasus Sudden Lane Change. Rentang manuver estimasi sinyal berlangsung 4,42–6,20 detik. Peak-to-peak gyro-z yang dihaluskan sekitar 1,23 rad/s, sedikit di bawah median 1,32 rad/s untuk delapan rekaman Sudden Lane Change. Ringkasan ini menggambarkan sinyal kasus tersebut. Penyebab keputusan model memerlukan analisis atribusi tersendiri.
- `REC_009` adalah satu false positive Random Forest. Fold 1 menilai probabilitas BERISIKO 0,665 pada rekaman NORMAL. Peak-to-peak gyro-z yang dihaluskan sekitar 0,33 rad/s, dibanding median 0,23 rad/s untuk 27 rekaman NORMAL.
- XGBoost juga melewatkan `REC_048` dan melewatkan tambahan `REC_043`, keduanya Sudden Lane Change. Recall Random Forest adalah 7/8 untuk Sudden Lane Change, 8/8 pengereman, 7/7 akselerasi, dan 3/3 zigzag. Angka dengan denominator kecil peka terhadap satu kesalahan. [Audit per rekaman](../05_AUDIT_REPORT/02_PER_RECORD_AUDIT.csv)

## Hasil berjendela dan batas evaluasi

Pada 248 window terpilih dari 52 rekaman, Random Forest menghasilkan matriks TN/FP/FN/TP sebesar 188/1/1/58 dan F1 BERISIKO 98,31%. False negative window berasal dari bagian awal `REC_053` (ZIGZAG). Eksperimen window mengukur hasil pada segmen yang dipilih berdasarkan estimasi waktu manuver. Beberapa window berasal dari rekaman yang sama. Perbedaan unit dan cakupan membuat F1 per window tidak dapat dibaca sebagai kenaikan langsung dari F1 per rekaman.

Data saat ini berasal dari satu pengendara. Generalisasi lintas pengendara, variasi kondisi jalan, dan perubahan orientasi sensor memerlukan data uji yang sesuai. Model untuk inferensi dipilih dengan membandingkan hasil OOF, lalu dilatih ulang pada seluruh 53 rekaman. Angka di atas menjelaskan estimasi validasi silang pada data ini. Pengukuran model terpilih pada dataset independen masih diperlukan. [Model card](06_MODEL_CARD.md)

Ringkasan yang bisa dibaca program, metrik per fold, 66 baris prediksi yang salah dari delapan kombinasi model dan mode, serta gambar confusion matrix tersedia di `models/final_bundle.zip`.
