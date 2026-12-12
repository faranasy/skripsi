#include <Arduino.h>
#include <AsyncTCP.h>
#include <ESPAsyncWebServer.h>
#include <Preferences.h>
#include <SD.h>
#include <SPI.h>
#include <WebSerial.h>
#include <WiFi.h>
#include <Wire.h>
#include "ImuInference.h"

constexpr int sda_pin = 32;
constexpr int scl_pin = 33;
constexpr int sd_cs_pin = 13;
constexpr int sd_sck_pin = 18;
constexpr int sd_miso_pin = 19;
constexpr int sd_mosi_pin = 23;
constexpr char wifi_ssid[] = "ESP32-Skripsi";
constexpr char wifi_password[] = "imu2026ok";
constexpr char results_dir[] = "/hasil_klasifikasi";
constexpr uint32_t sample_period_us = 20000;
constexpr int gyro_calibration_samples = 150;

enum class Activity { idle, calibrating, recording };

static AsyncWebServer server(80);
static bool web_ready = false;
static portMUX_TYPE command_mux = portMUX_INITIALIZER_UNLOCKED;
static char pending_web_command = 0;
static uint8_t mpu_address = 0;
static bool accel_ready = false;
static bool gyro_ready = false;
static bool sd_ready = false;
static unsigned long next_record_id = 1;
static Activity activity = Activity::idle;
static uint32_t next_sample_us = 0;
static int sample_index = 0;
static double gyro_sum[3], gyro_square[3];
static float accel_bias[3], accel_scale[3], gyro_bias[3];
static float samples_buffer[imu::samples][imu::channels];
static float vector_buffer[imu::feature_count];
static imu::Scratch scratch;

void log_message(const char *message) {
  Serial.println(message);
  if (web_ready) WebSerial.println(message);
}

void receive_web_command(uint8_t *data, size_t length) {
  if (length == 0 || length > 16) return;
  char command = 0;
  for (size_t i = 0; i < length; ++i) {
    const char byte = data[i];
    if (byte == ' ' || byte == '\t' || byte == '\r' || byte == '\n') continue;
    if (command != 0) {
      command = '?';
      break;
    }
    command = byte;
  }
  portENTER_CRITICAL(&command_mux);
  if (!pending_web_command) pending_web_command = command;
  portEXIT_CRITICAL(&command_mux);
}

char take_web_command() {
  portENTER_CRITICAL(&command_mux);
  const char command = pending_web_command;
  pending_web_command = 0;
  portEXIT_CRITICAL(&command_mux);
  return command;
}

void setup_webserial() {
  WiFi.mode(WIFI_AP);
  if (!WiFi.softAP(wifi_ssid, wifi_password)) {
    log_message("ERROR Wi-Fi gagal dimulai. Gunakan Serial Monitor USB.");
    return;
  }
  server.on("/", HTTP_GET, [](AsyncWebServerRequest *request) {
    request->redirect("/webserial");
  });
  WebSerial.onMessage(receive_web_command);
  WebSerial.begin(&server);
  server.begin();
  web_ready = true;
  Serial.printf("WebSerial: http://%s/webserial\n", WiFi.softAPIP().toString().c_str());
}

bool mount_sd() {
  if (!sd_ready) sd_ready = SD.begin(sd_cs_pin, SPI, 4000000);
  if (!sd_ready || SD.cardType() == CARD_NONE || SD.usedBytes() >= SD.totalBytes()) return false;
  if (!SD.exists(results_dir)) return SD.mkdir(results_dir);
  File directory = SD.open(results_dir);
  return directory && directory.isDirectory();
}

bool save_record(const char *label, double probability, char *path, size_t path_size) {
  char temp_path[64];
  do {
    if (next_record_id > 999999) return false;
    const unsigned long id = next_record_id++;
    snprintf(path, path_size, "%s/uji_%06lu.csv", results_dir, id);
    snprintf(temp_path, sizeof(temp_path), "%s/uji_%06lu.tmp", results_dir, id);
  } while (SD.exists(path) || SD.exists(temp_path));

  File file = SD.open(temp_path, FILE_WRITE);
  if (!file) return false;
  constexpr char header[] = "sample_index,elapsed_ms,accel_x_mps2,accel_y_mps2,accel_z_mps2,"
                            "gyro_x_cal_rads,gyro_y_cal_rads,gyro_z_cal_rads,"
                            "predicted_label,probability_risk,threshold\n";
  const size_t header_size = sizeof(header) - 1;
  bool complete = file.print(header) == header_size;
  size_t expected_bytes = header_size;
  for (int i = 0; i < imu::samples && complete; ++i) {
    const float *row = samples_buffer[i];
    char line[192];
    const int length = snprintf(line, sizeof(line),
                                "%d,%lu,%.9g,%.9g,%.9g,%.9g,%.9g,%.9g,%s,%.17g,%.17g\n",
                                i + 1, static_cast<unsigned long>(i) * (sample_period_us / 1000),
                                row[0], row[1], row[2], row[3], row[4], row[5],
                                label, probability, imu_model::threshold);
    complete = length > 0 && static_cast<size_t>(length) < sizeof(line) &&
               file.write(reinterpret_cast<const uint8_t *>(line), length) == static_cast<size_t>(length);
    if (complete) expected_bytes += length;
  }
  file.close();
  if (complete) {
    File saved = SD.open(temp_path, FILE_READ);
    complete = saved && saved.size() == expected_bytes;
    saved.close();
  }
  if (complete && SD.rename(temp_path, path)) return true;
  SD.remove(temp_path);
  return false;
}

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

void show_status() {
  log_message("c = kalibrasi gyro | p = rekam 10 detik, prediksi, simpan CSV | s = status");
  char line[160];
  snprintf(line, sizeof(line), "Random Forest | %d rekaman pelatihan | 50 Hz | MPU6050=%s | kalibrasi accel=%s | gyro=%s | SD=%s",
           imu_model::training_records, mpu_address ? "OK" : "ERROR", accel_ready ? "OK" : "BELUM",
           gyro_ready ? "SIAP" : "BELUM", sd_ready ? "TERPASANG" : "BELUM");
  log_message(line);
}

bool finish_gyro_calibration() {
  for (int c = 0; c < 3; ++c) {
    const double mean = gyro_sum[c] / gyro_calibration_samples;
    if (gyro_square[c] / gyro_calibration_samples - mean * mean > 0.15 * 0.15) return false;
    gyro_bias[c] = mean;
  }
  return true;
}

void finish_recording() {
  imu::features(samples_buffer, scratch, vector_buffer);
  const double probability = imu::risk_probability(vector_buffer);
  const char *label = probability >= imu_model::threshold ? "BERISIKO" : "NORMAL";
  char line[128];
  snprintf(line, sizeof(line), "Label=%s P(BERISIKO)=%.4f threshold=%.2f",
           label, probability, imu_model::threshold);
  log_message(line);
  char path[64];
  if (save_record(label, probability, path, sizeof(path))) {
    snprintf(line, sizeof(line), "OK CSV tersimpan di SD: %s", path);
    log_message(line);
  } else {
    SD.end();
    sd_ready = false;
    log_message("ERROR hasil gagal disimpan ke SD. Periksa kartu sebelum mengulangi p.");
  }
}

void update_sampling() {
  if (activity == Activity::idle) return;
  const int32_t late_us = static_cast<int32_t>(micros() - next_sample_us);
  if (late_us < 0) return;
  float row[imu::channels];
  if (late_us >= sample_period_us || !read_motion(row)) {
    log_message(activity == Activity::calibrating
                  ? "ERROR sampel terlewat atau I2C gagal. Ulangi c."
                  : "ERROR sampel terlewat atau I2C gagal. Ulangi p.");
    activity = Activity::idle;
    return;
  }
  next_sample_us += sample_period_us;
  if (activity == Activity::calibrating) {
    for (int c = 0; c < 3; ++c) {
      const double reading = row[c + 3];
      gyro_sum[c] += reading;
      gyro_square[c] += reading * reading;
    }
    if (++sample_index == gyro_calibration_samples) {
      gyro_ready = finish_gyro_calibration();
      log_message(gyro_ready ? "OK gyro siap" : "ERROR sensor bergerak saat kalibrasi. Ulangi c.");
      activity = Activity::idle;
    }
    return;
  }
  for (int c = 0; c < 3; ++c) {
    samples_buffer[sample_index][c] = (row[c] - accel_bias[c]) / accel_scale[c];
    samples_buffer[sample_index][c + 3] = row[c + 3] - gyro_bias[c];
  }
  if (++sample_index == imu::samples) {
    finish_recording();
    activity = Activity::idle;
  }
}

void execute_command(char command) {
  if (!command || command == '\r' || command == '\n' || command == ' ') return;
  if (command == 's' || command == 'S') {
    show_status();
    return;
  }
  if (activity != Activity::idle) {
    log_message("ESP32 sedang kalibrasi atau merekam. Tunggu hingga selesai.");
    return;
  }
  if (command != 'c' && command != 'C' && command != 'p' && command != 'P') {
    log_message("Perintah tidak dikenal. Ketik s untuk melihat perintah.");
    return;
  }
  if (!accel_ready || !mpu_address) {
    log_message("ERROR MPU6050 atau kalibrasi accelerometer belum siap. Ketik s untuk cek status.");
    return;
  }
  if (command == 'c' || command == 'C') {
    gyro_ready = false;
    memset(gyro_sum, 0, sizeof(gyro_sum));
    memset(gyro_square, 0, sizeof(gyro_square));
    activity = Activity::calibrating;
    log_message("Kalibrasi gyro, jaga sensor tetap diam selama 3 detik.");
  } else {
    if (!gyro_ready) {
      log_message("Kalibrasi gyro dengan c terlebih dahulu.");
      return;
    }
    if (!mount_sd()) {
      SD.end();
      sd_ready = false;
      log_message("ERROR microSD belum siap. Periksa kartu, ruang kosong, dan kabel, lalu ulangi p.");
      return;
    }
    activity = Activity::recording;
    log_message("Merekam 500 sampel IMU selama sekitar 10 detik...");
  }
  sample_index = 0;
  next_sample_us = micros() + sample_period_us;
}

void setup() {
  Serial.begin(115200);
  delay(1000);
  setup_webserial();
  accel_ready = load_accel_calibration();
  if (!accel_ready) log_message("ERROR kalibrasi accelerometer tidak tersedia. Kalibrasi dengan firmware akuisisi.");
  if (!Wire.begin(sda_pin, scl_pin, 400000)) {
    log_message("ERROR gagal memulai I2C.");
  } else {
    Wire.setTimeOut(5);
    if (!start_mpu()) {
      mpu_address = 0;
      log_message("ERROR MPU6050 gagal diinisialisasi. Periksa koneksi I2C.");
    }
  }
  pinMode(sd_cs_pin, OUTPUT);
  digitalWrite(sd_cs_pin, HIGH);
  SPI.begin(sd_sck_pin, sd_miso_pin, sd_mosi_pin);
  if (!mount_sd()) {
    SD.end();
    sd_ready = false;
    log_message("ERROR microSD belum siap. Periksa kartu sebelum menjalankan p.");
  }
  show_status();
}

void loop() {
  update_sampling();
  if (web_ready) WebSerial.loop();
  execute_command(take_web_command());
  if (Serial.available()) execute_command(static_cast<char>(Serial.read()));
  delay(1);
}
