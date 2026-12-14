#include "device_state.h"

void apply_note_profiles_to_dsp();
void set_alt_tuning(int index);

void handleNoteOn (byte channel, byte pitch, byte velocity) {
#if MIDI_DIAGNOSTICS
  recordMidiNoteOn(channel, pitch, velocity);
#endif

  //if (pitch < 96) {

  if (!velocity) {  // Note On velocity 0 按 MIDI 规范等价 Note Off
    handle_mpe_note_off(channel, pitch);
    return;
  }

  if (handle_mpe_note_on(channel, pitch)) return;

  if (channel == midi_ch_l) MIDISetPitch(0, Mode[0], pitch, channel);
  if (channel == midi_ch_r) MIDISetPitch(1, Mode[1], pitch, channel);

  if (channel == midi_ch_both) {
    MIDISetPitch(polyFlip, Mode[polyFlip], pitch, channel);
    polyFlip = !polyFlip;
  }

  //}
}

void handleNoteOff(byte channel, byte pitch, byte velocity) {
#if MIDI_DIAGNOSTICS
  recordMidiNoteOff(channel, pitch, velocity);
#endif
  handle_mpe_note_off(channel, pitch);
}

void MIDISetPitch(int ch, int mode, int pitch, byte channel) {

  if (mode == STRING_MODE || mode == BAR_MODE) {
    set_conventional_channel_note(ch, channel, pitch);
  }

  else if (mode == POLY_MODE || mode == RATIO_MODE) {
    taskENTER_CRITICAL(&g_deviceMux);
    conventionalPitchChannel[ch] = channel;
    conventionalPitchBend[ch] = mpe_state.channelPitchBendSemitones(channel);
    taskEXIT_CRITICAL(&g_deviceMux);
    cycle_voice_note(ch, pitch);
  }

}

void MIDISetTuning(byte cc, byte value) {
  if (cc == CC_TUNING) {
    const int previousTuning = use_alt_tuning ? alt_tuning_index : -1;
    if (value == 0) {
      set_alt_tuning(-1);
      Serial.println("MIDI: Alt tuning disabled");
    } else if (value < 9) {
      int t = value - 1;
      set_alt_tuning(t);
      Serial.printf("MIDI: Alt tuning enabled: %d\n", t);
    }
    if ((use_alt_tuning ? alt_tuning_index : -1) != previousTuning) tuning_preferences_dirty = true;
    apply_note_profiles_to_dsp();
  }
}

void handleControlChange (byte channel, byte number, byte value) {

  // Serial.printf("MIDI CC -> channel:%hhu, number:%hhu, value:%hhu\n", channel, number, value);

  if (handle_mpe_control_change(channel, number, value)) return;

  if (channel == midi_ch_l) MIDISetParam(0, number, value);
  if (channel == midi_ch_r) MIDISetParam(1, number, value);

  if (channel == midi_ch_both) {
    MIDISetParam(0, number, value);
    MIDISetParam(1, number, value);
  }

  if (number == 74) {
    // Osmose 满压后的第二段行程在常规通道同样发 CC74：与 0xD0 同一条整侧 decay 路径。
    taskENTER_CRITICAL(&g_deviceMux);
    mpe_state.setTimbre(channel, value);
    taskEXIT_CRITICAL(&g_deviceMux);
    refresh_conventional_side_expression(channel);
  }

  if (channel == CC_MIDI_CH_TUNING) {
    MIDISetTuning(number, value);
  }

  if (channel == 14 or channel == 15) { // Cave Frequency Settings
    int ch = channel - 14;
    int cave = oct[ch] + 1;

    if (Mode[ch] == CAVE_MODE) {
      for (int v = 0; v < 9; v++) { // Cave Frequency Adjustment
        if ((number == CC_CAVE_FREQ_1_MSB + v) or (number == CC_CAVE_FREQ_1_LSB + v)) {

          if (number == CC_CAVE_FREQ_1_MSB + v) cave_freq_midi_value[ch][v][MSB] = value;
          else cave_freq_midi_value[ch][v][LSB] = value;

          if (number == CC_CAVE_FREQ_1_MSB + v) {
            int midi_value_14bit = (cave_freq_midi_value[ch][v][MSB] << 7) | cave_freq_midi_value[ch][v][LSB];
            midi_value_14bit = max(midi_value_14bit, CAVE_LOWEST_FREQ);
            midi_value_14bit = min(midi_value_14bit, CAVE_HIGHEST_FREQ);

            set_cave_bank_from_midi(ch, cave, v, midi_value_14bit);
            cm_freq_set(ch, v, cm_freq[ch][cave][v]);
          }
        }
      }
    }
  }

  if (channel == 16) { // Global Settings

    if (number == CC_MIDI_CH_L && value >= 1 && value <= 16) { midi_ch_l = value; dirty[kDirtyMidiLeft] = true; }
    if (number == CC_MIDI_CH_R && value >= 1 && value <= 16) { midi_ch_r = value; dirty[kDirtyMidiRight] = true; }
    if (number == CC_MIDI_CH_BOTH && value >= 1 && value <= 16) { midi_ch_both = value; dirty[kDirtyMidiBoth] = true; }

    if (number == CC_A3_FREQ_MSB || number == CC_A3_FREQ_LSB) {

      if (number == CC_A3_FREQ_MSB) a3_freq_midi_value[MSB] = value;
      if (number == CC_A3_FREQ_LSB) a3_freq_midi_value[LSB] = value;

      if (number == CC_A3_FREQ_MSB) {
        int midi_value_14bit = (a3_freq_midi_value[MSB] << 7) | a3_freq_midi_value[LSB];
        float freq_offset = midi_value_14bit / 100. - 81.92;

        a3_freq = 440. + freq_offset;
        dsp.setParamValue("a3_freq", a3_freq);
        if (use_alt_tuning && alt_tuning_index >= 0) tune_caves();
        apply_note_profiles_to_dsp();
        dirty[kDirtyA3Frequency] = true;
      }
    }
  }

}

void MIDISetParam(int ch, byte number, byte value) {

  if (number == CC_MODE) {
    // 5 模式均分: 0-25 Poly / 26-51 String / 52-76 Bar / 77-102 Cave / 103-127 Ratio
    int modeFromMIDI = (value * 5) >> 7;
    set_mode_from_midi(ch, modeFromMIDI);
  }

  if (number == CC_MIX or number == CC_MIX + 32) {
    taskENTER_CRITICAL(&g_deviceMux);
    potValSampled[MIX] = potValRealtime[MIX];
    realtime_value_valid[MIX] = false;
    taskEXIT_CRITICAL(&g_deviceMux);

    if (number == CC_MIX) midiVal[ch][MIX][MSB] = value;
    else midiVal[ch][MIX][LSB] = value;

    if (number == CC_MIX) {
      int midiVal14Bit = (midiVal[ch][MIX][MSB] << 7) | midiVal[ch][MIX][LSB];
      float v = midiVal14Bit / 16383.;
      set_mix_target(ch, v);
    }
  }

  if (number == CC_DECAY or number == CC_DECAY + 32) {
    if (number == CC_DECAY) midiVal[ch][DECAY][MSB] = value;
    else midiVal[ch][DECAY][LSB] = value;

    if (number == CC_DECAY) {
      int midiVal14Bit = (midiVal[ch][DECAY][MSB] << 7) | midiVal[ch][DECAY][LSB];
      float v = (midiVal14Bit / 16383.) * 9.9 + 0.1;
      v = fscale(0.1, 10., 0.1, 10., v, -3.25);
      bool deferForStartup = false;
      taskENTER_CRITICAL(&g_deviceMux);
      potValSampled[DECAY] = potValRealtime[DECAY];
      realtime_value_valid[DECAY] = false;
      if (startup) {
        startupMidiDecayPending[ch] = true;
        startupMidiDecayValue[ch] = v;
        deferForStartup = true;
      } else {
        startupMidiDecayPending[ch] = false;
      }
      taskEXIT_CRITICAL(&g_deviceMux);
      if (!deferForStartup) {
        if (!ch) set_fader_decay(0, v);
        if (ch) set_fader_decay(1, v);
      }
    }
  }

  if (number == CC_VOL or number == CC_VOL + 32) {
    taskENTER_CRITICAL(&g_deviceMux);
    potValSampled[VOL] = potValRealtime[VOL];
    realtime_value_valid[VOL] = false;
    taskEXIT_CRITICAL(&g_deviceMux);

    if (number == CC_VOL) midiVal[ch][VOL][MSB] = value;
    else midiVal[ch][VOL][LSB] = value;

    if (number == CC_VOL) {
      int midiVal14Bit = (midiVal[ch][VOL][MSB] << 7) | midiVal[ch][VOL][LSB];
      float v = midiVal14Bit / 16383.;
      set_volume_target(ch, v);
    }
  }

}
