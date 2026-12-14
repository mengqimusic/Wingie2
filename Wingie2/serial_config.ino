#include "device_state.h"
#include "serial_response.h"

// Web 协议 mode 范围与固件模式枚举必须一致，防 get_settings limits 漂移
static_assert(POLY_MODE == wingie_config::kModeMin && RATIO_MODE == wingie_config::kModeMax,
              "Web protocol mode limits drifted from firmware mode enum");

void apply_ratio_profile_to_dsp();
bool save_all_preferences();
#if MIDI_DIAGNOSTICS
void serviceMidiDiagnosticsByte(char value);
#endif

namespace {

const char *kRatioProfileKey = "ratio_profile";
char serialConfigFrame[wingie_serial::kMaxFrameBytes + 1];
size_t serialConfigLength = 0;
bool serialConfigActive = false;
bool serialConfigOverflow = false;

const char *parseErrorCode(wingie_serial::ParseErrorCode code) {
  switch (code) {
    case wingie_serial::kParseUnsupportedVersion:
      return "unsupported_version";
    case wingie_serial::kParseUnknownOperation:
      return "unknown_operation";
    case wingie_serial::kParseFrameTooLarge:
      return "frame_too_large";
    default:
      return "invalid_json";
  }
}

void writeProtocolLine(const char *data, size_t length) {
  char frame[wingie_serial::kMaxFrameBytes + 3];
  frame[0] = '<';
  memcpy(frame + 1, data, length);
  frame[length + 1] = '\n';
  Serial.write(reinterpret_cast<const uint8_t *>(frame), length + 2);
}

void sendJson(wingie_serial::JsonResponse &response) {
  if (!response.valid) {
    char fallback[80];
    const size_t length = wingie_serial::encodeResponseTooLarge(fallback, sizeof(fallback));
    writeProtocolLine(fallback, length);
    return;
  }
  writeProtocolLine(response.data, response.length);
}

void sendError(uint32_t id, const char *code, const char *field, const char *message) {
  wingie_serial::JsonResponse response;
  wingie_serial::encodeError(response, id, code, field, message);
  sendJson(response);
}

byte caveSideIndex(const char *side) {
  return strcmp(side, "right") == 0 ? 1 : 0;
}

byte activeCaveBank(byte ch) {
  return static_cast<byte>(max(0, min(2, oct[ch] + 1)));
}

void caveStorageKey(char *key, size_t capacity, byte ch, byte bank, bool unquantized) {
  snprintf(key, capacity, unquantized ? "cu2_%c_%u" : "cv2_%c_%u", ch ? 'r' : 'l', bank);
}

bool loadCaveBankV2(Preferences &store, byte ch, byte bank, bool unquantized) {
  char key[12];
  caveStorageKey(key, sizeof(key), ch, bank, unquantized);
  if (store.getBytesLength(key) != sizeof(wingie_config::CaveBankStorage)) return false;

  wingie_config::CaveBankStorage storage;
  if (store.getBytes(key, &storage, sizeof(storage)) != sizeof(storage)) return false;
  wingie_config::CaveBankState decoded;
  if (!wingie_config::decodeCaveBank(storage, decoded)) return false;

  uint16_t legacyFrequencies[wingie_config::kRatioCount];
  bool legacyMute[wingie_config::kRatioCount] = {};
  for (byte index = 0; index < wingie_config::kRatioCount; index++) {
    legacyFrequencies[index] = static_cast<uint16_t>(lroundf(
        unquantized ? cm_freq_stored_unq[ch][bank][index] : cm_freq[ch][bank][index]));
    if (!unquantized) legacyMute[index] = cm_ms[ch][bank][index];
  }
  if (!wingie_config::caveBankMatchesLegacy(
          decoded, legacyFrequencies, legacyMute, wingie_config::kRatioCount)) return false;

  for (byte index = 0; index < wingie_config::kRatioCount; index++) {
    if (unquantized) {
      cm_freq_stored_unq[ch][bank][index] = decoded.frequencies[index];
    } else {
      cm_freq[ch][bank][index] = decoded.frequencies[index];
      cm_freq_prev[ch][bank][index] = decoded.frequencies[index];
      cm_ms[ch][bank][index] = decoded.mute[index];
      cm_ms_prev[ch][bank][index] = decoded.mute[index];
    }
  }
  if (unquantized) {
    unquantized_cave_config_dirty[ch][bank] = false;
    unquantized_cave_storage_migration_pending[ch][bank] = false;
  } else {
    cave_config_revision[ch][bank] = decoded.revision;
    cave_config_dirty[ch][bank] = false;
    cave_storage_migration_pending[ch][bank] = false;
  }
  return true;
}

bool saveCaveBankV2(Preferences &store, byte ch, byte bank, bool unquantized,
                    const wingie_config::CaveBankState &state) {
  wingie_config::CaveBankStorage encoded;
  if (!wingie_config::encodeCaveBank(state, encoded)) return false;
  char key[12];
  caveStorageKey(key, sizeof(key), ch, bank, unquantized);
  if (store.putBytes(key, &encoded, sizeof(encoded)) != sizeof(encoded)) return false;

  wingie_config::CaveBankStorage verified;
  if (store.getBytes(key, &verified, sizeof(verified)) != sizeof(verified)) return false;
  wingie_config::CaveBankState decoded;
  if (!wingie_config::decodeCaveBank(verified, decoded) || decoded.revision != state.revision) return false;
  for (byte index = 0; index < wingie_config::kRatioCount; index++) {
    if (fabsf(decoded.frequencies[index] - state.frequencies[index]) > 0.0051f ||
        decoded.mute[index] != state.mute[index]) return false;
  }
  return true;
}

bool generalSettingsAreDirty() {
  if (tuning_preferences_dirty) return true;
  for (byte index = 0; index < kDirtyCount; index++) {
    if (dirty[index]) return true;
  }
  return false;
}

bool configurationIsDirty() {
  if (generalSettingsAreDirty() || ratio_profile.dirty) return true;
  for (byte ch = 0; ch < 2; ch++) {
    for (byte bank = 0; bank < wingie_config::kCaveBankCount; bank++) {
      if (cave_config_dirty[ch][bank] || cave_storage_migration_pending[ch][bank]) return true;
      if (unq_caves_store &&
          (unquantized_cave_config_dirty[ch][bank] ||
           unquantized_cave_storage_migration_pending[ch][bank])) return true;
    }
  }
  return false;
}

float clampParameter(float value, float minimum, float maximum) {
  if (value < minimum) return minimum;
  if (value > maximum) return maximum;
  return value;
}

bool quantizeParameter(float value, float minimum, float maximum, float step, float &canonical) {
  if (!isfinite(value)) return false;
  const float clipped = clampParameter(value, minimum, maximum);
  canonical = minimum + roundf((clipped - minimum) / step) * step;
  canonical = clampParameter(canonical, minimum, maximum);
  return true;
}

bool quantizeIntegerParameter(float value, int minimum, int maximum, int &canonical) {
  if (!isfinite(value)) return false;
  if (value <= minimum) canonical = minimum;
  else if (value >= maximum) canonical = maximum;
  else canonical = static_cast<int>(lroundf(value));
  return true;
}

void setWebTuning(int tuning) {
  set_alt_tuning(tuning);
  tuning_preferences_dirty = true;
  apply_note_profiles_to_dsp();
}

bool applyScalarParameter(const wingie_serial::Request &request, float &canonical, bool &cavesChanged) {
  if (strcmp(request.target, "left") == 0 || strcmp(request.target, "right") == 0) {
    const byte ch = strcmp(request.target, "right") == 0 ? 1 : 0;
    if (strcmp(request.name, "mode") == 0) {
      int mode = wingie_config::kModeMin;
      if (!quantizeIntegerParameter(request.value, wingie_config::kModeMin, wingie_config::kModeMax, mode))
        return false;
      bool changed = false;
      taskENTER_CRITICAL(&g_deviceMux);
      if (Mode[ch] != mode) {
        Mode[ch] = mode;
        changed = true;
      }
      taskEXIT_CRITICAL(&g_deviceMux);
      if (changed) apply_channel_mode_change(ch);
      canonical = Mode[ch];
      return true;
    }

    int performanceIndex = -1;
    float minimum = 0.0f;
    float maximum = 1.0f;
    if (strcmp(request.name, "mix") == 0) {
      performanceIndex = MIX;
    } else if (strcmp(request.name, "decay") == 0) {
      performanceIndex = DECAY;
      minimum = 0.1f;
      maximum = 10.0f;
    } else if (strcmp(request.name, "volume") == 0) {
      performanceIndex = VOL;
    }
    if (performanceIndex >= 0) {
      if (!isfinite(request.value)) return false;
      canonical = clampParameter(request.value, minimum, maximum);
      taskENTER_CRITICAL(&g_deviceMux);
      potValSampled[performanceIndex] = potValRealtime[performanceIndex];
      realtime_value_valid[performanceIndex] = false;
      if (performanceIndex == DECAY) startupMidiDecayPending[ch] = false;
      taskEXIT_CRITICAL(&g_deviceMux);
      if (performanceIndex == DECAY) {
        // 走压力基线路径：直写 DSP 会丢 fader_decay 基线，下一次 0xD0 boost 会用旧基线覆盖。
        set_fader_decay(ch, canonical);
      } else if (performanceIndex == MIX) {
        set_mix_target(ch, canonical);
      } else {
        set_volume_target(ch, canonical);
      }
      return true;
    }

    if (strcmp(request.name, "threshold") == 0) {
      if (!quantizeParameter(request.value, wingie_config::kThresholdMin, wingie_config::kThresholdMax,
                             wingie_config::kThresholdStep, canonical))
        return false;
      float &threshold = ch ? right_thresh : left_thresh;
      if (fabsf(threshold - canonical) > 0.0001f) {
        threshold = canonical;
        dsp.setParamValue(ch ? "right_thresh" : "left_thresh", canonical);
        dirty[kDirtyLeftThreshold + ch] = true;
      }
      return true;
    }
    return false;
  }

  if (strcmp(request.target, "shared") != 0) return false;
  if (strcmp(request.name, "a3_hz") == 0) {
    if (!quantizeParameter(request.value, wingie_config::kA3FrequencyMin, wingie_config::kA3FrequencyMax,
                           wingie_config::kA3FrequencyStep, canonical))
      return false;
    if (fabsf(a3_freq - canonical) > 0.0051f) {
      a3_freq = canonical;
      dsp.setParamValue("a3_freq", canonical);
      if (use_alt_tuning && alt_tuning_index >= 0) {
        cavesChanged = tune_caves();
      }
      apply_note_profiles_to_dsp();
      dirty[kDirtyA3Frequency] = true;
    }
    return true;
  }
  if (strcmp(request.name, "tuning") == 0) {
    int tuning = wingie_config::kTuningMin;
    if (!quantizeIntegerParameter(request.value, wingie_config::kTuningMin,
                                  wingie_config::kTuningMax, tuning))
      return false;
    if ((use_alt_tuning ? alt_tuning_index : -1) != tuning) {
      setWebTuning(tuning);
      cavesChanged = true;
    }
    canonical = use_alt_tuning ? alt_tuning_index : -1;
    return true;
  }
  if (strcmp(request.name, "pre_clip_gain") == 0 || strcmp(request.name, "post_clip_gain") == 0) {
    const bool post = strcmp(request.name, "post_clip_gain") == 0;
    const float minimum = post ? wingie_config::kPostClipGainMin : wingie_config::kPreClipGainMin;
    const float step = post ? wingie_config::kClipGainStep : wingie_config::kThresholdStep;
    if (!quantizeParameter(request.value, minimum, wingie_config::kClipGainMax, step, canonical)) return false;
    float &gain = post ? post_clip_gain : pre_clip_gain;
    if (fabsf(gain - canonical) > 0.0001f) {
      gain = canonical;
      dsp.setParamValue(post ? "post_clip_gain" : "pre_clip_gain", canonical);
      dirty[post ? kDirtyPostClipGain : kDirtyPreClipGain] = true;
    }
    return true;
  }

  const char *midiNames[3] = {"midi_left", "midi_right", "midi_both"};
  int *midiValues[3] = {&midi_ch_l, &midi_ch_r, &midi_ch_both};
  for (byte index = 0; index < 3; index++) {
    if (strcmp(request.name, midiNames[index]) != 0) continue;
    int midiValue = wingie_config::kMidiChannelMin;
    if (!quantizeIntegerParameter(request.value, wingie_config::kMidiChannelMin,
                                  wingie_config::kMidiChannelMax, midiValue))
      return false;
    if (*midiValues[index] != midiValue) {
      *midiValues[index] = midiValue;
      dirty[kDirtyMidiLeft + index] = true;
    }
    canonical = *midiValues[index];
    return true;
  }
  if (strcmp(request.name, "mpe_enabled") == 0) {
    int enabled = wingie_config::kMpeEnabledMin;
    if (!quantizeIntegerParameter(request.value, wingie_config::kMpeEnabledMin,
                                  wingie_config::kMpeEnabledMax, enabled))
      return false;
    if (mpe_enabled != static_cast<bool>(enabled)) {
      mpe_enabled = enabled;
      configure_mpe_startup();
      dirty[kDirtyMpeEnabled] = true;
    }
    canonical = mpe_enabled ? 1.0f : 0.0f;
    return true;
  }
  if (strcmp(request.name, "line_input_mono") == 0) {
    int enabled = wingie_config::kLineInputMonoMin;
    if (!quantizeIntegerParameter(request.value, wingie_config::kLineInputMonoMin,
                                  wingie_config::kLineInputMonoMax, enabled))
      return false;
    if (line_input_mono != static_cast<bool>(enabled)) {
      line_input_mono = enabled;
      apply_line_input_mono();
      dirty[kDirtyLineInputMono] = true;
    }
    canonical = line_input_mono ? 1.0f : 0.0f;
    return true;
  }
  return false;
}

void sendSettings(uint32_t id) {
  wingie_serial::ChannelSettings left;
  left.mode = Mode[0];
  left.mix = dsp.getParamValue("mix0");
  left.decay = dsp.getParamValue("/Wingie/left/decay");
  left.volume = dsp.getParamValue("volume0");
  left.threshold = left_thresh;

  wingie_serial::ChannelSettings right;
  right.mode = Mode[1];
  right.mix = dsp.getParamValue("mix1");
  right.decay = dsp.getParamValue("/Wingie/right/decay");
  right.volume = dsp.getParamValue("volume1");
  right.threshold = right_thresh;

  wingie_serial::SharedSettings shared;
  shared.a3Hz = a3_freq;
  shared.tuning = use_alt_tuning ? alt_tuning_index : -1;
  shared.preClipGain = pre_clip_gain;
  shared.postClipGain = post_clip_gain;
  shared.midiLeft = midi_ch_l;
  shared.midiRight = midi_ch_r;
  shared.midiBoth = midi_ch_both;
  shared.mpeEnabled = mpe_enabled;
  shared.lineInputMono = line_input_mono;

  wingie_serial::JsonResponse response;
  wingie_serial::encodeSettings(response, id, source, generalSettingsAreDirty(),
                                configurationIsDirty(), left, right, shared);
  sendJson(response);
}

void sendParameterResponse(uint32_t id, float value, bool cavesChanged) {
  wingie_serial::JsonResponse response;
  wingie_serial::encodeParameterResponse(response, id, value, generalSettingsAreDirty(), cavesChanged);
  sendJson(response);
}

void sendHello(uint32_t id) {
  wingie_serial::JsonResponse response;
  wingie_serial::encodeHello(response, id, WINGIE_FW_VERSION);
  sendJson(response);
}

void sendRatioProfile(uint32_t id) {
  wingie_serial::JsonResponse response;
  wingie_serial::encodeRatioProfile(response, id, ratio_profile.ratios,
                                    ratio_profile.revision, ratio_profile.dirty);
  sendJson(response);
}

void sendCaveBank(uint32_t id, byte ch, byte bank) {
  float frequencies[wingie_config::kRatioCount];
  bool mute[wingie_config::kRatioCount];
  uint32_t revision = 0;
  bool dirty = false;
  snapshot_cave_bank(ch, bank, frequencies, mute, &revision, &dirty);

  wingie_serial::JsonResponse response;
  wingie_serial::encodeCaveBank(response, id, ch ? "right" : "left", bank,
                                activeCaveBank(ch) == bank, frequencies, mute, revision, dirty);
  sendJson(response);
}

void sendStatus(uint32_t id) {
  wingie_serial::StatusSnapshot snapshot;
  snapshot.mode[0] = Mode[0];
  snapshot.mode[1] = Mode[1];
  snapshot.note[0] = currentNote[0];
  snapshot.note[1] = currentNote[1];
  snapshot.fundamentalHz[0] = configured_note_frequency(snapshot.note[0]);
  snapshot.fundamentalHz[1] = configured_note_frequency(snapshot.note[1]);
  snapshot.midiRx = midi_rx_count;
  snapshot.profileRevision = ratio_profile.revision;
  snapshot.activeBank[0] = activeCaveBank(0);
  snapshot.activeBank[1] = activeCaveBank(1);
  snapshot_cave_revisions(snapshot.caveRevision);

  wingie_serial::JsonResponse response;
  wingie_serial::encodeStatus(response, id, snapshot);
  sendJson(response);
}

void sendControlCounts(uint32_t id, bool reset) {
  if (reset) reset_control_activity_and_pot_baselines();

  wingie_serial::ControlCountsSnapshot snapshot;
  snapshot.midiRx = midi_rx_count;
  taskENTER_CRITICAL(&g_deviceMux);
  snapshot.note[0] = currentNote[0];
  snapshot.note[1] = currentNote[1];
  for (uint8_t keyIndex = 0; keyIndex < 12; keyIndex++) {
    snapshot.key[0][keyIndex] = controlActivity.key[0][keyIndex];
    snapshot.key[1][keyIndex] = controlActivity.key[1][keyIndex];
  }
  snapshot.modeButton[0] = controlActivity.modeButton[0];
  snapshot.modeButton[1] = controlActivity.modeButton[1];
  snapshot.octButton[0][0] = controlActivity.octButton[0][0];
  snapshot.octButton[0][1] = controlActivity.octButton[0][1];
  snapshot.octButton[1][0] = controlActivity.octButton[1][0];
  snapshot.octButton[1][1] = controlActivity.octButton[1][1];
  snapshot.sourceSwitch = controlActivity.sourceSwitch;
  snapshot.pot[0] = controlActivity.pot[0];
  snapshot.pot[1] = controlActivity.pot[1];
  snapshot.pot[2] = controlActivity.pot[2];
  taskEXIT_CRITICAL(&g_deviceMux);

  wingie_serial::JsonResponse response;
  wingie_serial::encodeControlCounts(response, id, snapshot);
  sendJson(response);
}

void sendQueued(uint32_t id, const char *operation, uint32_t revision) {
  wingie_serial::JsonResponse response;
  wingie_serial::encodeQueued(response, id, operation, revision);
  sendJson(response);
}

void applyCaveBank(byte ch, byte bank) {
  if (Mode[ch] != CAVE_MODE || activeCaveBank(ch) != bank) return;
  apply_cave_bank_to_dsp(ch, bank);
}

void processSerialConfigFrame() {
  wingie_serial::Request request;
  memset(&request, 0, sizeof(request));
  wingie_serial::ParseError parseError;
  if (!wingie_serial::parseRequestLine(serialConfigFrame, serialConfigLength, request, parseError)) {
    sendError(request.id, parseErrorCode(parseError.code), nullptr, nullptr);
    return;
  }
  if (!serial_config_ready) {
    sendError(request.id, "busy", nullptr, "configuration is still loading");
    return;
  }

  switch (request.operation) {
    case wingie_serial::kOperationHello:
      sendHello(request.id);
      return;
    case wingie_serial::kOperationGet:
      sendRatioProfile(request.id);
      return;
    case wingie_serial::kOperationGetSettings:
      sendSettings(request.id);
      return;
    case wingie_serial::kOperationStatus:
      sendStatus(request.id);
      return;
    case wingie_serial::kOperationGetControls:
      sendControlCounts(request.id, request.reset);
      return;
    case wingie_serial::kOperationGetCave: {
      const byte ch = caveSideIndex(request.side);
      sendCaveBank(request.id, ch, request.bank);
      return;
    }
    case wingie_serial::kOperationSet: {
      if (request.hasExpectedRevision && request.expectedRevision != ratio_profile.revision) {
        sendError(request.id, "revision_conflict", "expected_revision", nullptr);
        return;
      }
      if (!wingie_config::validateRatios(request.ratios, wingie_config::kRatioCount)) {
        sendError(request.id, "invalid_ratio", "ratios", nullptr);
        return;
      }
      for (uint8_t index = 0; index < wingie_config::kRatioCount; index++) {
        uint32_t ratioMilli = 0;
        wingie_config::ratioToMilli(request.ratios[index], ratioMilli);
        ratio_profile.ratios[index] = static_cast<float>(ratioMilli) / wingie_config::kRatioScale;
      }
      ratio_profile.revision++;
      ratio_profile.dirty = true;
      apply_ratio_profile_to_dsp();
      sendQueued(request.id, "set", ratio_profile.revision);
      return;
    }
    case wingie_serial::kOperationSetCave: {
      const byte ch = caveSideIndex(request.side);
      uint32_t currentRevision = 0;
      snapshot_cave_revision(ch, request.bank, &currentRevision);
      if (request.hasExpectedRevision && request.expectedRevision != currentRevision) {
        sendError(request.id, "revision_conflict", "expected_revision", nullptr);
        return;
      }
      if (!wingie_config::validateCaveBank(request.frequencies, request.mute, wingie_config::kRatioCount)) {
        sendError(request.id, "invalid_cave_bank", "frequencies", nullptr);
        return;
      }
      float frequencies[wingie_config::kRatioCount];
      for (uint8_t index = 0; index < wingie_config::kRatioCount; index++) {
        uint32_t frequencyCentiHz = 0;
        wingie_config::caveFrequencyToCentiHz(request.frequencies[index], frequencyCentiHz);
        frequencies[index] = static_cast<float>(frequencyCentiHz) / wingie_config::kCaveFrequencyScale;
      }
      uint32_t revision = 0;
      if (!set_cave_bank_atomic(ch, request.bank, frequencies, request.mute,
                                request.hasExpectedRevision, request.expectedRevision, &revision)) {
        sendError(request.id, "revision_conflict", "expected_revision", nullptr);
        return;
      }
      applyCaveBank(ch, request.bank);
      sendQueued(request.id, "set_cave", revision);
      return;
    }
    case wingie_serial::kOperationSetParam: {
      float canonical = 0.0f;
      bool cavesChanged = false;
      if (!applyScalarParameter(request, canonical, cavesChanged)) {
        sendError(request.id, "invalid_parameter", request.name, nullptr);
        return;
      }
      sendParameterResponse(request.id, canonical, cavesChanged);
      return;
    }
    case wingie_serial::kOperationSave: {
      if (!save_all_preferences()) {
        sendError(request.id, "save_failed", nullptr, nullptr);
        return;
      }
      wingie_serial::JsonResponse response;
      wingie_serial::encodeSaveOk(response, request.id);
      sendJson(response);
      start_save_led_blink(ledColor[POLY_MODE]);
      return;
    }
    case wingie_serial::kOperationReset: {
      if (request.hasExpectedRevision && request.expectedRevision != ratio_profile.revision) {
        sendError(request.id, "revision_conflict", "expected_revision", nullptr);
        return;
      }
      const uint32_t nextRevision = ratio_profile.revision + 1;
      wingie_config::setFactoryRatios(ratio_profile);
      ratio_profile.revision = nextRevision;
      ratio_profile.dirty = true;
      apply_ratio_profile_to_dsp();
      sendQueued(request.id, "reset", ratio_profile.revision);
      return;
    }
    default:
      sendError(request.id, "unknown_operation", nullptr, nullptr);
      return;
  }
}

}  // namespace

bool load_cave_bank_from_preferences(Preferences &store, byte ch, byte bank, bool unquantized) {
  return loadCaveBankV2(store, ch, bank, unquantized);
}

void apply_ratio_profile_to_dsp() {
  for (byte ch = 0; ch < 2; ch++) {
    if (Mode[ch] == RATIO_MODE) {
      apply_all_ratio_voice_pitch(ch);
    }
  }
}

void load_ratio_profile_from_preferences() {
  wingie_config::setFactoryRatios(ratio_profile);
  if (prefs.getBytesLength(kRatioProfileKey) == sizeof(wingie_config::RatioProfileStorage)) {
    wingie_config::RatioProfileStorage storage;
    if (prefs.getBytes(kRatioProfileKey, &storage, sizeof(storage)) == sizeof(storage)) {
      wingie_config::RatioProfileState loaded;
      if (wingie_config::decodeRatioProfile(storage, loaded)) ratio_profile = loaded;
    }
  }
  apply_ratio_profile_to_dsp();
}

bool save_unquantized_cave_preferences(Preferences &store) {
  bool saved = true;
  for (byte ch = 0; ch < 2; ch++) {
    for (byte bank = 0; bank < wingie_config::kCaveBankCount; bank++) {
      const bool shouldSave = unquantized_cave_config_dirty[ch][bank] ||
                              unquantized_cave_storage_migration_pending[ch][bank];
      if (!shouldSave) continue;
      const bool wasDirty = unquantized_cave_config_dirty[ch][bank];
      const bool wasMigrationPending = unquantized_cave_storage_migration_pending[ch][bank];
      unquantized_cave_config_dirty[ch][bank] = false;
      unquantized_cave_storage_migration_pending[ch][bank] = false;

      wingie_config::CaveBankState snapshot;
      memset(&snapshot, 0, sizeof(snapshot));
      for (byte voice = 0; voice < wingie_config::kRatioCount; voice++) {
        snapshot.frequencies[voice] = cm_freq_stored_unq[ch][bank][voice];
      }

      bool bankSaved = true;
      for (byte voice = 0; voice < wingie_config::kRatioCount; voice++) {
        char key[20];
        snprintf(key, sizeof(key), ch ? "r_cf_unq_%u_%u" : "l_cf_unq_%u_%u", bank, voice);
        const uint16_t legacyFrequency = static_cast<uint16_t>(lroundf(snapshot.frequencies[voice]));
        if (!store.putUShort(key, legacyFrequency)) bankSaved = false;
      }
      if (bankSaved && !saveCaveBankV2(store, ch, bank, true, snapshot)) bankSaved = false;

      bool unchanged = true;
      for (byte voice = 0; voice < wingie_config::kRatioCount; voice++) {
        if (fabsf(cm_freq_stored_unq[ch][bank][voice] - snapshot.frequencies[voice]) > 0.0001f) {
          unchanged = false;
        }
      }
      if (!bankSaved || !unchanged) {
        if (wasDirty || !unchanged) unquantized_cave_config_dirty[ch][bank] = true;
        if (wasMigrationPending) unquantized_cave_storage_migration_pending[ch][bank] = true;
        saved = false;
      }
    }
  }
  return saved;
}

bool save_ratio_and_cave_preferences(Preferences &store) {
  bool saved = true;
  if (ratio_profile.dirty) {
    ratio_profile.dirty = false;
    const wingie_config::RatioProfileState snapshot = ratio_profile;
    wingie_config::RatioProfileStorage storage;
    if (!wingie_config::encodeRatioProfile(snapshot, storage) ||
        store.putBytes(kRatioProfileKey, &storage, sizeof(storage)) != sizeof(storage)) {
      ratio_profile.dirty = true;
      saved = false;
    }
  }

  for (byte ch = 0; ch < 2; ch++) {
    for (byte bank = 0; bank < wingie_config::kCaveBankCount; bank++) {
      wingie_config::CaveBankState snapshot;
      memset(&snapshot, 0, sizeof(snapshot));
      bool wasDirty = false;
      bool wasMigrationPending = false;

      taskENTER_CRITICAL(&g_deviceMux);
      wasDirty = cave_config_dirty[ch][bank];
      wasMigrationPending = cave_storage_migration_pending[ch][bank];
      if (wasDirty || wasMigrationPending) {
        cave_config_dirty[ch][bank] = false;
        cave_storage_migration_pending[ch][bank] = false;
        for (byte voice = 0; voice < wingie_config::kRatioCount; voice++) {
          snapshot.frequencies[voice] = cm_freq[ch][bank][voice];
          snapshot.mute[voice] = cm_ms[ch][bank][voice];
        }
        snapshot.revision = cave_config_revision[ch][bank];
      }
      taskEXIT_CRITICAL(&g_deviceMux);

      if (!wasDirty && !wasMigrationPending) continue;

      bool bankSaved = true;
      for (byte voice = 0; voice < wingie_config::kRatioCount; voice++) {
        char key[16];
        snprintf(key, sizeof(key), ch ? "r_cf_%u_%u" : "l_cf_%u_%u", bank, voice);
        const uint16_t legacyFrequency = static_cast<uint16_t>(lroundf(snapshot.frequencies[voice]));
        if (!store.putUShort(key, legacyFrequency)) bankSaved = false;
        snprintf(key, sizeof(key), ch ? "r_cms_%u_%u" : "l_cms_%u_%u", bank, voice);
        if (!store.putBool(key, snapshot.mute[voice])) bankSaved = false;
      }
      if (bankSaved && !saveCaveBankV2(store, ch, bank, false, snapshot)) bankSaved = false;

      float currentFreqs[wingie_config::kRatioCount];
      bool currentMutes[wingie_config::kRatioCount];
      uint32_t currentRevision = 0;
      bool currentDirty = false;
      snapshot_cave_bank(ch, bank, currentFreqs, currentMutes, &currentRevision, &currentDirty);

      bool unchanged = (currentRevision == snapshot.revision);
      for (byte voice = 0; voice < wingie_config::kRatioCount; voice++) {
        if (fabsf(currentFreqs[voice] - snapshot.frequencies[voice]) > 0.0001f ||
            currentMutes[voice] != snapshot.mute[voice]) {
          unchanged = false;
        }
      }
      if (bankSaved && unchanged) {
        for (byte voice = 0; voice < wingie_config::kRatioCount; voice++) {
          cm_freq_prev[ch][bank][voice] = snapshot.frequencies[voice];
          cm_ms_prev[ch][bank][voice] = snapshot.mute[voice];
        }
      } else {
        taskENTER_CRITICAL(&g_deviceMux);
        if (wasDirty || !unchanged) cave_config_dirty[ch][bank] = true;
        if (wasMigrationPending) cave_storage_migration_pending[ch][bank] = true;
        taskEXIT_CRITICAL(&g_deviceMux);
        saved = false;
      }
    }
  }

  return saved;
}

void service_serial_configuration() {
  while (Serial.available()) {
    const char value = static_cast<char>(Serial.read());
    if (serialConfigActive) {
      if (value == '\n') {
        if (!serialConfigOverflow) processSerialConfigFrame();
        else sendError(0, "frame_too_large", nullptr, nullptr);
        serialConfigActive = false;
        serialConfigOverflow = false;
        serialConfigLength = 0;
      } else if (value != '\r') {
        if (serialConfigLength < wingie_serial::kMaxFrameBytes) {
          serialConfigFrame[serialConfigLength++] = value;
          serialConfigFrame[serialConfigLength] = '\0';
        } else {
          serialConfigOverflow = true;
        }
      }
    } else if (value == '@') {
      serialConfigActive = true;
      serialConfigOverflow = false;
      serialConfigLength = 1;
      serialConfigFrame[0] = '@';
      serialConfigFrame[1] = '\0';
    } else {
#if MIDI_DIAGNOSTICS
      serviceMidiDiagnosticsByte(value);
#endif
    }
  }
}
