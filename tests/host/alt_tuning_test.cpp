#include <assert.h>
#include <math.h>
#include <stdint.h>

#include "../../Wingie2/alt_tuning.h"

using namespace wingie_tuning;

static void testAllTuningsExactOctavesAndFormula() {
  for (int tuning = 0; tuning < kAltTuningCount; tuning++) {
    float table[kFreqTableSize] = {};
    buildFreqTable(440.0f, tuning, table);

    // Every entry in 0..65 must be finite, within Cave bounds, and match the exact octave-base formula
    for (int i = 0; i < kFreqTableSize; i++) {
      assert(isfinite(table[i]));
      assert(table[i] >= wingie_config::kCaveFrequencyMin);
      assert(table[i] <= wingie_config::kCaveFrequencyMax);

      const int note = kMinNote + i;
      const int octaveBaseNote = kMinNote + ((note - kMinNote) / 12) * 12;
      const int degree = note % 12;
      float expected = 0.0f;
      assert(wingie_config::canonicalizeCaveFrequency(
          mtof(440.0f, octaveBaseNote) * kAltTunings[tuning][degree], expected));
      assert(fabsf(table[i] - expected) <= 0.011f);
    }

    // Exact octave doubling across all 5 octave boundaries, including i=48 (C6) -> i=60 (C7) (B-05)
    for (int i = 0; i < kFreqTableSize - 12; i++) {
      const float expectedOctave = table[i] * 2.0f;
      // Both entries are canonicalized to 0.01 Hz, so 2*table[i] can differ by <= 0.02 Hz
      assert(fabsf(table[i + 12] - expectedOctave) <= 0.021f);
    }

    // Every octave boundary C must be strictly above the previous octave's highest degree
    for (int boundary = 12; boundary < kFreqTableSize; boundary += 12) {
      assert(table[boundary] > table[boundary - 1]);
    }

    // Specifically verify High Cave bank (bank=2) left voice 6 (i=60, note=96 = C7)
    // is one octave above C6 (~1046.50 Hz), i.e., ~2093.00 Hz, and strictly between i=59 and i=61.
    const float expectedC7 = mtof(440.0f, 96);
    assert(fabsf(table[60] - expectedC7) <= 0.011f);
    assert(table[60] > table[59] && table[60] < table[61]);

    // For tunings with strictly ascending degrees, the entire 66-entry table is strictly monotonic
    bool degreesAscending = true;
    for (int d = 1; d < kDegreeCount; d++) {
      if (kAltTunings[tuning][d] <= kAltTunings[tuning][d - 1]) {
        degreesAscending = false;
        break;
      }
    }
    if (degreesAscending) {
      for (int i = 1; i < kFreqTableSize; i++) {
        assert(table[i] > table[i - 1]);
      }
    }
  }
}

static void testNonStandardA3Frequency() {
  float table[kFreqTableSize] = {};
  buildFreqTable(432.0f, 0, table);
  const float expectedC7 = mtof(432.0f, 96);
  assert(fabsf(table[60] - expectedC7) <= 0.011f);
  assert(table[60] > table[59] && table[60] < table[61]);
}

int main() {
  testAllTuningsExactOctavesAndFormula();
  testNonStandardA3Frequency();
  return 0;
}
