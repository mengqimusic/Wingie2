#include "device_state.h"

// 全局自旋锁定义。所有跨任务共享状态访问见 device_state.h 头部说明。
portMUX_TYPE g_deviceMux = portMUX_INITIALIZER_UNLOCKED;

void mark_cave_changed(byte ch, byte bank) {
  taskENTER_CRITICAL(&g_deviceMux);
  cave_config_revision[ch][bank]++;
  cave_config_dirty[ch][bank] = true;
  taskEXIT_CRITICAL(&g_deviceMux);
}

void snapshot_cave_bank(byte ch, byte bank, float *freq_out, bool *mute_out,
                        uint32_t *revision_out, bool *dirty_out) {
  taskENTER_CRITICAL(&g_deviceMux);
  for (byte index = 0; index < wingie_config::kRatioCount; index++) {
    freq_out[index] = cm_freq[ch][bank][index];
    mute_out[index] = cm_ms[ch][bank][index];
  }
  *revision_out = cave_config_revision[ch][bank];
  *dirty_out = cave_config_dirty[ch][bank];
  taskEXIT_CRITICAL(&g_deviceMux);
}

void snapshot_cave_revision(byte ch, byte bank, uint32_t *revision_out) {
  taskENTER_CRITICAL(&g_deviceMux);
  *revision_out = cave_config_revision[ch][bank];
  taskEXIT_CRITICAL(&g_deviceMux);
}

void snapshot_cave_revisions(uint32_t revision_out[2][wingie_config::kCaveBankCount]) {
  taskENTER_CRITICAL(&g_deviceMux);
  for (byte ch = 0; ch < 2; ch++) {
    for (byte bank = 0; bank < wingie_config::kCaveBankCount; bank++) {
      revision_out[ch][bank] = cave_config_revision[ch][bank];
    }
  }
  taskEXIT_CRITICAL(&g_deviceMux);
}

uint32_t set_cave_bank_from_midi(byte ch, byte bank, byte voice, float freq) {
  taskENTER_CRITICAL(&g_deviceMux);
  cm_freq[ch][bank][voice] = freq;
  cave_config_revision[ch][bank]++;
  cave_config_dirty[ch][bank] = true;
  const uint32_t revision = cave_config_revision[ch][bank];
  taskEXIT_CRITICAL(&g_deviceMux);
  return revision;
}

bool set_cave_bank_atomic(byte ch, byte bank, const float *freqs, const bool *mutes,
                          bool has_expected, uint32_t expected_revision,
                          uint32_t *revision_out) {
  taskENTER_CRITICAL(&g_deviceMux);
  const bool conflict = has_expected && cave_config_revision[ch][bank] != expected_revision;
  if (!conflict) {
    for (byte index = 0; index < wingie_config::kRatioCount; index++) {
      cm_freq[ch][bank][index] = freqs[index];
      cm_ms[ch][bank][index] = mutes[index];
    }
    cave_config_revision[ch][bank]++;
    cave_config_dirty[ch][bank] = true;
  }
  *revision_out = cave_config_revision[ch][bank];
  taskEXIT_CRITICAL(&g_deviceMux);
  return !conflict;
}

bool consume_mode_change_request(byte ch) {
  taskENTER_CRITICAL(&g_deviceMux);
  const bool viaKeys = modeChangingFromKeys[ch];
  modeChangingFromKeys[ch] = false;
  if (viaKeys) {
    if (Mode[ch] < MODE_NUM) Mode[ch] += 1;
    else Mode[ch] = 0;
  }
  taskEXIT_CRITICAL(&g_deviceMux);
  return viaKeys;
}

void set_mode_from_midi(byte ch, int mode) {
  bool changed = false;
  taskENTER_CRITICAL(&g_deviceMux);
  if (mode >= POLY_MODE && mode <= RATIO_MODE && Mode[ch] != mode) {
    Mode[ch] = mode;
    changed = true;
  }
  taskEXIT_CRITICAL(&g_deviceMux);
  if (changed) apply_channel_mode_change(ch);
}

void reset_control_activity_and_pot_baselines() {
  taskENTER_CRITICAL(&g_deviceMux);
  const_cast<ControlActivity &>(controlActivity) = ControlActivity{};
  for (int i = 0; i < 3; i++) {
    potValSampled[i] = potValRealtime[i];
    potActivityRef[i] = potValRealtime[i];
    potMoving[i] = false;
  }
  taskEXIT_CRITICAL(&g_deviceMux);
}

static float mixTarget[2] = {1.0f, 1.0f};
static uint32_t mixWriteSeq[2] = {0, 0};
static float volumeTarget[2] = {0.25f, 0.25f};
static uint32_t volumeWriteSeq[2] = {0, 0};

static void flush_mix_target(byte ch) {
  for (;;) {
    taskENTER_CRITICAL(&g_deviceMux);
    const uint32_t seq = mixWriteSeq[ch];
    const float current = mixTarget[ch];
    taskEXIT_CRITICAL(&g_deviceMux);

    dsp.setParamValue(ch ? "mix1" : "mix0", current);

    taskENTER_CRITICAL(&g_deviceMux);
    const bool done = (mixWriteSeq[ch] == seq);
    taskEXIT_CRITICAL(&g_deviceMux);
    if (done) break;
  }
}

void set_mix_target(byte ch, float value) {
  if (ch > 1) return;
  taskENTER_CRITICAL(&g_deviceMux);
  mixTarget[ch] = value;
  mixWriteSeq[ch]++;
  taskEXIT_CRITICAL(&g_deviceMux);
  flush_mix_target(ch);
}

void set_mix_target_from_pot(byte ch, float value) {
  if (ch > 1) return;
  taskENTER_CRITICAL(&g_deviceMux);
  if (!realtime_value_valid[MIX]) {
    taskEXIT_CRITICAL(&g_deviceMux);
    return;
  }
  mixTarget[ch] = value;
  mixWriteSeq[ch]++;
  taskEXIT_CRITICAL(&g_deviceMux);
  flush_mix_target(ch);
}

static void flush_volume_target(byte ch) {
  for (;;) {
    taskENTER_CRITICAL(&g_deviceMux);
    const uint32_t seq = volumeWriteSeq[ch];
    const float current = volumeTarget[ch];
    taskEXIT_CRITICAL(&g_deviceMux);

    dsp.setParamValue(ch ? "volume1" : "volume0", current);

    taskENTER_CRITICAL(&g_deviceMux);
    const bool done = (volumeWriteSeq[ch] == seq);
    taskEXIT_CRITICAL(&g_deviceMux);
    if (done) break;
  }
}

void set_volume_target(byte ch, float value) {
  if (ch > 1) return;
  taskENTER_CRITICAL(&g_deviceMux);
  volumeTarget[ch] = value;
  volumeWriteSeq[ch]++;
  taskEXIT_CRITICAL(&g_deviceMux);
  flush_volume_target(ch);
}

void set_volume_target_from_pot(byte ch, float value) {
  if (ch > 1) return;
  taskENTER_CRITICAL(&g_deviceMux);
  if (!realtime_value_valid[VOL]) {
    taskEXIT_CRITICAL(&g_deviceMux);
    return;
  }
  volumeTarget[ch] = value;
  volumeWriteSeq[ch]++;
  taskEXIT_CRITICAL(&g_deviceMux);
  flush_volume_target(ch);
}
