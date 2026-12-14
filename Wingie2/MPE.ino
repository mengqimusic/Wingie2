#include <string.h>

#include "decay_expression.h"
#include "device_state.h"

float mpe_manager_bend() {
  return mpe_state.managerPitchBendSemitones(wingie_mpe::kLowerZone);
}

// MPE 表情映射常量：深度分两档（poly/ratio 每音 2 秒；string/bar 与常规整侧
// 单音 6 秒），全行程线性（0xD0 第一段 + CC74 第二段，见 decay_expression.h）。
static float fader_decay[2] = {wingie_decay::kFaderMin, wingie_decay::kFaderMin};
static float decay_boost_seconds[2][wingie_mpe::kVoiceCount];
static uint32_t decay_write_seq[2] = {0, 0};

static void flush_effective_decay(byte ch) {
  if (ch > 1) return;
  for (;;) {
    uint32_t seq = 0;
    float fader = 0.0f;
    float boosts[wingie_mpe::kVoiceCount];
    taskENTER_CRITICAL(&g_deviceMux);
    seq = decay_write_seq[ch];
    fader = fader_decay[ch];
    memcpy(boosts, decay_boost_seconds[ch], sizeof(boosts));
    taskEXIT_CRITICAL(&g_deviceMux);

    const float effective = wingie_decay::effective_t60(
        fader, wingie_decay::side_boost(boosts, wingie_mpe::kVoiceCount));
    dsp.setParamValue(ch ? "/Wingie/right/decay" : "/Wingie/left/decay", effective);

    taskENTER_CRITICAL(&g_deviceMux);
    const bool done = (decay_write_seq[ch] == seq);
    taskEXIT_CRITICAL(&g_deviceMux);
    if (done) break;
  }
}

float mpe_pressure_decay_delta(byte channel, float depth) {
  taskENTER_CRITICAL(&g_deviceMux);
  const byte p = mpe_state.pressure(channel);
  const byte t = mpe_state.timbre(channel);
  taskEXIT_CRITICAL(&g_deviceMux);
  return wingie_decay::pressure_boost(p, t, depth);
}

void set_fader_decay(byte ch, float seconds) {
  if (ch > 1) return;
  taskENTER_CRITICAL(&g_deviceMux);
  fader_decay[ch] = seconds;
  decay_write_seq[ch]++;
  taskEXIT_CRITICAL(&g_deviceMux);
  flush_effective_decay(ch);
}

void set_decay_boost(byte ch, byte voice, float seconds) {
  if (ch > 1 || voice >= wingie_mpe::kVoiceCount) return;
  const float clamped = wingie_decay::clamp(seconds, 0.0f, wingie_decay::kPressureDepthPerVoiceSeconds);
  taskENTER_CRITICAL(&g_deviceMux);
  decay_boost_seconds[ch][voice] = clamped;
  decay_write_seq[ch]++;
  taskEXIT_CRITICAL(&g_deviceMux);
  flush_effective_decay(ch);
}

float voice_decay_boost(byte ch, byte voice) {
  if (ch > 1 || voice >= wingie_mpe::kVoiceCount) return 0.0f;
  taskENTER_CRITICAL(&g_deviceMux);
  const float value = decay_boost_seconds[ch][voice];
  taskEXIT_CRITICAL(&g_deviceMux);
  return value;
}

void set_side_decay_boost(byte ch, float seconds) {
  // 整侧只有一条增量：写入槽 0，其余清零。三个槽都写成同一个值再相加，单音满压会变成 +18 秒。
  if (ch > 1) return;
  const float clamped = wingie_decay::clamp(seconds, 0.0f, wingie_decay::kPressureDepthMonoSeconds);
  taskENTER_CRITICAL(&g_deviceMux);
  decay_boost_seconds[ch][0] = clamped;
  for (byte voice = 1; voice < wingie_mpe::kVoiceCount; voice++) decay_boost_seconds[ch][voice] = 0.0f;
  decay_write_seq[ch]++;
  taskEXIT_CRITICAL(&g_deviceMux);
  flush_effective_decay(ch);
}

void reset_voice_expressions(byte ch) {
  if (ch > 1) return;
  taskENTER_CRITICAL(&g_deviceMux);
  for (byte voice = 0; voice < wingie_mpe::kVoiceCount; voice++) {
    decay_boost_seconds[ch][voice] = 0.0f;
  }
  decay_write_seq[ch]++;
  taskEXIT_CRITICAL(&g_deviceMux);
  flush_effective_decay(ch);
}

// 声部表情源通道：MPE voice 用 owner channel；conventional 用该侧路由通道。
byte voice_expression_channel(byte ch, byte voice) {
  taskENTER_CRITICAL(&g_deviceMux);
  const byte owner = mpe_state.voices[ch][voice].channel;
  const byte fallback = conventionalPitchChannel[ch];
  taskEXIT_CRITICAL(&g_deviceMux);
  return owner != 0 ? owner : fallback;
}

// 单音（String/Bar）表情源通道：MPE mono owner 优先，否则该侧路由通道。
byte mono_expression_source(byte ch) {
  taskENTER_CRITICAL(&g_deviceMux);
  const bool active = mpeMonoState[ch].active;
  const byte owner = mpeMonoState[ch].channel;
  const byte fallback = conventionalPitchChannel[ch];
  taskEXIT_CRITICAL(&g_deviceMux);
  return active ? owner : fallback;
}

float mono_total_bend(byte ch) {
  taskENTER_CRITICAL(&g_deviceMux);
  const bool owned = mpeMonoState[ch].channel != 0;
  const float conv = conventionalPitchBend[ch];
  const float mgr = mpe_manager_bend();
  const float member = mpeMonoState[ch].memberBendSemitones;
  taskEXIT_CRITICAL(&g_deviceMux);
  return wingie_mpe::totalPitchBend(owned, conv, mgr, member);
}

float poly_total_bend(byte ch, byte voice) {
  taskENTER_CRITICAL(&g_deviceMux);
  const wingie_mpe::VoiceState &state = mpe_state.voices[ch][voice];
  const bool owned = state.channel != 0;
  const float conv = conventionalPitchBend[ch];
  const float mgr = mpe_manager_bend();
  const float member = state.memberBendSemitones;
  taskEXIT_CRITICAL(&g_deviceMux);
  return wingie_mpe::totalPitchBend(owned, conv, mgr, member);
}

void set_poly_voice_dsp(byte ch, byte voice, byte noteValue, float bendSemitones) {
  char notePath[48];
  char ratioPath[48];
  snprintf(notePath, sizeof(notePath), ch ? "/Wingie/right/poly_note_%u" : "/Wingie/left/poly_note_%u", voice);
  snprintf(ratioPath, sizeof(ratioPath), ch ? "/Wingie/right/poly_pitch_ratio_%u" : "/Wingie/left/poly_pitch_ratio_%u", voice);
  dsp.setParamValue(notePath, noteValue);
  dsp.setParamValue(ratioPath, wingie_mpe::pitchRatio(bendSemitones));
}

void apply_poly_voice_pitch(byte ch, byte voice) {
  taskENTER_CRITICAL(&g_deviceMux);
  const byte noteValue = mpe_state.voices[ch][voice].note;
  taskEXIT_CRITICAL(&g_deviceMux);
  set_poly_voice_dsp(ch, voice, noteValue, poly_total_bend(ch, voice));
}

void apply_all_poly_voice_pitch(byte ch) {
  for (byte voice = 0; voice < wingie_mpe::kVoiceCount; voice++) apply_poly_voice_pitch(ch, voice);
}

void set_poly_voice_note(byte ch, byte voice, byte noteValue) {
  taskENTER_CRITICAL(&g_deviceMux);
  wingie_mpe::VoiceState &state = mpe_state.voices[ch][voice];
  state.active = false;
  state.channel = 0;
  state.note = noteValue;
  state.memberBendSemitones = 0.0f;
  taskEXIT_CRITICAL(&g_deviceMux);
  apply_poly_voice_pitch(ch, voice);
}

void cycle_poly_voice_note(byte ch, byte noteValue) {
  taskENTER_CRITICAL(&g_deviceMux);
  const byte voice = currentPoly[ch];
  currentPoly[ch] = (currentPoly[ch] + 1) % wingie_mpe::kVoiceCount;
  taskEXIT_CRITICAL(&g_deviceMux);
  set_poly_voice_note(ch, voice, noteValue);
}

// RATIO 复音：声部 v 拥有共鸣器 {3v, 3v+1, 3v+2}，走 cave 通路直写 cave_freq。
void apply_ratio_voice_pitch(byte ch, byte voice) {
  taskENTER_CRITICAL(&g_deviceMux);
  const wingie_mpe::VoiceState state = mpe_state.voices[ch][voice];
  taskEXIT_CRITICAL(&g_deviceMux);
  const float fundamental = configured_note_frequency(state.note) * wingie_mpe::pitchRatio(poly_total_bend(ch, voice));
  for (byte k = 0; k < 3; k++) {
    const byte index = 3 * voice + k;
    const float frequency = max(static_cast<float>(wingie_config::kRatioFrequencyMin),
                                min(static_cast<float>(wingie_config::kRatioFrequencyMax),
                                    fundamental * ratio_profile.ratios[index]));
    cm_freq_set(ch, index, frequency);
  }
}

void apply_all_ratio_voice_pitch(byte ch) {
  for (byte voice = 0; voice < wingie_mpe::kVoiceCount; voice++) apply_ratio_voice_pitch(ch, voice);
}

void unmute_ratio_voice(byte ch, byte voice) {
  for (byte k = 0; k < 3; k++) cm_mute_set(ch, 3 * voice + k, false);
}

void set_ratio_voice_note(byte ch, byte voice, byte noteValue) {
  taskENTER_CRITICAL(&g_deviceMux);
  wingie_mpe::VoiceState &state = mpe_state.voices[ch][voice];
  state.active = false;
  state.channel = 0;
  state.note = noteValue;
  state.memberBendSemitones = 0.0f;
  taskEXIT_CRITICAL(&g_deviceMux);
  unmute_ratio_voice(ch, voice);
  apply_ratio_voice_pitch(ch, voice);
}

void cycle_ratio_voice_note(byte ch, byte noteValue) {
  taskENTER_CRITICAL(&g_deviceMux);
  const byte voice = currentPoly[ch];
  currentPoly[ch] = (currentPoly[ch] + 1) % wingie_mpe::kVoiceCount;
  taskEXIT_CRITICAL(&g_deviceMux);
  set_ratio_voice_note(ch, voice, noteValue);
}

// 按 Mode[ch] 分发的复音声部入口（POLY / RATIO 共用声部分配与弯音语义）。
// 顺带按声部表情源通道重写 decay boost，保证任何 refresh/重分配路径值一致。
void apply_voice_pitch(byte ch, byte voice) {
  set_decay_boost(ch, voice, mpe_pressure_decay_delta(voice_expression_channel(ch, voice),
                                                      wingie_decay::kPressureDepthPerVoiceSeconds));
  if (Mode[ch] == RATIO_MODE) apply_ratio_voice_pitch(ch, voice);
  else apply_poly_voice_pitch(ch, voice);
}

void apply_all_voice_pitch(byte ch) {
  for (byte voice = 0; voice < wingie_mpe::kVoiceCount; voice++) apply_voice_pitch(ch, voice);
}

void cycle_voice_note(byte ch, byte noteValue) {
  if (Mode[ch] == RATIO_MODE) cycle_ratio_voice_note(ch, noteValue);
  else cycle_poly_voice_note(ch, noteValue);
}

void clear_mpe_mono_assignment(byte ch) {
  // 三字段复位合并为单一临界区事务：control 任务（set_channel_note / apply_channel_mode_change）
  // 与 loop 任务（MPE 回调）都会写 mpeMonoState[ch]，避免交叉观察到半复位状态。
  taskENTER_CRITICAL(&g_deviceMux);
  mpeMonoState[ch].active = false;
  mpeMonoState[ch].channel = 0;
  mpeMonoState[ch].memberBendSemitones = 0.0f;
  taskEXIT_CRITICAL(&g_deviceMux);
  currentPitchBend[ch] = mono_total_bend(ch);
}

void reset_mpe_assignments(byte ch) {
  taskENTER_CRITICAL(&g_deviceMux);
  mpe_state.clearVoiceOwnership(ch);
  mpeMonoState[ch].active = false;
  mpeMonoState[ch].channel = 0;
  mpeMonoState[ch].memberBendSemitones = 0.0f;
  taskEXIT_CRITICAL(&g_deviceMux);
  currentPitchBend[ch] = mono_total_bend(ch);
}

void refresh_mono_pitch(byte ch) {
  currentPitchBend[ch] = mono_total_bend(ch);
  if (Mode[ch] == STRING_MODE || Mode[ch] == BAR_MODE) {
    apply_pitched_mode_channel(ch, currentNote[ch]);
  }
}

void refresh_side_pitch(byte ch) {
  if (Mode[ch] == POLY_MODE || Mode[ch] == RATIO_MODE) apply_all_voice_pitch(ch);
  else refresh_mono_pitch(ch);
}

void reset_mpe_performance(uint16_t channelMask) {
  for (byte channel = 1; channel <= wingie_mpe::kChannelCount; channel++) {
    if (!(channelMask & wingie_mpe::channelBit(channel))) continue;
    mpe_state.setPitchBend(channel, 0);
    mpe_state.selectRpn(channel, 101, 127);
    mpe_state.selectRpn(channel, 100, 127);
    mpe_state.channels[channel - 1].conventionalRange = {2, 0};
  }
  for (byte ch = 0; ch < 2; ch++) {
    for (byte voice = 0; voice < wingie_mpe::kVoiceCount; voice++) {
      wingie_mpe::VoiceState &state = mpe_state.voices[ch][voice];
      if (!(channelMask & wingie_mpe::channelBit(state.channel))) continue;
      state.active = false;
      state.channel = 0;
      state.memberBendSemitones = 0.0f;
    }
    if (channelMask & wingie_mpe::channelBit(conventionalPitchChannel[ch])) {
      conventionalPitchChannel[ch] = 0;
      conventionalPitchBend[ch] = 0.0f;
    }
    if (channelMask & wingie_mpe::channelBit(mpeMonoState[ch].channel)) clear_mpe_mono_assignment(ch);
    if (serial_config_ready) refresh_side_pitch(ch);
    reset_voice_expressions(ch);
  }
}

void configure_mpe_zone(byte memberCount) {
  reset_mpe_performance(mpe_state.configureZone(wingie_mpe::kLowerZone, memberCount));
  if (serial_config_ready) refresh_mpe_zone_pitch();
}

void configure_mpe_startup() {
  // MPE 开关是唯一权威：ON 建标准全 Lower Zone，OFF 不建 Zone（全常规路由）。
  configure_mpe_zone(mpe_enabled ? wingie_mpe::kFullZoneMemberCount : 0);
}

void initialize_mpe_state() {
  mpe_state.reset();
  memset(mpeMonoState, 0, sizeof(mpeMonoState));
  mpeFlip = false;
}

// 单 Zone 逐音交替：Cave 侧不参与分配，音符全部落到可发声侧；两侧均 Cave 时吞掉。
int8_t mpe_note_side() {
  const bool leftPlayable = Mode[0] != CAVE_MODE;
  const bool rightPlayable = Mode[1] != CAVE_MODE;
  if (!leftPlayable && !rightPlayable) return -1;
  if (!leftPlayable) return 1;
  if (!rightPlayable) return 0;
  const byte side = mpeFlip ? 1 : 0;
  mpeFlip = !mpeFlip;
  return side;
}

bool handle_mpe_note_on(byte channel, byte pitch) {
  if (mpe_state.zoneForChannel(channel) != wingie_mpe::kLowerZone) return false;
  const int8_t side = mpe_note_side();
  if (side < 0) return true;
  const byte ch = static_cast<byte>(side);
  const int mode = Mode[ch];
  if (mode == POLY_MODE || mode == RATIO_MODE) {
    taskENTER_CRITICAL(&g_deviceMux);
    const int voice = mpe_state.allocateVoice(ch, channel, pitch);
    taskEXIT_CRITICAL(&g_deviceMux);
    if (voice >= 0) {
      if (mode == RATIO_MODE) unmute_ratio_voice(ch, voice);
      apply_voice_pitch(ch, voice);
    }
  } else if (mode == STRING_MODE || mode == BAR_MODE) {
    taskENTER_CRITICAL(&g_deviceMux);
    mpeMonoState[ch].active = true;
    mpeMonoState[ch].channel = channel;
    mpeMonoState[ch].note = pitch;
    mpeMonoState[ch].memberBendSemitones = mpe_state.memberPitchBendSemitones(channel);
    taskEXIT_CRITICAL(&g_deviceMux);
    set_channel_pitch(ch, pitch, mono_total_bend(ch));
  }
  return true;
}

bool handle_mpe_note_off(byte channel, byte pitch) {
  if (mpe_state.zoneForChannel(channel) != wingie_mpe::kLowerZone) return false;
  // ownership 记录 (channel,note)->(side,voice)，Note Off 需在两侧查找归属。
  for (byte ch = 0; ch < 2; ch++) {
    const int mode = Mode[ch];
    if (mode == POLY_MODE || mode == RATIO_MODE) {
      taskENTER_CRITICAL(&g_deviceMux);
      const int released = mpe_state.releaseVoice(ch, channel, pitch);
      taskEXIT_CRITICAL(&g_deviceMux);
      if (released >= 0) return true;
    } else {
      bool releasedMono = false;
      taskENTER_CRITICAL(&g_deviceMux);
      if (mpeMonoState[ch].active && mpeMonoState[ch].channel == channel && mpeMonoState[ch].note == pitch) {
        mpeMonoState[ch].active = false;
        releasedMono = true;
      }
      taskEXIT_CRITICAL(&g_deviceMux);
      if (releasedMono) return true;
    }
  }
  return true;
}

void set_conventional_side_pitch(byte ch, byte channel) {
  taskENTER_CRITICAL(&g_deviceMux);
  conventionalPitchChannel[ch] = channel;
  conventionalPitchBend[ch] = mpe_state.channelPitchBendSemitones(channel);
  taskEXIT_CRITICAL(&g_deviceMux);
  refresh_side_pitch(ch);
}

void set_conventional_channel_note(byte ch, byte channel, byte pitch) {
  taskENTER_CRITICAL(&g_deviceMux);
  conventionalPitchChannel[ch] = channel;
  conventionalPitchBend[ch] = mpe_state.channelPitchBendSemitones(channel);
  mpeMonoState[ch].active = false;
  mpeMonoState[ch].channel = 0;
  mpeMonoState[ch].memberBendSemitones = 0.0f;
  taskEXIT_CRITICAL(&g_deviceMux);
  set_channel_pitch(ch, pitch, mono_total_bend(ch));
}

void refresh_mpe_zone_pitch() {
  for (byte ch = 0; ch < 2; ch++) {
    taskENTER_CRITICAL(&g_deviceMux);
    for (byte voice = 0; voice < wingie_mpe::kVoiceCount; voice++) {
      wingie_mpe::VoiceState &state = mpe_state.voices[ch][voice];
      if (state.active && !mpe_state.channelIsManager(state.channel)) {
        state.memberBendSemitones = mpe_state.memberPitchBendSemitones(state.channel);
      }
    }
    if (mpeMonoState[ch].active && !mpe_state.channelIsManager(mpeMonoState[ch].channel)) {
      mpeMonoState[ch].memberBendSemitones = mpe_state.memberPitchBendSemitones(mpeMonoState[ch].channel);
    }
    taskEXIT_CRITICAL(&g_deviceMux);
    refresh_side_pitch(ch);
  }
}

void refresh_mpe_member_pitch(byte channel) {
  for (byte ch = 0; ch < 2; ch++) {
    taskENTER_CRITICAL(&g_deviceMux);
    for (byte voice = 0; voice < wingie_mpe::kVoiceCount; voice++) {
      wingie_mpe::VoiceState &state = mpe_state.voices[ch][voice];
      if (state.active && state.channel == channel) {
        state.memberBendSemitones = mpe_state.memberPitchBendSemitones(channel);
      }
    }
    if (mpeMonoState[ch].active && mpeMonoState[ch].channel == channel) {
      mpeMonoState[ch].memberBendSemitones = mpe_state.memberPitchBendSemitones(channel);
    }
    taskEXIT_CRITICAL(&g_deviceMux);
    refresh_side_pitch(ch);
  }
}

// 0xD0 per-note 表情：按 owner channel 刷新声部 decay boost。
// 直控语义：不要求 voice active——释放后的尾音继续跟随 pressure 回落（抬键过程），
// 归零后自然回到基础 decay；voice 被重新分配后归属随 channel 更新自动切换。
void refresh_mpe_member_expression(byte channel) {
  for (byte ch = 0; ch < 2; ch++) {
    const int mode = Mode[ch];
    if (mode == POLY_MODE || mode == RATIO_MODE) {
      for (byte voice = 0; voice < wingie_mpe::kVoiceCount; voice++) {
        taskENTER_CRITICAL(&g_deviceMux);
        const wingie_mpe::VoiceState state = mpe_state.voices[ch][voice];
        taskEXIT_CRITICAL(&g_deviceMux);
        if (state.channel == channel) apply_voice_pitch(ch, voice);
      }
    } else {
      taskENTER_CRITICAL(&g_deviceMux);
      const byte monoChannel = mpeMonoState[ch].channel;
      taskEXIT_CRITICAL(&g_deviceMux);
      if (monoChannel == channel) refresh_mono_pitch(ch);
    }
  }
}

void apply_pitch_bend_range(byte channel, byte controller, byte value) {
  wingie_mpe::PitchBendRange range = mpe_state.pitchBendRange(channel);
  if (controller == 6) range.semitones = value;
  if (controller == 38) range.cents = value;
  mpe_state.setPitchBendRange(channel, range.semitones, range.cents);
  if (mpe_state.zoneForChannel(channel) == wingie_mpe::kLowerZone) {
    refresh_mpe_zone_pitch();
    return;
  }
  for (byte ch = 0; ch < 2; ch++) {
    if (conventionalPitchChannel[ch] == channel) set_conventional_side_pitch(ch, channel);
  }
}

bool handle_mpe_rpn(byte channel, byte number, byte value) {
  if (number == 101 || number == 100) {
    mpe_state.selectRpn(channel, number, value);
    return true;
  }
  if (number != 6 && number != 38) return false;
  if (mpe_state.selectedRpnIs(channel, 0, 6)) {
    // 单 Zone 策略：仅 Ch1 的 MCM 生效；Ch16 Upper MCM 被忽略（见 MPE.md）。
    // MPE 开关关闭时 MCM 同样被忽略——开关是 Zone 的唯一权威。
    if (number == 6 && channel == 1 && mpe_enabled) configure_mpe_zone(value);
    return true;
  }
  if (mpe_state.selectedRpnIs(channel, 0, 0)) {
    apply_pitch_bend_range(channel, number, value);
    return true;
  }
  return false;
}

bool handle_mpe_control_change(byte channel, byte number, byte value) {
  if (handle_mpe_rpn(channel, number, value)) return true;
  if (mpe_state.zoneForChannel(channel) != wingie_mpe::kLowerZone) return false;
  if (mpe_state.channelIsManager(channel)) {
    // 单 Manager 全局语义：Ch1 CC 同时作用左右两侧。
    MIDISetParam(0, number, value);
    MIDISetParam(1, number, value);
    return true;
  }
  if (number == 74) {
    // 成员通道 CC74 = 满压后第二段行程：锁存后走与 0xD0 相同的表情刷新链
    // （poly/ratio per-voice，string/bar 整侧）。
    mpe_state.setTimbre(channel, value);
    refresh_mpe_member_expression(channel);
  }
  return true;
}

void handlePitchBend(byte channel, int bend) {
#if MIDI_DIAGNOSTICS
  recordMidiPitchBend(channel, bend);
#endif
  mpe_state.setPitchBend(channel, bend);
  if (mpe_state.zoneForChannel(channel) == wingie_mpe::kLowerZone) {
    if (mpe_state.channelIsManager(channel)) {
      refresh_side_pitch(0);
      refresh_side_pitch(1);
    } else {
      refresh_mpe_member_pitch(channel);
    }
    return;
  }
  if (channel == midi_ch_l) set_conventional_side_pitch(0, channel);
  if (channel == midi_ch_r) set_conventional_side_pitch(1, channel);
  if (channel == midi_ch_both) {
    set_conventional_side_pitch(0, channel);
    set_conventional_side_pitch(1, channel);
  }
}

// 常规通道（l/r/both 路由）的表情增量写回整侧 decay，0xD0 与 CC74 共用。
void refresh_conventional_side_expression(byte channel) {
  const float delta = mpe_pressure_decay_delta(channel, wingie_decay::kPressureDepthMonoSeconds);
  if (channel == midi_ch_l) set_side_decay_boost(0, delta);
  if (channel == midi_ch_r) set_side_decay_boost(1, delta);
  if (channel == midi_ch_both) {
    set_side_decay_boost(0, delta);
    set_side_decay_boost(1, delta);
  }
}

void handleChannelPressure(byte channel, byte value) {
  mpe_state.setPressure(channel, value);
  if (mpe_state.zoneForChannel(channel) == wingie_mpe::kLowerZone) {
    if (mpe_state.channelIsManager(channel)) return;
    refresh_mpe_member_expression(channel);
    return;
  }
  refresh_conventional_side_expression(channel);
}
