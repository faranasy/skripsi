# 03 — Perbandingan empat model baseline

## Rancangan eksperimen

Baseline tanpa augmentation menggunakan 53 rekaman tervalidasi, 123 fitur numerik, dan label biner `NORMAL = 0` serta `BERISIKO = 1`. Eksperimen window memakai 248 window dari 52 rekaman. Kedelapan rekaman pengereman masuk baseline per rekaman. Label dan seleksi window mengikuti estimasi waktu kejadian. [Definisi fitur dan cakupan](02_FEATURE_ENGINEERING.md)

Seluruh model dan kedua mode memakai lima fold luar `StratifiedGroupKFold` berbasis `record_id` dengan seed 42. Fold dibentuk dari 53 baris referensi per rekaman, lalu diproyeksikan ke baris window. Di setiap fold luar, tiga subset validasi internal menilai empat kandidat parameter per model. Kriteria utama adalah rerata F1 BERISIKO, disusul balanced accuracy. Jika keduanya seri, urutan kandidat di konfigurasi menentukan pilihan. Setelah tuning, model dilatih pada seluruh subset training luar dan dinilai pada fold uji yang terpisah. Semua subset uji dan validasi internal pada kedua mode memuat kedua kelas.

KNN memakai pipeline `StandardScaler` yang di-fit pada subset pelatihan. XGBoost memakai bobot kelas seimbang yang dihitung dari masing-masing subset pelatihan. Decision Tree, Random Forest, dan XGBoost menggunakan fitur dalam skala asli. Keempat model memakai threshold 0,50 yang ditetapkan sebelum evaluasi. [Konfigurasi model](../configs/models.yaml)

## Prediksi gabungan per rekaman

Metrik *out-of-fold* (OOF) menggabungkan prediksi uji dari lima fold. Kolom F1 mean ± SD memakai rerata dan simpangan baku sampel dari lima nilai F1 fold. Baris confusion matrix aktual disajikan dengan urutan TN, FP, FN, TP.

| Model | Accuracy | Precision | Recall | Specificity | F1 BERISIKO | F1 macro | Balanced accuracy | ROC-AUC | F1 mean ± SD | TN / FP / FN / TP |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Decision Tree | 0,9245 | 0,9231 | 0,9231 | 0,9259 | 0,9231 | 0,9245 | 0,9245 | 0,9402 | 0,922 ± 0,046 | 25 / 2 / 2 / 24 |
| KNN | 0,8302 | 1,0000 | 0,6538 | 1,0000 | 0,7907 | 0,8239 | 0,8269 | 0,9473 | 0,789 ± 0,097 | 27 / 0 / 9 / 17 |
| Random Forest | 0,9623 | 0,9615 | 0,9615 | 0,9630 | 0,9615 | 0,9623 | 0,9623 | 0,9886 | 0,962 ± 0,053 | 26 / 1 / 1 / 25 |
| XGBoost | 0,9623 | 1,0000 | 0,9231 | 1,0000 | 0,9600 | 0,9621 | 0,9615 | 0,9915 | 0,956 ± 0,061 | 27 / 0 / 2 / 24 |

## Prediksi gabungan per window

| Model | Accuracy | Precision | Recall | Specificity | F1 BERISIKO | F1 macro | Balanced accuracy | ROC-AUC | F1 mean ± SD | TN / FP / FN / TP |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Decision Tree | 0,9355 | 0,8413 | 0,8983 | 0,9471 | 0,8689 | 0,9130 | 0,9227 | 0,9327 | 0,850 ± 0,117 | 179 / 10 / 6 / 53 |
| KNN | 0,9476 | 1,0000 | 0,7797 | 1,0000 | 0,8762 | 0,9215 | 0,8898 | 0,9237 | 0,872 ± 0,131 | 189 / 0 / 13 / 46 |
| Random Forest | 0,9919 | 0,9831 | 0,9831 | 0,9947 | 0,9831 | 0,9889 | 0,9889 | 0,9996 | 0,986 ± 0,020 | 188 / 1 / 1 / 58 |
| XGBoost | 0,9274 | 0,8475 | 0,8475 | 0,9524 | 0,8475 | 0,8999 | 0,8999 | 0,9763 | 0,847 ± 0,127 | 180 / 9 / 9 / 50 |

## Recall menurut skenario

Tiap sel menunjukkan jumlah yang diprediksi BERISIKO dibagi jumlah sebenarnya pada skenario tersebut. Angka di luar kurung dari baseline per rekaman dan angka di dalam kurung dari baseline per window.

| Model | PENGEREMAN | AKSELERASI | SUDDEN_LANE_CHANGE | ZIGZAG |
| --- | ---: | ---: | ---: | ---: |
| Decision Tree | 8/8 (10/11) | 7/7 (15/17) | 6/8 (11/12) | 3/3 (17/19) |
| KNN | 4/8 (11/11) | 3/7 (7/17) | 7/8 (12/12) | 3/3 (16/19) |
| Random Forest | 8/8 (11/11) | 7/7 (17/17) | 7/8 (12/12) | 3/3 (18/19) |
| XGBoost | 8/8 (7/11) | 7/7 (13/17) | 6/8 (12/12) | 3/3 (18/19) |

Random Forest memperoleh recall dan F1 BERISIKO tertinggi pada kedua baseline. Pada baseline per rekaman, Random Forest dan XGBoost masing-masing membuat dua kesalahan. Random Forest melewatkan satu manuver Sudden Lane Change dan memberi satu alarm palsu. XGBoost melewatkan dua manuver Sudden Lane Change dan memperoleh ROC-AUC tertinggi pada mode per rekaman. Selisih F1 antara keduanya pada mode ini sekitar 0,0015.

Seluruh data berasal dari satu pengendara. Evaluasi berbasis rekaman memperkirakan kinerja pada rekaman lain dalam dataset ini. Uji lintas pengendara memerlukan data tambahan. Metrik per window berlaku pada window yang terpilih oleh estimasi manuver dan menghitung beberapa window dari sebagian rekaman. Karena unit dan seleksinya berbeda, gunakan tabel tersebut untuk membandingkan model dalam tiap mode. Hasil ini menjadi acuan eksperimen augmentation.

## Reproduksi baseline

Eksekusi memakai Python 3.12.14, NumPy 2.3.5, scikit-learn 1.8.0, dan XGBoost 3.1.3. Jalankan `python -m scripts.build_features` lalu `python -m scripts.train_models` dari akar repo setelah memasang dependensi. Arsip `reports/experiments/baseline.zip` memuat 40 baris metrik fold, 1.204 prediksi uji, daftar kesalahan, recall per skenario, konfigurasi, hasil tuning, dan pembagian kelompok. [Cara menjalankan](../README.md#pelatihan-baseline-fase-4)
