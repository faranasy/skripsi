# Paket deploy Random Forest ESP32 — 82 rekaman

Isi branch ini mencakup paket training/ekstraksi fitur, artefak model Random Forest yang dilatih pada 82 rekaman lolos audit, serta source firmware ESP32.

## Berkas paket

- `artifacts/rf82_esp32_deployment/source_training_fitur_82.zip`: source training, ekstraksi fitur, konfigurasi, dan manifest/audit.
- `artifacts/rf82_esp32_deployment/random_forest_82.zip`: artefak estimator Random Forest dan manifest model.
- `artifacts/rf82_esp32_deployment/paket_deploy_esp32_rf82.zip`: sketch Arduino beserta header inferensi dan data pohon Random Forest.
- `esp32/imu_risk/`: source firmware yang sama dalam bentuk folder.
- `scripts/export_esp32.py`: exporter model ke header C++ untuk firmware.

Model ini memakai 82 rekaman yang lolos audit. Rekaman `PENGEREMAN_010` yang berstatus REVIEW tidak disertakan. Firmware menggunakan skema 123 fitur yang sama dan 150 pohon Random Forest. Instruksi wiring, kalibrasi, upload, dan penggunaan serial tersedia pada `README.md` di dalam ZIP deploy ESP32.

Branch ini dibuat dari `codex/augmentasi-120`; paket model yang disertakan tetap khusus model 82 rekaman dan terpisah dari eksperimen augmentasi 120 data.
