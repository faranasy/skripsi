# Analisis Perbandingan Kelas & Skenario Perilaku Berkendara

**Sumber Data:** [02_PER_RECORD_AUDIT.csv](file:///D:/fara/skripsi/data/05_AUDIT_REPORT/02_PER_RECORD_AUDIT.csv) dan visualisasi di [07_VISUALIZATIONS/class_comparison/](file:///D:/fara/skripsi/data/05_AUDIT_REPORT/07_VISUALIZATIONS/class_comparison/)

---

## 1. Ringkasan Kuantitatif Fitur Sinyal per Skenario

Tabel berikut merangkum nilai **median (min – max)** fitur utama berbasis *moving average* 25 sampel (`0,50 detik` @ 50 Hz) dan statistik sumbu mentah/terkalibrasi pada seluruh **70 rekaman** (serta catatan khusus untuk `NORMAL` tanpa 3 rekaman `HOLD`):

| Skenario (n) | `ax_ma_min` (m/s²) | `ax_ma_max` (m/s²) | `ay_ma_min` / `ay_ma_max` (m/s²) | `gz_ma_ptp` (rad/s) | `gyro_z_std` (rad/s) | `gz_cycles` (>0.15 rad/s) | `net_yaw_deg` (°) | `gyro_y_std` (rad/s) | `gyro_mag_mean` (rad/s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **NORMAL** (n=34 total) | `-2.186` (`-4.221`..`-1.789`) | `-0.244` (`-1.051`..`+1.199`) | `-0.458` / `+0.569` | `0.246` (`0.106`..`0.395`) | `0.079` (`0.028`..`0.112`) | `0` (`0`..`2`) | `+0.36°` (`-15.6°`..`+15.5°`) | `0.293` (`0.135`..`2.888`) | `0.282` (`0.158`..`2.489`) |
| **NORMAL (non-HOLD, n=31)** | `-2.169` (`-3.459`..`-1.789`) | `-0.284` (`-1.051`..`+0.678`) | `-0.437` / `+0.543` | `0.244` (`0.106`..`0.395`) | `0.077` (`0.028`..`0.110`) | `0` (`0`..`1`) | `+0.31°` (`-15.6°`..`+15.5°`) | `0.268` (`0.135`..`0.532`) | `0.274` (`0.158`..`0.426`) |
| **PENGEREMAN** (n=9) | **`-8.156`** (`-8.746`..`-7.184`) | `-0.345` (`-0.733`..`+0.489`) | `-0.610` / `+0.550` | `0.228` (`0.125`..`0.411`) | `0.066` (`0.048`..`0.087`) | `0` (`0`..`1`) | `+3.12°` (`-6.6°`..`+9.5°`) | `0.280` (`0.214`..`0.558`) | `0.298` (`0.237`..`0.338`) |
| **AKSELERASI** (n=10) | `-1.890` (`-2.968`..`-1.238`) | **`+1.784`** (`+1.325`..`+2.558`) | `-0.309` / `+0.729` | `0.308` (`0.137`..`0.431`) | `0.073` (`0.039`..`0.122`) | `0` (`0`..`1`) | `-2.14°` (`-5.2°`..`+2.0°`) | `0.267` (`0.184`..`0.372`) | `0.275` (`0.189`..`0.342`) |
| **SUDDEN_LANE_CHANGE** (n=11) | `-3.320` (`-5.930`..`-1.864`) | `+0.293` (`-0.344`..`+1.356`) | **`-1.843` / `+2.174`** | **`1.230`** (`0.937`..`1.718`) | **`0.257`** (`0.204`..`0.329`) | **`3`** (`2`..`5`) | `-0.27°` (`-5.5°`..`+6.6°`) | `0.350` (`0.291`..`0.537`) | `0.447` (`0.398`..`0.499`) |
| **ZIGZAG** (n=6) | `-3.071` (`-7.018`..`-2.516`) | `+0.616` (`+0.055`..`+1.395`) | **`-2.384` / `+2.385`** | **`2.684`** (`2.487`..`2.977`) | **`0.807`** (`0.731`..`0.868`) | **`7`** (`5`..`8`) | `+6.90°` (`-29.8°`..`+31.7°`) | `0.774` (`0.271`..`2.275`) | `1.145` (`0.838`..`2.189`) |

---

## 2. Karakteristik Sinyal Tiap Kelas & Skenario

### A. NORMAL (`TIDAK_ADA`, n=34)
- **31 Rekaman Stabil (`PASS_KANDIDAT` / `REVIEW`):**
  - `Accel X` berpusat di sekitar `-1.3 m/s²` (akibat sudut pasang pitch ~7–8°) dengan fluktuasi terhalus terbatas di `-3.46` s.d. `+0.68 m/s²`.
  - `Accel Y` berada di kisaran `-0.92` s.d. `+0.88 m/s²`; `Gyro Z` sangat tenang (`gyro_z_std <= 0.110 rad/s`, `gz_ma_ptp <= 0.395 rad/s`).
  - Empat rekaman (`NORMAL_043`, `NORMAL_048`, `NORMAL_049`, `NORMAL_053`) memuat lonjakan vertikal/pitch sesaat akibat gangguan jalan (misal `NORMAL_043` mencapai `73.79 m/s²` pada `t=7.78 s` dan `53.33 m/s²` pada `t=3.32 s`, khas polisi tidur atau lubang jalan) tanpa pola manuver berisiko berkelanjutan.
- **3 Rekaman Anomali Berat (`HOLD`: `NORMAL_054`, `NORMAL_055`, `NORMAL_056`):**
  - Mengalami osilasi periodik kuat **4–9 Hz** secara terus-menerus pada sumbu pitch (`gyro_y_std = 2.40–2.89 rad/s`, `gyro_mag_mean = 2.04–2.49 rad/s`) dan sumbu vertikal/longitudinal (`accel_z_std = 6.93–9.64 m/s²`, `3G+` hingga 37 sampel pada `NORMAL_056`), sementara `gyro_x_std` (`0.087–0.102`) dan `gyro_z_std` (`0.079–0.112`) tetap normal.
  - Rekaman ini terjadi berturutan pada sesi `22:54–22:56` WIB (tepat sebelum `ZIGZAG_001–004`). Dugaan penyebabnya adalah permukaan jalan sangat bergelombang/berbatu atau dudukan sensor bergetar/longgar pada sumbu pitch.

### B. Sudden Braking (`PENGEREMAN`, n=9)
- Seluruh 9 rekaman menampilkan **pulsa perlambatan longitudinal sangat kuat** di rentang `t = 4.2 s` hingga `8.5 s`, dengan `ax_ma_min` antara **`-8.75` hingga `-7.18 m/s²`** (tidak tumpang tindih sama sekali dengan `NORMAL` non-HOLD yang paling rendah hanya `-3.46 m/s²`).
- Setelah pulsa pengereman (~1,5–2,5 detik), sinyal kembali ke kondisi tenang/stabil pada 1–2 detik terakhir.
- `BERISIKO_PENGEREMAN_008` memiliki gangguan tambahan berupa 1 benturan >3G (`36.59 m/s²`) pada `t = 4.46 s` sebelum fase pengereman di `t = 7–8 s`.

### C. Sudden Acceleration (`AKSELERASI`, n=10)
- Seluruh 10 rekaman menunjukkan fase berkendara normal selama ~5,5 detik pertama (`ax_ma ≈ -1.3 m/s²`), diikuti **kenaikan percepatan maju (`ax_ma_max`) antara `+1.32` hingga `+2.56 m/s²`** mulai sekitar `t = 5.5–7.5 s` (kenaikan bersih ~`+2.6` s.d. `+3.9 m/s²` di atas baseline miring `-1.3 m/s²`).
- Tidak terdapat tumpang tindih dengan `NORMAL` non-HOLD (`max ax_ma_max = +0.68 m/s²`), namun **`NORMAL_055` (status `HOLD`) sempat menyentuh `+1.20 m/s²`** akibat osilasi pitch 4 Hz. Hal ini menegaskan pentingnya memisahkan `NORMAL_054/055/056` sebelum pelatihan model.
- *Keterbatasan:* Kenaikan `accel_x` mengonfirmasi adanya lonjakan gaya/percepatan longitudinal, namun besar kecepatan akhir (`km/h`) tidak dapat dibuktikan tanpa sensor kecepatan/GPS independen.

### D. Sudden Lane Change (`SUDDEN_LANE_CHANGE`, n=11; CSV tertulis `SUDDEN_TURN`)
- Seluruh 11 rekaman (`004`–`014`) memperlihatkan **satu manuver S-curve terlokalisasi** pada rentang `t = 4.5 s` hingga `8.5 s`:
  - `Gyro Z` berayun satu arah lalu berbalik ke arah berlawanan untuk meluruskan motor di jalur baru (`gz_ma_ptp = 0.94–1.72 rad/s`), disertai kemiringan roll (`Gyro X` berayun berpasangan dengan `Gyro Z`) dan percepatan lateral `Accel Y` (`±1.04` s.d. `±2.83 m/s²`).
  - **Bukti Kuat Perbedaan vs Sudden Turn:** Integrasi sudut yaw neto (`net_yaw_deg`) seluruh 11 rekaman hanya **`-5.46°` s.d. `+6.56°`** (median `-0.27°`). Pada manuver belok persimpangan (*Sudden Turn*), perubahan sudut hadap neto akan mendekati `±90°`; sedangkan yaw neto ~`0°` membuktikan kendaraan tetap bergerak sejajar arah semula setelah berpindah jalur.
  - Oleh karena itu, ke-11 file ini secara fisik benar-benar merupakan **Sudden Lane Change**, dan label `SUDDEN_TURN` di dalam kolom `scenario` CSV merupakan artefak nomenklatur firmware lama.
  - Catatan: `011` (6 sampel >3G, max `37.94 m/s²`) dan `014` (3 sampel >3G, max `48.37 m/s²`) mengalami benturan jalan di akhir rekaman (`t=8.5–9.7 s`), dan `010` memiliki sedikit goyangan awal sebelum manuver (`gz_cycles = 5`).

### E. Zigzag (`ZIGZAG`, n=6)
- Seluruh 6 rekaman menunjukkan **perubahan arah kiri-kanan berulang dan periodik** sepanjang rekaman (mulai `t ≈ 1.5–2.5 s` hingga `t = 10 s`):
  - `gz_ma_ptp = 2.49–2.98 rad/s`, `gyro_z_std = 0.73–0.87 rad/s`, dan `5–8` kali transisi arah yaw (`gz_cycles_015`).
  - `BERISIKO_ZIGZAG_003` (dari sesi `22:58:07`) memiliki pola zigzag valid (`8` transisi yaw), namun juga tercampur getaran pitch 4.8 Hz kuat (`gyro_y_std = 2.27 rad/s`, 15 sampel >3G), dan `ZIGZAG_001` serta `ZIGZAG_004` menunjukkan peningkatan `gyro_y_std` (`1.21` dan `0.98 rad/s`) dibanding sesi `23:35` (`ZIGZAG_005/006`: `0.27–0.28 rad/s`).

---

## 3. Potensi Tumpang Tindih (Overlap) Antar-Skenario

1. **Segmen Awal Tenang pada Rekaman `BERISIKO` vs `NORMAL`:**
   Pada `PENGEREMAN`, `AKSELERASI`, dan `SUDDEN_LANE_CHANGE`, **40%–60% durasi awal (`t = 0–4 s` atau `0–5.5 s`) adalah kondisi berkendara stabil**. Pada analisis tingkat *sliding window* (misal window 1–2 detik), jendela waktu awal ini akan identik secara fisis dengan kelas `NORMAL`.
2. **Osilasi Pitch Tinggi (`NORMAL_054/055/056`) vs `ZIGZAG` pada Fitur Non-Arah:**
   Jika fitur hanya mengandalkan `gyro_mag_mean` atau `accel_z_std`, maka `NORMAL_054/055/056` (`gyro_mag_mean = 2.04–2.49 rad/s`) beririsan dan bahkan **melebihi** `ZIGZAG` (`0.84–2.19 rad/s`). Namun jika fitur dipisahkan per sumbu (`gyro_z_std` dan `gz_ma_ptp`), `ZIGZAG` (`0.73–0.87 rad/s`) terpisah sempurna dari `NORMAL` (`0.03–0.11 rad/s`).
3. **`SUDDEN_LANE_CHANGE` vs `ZIGZAG`:**
   Pada skala rekaman penuh 10 detik, keduanya terpisah 100% melalui `gz_ma_ptp` (`0.94–1.72` vs `2.49–2.98 rad/s`), `gyro_z_std` (`0.20–0.33` vs `0.73–0.87 rad/s`), dan jumlah siklus arah. Namun pada *sliding window* pendek (misal `1.0–1.5 detik`), satu setengah-siklus `ZIGZAG` dapat menyerupai manuver `SUDDEN_LANE_CHANGE` jika panjang window terlalu pendek untuk menangkap pengulangan siklus.
4. **Lonjakan Jalan (`NORMAL_043`) vs Gangguan Sesaat di Kelas `BERISIKO`:**
   Lonjakan `accel_z` sesaat (`> 3G`) muncul pada `NORMAL_043/048/049` maupun pada `SUDDEN_LANE_011/014` dan `PENGEREMAN_008`. Fitur `accel_mag_max` saja tidak aman dijadikan pemisah utama antara `NORMAL` dan `BERISIKO`.
