#include <Arduino.h>
#include <Preferences.h>
#include <Wire.h>
#include "ImuInference.h"

constexpr int sda_pin = 32;
constexpr int scl_pin = 33;
constexpr uint32_t sample_period_us = 20000;
constexpr int gyro_calibration_samples = 150;

static uint8_t mpu_address = 0;
static bool gyro_ready = false;
static float accel_bias[3], accel_scale[3], gyro_bias[3];
static float samples_buffer[imu::samples][imu::channels];
static float vector_buffer[imu::feature_count];
static imu::Scratch scratch;

bool load_accel_calibration() {
  Preferences prefs;
  if (!prefs.begin("mpu6050cal", true)) return false;
  bool valid = prefs.getBool("valid", false);
  const char *bias_keys[] = {"biasX", "biasY", "biasZ"};
  const char *scale_keys[] = {"scaleX", "scaleY", "scaleZ"};
  for (int i = 0; i < 3; ++i) {
    accel_bias[i] = prefs.getFloat(bias_keys[i], NAN);
    accel_scale[i] = prefs.getFloat(scale_keys[i], NAN);
    valid = valid && isfinite(accel_bias[i]) && isfinite(accel_scale[i])
      && accel_scale[i] >= 0.50f && accel_scale[i] <= 1.50f;
  }
  prefs.end();
  return valid;
}

bool reg_write(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(mpu_address);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

bool reg_read(uint8_t reg, uint8_t *buffer, size_t count) {
  Wire.beginTransmission(mpu_address);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(mpu_address, count, true) != count) return false;
  for (size_t i = 0; i < count; ++i) {
    const int value = Wire.read();
    if (value < 0) return false;
    buffer[i] = static_cast<uint8_t>(value);
  }
  return true;
}

bool start_mpu() {
  for (uint8_t address : {0x68, 0x69}) {
    mpu_address = address;
    uint8_t who = 0;
    if (!reg_read(0x75, &who, 1) || who != 0x68) continue;
    if (!reg_write(0x6B, 0x01)) continue;  // Aktifkan sensor dengan PLL gyro.
    delay(100);
    if (reg_write(0x1A, 0x04) && reg_write(0x1B, 0x08)
        && reg_write(0x1C, 0x10) && reg_write(0x19, 19)) return true;
  }
  return false;
}

bool read_motion(float *output) {
  uint8_t raw[14];
  if (!reg_read(0x3B, raw, sizeof(raw))) return false;
  constexpr int offsets[] = {0, 2, 4, 8, 10, 12};
  bool nonzero = false;
  for (int i = 0; i < imu::channels; ++i) {
    const int p = offsets[i];
    const auto value = static_cast<int16_t>((uint16_t(raw[p]) << 8) | raw[p + 1]);
    if (value == INT16_MIN || value == INT16_MAX) return false;
    nonzero = nonzero || value != 0;
    output[i] = i < 3 ? (value / 4096.0f) * 9.80665f
                      : (value / 65.5f) * (imu::pi / 180.0);
  }
  return nonzero;
}

bool wait_for_sample(uint32_t deadline) {
  while (static_cast<int32_t>(micros() - deadline) < 0) delayMicroseconds(150);
  return uint32_t(micros() - deadline) < sample_period_us;
}

bool calibrate_gyro() {
  double sum[3] = {}, square[3] = {};
  uint32_t deadline = micros() + sample_period_us;
  for (int i = 0; i < gyro_calibration_samples; ++i) {
    float value[imu::channels];
    if (!wait_for_sample(deadline) || !read_motion(value)) return false;
    deadline += sample_period_us;
    for (int c = 0; c < 3; ++c) {
      const double reading = value[c + 3];
      sum[c] += reading;
      square[c] += reading * reading;
    }
  }
  for (int c = 0; c < 3; ++c) {
    const double mean = sum[c] / gyro_calibration_samples;
    if (square[c] / gyro_calibration_samples - mean * mean > 0.15 * 0.15) return false;
    gyro_bias[c] = mean;
  }
  return true;
}

bool record_motion() {
  uint32_t deadline = micros() + sample_period_us;
  for (auto &row : samples_buffer) {
    if (!wait_for_sample(deadline) || !read_motion(row)) return false;
    deadline += sample_period_us;
    for (int c = 0; c < 3; ++c) {
      row[c] = (row[c] - accel_bias[c]) / accel_scale[c];
      row[c + 3] -= gyro_bias[c];
    }
  }
  return true;
}

void setup() {
  Serial.begin(115200);
  delay(1000);
  if (!load_accel_calibration()) {
    Serial.println("ERROR kalibrasi accelerometer tidak tersedia. Kalibrasi dengan firmware akuisisi.");
    return;
  }
  if (!Wire.begin(sda_pin, scl_pin, 400000) || !start_mpu()) {
    Serial.println("ERROR MPU6050 gagal diinisialisasi. Periksa koneksi I2C.");
    mpu_address = 0;
    return;
  }
  Wire.setTimeOut(5);
  Serial.printf("Random Forest | %d rekaman pelatihan | 50 Hz\n", imu_model::training_records);
  Serial.println("c = kalibrasi gyro diam; p = rekam 10 detik dan prediksi");
}

void loop() {
  if (!mpu_address || !Serial.available()) {
    delay(10);
    return;
  }
  const int command = Serial.read();
  if (command == 'c' || command == 'C') {
    Serial.println("Kalibrasi gyro, jaga sensor tetap diam selama 3 detik.");
    gyro_ready = calibrate_gyro();
    Serial.println(gyro_ready ? "OK gyro siap" : "ERROR kalibrasi gyro gagal, ulangi c.");
  } else if (command == 'p' || command == 'P') {
    if (!gyro_ready) {
      Serial.println("Kalibrasi gyro dengan c terlebih dahulu.");
      return;
    }
    Serial.println("Merekam 500 sampel...");
    if (!record_motion()) {
      Serial.println("ERROR sampel terlewat atau I2C gagal. Ulangi p.");
      return;
    }
    imu::features(samples_buffer, scratch, vector_buffer);
    const double probability = imu::risk_probability(vector_buffer);
    Serial.printf("Label=%s P(BERISIKO)=%.4f threshold=%.2f\n",
                  probability >= imu_model::threshold ? "BERISIKO" : "NORMAL",
                  probability, imu_model::threshold);
  }
}
