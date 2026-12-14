#ifndef WINGIE2_ALT_TUNING_H
#define WINGIE2_ALT_TUNING_H

#include <math.h>
#include <stdint.h>

#include "config_profiles.h"

namespace wingie_tuning {

static const uint8_t kAltTuningCount = 8;
static const uint8_t kDegreeCount = 12;
static const int kMinNote = 36;
static const int kMaxNote = 96;
static const int kNumNotes = 60;
// 额外扩展 6 个音，填满高八度 Cave bank 的全部 9 个槽位
static const int kFreqTableSize = kNumNotes + 6;

static const float kAltTunings[kAltTuningCount][kDegreeCount] = {
  // 0: Centaur (Kraig Grady)
  { 1.0f, 21.0f / 20.0f, 9.0f / 8.0f, 7.0f / 6.0f, 5.0f / 4.0f, 4.0f / 3.0f, 7.0f / 5.0f, 3.0f / 2.0f, 14.0f / 9.0f, 5.0f / 3.0f, 7.0f / 4.0f, 15.0f / 8.0f },
  // 1: Harp of New Albion (Terry Riley)
  { 1.0f, 16.0f / 15.0f, 9.0f / 8.0f, 6.0f / 5.0f, 5.0f / 4.0f, 4.0f / 3.0f, 64.0f / 45.0f, 3.0f / 2.0f, 8.0f / 5.0f, 5.0f / 3.0f, 16.0f / 9.0f, 15.0f / 8.0f },
  // 2: Wendy Carlos' harmonic scale (also Ben Johnston)
  { 1.0f, 17.0f / 16.0f, 9.0f / 8.0f, 19.0f / 16.0f, 5.0f / 4.0f, 21.0f / 16.0f, 11.0f / 8.0f, 3.0f / 2.0f, 13.0f / 8.0f, 27.0f / 16.0f, 7.0f / 4.0f, 15.0f / 8.0f },
  // 3: Well Tuned Piano (La Monte Young)
  { 1.0f, 567.0f / 512.0f, 9.0f / 8.0f, 147.0f / 128.0f, 21.0f / 16.0f, 1323.0f / 1024.0f, 189.0f / 128.0f, 3.0f / 2.0f, 49.0f / 32.0f, 7.0f / 4.0f, 441.0f / 256.0f, 63.0f / 32.0f },
  // 4: Meta Slendro (Meru C, per Grady & Wilson)
  { 1.0f, 65.0f / 64.0f, 9.0f / 8.0f, 37.0f / 32.0f, 151.0f / 128.0f, 5.0f / 4.0f, 21.0f / 16.0f, 43.0f / 32.0f, 3.0f / 2.0f, 49.0f / 32.0f, 7.0f / 4.0f, 57.0f / 32.0f },
  // 5: bihexany (Gene Ward Smith)
  { 1.0f, 35.0f / 33.0f, 7.0f / 6.0f, 5.0f / 4.0f, 14.0f / 11.0f, 15.0f / 11.0f, 3.0f / 2.0f, 35.0f / 22.0f, 5.0f / 3.0f, 7.0f / 4.0f, 20.0f / 11.0f, 21.0f / 11.0f },
  // 6: Hexachordal dodecaphonic (Paul Erlich)
  { 1.0f, 1.065041f, 1.134313f, 1.208089f, 1.286664f, 1.328624f, 1.414214f, 1.506196f, 1.60416f, 1.708496f, 1.819619f, 1.937969f },
  // 7: Augmented[12] (15EDO subset per Mike Smith & Paul Erlich)
  { 1.0f, 1.096825f, 1.148698f, 1.203025f, 1.259921f, 1.381913f, 1.447269f, 1.515717f, 1.587401f, 1.741101f, 1.823445f, 1.909683f },
};

inline float mtof(float a3Freq, int note) {
  return static_cast<float>(static_cast<double>(a3Freq) * pow(2.0, (note - 69.0) / 12.0));
}

inline float mtoq(float a3Freq, int tuningIndex, int note, float base) {
  if (tuningIndex < 0 || tuningIndex >= kAltTuningCount) {
    return mtof(a3Freq, note);
  }
  int degree = note % 12;
  if (degree < 0) degree += 12;
  return base * kAltTunings[tuningIndex][degree];
}

inline void buildFreqTable(float a3Freq, int tuningIndex, float out[kFreqTableSize]) {
  if (tuningIndex < 0 || tuningIndex >= kAltTuningCount) return;

  const float cFreq[6] = {
    mtof(a3Freq, 36),
    mtof(a3Freq, 48),
    mtof(a3Freq, 60),
    mtof(a3Freq, 72),
    mtof(a3Freq, 84),
    mtof(a3Freq, 96),
  };

  for (int i = 0; i < kFreqTableSize; i++) {
    const int note = kMinNote + i;
    float base;
    if (36 <= note && note <= 47) {
      base = cFreq[0];
    } else if (48 <= note && note <= 59) {
      base = cFreq[1];
    } else if (60 <= note && note <= 71) {
      base = cFreq[2];
    } else if (72 <= note && note <= 83) {
      base = cFreq[3];
    } else if (84 <= note && note <= 95) {
      base = cFreq[4];
    } else {
      base = cFreq[5];
    }
    wingie_config::canonicalizeCaveFrequency(mtoq(a3Freq, tuningIndex, note, base), out[i]);
  }
}

}  // namespace wingie_tuning

#endif  // WINGIE2_ALT_TUNING_H
