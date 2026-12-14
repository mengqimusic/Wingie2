import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from extract_faust_user import extract


REPO_ROOT = Path(__file__).resolve().parents[2]
WINGIE_CPP = REPO_ROOT / "Wingie2/Wingie2.cpp"


HARNESS_CPP = r"""
#include <assert.h>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <map>
#include <string>
#include <vector>

#define IRAM_ATTR

struct Meta {
  virtual ~Meta() {}
  virtual void declare(const char *, const char *) {}
};

struct UI {
  virtual ~UI() {}
  virtual void openHorizontalBox(const char *label) = 0;
  virtual void openVerticalBox(const char *label) = 0;
  virtual void closeBox() = 0;
  virtual void addButton(const char *label, float *zone) = 0;
  virtual void addHorizontalSlider(const char *label, float *zone, float init, float min, float max, float step) = 0;
  virtual void addVerticalSlider(const char *label, float *zone, float init, float min, float max, float step) = 0;
  virtual void addHorizontalBargraph(const char *label, float *zone, float min, float max) = 0;
};

struct dsp {
  virtual ~dsp() {}
  virtual int getNumInputs() = 0;
  virtual int getNumOutputs() = 0;
  virtual void buildUserInterface(UI *) = 0;
  virtual int getSampleRate() = 0;
  virtual void init(int) = 0;
  virtual void instanceInit(int) = 0;
  virtual void instanceConstants(int) = 0;
  virtual void instanceResetUserInterface() = 0;
  virtual void instanceClear() = 0;
  virtual dsp *clone() = 0;
  virtual void metadata(Meta *) = 0;
  virtual void compute(int, float **, float **) = 0;
};

struct TestUI : public UI {
  std::vector<std::string> stack;
  std::map<std::string, float *> byPath;
  std::map<std::string, int> labelCount;

  std::string fullPath(const char *label) const {
    std::string p;
    for (const auto &s : stack) {
      p += "/";
      p += s;
    }
    p += "/";
    p += label;
    return p;
  }

  void reg(const char *label, float *zone) {
    byPath[fullPath(label)] = zone;
    labelCount[label]++;
  }

  void openHorizontalBox(const char *label) override { stack.push_back(label); }
  void openVerticalBox(const char *label) override { stack.push_back(label); }
  void closeBox() override { stack.pop_back(); }
  void addButton(const char *label, float *zone) override { reg(label, zone); }
  void addHorizontalSlider(const char *label, float *zone, float, float, float, float) override { reg(label, zone); }
  void addVerticalSlider(const char *label, float *zone, float, float, float, float) override { reg(label, zone); }
  void addHorizontalBargraph(const char *label, float *zone, float, float) override { reg(label, zone); }
};

#define private public
#include "user_dsp.h"
#undef private

static void setParam(TestUI &ui, const std::string &path, float value) {
  auto it = ui.byPath.find(path);
  assert(it != ui.byPath.end());
  *(it->second) = value;
}

static void runBlock(mydsp &d, int n, float amp, float &phase, float &peakL, float &peakR) {
  std::vector<float> inL(n), inR(n), outL(n), outR(n);
  float *ins[2] = {inL.data(), inR.data()};
  float *outs[2] = {outL.data(), outR.data()};
  for (int i = 0; i < n; ++i) {
    float s = amp * std::sin(phase);
    phase += 2.0f * 3.14159265f * 440.0f / 44100.0f;
    if (phase > 6.2831853f) phase -= 6.2831853f;
    inL[i] = s;
    inR[i] = s;
  }
  d.compute(n, ins, outs);
  peakL = 0.0f;
  peakR = 0.0f;
  for (int i = 0; i < n; ++i) {
    assert(std::isfinite(outL[i]) && std::isfinite(outR[i]));
    peakL = std::max(peakL, std::fabs(outL[i]));
    peakR = std::max(peakR, std::fabs(outR[i]));
  }
}

int main() {
  mydsp d;
  TestUI ui;
  d.init(44100);
  d.buildUserInterface(&ui);

  // B-29: env_mode_change_decay must be registered once at /Wingie/env_mode_change_decay
  assert(ui.labelCount["env_mode_change_decay"] == 1);
  assert(ui.byPath.count("/Wingie/env_mode_change_decay") == 1);
  assert(ui.byPath.count("/Wingie/left/env_mode_change_decay") == 0);
  assert(ui.byPath.count("/Wingie/right/env_mode_change_decay") == 0);

  // Configure symmetric wet-only resonators
  setParam(ui, "/Wingie/left/mode0", 1.0f);
  setParam(ui, "/Wingie/right/mode1", 1.0f);
  setParam(ui, "/Wingie/mix0", 1.0f);
  setParam(ui, "/Wingie/mix1", 1.0f);
  setParam(ui, "/Wingie/left/volume0", 1.0f);
  setParam(ui, "/Wingie/right/volume1", 1.0f);
  setParam(ui, "/Wingie/resonator_input_gain", 0.5f);
  setParam(ui, "/Wingie/pre_clip_gain", 0.5f);
  setParam(ui, "/Wingie/post_clip_gain", 0.8f);
  setParam(ui, "/Wingie/left/decay", 2.0f);
  setParam(ui, "/Wingie/right/decay", 2.0f);
  setParam(ui, "/Wingie/env_mode_change_decay", 0.025f);
  for (int v = 0; v < 9; ++v) {
    setParam(ui, "/Wingie/left/cave_freq_" + std::to_string(v), 440.0f);
    setParam(ui, "/Wingie/right/cave_freq_" + std::to_string(v), 440.0f);
  }

  float phase = 0.0f, peakL = 0.0f, peakR = 0.0f;

  // 1) Startup unmuted: warm up mix0/mix1 si.smoo to 1.0, produces audible finite symmetric output
  for (int b = 0; b < 400; ++b) runBlock(d, 64, 0.25f, phase, peakL, peakR);
  assert(peakL > 0.01f && peakR > 0.01f);
  assert(std::fabs(peakL - peakR) < 1e-5f);

  // 2) B-01 mute/unmute ramp: mute all -> decays smoothly within 0.3s (11025 samples = 173 blocks)
  for (int v = 0; v < 9; ++v) {
    setParam(ui, "/Wingie/left/mute_" + std::to_string(v), 1.0f);
    setParam(ui, "/Wingie/right/mute_" + std::to_string(v), 1.0f);
  }
  for (int b = 0; b < 200; ++b) runBlock(d, 64, 0.25f, phase, peakL, peakR);
  // Wet path is fully muted (>100 dB below unmuted; only ~1e-7 float32 si.smoo(1.0) dry bleed remains)
  assert(peakL < 1e-5f && peakR < 1e-5f);
  // Stop input and let dcblocker settle (0.995^k); resonators still hold energy yet muted output < 1e-9
  for (int b = 0; b < 50; ++b) runBlock(d, 64, 0.0f, phase, peakL, peakR);
  assert(peakL < 1e-9f && peakR < 1e-9f);

  // Unmute all -> recovers smoothly back to full level
  for (int v = 0; v < 9; ++v) {
    setParam(ui, "/Wingie/left/mute_" + std::to_string(v), 0.0f);
    setParam(ui, "/Wingie/right/mute_" + std::to_string(v), 0.0f);
  }
  for (int b = 0; b < 200; ++b) runBlock(d, 64, 0.25f, phase, peakL, peakR);
  assert(peakL > 0.01f && peakR > 0.01f);
  assert(std::fabs(peakL - peakR) < 1e-5f);

  // 3) B-01 13.53h INT32_MAX rollover torture test on all remaining integer counters
  // Fast-forward every int iRec* near INT32_MAX and step across wrap boundary.
  __FAST_FORWARD_COUNTERS__
  for (int b = 0; b < 100; ++b) {
    runBlock(d, 64, 0.001f, phase, peakL, peakR);
    assert(peakL < 2.0f && peakR < 2.0f);
  }

  // 4) B-29 symmetric mode_changed ducking on left & right (25 ms decay)
  d.instanceClear();
  setParam(ui, "/Wingie/mix0", 0.0f);
  setParam(ui, "/Wingie/mix1", 0.0f);
  setParam(ui, "/Wingie/env_mode_change_decay", 0.025f);
  phase = 0.0f;
  // Warm up dcblocker/volume smoothers
  for (int b = 0; b < 100; ++b) runBlock(d, 64, 0.5f, phase, peakL, peakR);
  setParam(ui, "/Wingie/left/mode_changed", 1.0f);
  setParam(ui, "/Wingie/right/mode_changed", 1.0f);
  for (int b = 0; b < 30; ++b) {
    std::vector<float> inL(64, 0.5f), inR(64, 0.5f), outL(64), outR(64);
    float *ins[2] = {inL.data(), inR.data()};
    float *outs[2] = {outL.data(), outR.data()};
    d.compute(64, ins, outs);
    for (int i = 0; i < 64; ++i) {
      assert(std::fabs(outL[i] - outR[i]) < 1e-6f);
    }
    if (b == 1) {
      setParam(ui, "/Wingie/left/mode_changed", 0.0f);
      setParam(ui, "/Wingie/right/mode_changed", 0.0f);
    }
  }

  return 0;
}
"""


CLIP_TEST_CPP = r"""
#include <assert.h>
#include <cmath>
#include <cstdint>
#include <limits>

#define MULT_S32 2147483647
__CLIP_FUNC__

int main() {
  assert(clip(0.0f) == 0);
  assert(clip(1.0f) == MULT_S32);
  assert(clip(-1.0f) == -MULT_S32);
  assert(clip(1.995f) == MULT_S32);
  assert(clip(-1.995f) == -MULT_S32);
  assert(clip(1e20f) == MULT_S32);
  assert(clip(-1e20f) == -MULT_S32);
  assert(clip(std::numeric_limits<float>::infinity()) == MULT_S32);
  assert(clip(-std::numeric_limits<float>::infinity()) == -MULT_S32);
  assert(clip(std::numeric_limits<float>::quiet_NaN()) == 0);
  const float nearOne = std::nextafter(1.0f, 0.0f);
  assert(clip(nearOne) > 2147480000 && clip(nearOne) <= MULT_S32);
  assert(clip(-nearOne) < -2147480000 && clip(-nearOne) >= -MULT_S32);
  assert(clip(0.5f) > 1073740000 && clip(0.5f) < 1073742000);
  return 0;
}
"""


class DspSafetyTest(unittest.TestCase):
    def test_env_mute_has_no_unbounded_int_counters_and_survives_rollover(self):
        cpp_text = WINGIE_CPP.read_text(encoding="utf-8")
        user_code = extract(cpp_text)
        # No 18-voice unbounded en.asr release counters left in mydsp
        int_recs = re.findall(r"\bint\s+(iRec\w+)\[2\];", user_code)
        self.assertLessEqual(
            len(int_recs),
            3,
            f"Unexpected unbounded int counters in mydsp: {int_recs}",
        )

        # Strip #include "esp_attr.h" for host compilation
        host_user = user_code.replace('#include "esp_attr.h"', "")
        ff_lines = "\n".join(
            f"  d.{name}[0] = d.{name}[1] = INT32_MAX - 100;" for name in int_recs
        )
        harness = HARNESS_CPP.replace("__FAST_FORWARD_COUNTERS__", ff_lines)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "user_dsp.h").write_text(host_user, encoding="utf-8")
            src = tmp_path / "harness.cpp"
            bin_path = tmp_path / "harness"
            src.write_text(harness, encoding="utf-8")
            subprocess.run(
                [
                    "g++",
                    "-std=c++17",
                    "-O1",
                    "-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all",
                    "-I",
                    str(tmp_path),
                    str(src),
                    "-o",
                    str(bin_path),
                ],
                check=True,
            )
            subprocess.run([str(bin_path)], check=True)

    def test_clip_function_has_no_ub_at_extremes(self):
        cpp_text = WINGIE_CPP.read_text(encoding="utf-8")
        match = re.search(
            r"static inline int32_t clip\(float sample\)\s*\{.*?\n\}",
            cpp_text,
            re.DOTALL,
        )
        self.assertIsNotNone(match, "Expected UB-free static inline clip(float) in Wingie2.cpp")
        harness = CLIP_TEST_CPP.replace("__CLIP_FUNC__", match.group(0))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src = tmp_path / "clip_test.cpp"
            bin_path = tmp_path / "clip_test"
            src.write_text(harness, encoding="utf-8")
            subprocess.run(
                [
                    "g++",
                    "-std=c++17",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all",
                    str(src),
                    "-o",
                    str(bin_path),
                ],
                check=True,
            )
            subprocess.run([str(bin_path)], check=True)


if __name__ == "__main__":
    unittest.main()
