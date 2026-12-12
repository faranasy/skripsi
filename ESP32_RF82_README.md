# Paket deploy Random Forest ESP32 — 82 rekaman

Isi branch ini mencakup paket training/ekstraksi fitur, artefak model Random Forest yang dilatih pada 82 rekaman lolos audit, serta source firmware ESP32.

## Berkas paket

- `artifacts/rf82_esp32_deployment/source_training_fitur_82.zip`: source training, ekstraksi fitur, konfigurasi, dan manifest/audit.
- `artifacts/rf82_esp32_deployment/random_forest_82.zip`: artefak estimator Random Forest dan manifest model.
- `artifacts/rf82_esp32_deployment/paket_deploy_esp32_rf82.zip`: sketch Arduino beserta header inferensi dan data pohon Random Forest.
- `esp32/imu_risk/`: source firmware yang sama dalam bentuk folder.
- `scripts/export_esp32.py`: exporter model ke header C++ untuk firmware.

Model memakai 82 rekaman yang lolos audit, dengan 123 fitur dan 150 pohon Random Forest. Jalankan `p` dari WebSerial atau Serial Monitor untuk merekam IMU, mengklasifikasi satu rekaman, dan menyimpan CSV hasilnya ke kartu SD. Panduan wiring, kalibrasi, upload, dan pengujian tersedia di [esp32/README.md](esp32/README.md) dan di dalam ZIP deploy ESP32.

Branch ini dibuat dari `codex/augmentasi-120`; paket model yang disertakan tetap khusus model 82 rekaman dan terpisah dari eksperimen augmentasi 120 data.
