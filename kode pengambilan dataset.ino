#include <Arduino.h>
#include <WiFi.h>
#include <AsyncTCP.h>
#include <ESPAsyncWebServer.h>
#include <WebSerial.h>
#include <Update.h>
#include <ArduinoOTA.h>

#include <Wire.h>
#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>

#include <SPI.h>
#include <SD.h>

#include <time.h>
#include <sys/time.h>
#include <string.h>
#include <math.h>
#include <Preferences.h>

// ============================================
// 1. KONFIGURASI WIFI ACCESS POINT
// ============================================

const char* WIFI_SSID = "ESP32-Skripsi";
const char* WIFI_PASSWORD = "imu2026ok";

AsyncWebServer server(80);

// ============================================
// 2. KONFIGURASI PIN
// ============================================

// MPU6050
#define SDA_PIN 32
#define SCL_PIN 33

// MicroSD
#define SD_CS   13
#define SD_SCK  18
#define SD_MISO 19
#define SD_MOSI 23

// ============================================
// 3. PARAMETER DATASET (10 DETIK @ 50 HZ)
// ============================================

#define SAMPLE_RATE_HZ       50
#define SAMPLE_PERIOD_US     20000UL
#define RECORD_DURATION_US   10000000UL
#define TARGET_SAMPLES       500

// Kalibrasi gyroscope:
// 150 sampel x 20 ms = sekitar 3 detik
#define CALIBRATION_SAMPLES  150

// Baseline yang sebelumnya terbukti membantu pada perangkat pengguna:
// I2C Fast Mode 400 kHz dan timeout 5 ms.
// Pastikan kualitas kabel/pull-up I2C memadai untuk 400 kHz.
#define I2C_CLOCK_HZ          400000UL
#define I2C_TIMEOUT_MS        5

// Register data MPU6050: ACCEL_XOUT_H sampai GYRO_ZOUT_L (14 byte).
#define MPU6050_REG_ACCEL_XOUT_H 0x3B
#define MPU6050_DATA_LENGTH      14

// Sensitivitas berdasarkan konfigurasi sensor di bawah:
// Accelerometer +/-8G = 4096 LSB/g
// Gyroscope +/-500 derajat/detik = 65.5 LSB/(derajat/detik)
#define ACCEL_LSB_PER_G       4096.0f
#define GYRO_LSB_PER_DPS      65.5f
#define STANDARD_GRAVITY      9.80665f
#define DEG_TO_RAD_F          0.017453292519943295f

// Pemeriksaan temperatur hanya untuk diagnostik, bukan fitur klasifikasi.
// Rentang pengujian sesuai rentang temperatur sensor pada spesifikasi MPU-6050.
#define TEMP_MIN_C            (-40.0f)
#define TEMP_MAX_C            (85.0f)

// Hindari menyimpan pembacaan yang mendekati batas saturasi ADC.
#define RAW_SATURATION_LIMIT  32760

// Kalibrasi accelerometer enam posisi:
// 150 sampel x 20 ms = sekitar 3 detik untuk setiap posisi.
#define ACCEL_CALIBRATION_SAMPLES 150
#define ACCEL_CAL_MIN_AXIS_MS2    6.0f
#define ACCEL_CAL_MAX_SCALE       1.50f
#define ACCEL_CAL_MIN_SCALE       0.50f
#define ACCEL_CAL_NAMESPACE       "mpu6050cal"

// ============================================
// 4. OBJEK SENSOR
// ============================================

Adafruit_MPU6050 mpu;
Preferences accelCalPrefs;

bool mpuOK = false;
bool sdOK = false;
bool webSerialReady = false;
bool sensorTestPassed = false;
uint8_t mpuAddress = 0;

uint32_t calibrationReadErrors = 0;
uint32_t recordingReadErrors = 0;
uint32_t recordingRangeErrors = 0;
uint32_t recordingTempWarnings = 0;

// ============================================
// 5. BUFFER DATA
// ============================================

struct SampleData {
  uint32_t elapsedMs;

  float ax;
  float ay;
  float az;

  float gxRaw;
  float gyRaw;
  float gzRaw;

  float temperature;
  bool temperatureValid;
};

// 500 sampel, sekitar 16 KB RAM
SampleData dataBuffer[TARGET_SAMPLES];

uint16_t sampleCount = 0;
uint32_t missedSamples = 0;

struct MPU6050Reading {
  int16_t rawAx, rawAy, rawAz;
  int16_t rawTemp;
  int16_t rawGx, rawGy, rawGz;

  float ax, ay, az;       // m/s^2
  float gx, gy, gz;       // rad/s, belum dikurangi bias
  float temperatureC;     // diagnostik saja
  bool temperatureValid;
};

String lastMPUError = "Belum ada pembacaan";

// ============================================
// 6. STATUS PROGRAM
// ============================================

enum SystemState {
  IDLE,
  CALIBRATING,
  ACCEL_CALIBRATING,
  RECORDING
};

SystemState systemState = IDLE;

bool calibrationReady = false;

// Bias gyroscope hasil kalibrasi
float gyroBiasX = 0.0;
float gyroBiasY = 0.0;
float gyroBiasZ = 0.0;

// Parameter kalibrasi accelerometer per sumbu.
// Koreksi: (nilai_terukur - bias) / faktor_skala.
// Nilai ini disimpan permanen pada NVS ESP32.
bool accelCalibrationValid = false;
float accelBiasX = 0.0f;
float accelBiasY = 0.0f;
float accelBiasZ = 0.0f;
float accelScaleX = 1.0f;
float accelScaleY = 1.0f;
float accelScaleZ = 1.0f;

// Urutan pengukuran: +X ke atas, -X ke atas, +Y ke atas,
// -Y ke atas, +Z ke atas, -Z ke atas.
const char* accelFaceNames[6] = {
  "+X menghadap ke atas", "-X menghadap ke atas",
  "+Y menghadap ke atas", "-Y menghadap ke atas",
  "+Z menghadap ke atas", "-Z menghadap ke atas"
};

float accelFaceMeans[6][3] = {{0}};
uint8_t accelCalFaceIndex = 0;
bool accelCalCaptureActive = false;
uint16_t accelCalSampleCount = 0;
uint32_t accelCalNextSampleUs = 0;
uint32_t accelCalMissedSamples = 0;
uint32_t accelCalReadErrors = 0;
double accelCalSumX = 0.0;
double accelCalSumY = 0.0;
double accelCalSumZ = 0.0;

// ============================================
// 7. VARIABEL KALIBRASI
// ============================================

uint16_t calibrationCount = 0;

double gyroSumX = 0;
double gyroSumY = 0;
double gyroSumZ = 0;

uint32_t calibrationNextSampleUs = 0;
uint32_t calibrationMissedSamples = 0;

// ============================================
// 8. VARIABEL RECORDING & PENAMAAN FOLDER/FILE
// ============================================

char recordLabel[16];     // Contoh: NORMAL atau BERISIKO
char recordScenario[24];  // Contoh: TIDAK_ADA, PENGEREMAN, AKSELERASI, SUDDEN_LANE_CHANGE, ZIGZAG
char recordFolder[32];    // Contoh: /NORMAL atau /BERISIKO_SUDDEN_LANE
char recordPrefix[32];    // Contoh: NORMAL atau BERISIKO_SUDDEN_LANE

uint32_t recordStartUs = 0;
uint32_t recordStartMs = 0;

uint32_t recordNextSampleUs = 0;
uint32_t lastProgressSecond = 0;

// ============================================
// 9. VARIABEL WAKTU
// ============================================

bool clockIsSet = false;

// ============================================
// 10. BUFFER PERINTAH WEBSERIAL, SERIAL & OTA
// ============================================

portMUX_TYPE commandMux = portMUX_INITIALIZER_UNLOCKED;

char pendingCommand[80] = "";
volatile bool commandPending = false;

char serialInputBuffer[80];
uint8_t serialInputIndex = 0;

bool shouldReboot = false;
unsigned long rebootTimer = 0;

const char OTA_HTML[] PROGMEM = R"rawliteral(
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>ESP32 OTA Update</title>
  <style>
    body { font-family: sans-serif; max-width: 420px; margin: 40px auto; padding: 0 16px; }
    .box { border: 1px solid #ccc; padding: 20px; border-radius: 8px; }
    progress { width: 100%; height: 22px; margin-top: 12px; }
    button { margin-top: 12px; padding: 8px 16px; cursor: pointer; }
  </style>
</head>
<body>
  <div class="box">
    <h3>ESP32 Dataset Logger - OTA Update</h3>
    <input type="file" id="file" accept=".bin"><br>
    <button onclick="upload()">Upload Firmware (.bin)</button>
    <progress id="prg" value="0" max="100"></progress>
    <p id="status">Pilih file .bin hasil compile.</p>
  </div>
  <script>
    function upload() {
      const file = document.getElementById('file').files[0];
      if (!file) { alert('Pilih file .bin terlebih dahulu!'); return; }
      const formData = new FormData();
      formData.append('update', file);
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/update', true);
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) {
          const pct = Math.round((e.loaded / e.total) * 100);
          document.getElementById('prg').value = pct;
          document.getElementById('status').innerText = 'Mengunggah: ' + pct + '%';
        }
      };
      xhr.onload = () => {
        document.getElementById('status').innerText = xhr.responseText;
      };
      xhr.onerror = () => {
        document.getElementById('status').innerText = 'Koneksi terputus atau gagal.';
      };
      xhr.send(formData);
    }
  </script>
</body>
</html>
)rawliteral";

// ============================================
// 11. FUNGSI LOG
// ============================================

void logMessage(const String& message) {
  Serial.println(message);
  if (webSerialReady) {
    WebSerial.println(message);
  }
}

// ============================================
// 12. CALLBACK WEBSERIAL
// ============================================

void onWebSerialMessage(uint8_t* data, size_t len) {

  char received[80];

  size_t n = len;

  if (n >= sizeof(received)) {
    n = sizeof(received) - 1;
  }

  memcpy(received, data, n);
  received[n] = '\0';

  for (size_t i = 0; i < n; i++) {
    if (received[i] == '\r' || received[i] == '\n') {
      received[i] = ' ';
    }
  }

  portENTER_CRITICAL(&commandMux);

  strncpy(
    pendingCommand,
    received,
    sizeof(pendingCommand) - 1
  );

  pendingCommand[sizeof(pendingCommand) - 1] = '\0';

  commandPending = true;

  portEXIT_CRITICAL(&commandMux);
}

// ============================================
// 12B. INISIALISASI OTA (WEB OTA & ARDUINO OTA)
// ============================================

void setupOTA() {
  server.on("/update", HTTP_GET, [](AsyncWebServerRequest *request) {
    request->send_P(200, "text/html", OTA_HTML);
  });

  server.on("/update", HTTP_POST, [](AsyncWebServerRequest *request) {
    bool ok = !Update.hasError();
    AsyncWebServerResponse *response = request->beginResponse(
      200,
      "text/plain",
      ok ? "Update BERHASIL! ESP32 akan restart..." : "Update GAGAL! Periksa file .bin."
    );
    response->addHeader("Connection", "close");
    request->send(response);

    if (ok) {
      shouldReboot = true;
      rebootTimer = millis();
    }
  }, [](AsyncWebServerRequest *request, String filename, size_t index, uint8_t *data, size_t len, bool final) {
    if (!index) {
      Serial.printf("Mulai Web OTA: %s\n", filename.c_str());
      systemState = IDLE;
      calibrationReady = false;
      SD.end();

      if (!Update.begin(UPDATE_SIZE_UNKNOWN)) {
        Update.printError(Serial);
      }
    }

    if (!Update.hasError()) {
      if (Update.write(data, len) != len) {
        Update.printError(Serial);
      }
    }

    if (final) {
      if (Update.end(true)) {
        Serial.printf("Web OTA Selesai: %u bytes\n", index + len);
      } else {
        Update.printError(Serial);
      }
    }
  });

  ArduinoOTA.setHostname("esp32-skripsi");

  ArduinoOTA.onStart([]() {
    systemState = IDLE;
    calibrationReady = false;
    SD.end();
    Serial.println("Mulai ArduinoOTA...");
  });

  ArduinoOTA.onEnd([]() {
    Serial.println("\nArduinoOTA Selesai.");
  });

  ArduinoOTA.onError([](ota_error_t error) {
    Serial.printf("ArduinoOTA Error[%u]\n", error);
  });

  ArduinoOTA.begin();
}

// ============================================
// 13. INISIALISASI WIFI DAN WEBSERIAL
// ============================================

void setupWiFiWebSerial() {

  WiFi.mode(WIFI_AP);

  bool apStarted = WiFi.softAP(
    WIFI_SSID,
    WIFI_PASSWORD
  );

  if (apStarted) {
    logMessage("WiFi Access Point berhasil dibuat!");
    logMessage("IP Address: " + WiFi.softAPIP().toString());
  } else {
    logMessage("GAGAL membuat Access Point!");
  }

  server.on("/", HTTP_GET, [](AsyncWebServerRequest *request) {
    request->send(
      200,
      "text/plain",
      "ESP32 Dataset Acquisition. Buka /webserial atau /update."
    );
  });

  setupOTA();

  WebSerial.begin(&server);
  WebSerial.onMessage(onWebSerialMessage);
  server.begin();
  webSerialReady = true;

  logMessage("WebSerial berhasil dijalankan!");
  logMessage("WebSerial : http://" + WiFi.softAPIP().toString() + "/webserial");
  logMessage("Web OTA   : http://" + WiFi.softAPIP().toString() + "/update");
}

// ============================================
// 14. INISIALISASI MPU6050 DAN PEMBACAAN I2C TERVALIDASI
// ============================================

int16_t combineSigned16(uint8_t highByte, uint8_t lowByte) {
  uint16_t combined = ((uint16_t)highByte << 8) | lowByte;
  return (int16_t)combined;
}

bool isFiniteMotion(const MPU6050Reading& r) {
  return isfinite(r.ax) && isfinite(r.ay) && isfinite(r.az) &&
         isfinite(r.gx) && isfinite(r.gy) && isfinite(r.gz);
}

bool hasAnyNonZeroMotionRaw(const MPU6050Reading& r) {
  // Enam kanal gerak semuanya nol sekaligus tidak masuk akal untuk MPU6050
  // yang sedang beroperasi; kemungkinan data register nol/stale.
  return (r.rawAx != 0 || r.rawAy != 0 || r.rawAz != 0 ||
          r.rawGx != 0 || r.rawGy != 0 || r.rawGz != 0);
}

bool isMotionRawInRange(const MPU6050Reading& r) {
  // Tolak blok gerak yang seluruh enam kanalnya nol.
  if (!hasAnyNonZeroMotionRaw(r)) {
    return false;
  }

  // Nilai yang mencapai batas ADC menandakan kemungkinan saturasi.
  if (abs((int32_t)r.rawAx) >= RAW_SATURATION_LIMIT ||
      abs((int32_t)r.rawAy) >= RAW_SATURATION_LIMIT ||
      abs((int32_t)r.rawAz) >= RAW_SATURATION_LIMIT ||
      abs((int32_t)r.rawGx) >= RAW_SATURATION_LIMIT ||
      abs((int32_t)r.rawGy) >= RAW_SATURATION_LIMIT ||
      abs((int32_t)r.rawGz) >= RAW_SATURATION_LIMIT) {
    return false;
  }

  return isFiniteMotion(r);
}

// Membaca semua register akselerometer, temperatur, dan gyroscope
// dalam SATU burst read 14 byte. Keberhasilan transaksi diperiksa eksplisit.
bool readMPU6050(MPU6050Reading& out) {
  if (!mpuOK || mpuAddress == 0) {
    lastMPUError = "MPU6050 belum terinisialisasi";
    return false;
  }

  Wire.beginTransmission(mpuAddress);
  if (Wire.write((uint8_t)MPU6050_REG_ACCEL_XOUT_H) != 1) {
    lastMPUError = "Gagal mengirim alamat register awal";
    return false;
  }

  uint8_t txError = Wire.endTransmission(false); // repeated-start
  if (txError != 0) {
    lastMPUError = "I2C endTransmission error=" + String(txError);
    return false;
  }

  size_t received = Wire.requestFrom((uint8_t)mpuAddress,
                                     (size_t)MPU6050_DATA_LENGTH,
                                     (bool)true);
  if (received != MPU6050_DATA_LENGTH || Wire.available() < MPU6050_DATA_LENGTH) {
    while (Wire.available()) Wire.read();
    lastMPUError = "Data I2C tidak lengkap: " + String((unsigned int)received) + "/14 byte";
    return false;
  }

  uint8_t data[MPU6050_DATA_LENGTH];
  for (uint8_t i = 0; i < MPU6050_DATA_LENGTH; i++) {
    int value = Wire.read();
    if (value < 0) {
      while (Wire.available()) Wire.read();
      lastMPUError = "Gagal membaca byte I2C ke-" + String(i);
      return false;
    }
    data[i] = (uint8_t)value;
  }

  out.rawAx = combineSigned16(data[0], data[1]);
  out.rawAy = combineSigned16(data[2], data[3]);
  out.rawAz = combineSigned16(data[4], data[5]);
  out.rawTemp = combineSigned16(data[6], data[7]);
  out.rawGx = combineSigned16(data[8], data[9]);
  out.rawGy = combineSigned16(data[10], data[11]);
  out.rawGz = combineSigned16(data[12], data[13]);

  out.ax = ((float)out.rawAx / ACCEL_LSB_PER_G) * STANDARD_GRAVITY;
  out.ay = ((float)out.rawAy / ACCEL_LSB_PER_G) * STANDARD_GRAVITY;
  out.az = ((float)out.rawAz / ACCEL_LSB_PER_G) * STANDARD_GRAVITY;

  out.gx = ((float)out.rawGx / GYRO_LSB_PER_DPS) * DEG_TO_RAD_F;
  out.gy = ((float)out.rawGy / GYRO_LSB_PER_DPS) * DEG_TO_RAD_F;
  out.gz = ((float)out.rawGz / GYRO_LSB_PER_DPS) * DEG_TO_RAD_F;

  out.temperatureC = ((float)out.rawTemp / 340.0f) + 36.53f;
  out.temperatureValid = isfinite(out.temperatureC) &&
                         out.temperatureC >= TEMP_MIN_C &&
                         out.temperatureC <= TEMP_MAX_C;

  lastMPUError = "OK";
  return true;
}

void setupMPU6050() {
  logMessage("Memeriksa MPU6050...");

  if (!Wire.begin(SDA_PIN, SCL_PIN)) {
    mpuOK = false;
    logMessage("GAGAL menginisialisasi I2C. Periksa pin SDA/SCL.");
    return;
  }

  Wire.setClock(I2C_CLOCK_HZ);
  Wire.setTimeOut(I2C_TIMEOUT_MS);

  logMessage("I2C clock: " + String(I2C_CLOCK_HZ) + " Hz");
  logMessage("I2C timeout: " + String(I2C_TIMEOUT_MS) + " ms");

  mpuOK = mpu.begin(0x68, &Wire);
  if (mpuOK) {
    mpuAddress = 0x68;
  } else {
    mpuOK = mpu.begin(0x69, &Wire);
    if (mpuOK) mpuAddress = 0x69;
  }

  if (!mpuOK) {
    mpuAddress = 0;
    logMessage("MPU6050 GAGAL TERDETEKSI pada 0x68 maupun 0x69!");
    return;
  }

  mpu.setAccelerometerRange(MPU6050_RANGE_8_G);
  mpu.setGyroRange(MPU6050_RANGE_500_DEG);
  mpu.setFilterBandwidth(MPU6050_BAND_21_HZ);
  delay(100);

  MPU6050Reading testReading;
  if (!readMPU6050(testReading)) {
    mpuOK = false;
    logMessage("MPU6050 terdeteksi, tetapi burst read pertama gagal: " + lastMPUError);
    return;
  }

  logMessage("MPU6050 BERHASIL TERDETEKSI pada alamat 0x" + String(mpuAddress, HEX));
  logMessage("Konfigurasi: Accelerometer +/-8G, Gyroscope +/-500 dps, DLPF 21 Hz");
  logMessage("Pembacaan I2C 14 byte: BERHASIL");
  if (!testReading.temperatureValid) {
    logMessage("PERINGATAN: temperatur internal di luar rentang diagnostik: " + String(testReading.temperatureC, 2) + " C");
  }
}

void scanI2CBus() {
  if (systemState != IDLE) {
    logMessage("Scan I2C hanya dapat dilakukan saat IDLE.");
    return;
  }

  logMessage("Memindai alamat I2C...");
  uint8_t found = 0;
  for (uint8_t address = 1; address < 127; address++) {
    Wire.beginTransmission(address);
    uint8_t error = Wire.endTransmission();
    if (error == 0) {
      logMessage("Perangkat ditemukan pada 0x" + String(address, HEX));
      found++;
    }
    delay(2);
  }
  logMessage("Jumlah perangkat I2C ditemukan: " + String(found));
}

void checkSensorOnce() {
  if (systemState != IDLE) {
    logMessage("Pemeriksaan sensor hanya dapat dilakukan saat IDLE.");
    return;
  }

  MPU6050Reading r;
  if (!readMPU6050(r)) {
    logMessage("PEMBACAAN SENSOR GAGAL: " + lastMPUError);
    return;
  }

  logMessage("Transaksi I2C burst 14 byte: BERHASIL.");
  logMessage("Accel [m/s^2]: X=" + String(r.ax, 4) +
             " Y=" + String(r.ay, 4) + " Z=" + String(r.az, 4));
  logMessage("Gyro [rad/s]: X=" + String(r.gx, 5) +
             " Y=" + String(r.gy, 5) + " Z=" + String(r.gz, 5));
  logMessage("Temperatur diagnostik: " + String(r.temperatureC, 2) +
             " C | status=" + String(r.temperatureValid ? "VALID" : "DI LUAR RENTANG"));
  if (accelCalibrationValid) {
    float correctedX = (r.ax - accelBiasX) / accelScaleX;
    float correctedY = (r.ay - accelBiasY) / accelScaleY;
    float correctedZ = (r.az - accelBiasZ) / accelScaleZ;
    logMessage("Accel terkoreksi [m/s^2]: X=" + String(correctedX, 4) +
               " Y=" + String(correctedY, 4) + " Z=" + String(correctedZ, 4));
  } else {
    logMessage("Accel belum dikoreksi: kalibrasi 6 posisi belum tersedia.");
  }
  if (!hasAnyNonZeroMotionRaw(r)) {
    logMessage("STATUS DATA GERAK: TIDAK VALID - keenam kanal accelerometer/gyroscope bernilai nol.");
  } else {
    logMessage("Status rentang gerak: " + String(isMotionRawInRange(r) ? "VALID" : "SATURASI/NILAI TIDAK VALID"));
  }
}

void runSensorTest() {
  if (systemState != IDLE) {
    logMessage("Uji sensor hanya dapat dilakukan saat IDLE.");
    return;
  }
  if (!mpuOK) {
    logMessage("MPU6050 belum siap.");
    return;
  }

  const uint16_t TEST_SAMPLES = 100;
  uint16_t successCount = 0;
  uint16_t readErrorCount = 0;
  uint16_t rangeErrorCount = 0;
  uint16_t tempWarningCount = 0;

  float minimum[7] = {  1e9,  1e9,  1e9,  1e9,  1e9,  1e9,  1e9 };
  float maximum[7] = { -1e9, -1e9, -1e9, -1e9, -1e9, -1e9, -1e9 };

  logMessage("UJI SENSOR DIMULAI: 100 pembacaan / sekitar 2 detik.");
  logMessage("Pastikan sensor diam dan tidak disentuh selama pengujian.");

  uint32_t nextSample = micros();
  for (uint16_t i = 0; i < TEST_SAMPLES; i++) {
    while ((int32_t)(micros() - nextSample) < 0) {
      delayMicroseconds(100);
    }

    MPU6050Reading r;
    if (!readMPU6050(r)) {
      readErrorCount++;
    } else {
      successCount++;
      if (!isMotionRawInRange(r)) rangeErrorCount++;
      if (!r.temperatureValid) tempWarningCount++;

      float values[7] = { r.ax, r.ay, r.az, r.gx, r.gy, r.gz, r.temperatureC };
      for (uint8_t j = 0; j < 7; j++) {
        if (values[j] < minimum[j]) minimum[j] = values[j];
        if (values[j] > maximum[j]) maximum[j] = values[j];
      }
    }
    nextSample += SAMPLE_PERIOD_US;
  }

  logMessage("----- HASIL UJI SENSOR -----");
  logMessage("Transaksi I2C lengkap: " + String(successCount) + "/" + String(TEST_SAMPLES));
  logMessage("Kegagalan I2C: " + String(readErrorCount));
  logMessage("Data gerak nol/saturasi/tidak valid: " + String(rangeErrorCount));
  logMessage("Temperatur di luar rentang diagnostik: " + String(tempWarningCount));

  if (successCount > 0) {
    const char* names[7] = {"Accel X", "Accel Y", "Accel Z", "Gyro X", "Gyro Y", "Gyro Z", "Temp"};
    const char* units[7] = {"m/s^2", "m/s^2", "m/s^2", "rad/s", "rad/s", "rad/s", "C"};
    for (uint8_t j = 0; j < 7; j++) {
      logMessage(String(names[j]) + " min=" + String(minimum[j], 4) +
                 " max=" + String(maximum[j], 4) + " " + units[j]);
    }
  }

  sensorTestPassed = (readErrorCount == 0 &&
                      rangeErrorCount == 0 &&
                      tempWarningCount == 0 &&
                      successCount == TEST_SAMPLES);

  if (sensorTestPassed) {
    logMessage("HASIL: LOLOS. Komunikasi I2C dan seluruh pemeriksaan sensor awal normal.");
  } else {
    logMessage("HASIL: BELUM LOLOS. Periksa kabel, catu daya, konektor, dan modul MPU6050.");
  }
  if (tempWarningCount > 0) {
    logMessage("CATATAN: temperatur bukan fitur XGBoost, tetapi anomali ini perlu dibereskan sebelum akuisisi utama.");
  }
  logMessage("----------------------------");
}

// ============================================
// 15. INISIALISASI MICROSD
// ============================================

void setupSDCard() {

  logMessage("Memeriksa microSD...");

  pinMode(SD_CS, OUTPUT);
  digitalWrite(SD_CS, HIGH);
  SPI.begin(SD_SCK, SD_MISO, SD_MOSI);

  if (!SD.begin(SD_CS, SPI, 4000000)) {
    sdOK = false;
    logMessage("microSD GAGAL DIINISIALISASI!");
    return;
  }

  if (SD.cardType() == CARD_NONE) {
    sdOK = false;
    logMessage("Kartu microSD tidak ditemukan!");
    return;
  }

  sdOK = true;

  logMessage("microSD BERHASIL TERDETEKSI!");

  uint64_t cardSize = SD.cardSize() / (1024 * 1024);

  logMessage("Kapasitas microSD: " + String((unsigned long)cardSize) + " MB");
}

// ============================================
// 16. MENGATUR WAKTU SECARA MANUAL
// ============================================

void setLocalClock(String command) {

  int year, month, day;
  int hour, minute, second;

  int parsed = sscanf(
    command.c_str(),
    "waktu %d-%d-%d %d:%d:%d",
    &year,
    &month,
    &day,
    &hour,
    &minute,
    &second
  );

  if (parsed != 6) {
    logMessage("Format waktu salah!");
    logMessage("Contoh: waktu 2026-12-05 17:30:00");
    return;
  }

  if (
    year < 2024 ||
    month < 1 || month > 12 ||
    day < 1 || day > 31 ||
    hour < 0 || hour > 23 ||
    minute < 0 || minute > 59 ||
    second < 0 || second > 59
  ) {
    logMessage("Nilai tanggal atau waktu tidak valid!");
    return;
  }

  setenv("TZ", "WIB-7", 1);
  tzset();

  struct tm timeInfo = {};

  timeInfo.tm_year = year - 1900;
  timeInfo.tm_mon  = month - 1;
  timeInfo.tm_mday = day;

  timeInfo.tm_hour = hour;
  timeInfo.tm_min  = minute;
  timeInfo.tm_sec  = second;

  timeInfo.tm_isdst = -1;

  time_t epoch = mktime(&timeInfo);

  if (
    timeInfo.tm_year != year - 1900 ||
    timeInfo.tm_mon != month - 1 ||
    timeInfo.tm_mday != day ||
    epoch < 0
  ) {
    logMessage("Tanggal tidak valid!");
    return;
  }

  struct timeval tv;
  tv.tv_sec = epoch;
  tv.tv_usec = 0;

  if (settimeofday(&tv, nullptr) == 0) {
    clockIsSet = true;
    logMessage("Waktu ESP32 berhasil diatur!");
    logMessage("Waktu WIB: " + command.substring(6));
  } else {
    logMessage("Gagal mengatur waktu ESP32!");
  }
}

// ============================================
// 17. MEMBUAT TOKEN WAKTU_TANGGAL FILE
// ============================================

void createWaktuTanggalToken(char* output, size_t outputSize) {

  if (clockIsSet) {
    time_t now = time(nullptr);
    struct tm timeInfo;
    localtime_r(&now, &timeInfo);
    // Format konsisten dengan dataset: YYYYMMDD_HHMMSS (contoh: 20261207_181500)
    strftime(output, outputSize, "%Y%m%d_%H%M%S", &timeInfo);
  } else {
    // Fallback jika jam belum diatur manual
    snprintf(output, outputSize, "UPTIME_%06lus", (unsigned long)(recordStartMs / 1000UL));
  }
}

uint16_t getNextRecordIndex(const char* folderPath, const char* filePrefix) {
  uint16_t maxIndex = 0;
  File dir = SD.open(folderPath);
  if (!dir || !dir.isDirectory()) {
    if (dir) dir.close();
    return 1;
  }

  size_t prefixLen = strlen(filePrefix);
  File entry = dir.openNextFile();
  while (entry) {
    if (!entry.isDirectory()) {
      const char* fullName = entry.name();
      const char* baseName = strrchr(fullName, '/');
      baseName = (baseName != nullptr) ? (baseName + 1) : fullName;

      if (strncmp(baseName, filePrefix, prefixLen) == 0 &&
          baseName[prefixLen] == '_') {
        const char* idxStart = baseName + prefixLen + 1;
        char* endPtr = nullptr;
        unsigned long parsedIdx = strtoul(idxStart, &endPtr, 10);
        if (endPtr != idxStart && *endPtr == '_' && parsedIdx <= 9999UL && parsedIdx > maxIndex) {
          maxIndex = (uint16_t)parsedIdx;
        }
      }
    }
    entry.close();
    entry = dir.openNextFile();
  }
  dir.close();
  return maxIndex + 1;
}

// ============================================
// 18. MEMASTIKAN FOLDER TUJUAN ADA DI MICROSD
// ============================================

bool ensureFolderExists(const char* folderPath) {
  if (SD.exists(folderPath)) {
    return true;
  }
  return SD.mkdir(folderPath);
}

// ============================================
// 18B. KALIBRASI ACCELEROMETER ENAM POSISI
// ============================================

void loadAccelCalibration() {
  if (!accelCalPrefs.begin(ACCEL_CAL_NAMESPACE, true)) {
    accelCalibrationValid = false;
    logMessage("Kalibrasi accelerometer tersimpan tidak dapat dibuka.");
    return;
  }

  bool storedValid = accelCalPrefs.getBool("valid", false);
  float bx = accelCalPrefs.getFloat("biasX", 0.0f);
  float by = accelCalPrefs.getFloat("biasY", 0.0f);
  float bz = accelCalPrefs.getFloat("biasZ", 0.0f);
  float sx = accelCalPrefs.getFloat("scaleX", 1.0f);
  float sy = accelCalPrefs.getFloat("scaleY", 1.0f);
  float sz = accelCalPrefs.getFloat("scaleZ", 1.0f);
  accelCalPrefs.end();

  bool valuesValid = isfinite(bx) && isfinite(by) && isfinite(bz) &&
                     isfinite(sx) && isfinite(sy) && isfinite(sz) &&
                     sx >= ACCEL_CAL_MIN_SCALE && sx <= ACCEL_CAL_MAX_SCALE &&
                     sy >= ACCEL_CAL_MIN_SCALE && sy <= ACCEL_CAL_MAX_SCALE &&
                     sz >= ACCEL_CAL_MIN_SCALE && sz <= ACCEL_CAL_MAX_SCALE;

  accelCalibrationValid = storedValid && valuesValid;
  if (accelCalibrationValid) {
    accelBiasX = bx; accelBiasY = by; accelBiasZ = bz;
    accelScaleX = sx; accelScaleY = sy; accelScaleZ = sz;
    logMessage("Kalibrasi accelerometer enam posisi ditemukan di memori ESP32.");
    logMessage("Bias XYZ: " + String(bx, 5) + ", " + String(by, 5) + ", " + String(bz, 5) + " m/s^2");
    logMessage("Skala XYZ: " + String(sx, 6) + ", " + String(sy, 6) + ", " + String(sz, 6));
  } else {
    accelCalibrationValid = false;
    logMessage("Kalibrasi accelerometer enam posisi BELUM tersedia. Jalankan perintah '0'.");
  }
}

bool saveAccelCalibration() {
  if (!accelCalPrefs.begin(ACCEL_CAL_NAMESPACE, false)) {
    logMessage("GAGAL membuka memori NVS untuk menyimpan kalibrasi accelerometer.");
    return false;
  }

  // Tandai tidak valid lebih dahulu agar data parsial tidak dianggap kalibrasi lengkap.
  accelCalPrefs.putBool("valid", false);
  size_t n1 = accelCalPrefs.putFloat("biasX", accelBiasX);
  size_t n2 = accelCalPrefs.putFloat("biasY", accelBiasY);
  size_t n3 = accelCalPrefs.putFloat("biasZ", accelBiasZ);
  size_t n4 = accelCalPrefs.putFloat("scaleX", accelScaleX);
  size_t n5 = accelCalPrefs.putFloat("scaleY", accelScaleY);
  size_t n6 = accelCalPrefs.putFloat("scaleZ", accelScaleZ);
  bool allWritten = n1 > 0 && n2 > 0 && n3 > 0 && n4 > 0 && n5 > 0 && n6 > 0;
  size_t validWritten = 0;
  if (allWritten) validWritten = accelCalPrefs.putBool("valid", true);
  accelCalPrefs.end();

  return allWritten && validWritten > 0;
}

void printAccelFacePrompt() {
  if (accelCalFaceIndex >= 6) return;
  logMessage("--------------------------------------------");
  logMessage("POSISI " + String(accelCalFaceIndex + 1) + "/6: " + String(accelFaceNames[accelCalFaceIndex]));
  logMessage("Atur MPU6050 dengan arah tersebut benar-benar menghadap ke atas.");
  logMessage("Stabilkan sensor di meja/penyangga, lalu ketik: ambil");
  logMessage("Pengambilan rata-rata: 150 sampel, interval 20 ms (~3 detik).");
  logMessage("--------------------------------------------");
}

void startAccelCalibration() {
  if (systemState != IDLE) {
    logMessage("Sistem sedang sibuk. Kalibrasi accelerometer tidak dapat dimulai.");
    return;
  }
  if (!mpuOK || !sensorTestPassed) {
    logMessage("UJI SENSOR BELUM LOLOS. Jalankan uji_sensor terlebih dahulu.");
    return;
  }

  accelCalFaceIndex = 0;
  accelCalCaptureActive = false;
  accelCalSampleCount = 0;
  accelCalMissedSamples = 0;
  accelCalReadErrors = 0;
  memset(accelFaceMeans, 0, sizeof(accelFaceMeans));
  systemState = ACCEL_CALIBRATING;

  logMessage("KALIBRASI ACCELEROMETER ENAM POSISI DIMULAI.");
  logMessage("Ini BERBEDA dari kalibrasi gyroscope [1].");
  logMessage("Lepaskan modul dari dudukan motor bila perlu, tetapi jangan ubah kabel secara berbahaya.");
  logMessage("Lakukan keenam posisi sesuai tanda sumbu X/Y/Z pada PCB.");
  printAccelFacePrompt();
}

void beginAccelFaceCapture() {
  if (systemState != ACCEL_CALIBRATING) {
    logMessage("Tidak sedang dalam mode kalibrasi accelerometer. Ketik '0' dahulu.");
    return;
  }
  if (accelCalCaptureActive) {
    logMessage("Pengambilan posisi sedang berlangsung. Tunggu hingga selesai.");
    return;
  }

  accelCalSampleCount = 0;
  accelCalMissedSamples = 0;
  accelCalReadErrors = 0;
  accelCalSumX = 0.0;
  accelCalSumY = 0.0;
  accelCalSumZ = 0.0;
  accelCalNextSampleUs = micros();
  accelCalCaptureActive = true;
  logMessage("Mengambil posisi " + String(accelCalFaceIndex + 1) + "/6: " + String(accelFaceNames[accelCalFaceIndex]));
  logMessage("Jangan sentuh atau gerakkan sensor selama sekitar 3 detik.");
}

bool accelFaceOrientationLooksCorrect(uint8_t faceIndex, float mx, float my, float mz) {
  float values[3] = {mx, my, mz};
  uint8_t axis = faceIndex / 2;
  float sign = (faceIndex % 2 == 0) ? 1.0f : -1.0f;
  float expected = values[axis] * sign;
  float otherMax = 0.0f;

  for (uint8_t i = 0; i < 3; i++) {
    if (i != axis && fabsf(values[i]) > otherMax) otherMax = fabsf(values[i]);
  }

  return expected >= ACCEL_CAL_MIN_AXIS_MS2 && expected >= (otherMax + 2.0f);
}

void finishAccelFaceCapture() {
  accelCalCaptureActive = false;

  if (accelCalMissedSamples > 0 || accelCalReadErrors > 0 ||
      accelCalSampleCount != ACCEL_CALIBRATION_SAMPLES) {
    logMessage("POSISI DITOLAK: pengambilan tidak lengkap/stabil.");
    logMessage("Sampel=" + String(accelCalSampleCount) +
               ", missed=" + String(accelCalMissedSamples) +
               ", I2C error=" + String(accelCalReadErrors));
    logMessage("Ulangi posisi yang sama setelah sensor stabil. Ketik 'ambil'.");
    return;
  }

  float mx = (float)(accelCalSumX / accelCalSampleCount);
  float my = (float)(accelCalSumY / accelCalSampleCount);
  float mz = (float)(accelCalSumZ / accelCalSampleCount);

  if (!accelFaceOrientationLooksCorrect(accelCalFaceIndex, mx, my, mz)) {
    logMessage("POSISI TIDAK SESUAI ARAH YANG DIMINTA.");
    logMessage("Rata-rata terbaca X=" + String(mx, 4) +
               ", Y=" + String(my, 4) + ", Z=" + String(mz, 4) + " m/s^2");
    logMessage("Periksa tanda sumbu pada PCB dan arah yang menghadap ke atas, lalu ketik 'ambil' lagi.");
    return;
  }

  accelFaceMeans[accelCalFaceIndex][0] = mx;
  accelFaceMeans[accelCalFaceIndex][1] = my;
  accelFaceMeans[accelCalFaceIndex][2] = mz;

  logMessage("POSISI BERHASIL DIREKAM: " + String(accelFaceNames[accelCalFaceIndex]));
  logMessage("Rata-rata Accel X=" + String(mx, 5) +
             ", Y=" + String(my, 5) + ", Z=" + String(mz, 5) + " m/s^2");

  accelCalFaceIndex++;
  if (accelCalFaceIndex < 6) {
    printAccelFacePrompt();
    return;
  }

  // Urutan face: +X, -X, +Y, -Y, +Z, -Z.
  // Hitung dahulu ke variabel sementara agar kalibrasi lama tidak tertimpa
  // bila orientasi atau penyimpanan kalibrasi baru gagal.
  float newBiasX = (accelFaceMeans[0][0] + accelFaceMeans[1][0]) * 0.5f;
  float newBiasY = (accelFaceMeans[2][1] + accelFaceMeans[3][1]) * 0.5f;
  float newBiasZ = (accelFaceMeans[4][2] + accelFaceMeans[5][2]) * 0.5f;

  float newScaleX = (accelFaceMeans[0][0] - accelFaceMeans[1][0]) / (2.0f * STANDARD_GRAVITY);
  float newScaleY = (accelFaceMeans[2][1] - accelFaceMeans[3][1]) / (2.0f * STANDARD_GRAVITY);
  float newScaleZ = (accelFaceMeans[4][2] - accelFaceMeans[5][2]) / (2.0f * STANDARD_GRAVITY);

  bool scalesValid = isfinite(newScaleX) && isfinite(newScaleY) && isfinite(newScaleZ) &&
                     newScaleX >= ACCEL_CAL_MIN_SCALE && newScaleX <= ACCEL_CAL_MAX_SCALE &&
                     newScaleY >= ACCEL_CAL_MIN_SCALE && newScaleY <= ACCEL_CAL_MAX_SCALE &&
                     newScaleZ >= ACCEL_CAL_MIN_SCALE && newScaleZ <= ACCEL_CAL_MAX_SCALE;

  if (!scalesValid) {
    systemState = IDLE;
    logMessage("KALIBRASI GAGAL: faktor skala di luar batas pemeriksaan.");
    logMessage("Skala X/Y/Z: " + String(newScaleX, 6) + ", " + String(newScaleY, 6) + ", " + String(newScaleZ, 6));
    logMessage("Kalibrasi lama (jika ada) tetap dipertahankan. Periksa orientasi lalu ulangi.");
    return;
  }

  float oldBiasX = accelBiasX, oldBiasY = accelBiasY, oldBiasZ = accelBiasZ;
  float oldScaleX = accelScaleX, oldScaleY = accelScaleY, oldScaleZ = accelScaleZ;
  accelBiasX = newBiasX; accelBiasY = newBiasY; accelBiasZ = newBiasZ;
  accelScaleX = newScaleX; accelScaleY = newScaleY; accelScaleZ = newScaleZ;

  if (!saveAccelCalibration()) {
    accelBiasX = oldBiasX; accelBiasY = oldBiasY; accelBiasZ = oldBiasZ;
    accelScaleX = oldScaleX; accelScaleY = oldScaleY; accelScaleZ = oldScaleZ;
    systemState = IDLE;
    logMessage("KALIBRASI dihitung tetapi GAGAL disimpan ke NVS.");
    logMessage("Parameter sebelumnya (jika ada) dipulihkan di RAM.");
    return;
  }

  accelCalibrationValid = true;
  systemState = IDLE;
  logMessage("============================================");
  logMessage("KALIBRASI ACCELEROMETER 6 POSISI BERHASIL!");
  logMessage("Model koreksi: bias dan faktor skala tiap sumbu (bukan koreksi cross-axis).");
  logMessage("Bias X/Y/Z: " + String(accelBiasX, 6) + ", " + String(accelBiasY, 6) + ", " + String(accelBiasZ, 6) + " m/s^2");
  logMessage("Skala X/Y/Z: " + String(accelScaleX, 6) + ", " + String(accelScaleY, 6) + ", " + String(accelScaleZ, 6));
  logMessage("Parameter tersimpan permanen di memori NVS ESP32.");
  logMessage("Pemasangan sensor pada motor boleh dilakukan tanpa mengulang enam posisi,");
  logMessage("selama modul yang sama dan orientasi sumbu PCB tidak berubah.");
  logMessage("Besok tetap lakukan uji_sensor dan kalibrasi gyroscope [1].");
  logMessage("============================================");
}

void processAccelCalibration() {
  if (systemState != ACCEL_CALIBRATING || !accelCalCaptureActive) return;

  uint32_t nowUs = micros();
  int32_t lateness = (int32_t)(nowUs - accelCalNextSampleUs);
  if (lateness < 0) return;

  uint32_t skipped = 0;
  if ((uint32_t)lateness >= SAMPLE_PERIOD_US) {
    skipped = (uint32_t)lateness / SAMPLE_PERIOD_US;
    accelCalMissedSamples += skipped;
  }
  accelCalNextSampleUs += (skipped + 1) * SAMPLE_PERIOD_US;

  MPU6050Reading reading;
  if (!readMPU6050(reading) || !isMotionRawInRange(reading)) {
    accelCalReadErrors++;
    accelCalCaptureActive = false;
    logMessage("PEMBACAAN POSISI GAGAL: " + lastMPUError);
    logMessage("Posisi ini belum disimpan. Periksa sensor, lalu ketik 'ambil' untuk mengulang.");
    return;
  }

  accelCalSumX += reading.ax;
  accelCalSumY += reading.ay;
  accelCalSumZ += reading.az;
  accelCalSampleCount++;

  if (accelCalSampleCount >= ACCEL_CALIBRATION_SAMPLES) {
    finishAccelFaceCapture();
  }
}

void printAccelCalibration() {
  if (!accelCalibrationValid) {
    logMessage("Kalibrasi accelerometer enam posisi belum tersedia.");
    return;
  }
  logMessage("Kalibrasi accelerometer tersimpan:");
  logMessage("Bias X/Y/Z: " + String(accelBiasX, 6) + ", " + String(accelBiasY, 6) + ", " + String(accelBiasZ, 6) + " m/s^2");
  logMessage("Skala X/Y/Z: " + String(accelScaleX, 6) + ", " + String(accelScaleY, 6) + ", " + String(accelScaleZ, 6));
}

// ============================================
// 19. MEMULAI KALIBRASI GYROSCOPE
// ============================================

void startCalibration() {

  if (!accelCalibrationValid) {
    logMessage("KALIBRASI ACCELEROMETER 6 POSISI BELUM TERSEDIA.");
    logMessage("Jalankan perintah '0' terlebih dahulu.");
    return;
  }

  if (!sensorTestPassed) {
    logMessage("UJI SENSOR BELUM LOLOS.");
    logMessage("Jalankan 'uji_sensor' saat motor berhenti dan sensor diam terlebih dahulu.");
    return;
  }

  if (systemState != IDLE) {
    logMessage("Tidak bisa kalibrasi. Sistem sedang sibuk!");
    return;
  }

  if (!mpuOK) {
    logMessage("MPU6050 belum siap!");
    return;
  }

  calibrationReady = false;
  calibrationCount = 0;
  calibrationMissedSamples = 0;
  calibrationReadErrors = 0;

  gyroSumX = 0;
  gyroSumY = 0;
  gyroSumZ = 0;

  calibrationNextSampleUs = micros();
  systemState = CALIBRATING;

  logMessage("--------------------------------");
  logMessage("KALIBRASI GYROSCOPE DIMULAI");
  logMessage("JANGAN GERAKKAN SENSOR SELAMA 3 DETIK!");
  logMessage("--------------------------------");
}

// ============================================
// 20. PROSES KALIBRASI NON-BLOCKING
// ============================================

void processCalibration() {

  if (systemState != CALIBRATING) {
    return;
  }

  uint32_t nowUs = micros();
  int32_t lateness = (int32_t)(nowUs - calibrationNextSampleUs);

  if (lateness < 0) {
    return;
  }

  MPU6050Reading reading;
  bool readOK = readMPU6050(reading);
  if (!readOK || !isMotionRawInRange(reading)) {
    calibrationReadErrors++;
    calibrationReady = false;
    systemState = IDLE;
    logMessage("KALIBRASI GAGAL: pembacaan MPU6050 tidak valid.");
    if (!readOK) {
      logMessage("Detail komunikasi: " + lastMPUError);
    } else {
      logMessage("Detail: nilai raw sensor mendekati saturasi ADC.");
    }
    logMessage("Periksa kabel/power, lalu ulangi perintah uji_sensor dan kalibrasi.");
    return;
  }

  gyroSumX += reading.gx;
  gyroSumY += reading.gy;
  gyroSumZ += reading.gz;

  calibrationCount++;

  uint32_t skipped = 0;

  if ((uint32_t)lateness >= SAMPLE_PERIOD_US) {
    skipped = (uint32_t)lateness / SAMPLE_PERIOD_US;
    calibrationMissedSamples += skipped;
  }

  calibrationNextSampleUs += (skipped + 1) * SAMPLE_PERIOD_US;

  if (calibrationCount >= CALIBRATION_SAMPLES) {

    gyroBiasX = gyroSumX / calibrationCount;
    gyroBiasY = gyroSumY / calibrationCount;
    gyroBiasZ = gyroSumZ / calibrationCount;

    calibrationReady = true;
    systemState = IDLE;

    logMessage("--------------------------------");
    logMessage("KALIBRASI BERHASIL!");
    logMessage("Gyro Bias X: " + String(gyroBiasX, 6));
    logMessage("Gyro Bias Y: " + String(gyroBiasY, 6));
    logMessage("Gyro Bias Z: " + String(gyroBiasZ, 6));
    logMessage("Sampel kalibrasi terlewat: " + String(calibrationMissedSamples));
    logMessage("Pilih shortcut data: 2=Normal | 3=Pengereman | 4=Akselerasi | 5=Sudden Lane Change | 6=Zigzag");
    logMessage("--------------------------------");
  }
}

// ============================================
// 21. MEMULAI PENGAMBILAN DATASET
// ============================================

void startRecording(
  const char* label,
  const char* scenario,
  const char* folderName,
  const char* filePrefix
) {

  if (systemState != IDLE) {
    logMessage("Sistem sedang sibuk!");
    return;
  }

  if (!mpuOK || !sdOK) {
    logMessage("Pengambilan dibatalkan: periksa MPU6050 dan microSD!");
    return;
  }

  if (!sensorTestPassed) {
    logMessage("UJI SENSOR BELUM LOLOS.");
    logMessage("Pastikan motor berhenti dan sensor diam, lalu jalankan 'uji_sensor'.");
    return;
  }

  if (!accelCalibrationValid) {
    logMessage("KALIBRASI ACCELEROMETER 6 POSISI BELUM TERSEDIA.");
    logMessage("Jalankan perintah '0' sebelum kalibrasi gyroscope dan perekaman.");
    return;
  }

  if (!calibrationReady) {
    logMessage("KALIBRASI BELUM DILAKUKAN!");
    logMessage("Ketik '1' atau 'kalibrasi' sebelum mengambil dataset.");
    return;
  }

  strncpy(recordLabel, label, sizeof(recordLabel) - 1);
  recordLabel[sizeof(recordLabel) - 1] = '\0';

  strncpy(recordScenario, scenario, sizeof(recordScenario) - 1);
  recordScenario[sizeof(recordScenario) - 1] = '\0';

  strncpy(recordFolder, folderName, sizeof(recordFolder) - 1);
  recordFolder[sizeof(recordFolder) - 1] = '\0';

  strncpy(recordPrefix, filePrefix, sizeof(recordPrefix) - 1);
  recordPrefix[sizeof(recordPrefix) - 1] = '\0';

  sampleCount = 0;
  missedSamples = 0;
  recordingReadErrors = 0;
  recordingRangeErrors = 0;
  recordingTempWarnings = 0;

  logMessage("--------------------------------");
  logMessage("PENGAMBILAN DATASET DIMULAI");
  logMessage("Kelas   : " + String(recordLabel));
  logMessage("Skenario: " + String(recordScenario));
  logMessage("Folder  : " + String(recordFolder));
  logMessage("Durasi  : 10 detik | 50 Hz | 500 sampel");
  logMessage("Kalibrasi accel 6 posisi: AKTIF");
  logMessage("Tunggu hingga laporan selesai muncul...");
  logMessage("--------------------------------");

  recordStartUs = micros();
  recordStartMs = millis();
  recordNextSampleUs = recordStartUs;
  lastProgressSecond = 0;

  calibrationReady = false;
  systemState = RECORDING;
}

// ============================================
// 22. MENGAMBIL SATU SAMPEL
// ============================================

bool takeSample(uint32_t nowUs) {
  if (sampleCount >= TARGET_SAMPLES) return false;

  MPU6050Reading reading;
  if (!readMPU6050(reading)) {
    recordingReadErrors++;
    return false;
  }

  if (!isMotionRawInRange(reading)) {
    recordingRangeErrors++;
    return false;
  }

  if (!reading.temperatureValid) {
    // Temperatur bukan fitur model; tetap dicatat sebagai diagnostik.
    recordingTempWarnings++;
  }

  SampleData &sample = dataBuffer[sampleCount];
  sample.elapsedMs = (nowUs - recordStartUs) / 1000UL;

  // Terapkan koreksi bias dan faktor skala dari kalibrasi enam posisi.
  sample.ax = (reading.ax - accelBiasX) / accelScaleX;
  sample.ay = (reading.ay - accelBiasY) / accelScaleY;
  sample.az = (reading.az - accelBiasZ) / accelScaleZ;

  sample.gxRaw = reading.gx;
  sample.gyRaw = reading.gy;
  sample.gzRaw = reading.gz;

  sample.temperature = reading.temperatureC;
  sample.temperatureValid = reading.temperatureValid;

  sampleCount++;
  return true;
}

// ============================================
// 23. MENYIMPAN DATASET KE MICROSD
// ============================================

bool saveDataset() {

  // Dataset utama harus lengkap dan tidak memiliki sampel hilang/gagal.
  if (sampleCount != TARGET_SAMPLES) {
    logMessage("DATASET DITOLAK: jumlah sampel " + String(sampleCount) +
               "/" + String(TARGET_SAMPLES) + ". File tidak dibuat.");
    return false;
  }

  if (missedSamples > 0 || recordingReadErrors > 0 ||
      recordingRangeErrors > 0 || recordingTempWarnings > 0) {
    logMessage("DATASET DITOLAK karena ada masalah akuisisi:");
    logMessage("Missed samples: " + String(missedSamples));
    logMessage("I2C read errors: " + String(recordingReadErrors));
    logMessage("Gerak saturasi/tidak valid: " + String(recordingRangeErrors));
    logMessage("Temperatur di luar rentang diagnostik: " + String(recordingTempWarnings));
    return false;
  }

  if (!sdOK) {
    logMessage("microSD belum siap, file tidak dapat disimpan.");
    return false;
  }

  // Buat folder sesuai jenis data jika belum ada
  if (!ensureFolderExists(recordFolder)) {
    logMessage("GAGAL MEMBUAT FOLDER: " + String(recordFolder));
    return false;
  }

  char waktuTanggal[32];
  createWaktuTanggalToken(waktuTanggal, sizeof(waktuTanggal));

  uint16_t nextIdx = getNextRecordIndex(recordFolder, recordPrefix);

  char filepath[128];
  snprintf(
    filepath,
    sizeof(filepath),
    "%s/%s_%03u_%s.csv",
    recordFolder,
    recordPrefix,
    (unsigned int)nextIdx,
    waktuTanggal
  );

  // Jika file dengan nama yang sama sudah ada, naikkan indeks agar tidak tertimpa
  uint8_t dupGuard = 0;
  while (SD.exists(filepath) && dupGuard < 100) {
    nextIdx++;
    dupGuard++;
    snprintf(
      filepath,
      sizeof(filepath),
      "%s/%s_%03u_%s.csv",
      recordFolder,
      recordPrefix,
      (unsigned int)nextIdx,
      waktuTanggal
    );
  }

  logMessage("Menyimpan dataset: " + String(filepath));

  File file = SD.open(filepath, FILE_WRITE);

  if (!file) {
    logMessage("GAGAL MEMBUKA FILE UNTUK PENYIMPANAN!");
    return false;
  }

  file.println(
    "sample_index,elapsed_ms,label,scenario,"
    "accel_x_mps2,accel_y_mps2,accel_z_mps2,"
    "gyro_x_raw_rads,gyro_y_raw_rads,gyro_z_raw_rads,"
    "gyro_x_cal_rads,gyro_y_cal_rads,gyro_z_cal_rads,"
    "temp_C,temp_valid"
  );

  bool writeOK = true;
  char row[320];

  for (uint16_t i = 0; i < sampleCount; i++) {

    SampleData &s = dataBuffer[i];

    float gxCal = s.gxRaw - gyroBiasX;
    float gyCal = s.gyRaw - gyroBiasY;
    float gzCal = s.gzRaw - gyroBiasZ;

    int len = snprintf(
      row,
      sizeof(row),
      "%u,%lu,%s,%s,"
      "%.5f,%.5f,%.5f,"
      "%.5f,%.5f,%.5f,"
      "%.5f,%.5f,%.5f,"
      "%.2f,%u\n",
      (unsigned int)(i + 1),
      (unsigned long)s.elapsedMs,
      recordLabel,
      recordScenario,
      s.ax,
      s.ay,
      s.az,
      s.gxRaw,
      s.gyRaw,
      s.gzRaw,
      gxCal,
      gyCal,
      gzCal,
      s.temperature,
      (unsigned int)(s.temperatureValid ? 1 : 0)
    );

    if (len <= 0 || len >= (int)sizeof(row)) {
      writeOK = false;
      break;
    }

    size_t written = file.write((const uint8_t*)row, (size_t)len);

    if (written != (size_t)len) {
      writeOK = false;
      break;
    }

    if ((i + 1) % 100 == 0) {
      file.flush();
    }
  }

  file.flush();
  file.close();

  if (writeOK) {
    char metaPath[136];
    snprintf(
      metaPath,
      sizeof(metaPath),
      "%s/%s_%03u_%s.meta.json",
      recordFolder,
      recordPrefix,
      (unsigned int)nextIdx,
      waktuTanggal
    );
    File metaFile = SD.open(metaPath, FILE_WRITE);
    if (metaFile) {
      metaFile.printf(
        "{\n"
        "  \"csv_file\": \"%s_%03u_%s.csv\",\n"
        "  \"label\": \"%s\",\n"
        "  \"scenario\": \"%s\",\n"
        "  \"sample_rate_hz\": %u,\n"
        "  \"target_samples\": %u,\n"
        "  \"captured_samples\": %u,\n"
        "  \"missed_samples\": %lu,\n"
        "  \"i2c_clock_hz\": %lu,\n"
        "  \"read_errors\": %lu,\n"
        "  \"range_errors\": %lu,\n"
        "  \"temp_warnings\": %lu,\n"
        "  \"accel_cal_valid\": %s,\n"
        "  \"accel_bias_mps2\": [%.6f, %.6f, %.6f],\n"
        "  \"accel_scale\": [%.6f, %.6f, %.6f],\n"
        "  \"gyro_bias_rads\": [%.6f, %.6f, %.6f]\n"
        "}\n",
        recordPrefix, (unsigned int)nextIdx, waktuTanggal,
        recordLabel, recordScenario,
        (unsigned int)SAMPLE_RATE_HZ,
        (unsigned int)TARGET_SAMPLES,
        (unsigned int)sampleCount,
        (unsigned long)missedSamples,
        (unsigned long)I2C_CLOCK_HZ,
        (unsigned long)recordingReadErrors,
        (unsigned long)recordingRangeErrors,
        (unsigned long)recordingTempWarnings,
        accelCalibrationValid ? "true" : "false",
        accelBiasX, accelBiasY, accelBiasZ,
        accelScaleX, accelScaleY, accelScaleZ,
        gyroBiasX, gyroBiasY, gyroBiasZ
      );
      metaFile.flush();
      metaFile.close();
      logMessage("Metadata kalibrasi disimpan: " + String(metaPath));
    } else {
      logMessage("PERINGATAN: gagal menulis file metadata pendamping.");
    }

    logMessage("--------------------------------");
    logMessage("DATASET BERHASIL DISIMPAN!");
    logMessage("Lokasi File    : " + String(filepath));
    logMessage("Jumlah sampel  : " + String(sampleCount));
    logMessage("Sampel terlewat: " + String(missedSamples));
    logMessage("Kesalahan I2C  : " + String(recordingReadErrors));
    logMessage("Data gerak invalid: " + String(recordingRangeErrors));
    logMessage("Peringatan temperatur (diagnostik): " + String(recordingTempWarnings));
    logMessage("--------------------------------");
    return true;
  } else {
    logMessage("PERINGATAN: PENULISAN FILE TIDAK SELESAI!");
    return false;
  }
}

// ============================================
// 24. MENGAKHIRI PENGAMBILAN DATASET
// ============================================

void finishRecording() {

  if (systemState != RECORDING) {
    return;
  }

  systemState = IDLE;

  uint16_t capturedSamples = sampleCount;

  logMessage("PENGAMBILAN DATA SELESAI.");
  logMessage("Jumlah sampel terkumpul: " + String(capturedSamples));
  logMessage("Missed samples: " + String(missedSamples));
  logMessage("Kesalahan pembacaan I2C: " + String(recordingReadErrors));
  logMessage("Pembacaan gerak tidak valid: " + String(recordingRangeErrors));
  logMessage("Peringatan temperatur (diagnostik): " + String(recordingTempWarnings));

  bool saved = saveDataset();
  if (!saved) {
    logMessage("Rekaman ini TIDAK dimasukkan sebagai dataset valid. Perbaiki penyebabnya lalu rekam ulang.");
  }

  calibrationReady = false;

  logMessage("Ketik '1' untuk kalibrasi ulang sebelum mengambil dataset berikutnya.");
}

// ============================================
// 25. PROSES RECORDING NON-BLOCKING
// ============================================

void processRecording() {

  if (systemState != RECORDING) {
    return;
  }

  uint32_t nowUs = micros();
  uint32_t elapsedUs = nowUs - recordStartUs;

  if (elapsedUs >= RECORD_DURATION_US) {
    finishRecording();
    return;
  }

  int32_t lateness = (int32_t)(nowUs - recordNextSampleUs);

  if (lateness >= 0 && sampleCount < TARGET_SAMPLES) {

    uint32_t skipped = 0;

    if ((uint32_t)lateness >= SAMPLE_PERIOD_US) {
      skipped = (uint32_t)lateness / SAMPLE_PERIOD_US;
      missedSamples += skipped;
    }

    recordNextSampleUs += (skipped + 1) * SAMPLE_PERIOD_US;

    takeSample(nowUs);
  }

  // Progres hanya dicetak ke Serial kabel agar WebSerial tidak menambah lalu lintas saat sampling
  uint32_t currentSecond = elapsedUs / 1000000UL;

  if (currentSecond > lastProgressSecond && currentSecond < 10) {
    lastProgressSecond = currentSecond;
    Serial.printf(
      "Recording %s: %lu/10 detik | Sampel: %u\n",
      recordPrefix,
      (unsigned long)currentSecond,
      sampleCount
    );
  }
}

// ============================================
// 26. STATUS PERANGKAT
// ============================================

void printStatus() {

  logMessage("========== STATUS PERANGKAT ==========");
  logMessage(String("MPU6050   : ") + (mpuOK ? "CONNECTED" : "FAILED"));
  if (mpuAddress != 0) logMessage("Alamat I2C: 0x" + String(mpuAddress, HEX));
  logMessage(String("Uji sensor: ") + (sensorTestPassed ? "LULUS" : "BELUM LULUS"));
  logMessage(String("Kalibrasi accel 6 posisi: ") + (accelCalibrationValid ? "TERSIMPAN/AKTIF" : "BELUM ADA"));
  logMessage(String("microSD   : ") + (sdOK ? "CONNECTED" : "FAILED"));
  logMessage("I2C clock  : " + String(Wire.getClock()) + " Hz");
  logMessage(String("Kalibrasi : ") + (calibrationReady ? "READY" : "NOT READY"));
  logMessage(String("Jam Lokal : ") + (clockIsSet ? "TERATUR" : "BELUM DIATUR"));

  if (systemState == IDLE) logMessage("Status    : IDLE");
  if (systemState == CALIBRATING) logMessage("Status    : CALIBRATING GYROSCOPE");
  if (systemState == ACCEL_CALIBRATING) logMessage("Status    : CALIBRATING ACCELEROMETER 6 POSISI");
  if (systemState == RECORDING) logMessage("Status    : RECORDING");

  logMessage("======================================");
}

// ============================================
// 27. MENU SHORTCUT PENGAMBILAN DATA
// ============================================

void printHelp() {

  logMessage("====== MENU SHORTCUT PENGAMBILAN DATA ======");
  logMessage("  [0] Kalibrasi Accelerometer 6 Posisi (cukup saat awal/ubah modul)");
  logMessage("  ambil                      (Ambil posisi saat mode kalibrasi accel 6 posisi)");
  logMessage("  batal_accel                (Batalkan kalibrasi accelerometer)");
  logMessage("  lihat_accel_cal            (Lihat parameter kalibrasi accelerometer)");
  logMessage("  uji_sensor                 (Wajib: 100 pembacaan saat sensor diam)");
  logMessage("  [1] Kalibrasi Gyroscope (wajib sebelum setiap rekaman)");
  logMessage("  [2] Normal                    -> /NORMAL");
  logMessage("  [3] Berisiko Pengereman       -> /BERISIKO_PENGEREMAN");
  logMessage("  [4] Berisiko Akselerasi       -> /BERISIKO_AKSELERASI");
  logMessage("  [5] Berisiko Sudden Lane Chg  -> /BERISIKO_SUDDEN_LANE");
  logMessage("  [6] Berisiko Zigzag           -> /BERISIKO_ZIGZAG");
  logMessage("--------------------------------------------");
  logMessage("Perintah lain:");
  logMessage("  waktu YYYY-MM-DD HH:MM:SS  (Atur jam & tanggal)");
  logMessage("  status                     (Cek status sensor/SD)");
  logMessage("  scan_i2c                   (Pindai alamat perangkat I2C)");
  logMessage("  cek_sensor                 (Baca satu sampel sensor)");
  logMessage("  uji_sensor                 (Uji 100 pembacaan saat sensor diam)");
  logMessage("  stop                       (Hentikan proses)");
  logMessage("  help                       (Tampilkan menu ini)");
  logMessage("  Web OTA: http://192.168.4.1/update");
  logMessage("============================================");
}

// ============================================
// 28. EKSEKUSI PERINTAH (SERIAL MONITOR & WEBSERIAL)
// ============================================

void executeCommand(String command) {

  command.trim();
  command.toLowerCase();

  if (command.length() == 0) {
    return;
  }

  logMessage("Perintah diterima: " + command);

  if (command == "stop") {
    if (systemState == RECORDING) {
      logMessage("Recording dihentikan oleh pengguna.");
      finishRecording();
    } else if (systemState == CALIBRATING) {
      systemState = IDLE;
      calibrationReady = false;
      logMessage("Kalibrasi gyroscope dibatalkan.");
    } else if (systemState == ACCEL_CALIBRATING) {
      systemState = IDLE;
      accelCalCaptureActive = false;
      logMessage("Kalibrasi accelerometer enam posisi dibatalkan.");
      logMessage("Parameter kalibrasi lama (jika ada) tetap dipertahankan.");
    } else {
      logMessage("Tidak ada proses yang berjalan.");
    }
    return;
  }

  if (command == "batal_accel") {
    if (systemState == ACCEL_CALIBRATING) {
      systemState = IDLE;
      accelCalCaptureActive = false;
      logMessage("Kalibrasi accelerometer enam posisi dibatalkan.");
      logMessage("Parameter kalibrasi lama (jika ada) tetap dipertahankan.");
    } else {
      logMessage("Tidak sedang melakukan kalibrasi accelerometer.");
    }
    return;
  }

  if (command == "ambil" || command == "capture") {
    beginAccelFaceCapture();
    return;
  }

  if (command == "lihat_accel_cal") {
    printAccelCalibration();
    return;
  }

  if (command == "help" || command == "menu") {
    printHelp();
    return;
  }

  if (command == "status") {
    printStatus();
    return;
  }

  if (command == "scan_i2c") {
    scanI2CBus();
    return;
  }

  if (command == "cek_sensor") {
    checkSensorOnce();
    return;
  }

  if (command == "uji_sensor") {
    runSensorTest();
    return;
  }

  if (command.startsWith("waktu ")) {
    if (systemState != IDLE) {
      logMessage("Atur waktu saat sistem dalam kondisi IDLE.");
      return;
    }
    setLocalClock(command);
    return;
  }

  // Shortcut [0]: Kalibrasi accelerometer enam posisi
  if (command == "0" || command == "kalibrasi_accel" || command == "kalibrasi accelerometer") {
    startAccelCalibration();
    return;
  }

  // Shortcut [1]: Kalibrasi gyroscope
  if (command == "1" || command == "kalibrasi") {
    startCalibration();
    return;
  }

  // Shortcut [2]: Normal
  if (command == "2" || command == "normal") {
    startRecording(
      "NORMAL",
      "TIDAK_ADA",
      "/NORMAL",
      "NORMAL"
    );
    return;
  }

  // Shortcut [3]: Berisiko Pengereman
  if (command == "3" || command == "berisiko pengereman" || command == "pengereman") {
    startRecording(
      "BERISIKO",
      "PENGEREMAN",
      "/BERISIKO_PENGEREMAN",
      "BERISIKO_PENGEREMAN"
    );
    return;
  }

  // Shortcut [4]: Berisiko Akselerasi
  if (command == "4" || command == "berisiko akselerasi" || command == "akselerasi") {
    startRecording(
      "BERISIKO",
      "AKSELERASI",
      "/BERISIKO_AKSELERASI",
      "BERISIKO_AKSELERASI"
    );
    return;
  }

  // Shortcut [5]: Berisiko Sudden Lane Change
  if (command == "5" || command == "berisiko sudden lane" || command == "berisiko sudden lane change" ||
      command == "sudden lane" || command == "sudden lane change") {
    startRecording(
      "BERISIKO",
      "SUDDEN_LANE_CHANGE",
      "/BERISIKO_SUDDEN_LANE",
      "BERISIKO_SUDDEN_LANE"
    );
    return;
  }

  if (command == "berisiko sudden turn" || command == "sudden turn" || command == "berisiko belok") {
    logMessage("Nomenklatur SUDDEN_TURN sudah diganti menjadi SUDDEN_LANE_CHANGE.");
    logMessage("Gunakan perintah '5' atau 'sudden lane change' untuk merekam perpindahan jalur mendadak.");
    return;
  }

  // Shortcut [6]: Berisiko Zigzag
  if (command == "6" || command == "berisiko zigzag" || command == "zigzag") {
    startRecording(
      "BERISIKO",
      "ZIGZAG",
      "/BERISIKO_ZIGZAG",
      "BERISIKO_ZIGZAG"
    );
    return;
  }

  logMessage("Perintah tidak dikenal. Ketik 'help' untuk melihat menu shortcut.");
}

// Memproses antrean perintah dari WebSerial
void processWebSerialCommand() {

  char localCommand[80];
  bool received = false;

  portENTER_CRITICAL(&commandMux);

  if (commandPending) {
    strncpy(localCommand, pendingCommand, sizeof(localCommand) - 1);
    localCommand[sizeof(localCommand) - 1] = '\0';
    commandPending = false;
    received = true;
  }

  portEXIT_CRITICAL(&commandMux);

  if (received) {
    executeCommand(String(localCommand));
  }
}

// Memproses input langsung dari Serial Monitor USB (non-blocking)
void processSerialMonitorInput() {

  while (Serial.available() > 0) {
    char c = (char)Serial.read();

    if (c == '\r') {
      continue;
    }

    if (c == '\n') {
      serialInputBuffer[serialInputIndex] = '\0';
      serialInputIndex = 0;
      executeCommand(String(serialInputBuffer));
    } else if (serialInputIndex < sizeof(serialInputBuffer) - 1) {
      serialInputBuffer[serialInputIndex++] = c;
    }
  }
}

// ============================================
// 29. SETUP
// ============================================

void setup() {

  Serial.begin(115200);
  delay(200);

  setenv("TZ", "WIB-7", 1);
  tzset();

  logMessage("================================");
  logMessage("ESP32 DATASET ACQUISITION");
  logMessage("Memulai inisialisasi sistem...");
  logMessage("================================");

  setupWiFiWebSerial();
  setupMPU6050();
  loadAccelCalibration();
  setupSDCard();
  printStatus();
  printHelp();
}

// ============================================
// 30. LOOP
// ============================================

void loop() {

  WebSerial.loop();
  if (systemState != RECORDING) {
    ArduinoOTA.handle();
  }

  if (shouldReboot && (millis() - rebootTimer > 1000)) {
    ESP.restart();
  }

  processWebSerialCommand();
  processSerialMonitorInput();
  processCalibration();
  processAccelCalibration();
  processRecording();
}