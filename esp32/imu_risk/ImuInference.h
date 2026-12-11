#pragma once

#include <algorithm>
#include <cmath>
#include "ModelData.h"

namespace imu {
constexpr int samples = 500;
constexpr int channels = 6;
constexpr int feature_count = 123;
constexpr double step = 0.02;
constexpr double pi = 3.14159265358979323846;

struct Scratch {
  double values[samples], sorted[samples], smooth[samples], prefix[samples + 1];
};

inline double percentile(const double *sorted, double q) {
  const double position = q * (samples - 1);
  const int lower = static_cast<int>(position);
  const double fraction = position - lower;
  return sorted[lower] + fraction * (sorted[lower + 1] - sorted[lower]);
}

inline void stats(const double *x, double *sorted, double *out) {
  std::copy(x, x + samples, sorted);
  std::sort(sorted, sorted + samples);
  const double low = sorted[0], high = sorted[samples - 1];
  double sum = 0, square = 0, var = 0;
  for (int i = 0; i < samples; ++i) {
    sum += x[i];
    square += x[i] * x[i];
  }
  const double mean = low == high ? low : sum / samples;
  for (int i = 0; i < samples; ++i) {
    const double d = x[i] - mean;
    var += d * d;
  }
  var /= samples;
  const double sd = std::sqrt(var);
  double skew = 0, fourth = 0;
  if (sd > 0) {
    for (int i = 0; i < samples; ++i) {
      const double z = (x[i] - mean) / sd;
      const double z2 = z * z;
      skew += z2 * z;
      fourth += z2 * z2;
    }
  }
  out[0] = mean;
  out[1] = sd;
  out[2] = var;
  out[3] = std::sqrt(square / samples);
  out[4] = low;
  out[5] = high;
  out[6] = high - low;
  out[7] = percentile(sorted, 0.50);
  out[8] = percentile(sorted, 0.75) - percentile(sorted, 0.25);
  out[9] = percentile(sorted, 0.05);
  out[10] = percentile(sorted, 0.95);
  out[11] = square * step;
  out[12] = skew / samples;
  out[13] = sd > 0 ? fourth / samples - 3.0 : 0.0;
}

inline void smooth(Scratch &s, const float (*data)[channels], int channel) {
  s.prefix[0] = 0;
  for (int i = 0; i < samples; ++i) s.prefix[i + 1] = s.prefix[i] + data[i][channel];
  for (int i = 0; i < samples; ++i) {
    const int lo = std::max(0, i - 12);
    const int hi = std::min(samples, i + 13);
    s.smooth[i] = (s.prefix[hi] - s.prefix[lo]) / (hi - lo);
  }
}

inline void features(const float (*data)[channels], Scratch &s, float *out) {
  double result[14];
  for (int c = 0; c < 8; ++c) {
    for (int i = 0; i < samples; ++i) {
      if (c < channels) {
        s.values[i] = data[i][c];
      } else {
        const int j = (c - channels) * 3;
        const double x = data[i][j], y = data[i][j + 1], z = data[i][j + 2];
        s.values[i] = std::sqrt(x * x + y * y + z * z);
      }
    }
    stats(s.values, s.sorted, result);
    std::copy(result, result + 14, out + 14 * c);
  }
  smooth(s, data, 0);
  stats(s.smooth, s.sorted, result);
  constexpr int order[] = {0, 4, 5, 9, 10, 6};
  for (int i = 0; i < 6; ++i) out[112 + i] = result[order[i]];

  smooth(s, data, 5);
  int old = 0, reversals = 0;
  double sma_accel = 0, sma_gyro = 0;
  for (int i = 0; i < samples; ++i) {
    for (int c = 0; c < 3; ++c) {
      sma_accel += std::abs(data[i][c]);
      sma_gyro += std::abs(data[i][c + 3]);
    }
    if (std::abs(s.smooth[i]) > 0.15) {
      const int sign = s.smooth[i] < 0 ? -1 : 1;
      if (old && old != sign) ++reversals;
      old = sign;
    }
  }
  const double sum = s.prefix[samples];
  const double yaw_mean = sum / samples;
  double taper_square = 0, yaw_power = 0;
  for (int i = 0; i < samples; ++i) {
    const double w = 0.5 - 0.5 * std::cos((2 * pi * i) / (samples - 1));
    taper_square += w * w;
    s.values[i] = (data[i][5] - yaw_mean) * w;
  }
  // Resolusi 0,1 Hz pada 500 sampel; bin 2..15 setara pita 0,2–1,5 Hz.
  for (int k = 2; k <= 15; ++k) {
    double re = 0, im = 0;
    for (int i = 0; i < samples; ++i) {
      const double angle = (2 * pi * k * i) / samples;
      re += s.values[i] * std::cos(angle);
      im += s.values[i] * std::sin(angle);
    }
    yaw_power += 2 * (re * re + im * im);
  }
  out[118] = sma_accel / samples;
  out[119] = sma_gyro / samples;
  out[120] = reversals;
  out[121] = sum * step;
  out[122] = yaw_power * step / taper_square;
}

inline double risk_probability(const float *features) {
  double total = 0;
  for (auto root : imu_model::roots) {
    auto i = root;
    while (imu_model::nodes[i].feature >= 0) {
      const auto &node = imu_model::nodes[i];
      i = features[node.feature] <= node.value ? node.left : node.right;
    }
    total += imu_model::nodes[i].value;
  }
  return total / (sizeof(imu_model::roots) / sizeof(imu_model::roots[0]));
}
}  // namespace imu
