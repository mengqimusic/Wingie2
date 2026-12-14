#ifndef WINGIE2_CONFIG_PROFILES_H
#define WINGIE2_CONFIG_PROFILES_H

#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

namespace wingie_config {

static const uint8_t kRatioCount = 9;
static const uint8_t kCaveBankCount = 3;

// 性能参数量化与默认值（网页 set_param 与按键微调共用）
static const float kThresholdMin = 0.0825f;
static const float kThresholdMax = 0.99f;
static const float kThresholdStep = 0.0825f;
static const float kPreClipGainMin = 0.0825f;
static const float kPostClipGainMin = 0.385f;
static const float kClipGainStep = 0.055f;
static const float kA3FrequencyMin = 358.08f;
static const float kA3FrequencyMax = 521.91f;
static const float kA3FrequencyStep = 0.01f;
// set_param 整数参数范围（get_settings limits 单一真值；与 Wingie2.ino 枚举的
// 一致性由 serial_config.ino 的 static_assert 锁定，消除网页端双份维护）
static const int kModeMin = 0;              // POLY_MODE
static const int kModeMax = 4;              // RATIO_MODE
static const int kTuningMin = -1;
static const int kTuningMax = 7;
static const int kMidiChannelMin = 1;
static const int kMidiChannelMax = 16;
static const int kMpeEnabledMin = 0;
static const int kMpeEnabledMax = 1;
static const int kLineInputMonoMin = 0;
static const int kLineInputMonoMax = 1;
static const float kClipGainMax = 0.99f;
static const float kDefaultA3Frequency = 440.0f;
static const float kDefaultPreClipGain = 0.2475f;
static const float kDefaultPostClipGain = 0.825f;
static const float kDefaultThreshold = 0.4125f;
static const float kRatioMin = 0.125f;
static const float kRatioMax = 32.0f;
static const float kRatioStep = 0.001f;
static const uint16_t kRatioFrequencyMin = 16;
static const uint16_t kRatioFrequencyMax = 16000;
static const uint32_t kRatioScale = 1000;
static const float kCaveFrequencyMin = 16.0f;
static const float kCaveFrequencyMax = 16000.0f;
static const float kCaveFrequencyStep = 0.01f;
static const uint32_t kCaveFrequencyScale = 100;
static const uint32_t kRatioProfileMagic = 0x31544152;
static const uint16_t kRatioProfileVersion = 1;
static const uint32_t kCaveBankMagic = 0x32564143;
static const uint16_t kCaveBankVersion = 2;

static const float kDefaultRatios[kRatioCount] = {
  1.0f, 2.0f, 3.0f, 4.0f, 5.0f, 6.0f, 7.0f, 8.0f, 9.0f
};

struct RatioProfileState {
  float ratios[kRatioCount];
  uint32_t revision;
  bool dirty;
};

struct CaveBankState {
  float frequencies[kRatioCount];
  bool mute[kRatioCount];
  uint32_t revision;
  bool dirty;
};

struct RatioProfileStorage {
  uint32_t magic;
  uint16_t version;
  uint16_t scale;
  uint32_t revision;
  uint32_t ratiosMilli[kRatioCount];
  uint32_t crc;
};

static_assert(sizeof(RatioProfileStorage) == 52, "Ratio profile storage layout changed");

struct CaveBankStorage {
  uint32_t magic;
  uint16_t version;
  uint16_t scale;
  uint32_t revision;
  uint32_t frequenciesCentiHz[kRatioCount];
  uint16_t muteBits;
  uint16_t reserved;
  uint32_t crc;
};

static_assert(sizeof(CaveBankStorage) == 56, "Cave bank storage layout changed");

inline bool finite(float value) {
  return isfinite(value);
}

inline bool ratioToMilli(float value, uint32_t &ratioMilli) {
  if (!finite(value) || value < kRatioMin || value > kRatioMax) return false;
  const double valueDouble = static_cast<double>(value);
  const long rounded = lround(valueDouble * static_cast<double>(kRatioScale));
  if (rounded < lround(static_cast<double>(kRatioMin) * kRatioScale) ||
      rounded > lround(static_cast<double>(kRatioMax) * kRatioScale)) return false;
  const double canonical = static_cast<double>(rounded) / static_cast<double>(kRatioScale);
  if (fabs(valueDouble - canonical) > (static_cast<double>(kRatioStep) * 0.51)) return false;
  ratioMilli = static_cast<uint32_t>(rounded);
  return true;
}

inline bool canonicalizeCaveFrequency(float value, float &canonical) {
  if (!finite(value)) return false;
  if (value < kCaveFrequencyMin) value = kCaveFrequencyMin;
  if (value > kCaveFrequencyMax) value = kCaveFrequencyMax;
  const double scaled = static_cast<double>(value) * static_cast<double>(kCaveFrequencyScale);
  canonical = static_cast<float>(static_cast<double>(lround(scaled)) / static_cast<double>(kCaveFrequencyScale));
  return true;
}

inline bool caveFrequencyToCentiHz(float value, uint32_t &frequencyCentiHz) {
  if (!finite(value) || value < kCaveFrequencyMin || value > kCaveFrequencyMax) return false;
  const double valueDouble = static_cast<double>(value);
  const long rounded = lround(valueDouble * static_cast<double>(kCaveFrequencyScale));
  if (rounded < lround(static_cast<double>(kCaveFrequencyMin) * kCaveFrequencyScale) ||
      rounded > lround(static_cast<double>(kCaveFrequencyMax) * kCaveFrequencyScale)) return false;
  const double canonical = static_cast<double>(rounded) / static_cast<double>(kCaveFrequencyScale);
  if (fabs(valueDouble - canonical) > (static_cast<double>(kCaveFrequencyStep) * 0.51)) return false;
  frequencyCentiHz = static_cast<uint32_t>(rounded);
  return true;
}

inline bool validateRatios(const float *ratios, size_t count) {
  if (!ratios || count != kRatioCount) return false;
  for (size_t index = 0; index < count; index++) {
    uint32_t ignored = 0;
    if (!ratioToMilli(ratios[index], ignored)) return false;
  }
  return true;
}

inline bool validateCaveBank(const float *frequencies, const bool *mute, size_t count) {
  if (!frequencies || !mute || count != kRatioCount) return false;
  for (size_t index = 0; index < count; index++) {
    uint32_t ignored = 0;
    if (!caveFrequencyToCentiHz(frequencies[index], ignored)) return false;
  }
  return true;
}

inline void setFactoryRatios(RatioProfileState &profile) {
  memcpy(profile.ratios, kDefaultRatios, sizeof(kDefaultRatios));
  profile.revision = 0;
  profile.dirty = false;
}

inline uint32_t crc32(const uint8_t *data, size_t length) {
  uint32_t crc = 0xFFFFFFFFu;
  for (size_t index = 0; index < length; index++) {
    crc ^= data[index];
    for (uint8_t bit = 0; bit < 8; bit++) {
      const uint32_t mask = -(crc & 1u);
      crc = (crc >> 1) ^ (0xEDB88320u & mask);
    }
  }
  return ~crc;
}

inline bool encodeRatioProfile(const RatioProfileState &profile, RatioProfileStorage &storage) {
  if (!validateRatios(profile.ratios, kRatioCount)) return false;
  memset(&storage, 0, sizeof(storage));
  storage.magic = kRatioProfileMagic;
  storage.version = kRatioProfileVersion;
  storage.scale = kRatioScale;
  storage.revision = profile.revision;
  for (uint8_t index = 0; index < kRatioCount; index++) {
    if (!ratioToMilli(profile.ratios[index], storage.ratiosMilli[index])) return false;
  }
  storage.crc = crc32(reinterpret_cast<const uint8_t *>(&storage), offsetof(RatioProfileStorage, crc));
  return true;
}

inline bool decodeRatioProfile(const RatioProfileStorage &storage, RatioProfileState &profile) {
  if (storage.magic != kRatioProfileMagic || storage.version != kRatioProfileVersion || storage.scale != kRatioScale) return false;
  const uint32_t expected = crc32(reinterpret_cast<const uint8_t *>(&storage), offsetof(RatioProfileStorage, crc));
  if (storage.crc != expected) return false;
  for (uint8_t index = 0; index < kRatioCount; index++) {
    if (storage.ratiosMilli[index] < kRatioMin * kRatioScale || storage.ratiosMilli[index] > kRatioMax * kRatioScale) return false;
    profile.ratios[index] = static_cast<float>(storage.ratiosMilli[index]) / kRatioScale;
  }
  profile.revision = storage.revision;
  profile.dirty = false;
  return true;
}

inline bool encodeCaveBank(const CaveBankState &bank, CaveBankStorage &storage) {
  if (!validateCaveBank(bank.frequencies, bank.mute, kRatioCount)) return false;
  memset(&storage, 0, sizeof(storage));
  storage.magic = kCaveBankMagic;
  storage.version = kCaveBankVersion;
  storage.scale = kCaveFrequencyScale;
  storage.revision = bank.revision;
  for (uint8_t index = 0; index < kRatioCount; index++) {
    if (!caveFrequencyToCentiHz(bank.frequencies[index], storage.frequenciesCentiHz[index])) return false;
    if (bank.mute[index]) storage.muteBits |= static_cast<uint16_t>(1u << index);
  }
  storage.crc = crc32(reinterpret_cast<const uint8_t *>(&storage), offsetof(CaveBankStorage, crc));
  return true;
}

inline bool decodeCaveBank(const CaveBankStorage &storage, CaveBankState &bank) {
  if (storage.magic != kCaveBankMagic || storage.version != kCaveBankVersion ||
      storage.scale != kCaveFrequencyScale || storage.reserved != 0) return false;
  const uint16_t validMuteBits = static_cast<uint16_t>((1u << kRatioCount) - 1u);
  if (storage.muteBits & static_cast<uint16_t>(~validMuteBits)) return false;
  const uint32_t expected = crc32(reinterpret_cast<const uint8_t *>(&storage), offsetof(CaveBankStorage, crc));
  if (storage.crc != expected) return false;

  CaveBankState decoded;
  memset(&decoded, 0, sizeof(decoded));
  for (uint8_t index = 0; index < kRatioCount; index++) {
    const uint32_t frequencyCentiHz = storage.frequenciesCentiHz[index];
    if (frequencyCentiHz < lroundf(kCaveFrequencyMin * kCaveFrequencyScale) ||
        frequencyCentiHz > lroundf(kCaveFrequencyMax * kCaveFrequencyScale)) return false;
    decoded.frequencies[index] = static_cast<float>(frequencyCentiHz) / kCaveFrequencyScale;
    decoded.mute[index] = (storage.muteBits & static_cast<uint16_t>(1u << index)) != 0;
  }
  decoded.revision = storage.revision;
  decoded.dirty = false;
  bank = decoded;
  return true;
}

inline bool caveBankMatchesLegacy(const CaveBankState &bank, const uint16_t *legacyFrequencies,
                                  const bool *legacyMute, size_t count) {
  if (!legacyFrequencies || !legacyMute || count != kRatioCount) return false;
  for (size_t index = 0; index < count; index++) {
    if (lroundf(bank.frequencies[index]) != legacyFrequencies[index] || bank.mute[index] != legacyMute[index]) {
      return false;
    }
  }
  return true;
}

}  // namespace wingie_config

#endif
