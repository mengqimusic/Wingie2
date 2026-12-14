#include "device_state.h"

namespace {

void applyAw0Snapshot(uint16_t bits) {
  for (int i = 0; i < 16; i++) {
    const bool value = (bits >> i) & 1u;
    if (i < 8) key[0][7 - i] = value;
    else if (i < 12) key[0][11 - i + 8] = value;
    else key[1][i - 12] = value;
  }
}

void applyAw1Snapshot(uint16_t bits) {
  for (int i = 0; i < 4; i++) {
    key[1][3 - i + 4] = (bits >> i) & 1u;
  }
  for (int i = 8; i < 12; i++) {
    key[1][11 - i + 8] = (bits >> i) & 1u;
  }
  modeButtonState[0] = (bits >> modePin[0]) & 1u;
  modeButtonState[1] = (bits >> modePin[1]) & 1u;
}

}  // namespace

void control(void *pvParameters) {
  Serial.print("control running on core ");
  Serial.println(xPortGetCoreID());

  //
  // Hardware Init Begin
  //

  Wire.begin(17, 18);

  for (int i = 0; i < 2; i++) {
    pinMode(rstn[i], OUTPUT);
    digitalWrite(rstn[i], true);
    pinMode(intn[i], INPUT);
  }

  delay(5);

  Serial.println("AW9523 : Connecting...");

  if (!aw0.begin(0x58)) Serial.println("AW9523 0 : Connection Failed");
  else Serial.println("AW9523 0 : Connected");

  if (!aw1.begin(0x59)) Serial.println("AW9523 1 : Connection Failed");
  else Serial.println("AW9523 1 : Connected");

  aw0.reset();
  aw1.reset();

  for (int i = 0; i < 16; i++) {  // setup aw9523
    aw0.pinMode(i, INPUT);
    aw0.enableInterrupt(i, true);
    aw1.pinMode(i, INPUT);
    aw1.enableInterrupt(i, true);
  }

  // 读取整 16-bit 端口快照清初始中断标志（B-32）
  (void)aw0.inputGPIO();
  (void)aw1.inputGPIO();

  attachInterrupt(digitalPinToInterrupt(intn[0]), Pressed0, FALLING);
  attachInterrupt(digitalPinToInterrupt(intn[1]), Pressed1, FALLING);

  Serial.println("AC101 : Connecting...");

  esp_err_t acError = ESP_OK;
  for (int attempt = 1; attempt <= 5; attempt++) {
    acError = ac.begin();
    if (acError == ESP_OK) break;
    Serial.printf("AC101 : Init failed (err %d), retry %d/5\n", acError, attempt);
    delay(100);
  }
  const bool acReady = (acError == ESP_OK);
  if (acReady) Serial.println("AC101 : Connected");
  else Serial.printf("AC101 : Init failed (err %d), continuing without codec\n", acError);

  source = !((aw1.inputGPIO() >> sourcePin) & 1u);

  if (acReady) {
    acWriteReg(ADC_SRCBST_CTRL, MIC_BOOST);
    acWriteReg(OMIXER_BST1_CTRL, 0x56DB);

    ac.SetVolumeHeadphone(volume);
    ac.SetVolumeSpeaker(0);

    acWriteReg(OMIXER_SR, 0x0102);      // 摆正左右通道 : 左 DAC -> 左输出 右 DAC -> 右输出
    acWriteReg(DAC_VOL_CTRL, DAC_VOL);  // 左右通道输出音量 A0 = 0dB A4 = 3dB

    acWriteReg(ADC_SRC, sources[source]);

    ac.DumpRegisters();
  }

  //
  // Hardware Init End
  //

  //
  // Software Init Begin
  //

  // Preferences Section Begin

  prefs.begin("counter");
  unsigned int counter = prefs.getUInt("counter", 0);
  counter++;
  Serial.printf("这是此小羽第 %u 次启动。\n", counter);
  prefs.putUInt("counter", counter);
  prefs.end();
  // counter 写入在 serial_config_ready 之前（control 任务初始化阶段），此时 loop()
  // 里 MIDI.read() 尚未被调用（Wingie2.ino:304 在 serial_config_ready 前 return），
  // 所以 NVS 擦写的 flash stall 不影响 MIDI 接收。NVS 自带页式 wear levelling，
  // 5 个 4KB 页面轮转擦除，counter 的磨损开销可忽略。

  prefs.begin("settings", RO_MODE);

  bool nvs_init = prefs.isKey("nvs_init");

  if (!nvs_init) {
    prefs.end();
    prefs.begin("settings", RW_MODE);

    prefs.putUChar("midi_ch_l", 1);
    prefs.putUChar("midi_ch_r", 2);
    prefs.putUChar("midi_ch_both", 3);
    prefs.putFloat("a3_freq_offset", 0.);
    prefs.putFloat("pre_clip_gain", wingie_config::kDefaultPreClipGain);
    prefs.putFloat("post_clip_gain", wingie_config::kDefaultPostClipGain);
    prefs.putFloat("left_thresh", wingie_config::kDefaultThreshold);
    prefs.putFloat("right_thresh", wingie_config::kDefaultThreshold);
    prefs.putUChar("left_mode", 0);
    prefs.putUChar("right_mode", 0);
    prefs.putUChar("use_alt_tuning", 0);
    prefs.putChar("alt_tuning_idx", -1);
    prefs.putBool("mpe_enabled", false);
    prefs.putBool("line_input_mono", false);
    prefs.putBool("unq_caves_store", false);
    for (int ch = 0; ch < 2; ch++) {
      for (int cave = 0; cave < 3; cave++) {
        for (int v = 0; v < 9; v++) {
          char buff[100];

          if (!ch) snprintf(buff, sizeof(buff), "l_cf_%d_%d", cave, v);
          else snprintf(buff, sizeof(buff), "r_cf_%d_%d", cave, v);
          const char *addr = buff;
          prefs.putUShort(addr, static_cast<uint16_t>(lroundf(cm_freq_prev[ch][cave][v])));

          if (!ch) snprintf(buff, sizeof(buff), "l_cms_%d_%d", cave, v);
          else snprintf(buff, sizeof(buff), "r_cms_%d_%d", cave, v);
          addr = buff;
          prefs.putBool(addr, cm_ms_prev[ch][cave][v]);
        }
      }
    }
    prefs.putBool("nvs_init", true);
    prefs.end();
    Serial.println("NVS initialized");
    prefs.begin("settings", RO_MODE);
  }

  midi_ch_l = prefs.getUChar("midi_ch_l", 1);
  midi_ch_r = prefs.getUChar("midi_ch_r", 2);
  midi_ch_both = prefs.getUChar("midi_ch_both", 3);
  if (midi_ch_l < 1 || midi_ch_l > 16) midi_ch_l = 1;
  if (midi_ch_r < 1 || midi_ch_r > 16) midi_ch_r = 2;
  if (midi_ch_both < 1 || midi_ch_both > 16) midi_ch_both = 3;
  Serial.printf("midi_ch_l = %d / midi_ch_r = %d / midi_ch_both = %d\n", midi_ch_l, midi_ch_r, midi_ch_both);
  mpe_enabled = prefs.getBool("mpe_enabled", false);
  configure_mpe_startup();
  Serial.printf("mpe_enabled = %d, mpe zone claimed = 0x%04x\n", mpe_enabled, mpe_state.claimedChannels());
  line_input_mono = prefs.getBool("line_input_mono", false);
  apply_line_input_mono();
  Serial.printf("line_input_mono = %d, active = %d\n", line_input_mono, line_input_mono_active);
  float a3_freq_offset = prefs.getFloat("a3_freq_offset", 0.0f);
  a3_freq = wingie_config::kDefaultA3Frequency + a3_freq_offset;
  if (!isfinite(a3_freq) || a3_freq < wingie_config::kA3FrequencyMin - 0.005f ||
      a3_freq > wingie_config::kA3FrequencyMax + 0.005f) {
    a3_freq = wingie_config::kDefaultA3Frequency;
  }
  dsp.setParamValue("a3_freq", a3_freq);
  Serial.printf("a3_freq = %.2f\n", a3_freq);

  pre_clip_gain = prefs.getFloat("pre_clip_gain", wingie_config::kDefaultPreClipGain);
  if (!isfinite(pre_clip_gain) || pre_clip_gain < wingie_config::kPreClipGainMin - 0.0005f ||
      pre_clip_gain > wingie_config::kClipGainMax + 0.0005f) {
    pre_clip_gain = wingie_config::kDefaultPreClipGain;
  }
  dsp.setParamValue("pre_clip_gain", pre_clip_gain);
  Serial.printf("pre_clip_gain = %.4f\n", pre_clip_gain);

  post_clip_gain = prefs.getFloat("post_clip_gain", wingie_config::kDefaultPostClipGain);
  if (!isfinite(post_clip_gain) || post_clip_gain < wingie_config::kPostClipGainMin - 0.0005f ||
      post_clip_gain > wingie_config::kClipGainMax + 0.0005f) {
    post_clip_gain = wingie_config::kDefaultPostClipGain;
  }
  dsp.setParamValue("post_clip_gain", post_clip_gain);
  Serial.printf("post_clip_gain = %.4f\n", post_clip_gain);

  left_thresh = prefs.getFloat("left_thresh", wingie_config::kDefaultThreshold);
  if (!isfinite(left_thresh) || left_thresh < wingie_config::kThresholdMin - 0.0005f ||
      left_thresh > wingie_config::kThresholdMax + 0.0005f) {
    left_thresh = wingie_config::kDefaultThreshold;
  }
  dsp.setParamValue("left_thresh", left_thresh);
  Serial.printf("left_thresh = %.4f\n", left_thresh);

  right_thresh = prefs.getFloat("right_thresh", wingie_config::kDefaultThreshold);
  if (!isfinite(right_thresh) || right_thresh < wingie_config::kThresholdMin - 0.0005f ||
      right_thresh > wingie_config::kThresholdMax + 0.0005f) {
    right_thresh = wingie_config::kDefaultThreshold;
  }
  dsp.setParamValue("right_thresh", right_thresh);
  Serial.printf("right_thresh = %.4f\n", right_thresh);

  for (int ch = 0; ch < 2; ch++) {
    for (int cave = 0; cave < 3; cave++) {
      for (int v = 0; v < 9; v++) {
        char buff[100];

        if (!ch) snprintf(buff, sizeof(buff), "l_cf_%d_%d", cave, v);
        else snprintf(buff, sizeof(buff), "r_cf_%d_%d", cave, v);
        const char *addr = buff;
        cm_freq[ch][cave][v] = prefs.getUShort(addr, static_cast<uint16_t>(lroundf(cm_freq_prev[ch][cave][v])));

        if (!ch) snprintf(buff, sizeof(buff), "l_cms_%d_%d", cave, v);
        else snprintf(buff, sizeof(buff), "r_cms_%d_%d", cave, v);
        addr = buff;
        cm_ms[ch][cave][v] = prefs.getBool(addr, cm_ms_prev[ch][cave][v]);
        cm_ms_prev[ch][cave][v] = cm_ms[ch][cave][v];
      }

      if (!load_cave_bank_from_preferences(prefs, ch, cave, false)) {
        cave_storage_migration_pending[ch][cave] = true;
        for (int v = 0; v < 9; v++) {
          float canonical = 0.0f;
          wingie_config::canonicalizeCaveFrequency(cm_freq[ch][cave][v], canonical);
          cm_freq[ch][cave][v] = canonical;
          cm_freq_prev[ch][cave][v] = canonical;
        }
      }

      char str_cm_f[160];
      char str_cm_ms[100];
      sprintf(str_cm_f, "ch %d cave %d frequency  =", ch, cave);
      sprintf(str_cm_ms, "ch %d cave %d mute state =", ch, cave);
      for (int v = 0; v < 9; v++) {
        char tmp[20];
        sprintf(tmp, " %8.2f", cm_freq[ch][cave][v]);
        strcat(str_cm_f, tmp);
        sprintf(tmp, " %5d", cm_ms[ch][cave][v]);
        strcat(str_cm_ms, tmp);
      }
      Serial.println(str_cm_f);
      Serial.println(str_cm_ms);
    }
  }

  use_alt_tuning = prefs.getUChar("use_alt_tuning", 0);
  if (use_alt_tuning > 1) use_alt_tuning = 0;
  alt_tuning_index = prefs.getChar("alt_tuning_idx", -1);
  if (alt_tuning_index < -1 || alt_tuning_index > 7) alt_tuning_index = -1;
  if (use_alt_tuning == 0 || alt_tuning_index < 0) {
    use_alt_tuning = 0;
    alt_tuning_index = -1;
  }
  dsp.setParamValue("use_alt_tuning", 0);
  Serial.printf("use_alt_tuning = %d, alt_tuning_index = %d\n", use_alt_tuning, alt_tuning_index);

  // 仅在备选调律实际生效时加载未量化备份，避免旧固件遗留的毒标志在标准律下覆盖 Cave
  unq_caves_store = (use_alt_tuning != 0) && prefs.getBool("unq_caves_store", false);
  Serial.printf("unq_caves_store = %d\n", unq_caves_store);
  if (unq_caves_store) {
    for (int ch = 0; ch < 2; ch++) {
      for (int cave = 0; cave < 3; cave++) {
        for (int v = 0; v < 9; v++) {
          char buff[100];

          if (!ch) snprintf(buff, sizeof(buff), "l_cf_unq_%d_%d", cave, v);
          else snprintf(buff, sizeof(buff), "r_cf_unq_%d_%d", cave, v);
          const char *addr = buff;
          cm_freq_stored_unq[ch][cave][v] = prefs.getUShort(addr, static_cast<uint16_t>(lroundf(cm_freq[ch][cave][v])));
        }

        if (!load_cave_bank_from_preferences(prefs, ch, cave, true)) {
          unquantized_cave_storage_migration_pending[ch][cave] = true;
          for (int v = 0; v < 9; v++) {
            float canonical = 0.0f;
            wingie_config::canonicalizeCaveFrequency(cm_freq_stored_unq[ch][cave][v], canonical);
            cm_freq_stored_unq[ch][cave][v] = canonical;
          }
        }

        char str_cm_f[180];
        sprintf(str_cm_f, "ch %d cave %d unquantized frequency  =", ch, cave);
        for (int v = 0; v < 9; v++) {
          char tmp[20];
          sprintf(tmp, " %8.2f", cm_freq_stored_unq[ch][cave][v]);
          strcat(str_cm_f, tmp);
        }
        Serial.println(str_cm_f);
      }
    }
  }

  Mode[0] = prefs.getUChar("left_mode", POLY_MODE);
  if (Mode[0] > RATIO_MODE) Mode[0] = POLY_MODE;
  set_channel_dsp_mode(0);
  Serial.printf("left_mode = %d\n", Mode[0]);

  Mode[1] = prefs.getUChar("right_mode", POLY_MODE);
  if (Mode[1] > RATIO_MODE) Mode[1] = POLY_MODE;
  set_channel_dsp_mode(1);
  Serial.printf("right_mode = %d\n", Mode[1]);

  load_ratio_profile_from_preferences();

  prefs.end();

  // Preferences Section End

  dsp.setParamValue("resonator_input_gain", 0.25);
  dsp.setParamValue("env_mode_change_decay", 0.025);

  for (int ch = 0; ch < 2; ch++) {
    for (int i = 0; i < 2; i++) {
      pinMode(ledPin[ch][i], OUTPUT);
    }
    set_mode_led(ch);
  }

  //
  // Key Init State Read 用来面对，开机时有些键是被按着的情况
  //
  const uint16_t initAw0Bits = aw0.inputGPIO();
  uint16_t aw1PrevBits = aw1.inputGPIO();
  oct[0] = -!((aw1PrevBits >> lOctPin[0]) & 1u) + !((aw1PrevBits >> lOctPin[1]) & 1u);
  oct[1] = -!((aw1PrevBits >> rOctPin[0]) & 1u) + !((aw1PrevBits >> rOctPin[1]) & 1u);
  applyAw0Snapshot(initAw0Bits);
  applyAw1Snapshot(aw1PrevBits);

  for (int ch = 0; ch < 2; ch++) {
    for (int i = 0; i < 12; i++) keyPrev[ch][i] = key[ch][i];
  }

  // handle mode button holds for alternate tuning settings or preference clearing
  //    - left button held: enable alternate tuning and select scale bases on slider positions (base 2)
  //    - right button held: disable alternate tuning and revert to standard tuning
  //    - both buttons held: clear prefs and restart clean

  const int loadedTuning = use_alt_tuning ? alt_tuning_index : -1;

  if (!modeButtonState[0] && !modeButtonState[1]) {
    // both buttons -- CLEAR ALL PREFS AND REBOOT
    Serial.printf("Clearing prefs!\n");
    prefs.begin("settings", RW_MODE);
    prefs.clear();
    prefs.end();
    Serial.printf("Restarting device...\n");
    ESP.restart();
  } else if (!modeButtonState[0]) {
    // left button only
    Serial.printf("Enabling/resetting alt tuning\n");
    set_alt_tuning(get_int_from_sliders());
  } else if (!modeButtonState[1]) {
    // right button only
    Serial.printf("Disabling alt tuning\n");
    set_alt_tuning(-1);
  }

  if ((use_alt_tuning ? alt_tuning_index : -1) != loadedTuning) tuning_preferences_dirty = true;

  // 开机双 C：切换线路立体声/单声道并立刻写入 NVS。音符键按下为低。
  if (!key[0][0] && !key[1][0]) {
    line_input_mono = !line_input_mono;
    apply_line_input_mono();
    persist_line_input_mono_now();
    Serial.printf("Boot C+C toggled line_input_mono = %d\n", line_input_mono);
  }

  if (modeButtonState[0] && modeButtonState[1]) {
    // 无模式键按下：只恢复 DSP 调律比例，禁止重跑 tune_caves() 覆盖已保存的自定义 Cave
    if (use_alt_tuning != 0 && alt_tuning_index >= 0) {
      alt_tuning_set(alt_tuning_index);
      dsp.setParamValue("use_alt_tuning", 1);
    }
  }

  Serial.printf("Using %s tuning\n", use_alt_tuning == 0 ? "standard" : "alternate");

  set_channel_note(0, BASE_NOTE + oct[0] * 12);
  set_channel_note(1, BASE_NOTE + oct[1] * 12 + 12);
  apply_current_mode_parameters(0);
  apply_current_mode_parameters(1);

  set_poly_voice_note(0, 0, 0 + BASE_NOTE + POLY_MODE_NOTE_ADD_L);
  set_poly_voice_note(0, 1, 4 + BASE_NOTE + POLY_MODE_NOTE_ADD_L);
  set_poly_voice_note(0, 2, 7 + BASE_NOTE + POLY_MODE_NOTE_ADD_L);
  set_poly_voice_note(1, 0, 0 + BASE_NOTE + POLY_MODE_NOTE_ADD_R);
  set_poly_voice_note(1, 1, 4 + BASE_NOTE + POLY_MODE_NOTE_ADD_R);
  set_poly_voice_note(1, 2, 7 + BASE_NOTE + POLY_MODE_NOTE_ADD_R);

  // RATIO 通道开机三和弦：{0,4,7} + BASE_NOTE + oct*12 + (ch ? 12 : 0)，后写生效。
  for (byte ch = 0; ch < 2; ch++) {
    if (Mode[ch] == RATIO_MODE) {
      set_ratio_voice_note(ch, 0, 0 + BASE_NOTE + oct[ch] * 12 + (ch ? 12 : 0));
      set_ratio_voice_note(ch, 1, 4 + BASE_NOTE + oct[ch] * 12 + (ch ? 12 : 0));
      set_ratio_voice_note(ch, 2, 7 + BASE_NOTE + oct[ch] * 12 + (ch ? 12 : 0));
    }
  }

  set_fader_decay(0, 0.1f);  // 最小 Startup Decay 避免开机声音过大
  set_fader_decay(1, 0.1f);

  // 所有 DSP 参数与编解码器静音态就绪后再启动音频任务，避免开机热增益爆音
  dsp.start();
  startupMillis = millis();
  routineReadTimer = startupMillis;
  if (!acReady) {
    volume = 63;
    startup = false;
  }
  serial_config_ready = true;

  for (;;) {
    // ESP32 Arduino Core 的 interrupts()/noInterrupts() 是空宏（cli()/sei() 均为空），
    // 不屏蔽任何中断。an[] 是 volatile bool 单字节，读写天然原子，不需要临界区保护。
    currentMillis = millis();

    //Serial.println(uxTaskGetStackHighWaterMark(NULL)); // get unused memory

    //
    // startup
    //
    if (startup) {
      if (static_cast<int32_t>(currentMillis - startupMillis) > 25) {
        startupMillis = currentMillis;
        if (volume < 63) {
          volume += 1;
          if (acReady) ac.SetVolumeHeadphone(volume);
        } else {
          bool applyPendingDecay[2] = {false, false};
          float pendingDecayValue[2] = {0.1f, 0.1f};
          taskENTER_CRITICAL(&g_deviceMux);
          startup = false;
          for (int ch = 0; ch < 2; ch++) {
            if (startupMidiDecayPending[ch]) {
              startupMidiDecayPending[ch] = false;
              applyPendingDecay[ch] = true;
              pendingDecayValue[ch] = startupMidiDecayValue[ch];
            }
          }
          taskEXIT_CRITICAL(&g_deviceMux);
          for (int ch = 0; ch < 2; ch++) {
            if (applyPendingDecay[ch]) set_fader_decay(ch, pendingDecayValue[ch]);
          }
        }
      }
    }

    //
    // 9523 Anti-Stuck：整 16-bit 快照同步回写 key[][]（B-32）
    //
    if (static_cast<int32_t>(currentMillis - routineReadTimer) > 500) {
      routineReadTimer = currentMillis;
      an[0] = 0;
      applyAw0Snapshot(aw0.inputGPIO());
      keyChanged = true;
    }


    //
    // Interface Reading
    //
    int rawPots[3];
    for (int i = 0; i < 3; i++) {
      rawPots[i] = analogRead(potPin[i]);
    }

    bool applyPot[3] = {false, false, false};
    bool isStartup = false;
    taskENTER_CRITICAL(&g_deviceMux);
    for (int i = 0; i < 3; i++) {
      potValRealtime[i] = rawPots[i];
      if (!potReadValid) {
        potValSampled[i] = rawPots[i];
        potActivityRef[i] = rawPots[i];
      }
      const int difference = abs(rawPots[i] - potValSampled[i]);
      if (!realtime_value_valid[i] && difference > slider_movement_detect) {
        realtime_value_valid[i] = true;
        if (i == DECAY) {
          startupMidiDecayPending[0] = false;
          startupMidiDecayPending[1] = false;
        }
      }
      if (potReadValid) {
        const int activityDiff = abs(rawPots[i] - potActivityRef[i]);
        if (activityDiff > slider_movement_detect) {
          controlActivity.pot[i]++;
          potActivityRef[i] = rawPots[i];
          potMoving[i] = true;
        } else {
          potMoving[i] = false;
        }
      }
      applyPot[i] = realtime_value_valid[i];
    }
    potReadValid = true;
    isStartup = startup;
    taskEXIT_CRITICAL(&g_deviceMux);

    float Mix = rawPots[0] / 4095.;
    if (applyPot[MIX]) {
      set_mix_target(0, Mix);
      set_mix_target(1, Mix);
    }

    float Decay = (rawPots[1] / 4095.) * 9.9 + 0.1;
    Decay = fscale(0.1, 10., 0.1, 10., Decay, -3.25);
    if (applyPot[DECAY] && !isStartup) {
      set_fader_decay(0, Decay);
      set_fader_decay(1, Decay);
    }

    float Volume = rawPots[2] / 4095.;
    if (applyPot[VOL]) {
      set_volume_target(0, Volume);
      set_volume_target(1, Volume);
    }

    const uint16_t aw1Bits = aw1.inputGPIO();
    bool sourceSwitchPos = !((aw1Bits >> sourcePin) & 1u);

    currentMillis = millis();

    //
    // source change
    //
    if (sourceSwitchPos != source) {
      taskENTER_CRITICAL(&g_deviceMux);
      controlActivity.sourceSwitch++;
      taskEXIT_CRITICAL(&g_deviceMux);
      source = sourceSwitchPos;
      sourceChanged = true;
      if (acReady) ac.SetVolumeHeadphone(0);
      dsp.setParamValue("/Wingie/left/mode_changed", 1);
      dsp.setParamValue("/Wingie/right/mode_changed", 1);
      sourceChangedMillis = currentMillis;
    }

    if (sourceChanged) {
      if (static_cast<int32_t>(currentMillis - sourceChangedMillis) > 5) {
        sourceChanged = false;
        sourceChanged2 = true;
        if (acReady) acWriteReg(ADC_SRC, sources[source]);
        apply_line_input_mono();
        sourceChangedMillis = currentMillis;
      }
    }

    if (sourceChanged2) {
      if (static_cast<int32_t>(currentMillis - sourceChangedMillis) > 50) {
        sourceChanged2 = false;
        if (acReady) ac.SetVolumeHeadphone(volume);
        dsp.setParamValue("/Wingie/left/mode_changed", 0);
        dsp.setParamValue("/Wingie/right/mode_changed", 0);
      }
    }

    //
    // oct change
    //
    bool octPressed[2][2] = {{!((aw1Bits >> lOctPin[0]) & 1u), !((aw1Bits >> lOctPin[1]) & 1u)},
                             {!((aw1Bits >> rOctPin[0]) & 1u), !((aw1Bits >> rOctPin[1]) & 1u)}};
    for (int ch = 0; ch < 2; ch++) {
      for (int i = 0; i < 2; i++) {
        if (octButtonPrevValid && octPressed[ch][i] && !octButtonPrev[ch][i]) {
          taskENTER_CRITICAL(&g_deviceMux);
          controlActivity.octButton[ch][i]++;
          taskEXIT_CRITICAL(&g_deviceMux);
        }
        octButtonPrev[ch][i] = octPressed[ch][i];
      }
    }
    octButtonPrevValid = true;
    oct[0] = -octPressed[0][0] + octPressed[0][1];
    oct[1] = -octPressed[1][0] + octPressed[1][1];

    for (int ch = 0; ch < 2; ch++) {
      if (octPrev[ch] != oct[ch]) {
        octPrev[ch] = oct[ch];
        set_channel_note(ch, note[ch] + BASE_NOTE + oct[ch] * 12 + (ch ? 12 : 0));
        if (Mode[ch] == CAVE_MODE) {
          const int cave = oct[ch] + 1;
          const unsigned long duckAt = millis();
          dsp.setParamValue(ch ? "/Wingie/right/mode_changed" : "/Wingie/left/mode_changed", 1);
          taskENTER_CRITICAL(&g_deviceMux);
          duck_env_triggered[ch] = true;
          duck_env_init_timer[ch] = duckAt;
          taskEXIT_CRITICAL(&g_deviceMux);
          apply_cave_bank_to_dsp(ch, cave);
        }
      }
    }

    //
    // mode change
    //
    for (int ch = 0; ch < 2; ch++) {

      // 模式切换标志（keys）的读-清-用合并为原子事务，Mode 递增与 MIDI/网页写 Mode 串行化
      if (consume_mode_change_request(ch)) {
        apply_channel_mode_change(ch);
      }

      const unsigned long duckNow = millis();
      bool clearDuck = false;
      taskENTER_CRITICAL(&g_deviceMux);
      if (duck_env_triggered[ch] &&
          static_cast<int32_t>(duckNow - duck_env_init_timer[ch]) > 20) {
        duck_env_triggered[ch] = false;
        clearDuck = true;
      }
      taskEXIT_CRITICAL(&g_deviceMux);
      if (clearDuck) {
        dsp.setParamValue(ch ? "/Wingie/right/mode_changed" : "/Wingie/left/mode_changed", 0);
      }
    }


    //
    // Key Read：整 16-bit 端口快照读取（B-32）
    //
    if (an[0]) {
      an[0] = 0;
      keyChanged = true;
      applyAw0Snapshot(aw0.inputGPIO());
    }

    if (an[1] || aw1Bits != aw1PrevBits) {
      an[1] = 0;
      aw1PrevBits = aw1Bits;
      keyChanged = true;
      applyAw1Snapshot(aw1Bits);
    }

    // 用 state change 来触发动作，不在 ISR 中做动作，使连续的两次 false 只做一次动作，消弭 double trigger。

    //
    // Key Change Routine
    //
    if (keyChanged) {
      keyChanged = false;

      for (int ch = 0; ch < 2; ch++) {

        //
        // mode change
        //
        if (!modeButtonState[ch]) {
          if (!modeButtonPressed[ch]) {
            taskENTER_CRITICAL(&g_deviceMux);
            controlActivity.modeButton[ch]++;
            taskEXIT_CRITICAL(&g_deviceMux);
          }
          modeButtonPressed[ch] = true;
        } else if (modeButtonState[ch]) {
          if (modeButtonPressed[ch] && !threshChanged[ch] && !stuff_saved) modeChangingFromKeys[ch] = true;
          threshChanged[ch] = false;
          modeButtonPressed[ch] = false;
        }


        //
        // note change
        //
        for (int i = 0; i < 12; i++) {
          bool tmp = key[ch][i];
          bitWrite(allKeys[ch], i, !tmp);

          if (key[ch][i] != keyPrev[ch][i]) {
            if (!key[ch][i]) {
              taskENTER_CRITICAL(&g_deviceMux);
              controlActivity.key[ch][i]++;
              taskEXIT_CRITICAL(&g_deviceMux);

              if (modeButtonPressed[0]) {  // Change threshold
                threshChanged[0] = true;
                if (!ch) {
                  left_thresh = 0.0825 * i + 0.0825;
                  dsp.setParamValue("left_thresh", left_thresh);
                  dirty[kDirtyLeftThreshold] = true;
                }
                if (ch) {
                  right_thresh = 0.0825 * i + 0.0825;
                  dsp.setParamValue("right_thresh", right_thresh);
                  dirty[kDirtyRightThreshold] = true;
                }
              }

              else if (modeButtonPressed[1]) {  // Change gain
                threshChanged[1] = true;
                if (!ch) {
                  pre_clip_gain = 0.0825 * i + 0.0825;
                  dsp.setParamValue("pre_clip_gain", pre_clip_gain);
                  dirty[kDirtyPreClipGain] = true;
                }
                if (ch) {
                  post_clip_gain = 0.055 * i + 0.385;
                  dsp.setParamValue("post_clip_gain", post_clip_gain);
                  dirty[kDirtyPostClipGain] = true;
                }
              }

              else {
                //if (!ch) dsp.setParamValue("/Wingie/left/mode_changed", 1);
                //if (ch) dsp.setParamValue("/Wingie/right/mode_changed", 1);

                if (firstPress[ch]) {
                  firstPress[ch] = false;

                  if (Mode[ch] == STRING_MODE || Mode[ch] == BAR_MODE) {
                    note[ch] = i;
                    tapSequence[ch].reset(uint8_t(i));
                    set_channel_note(ch, note[ch] + BASE_NOTE + oct[ch] * 12 + (ch ? 12 : 0));
                  }
                } else {  // Not First Press
                  if (Mode[ch] == STRING_MODE || Mode[ch] == BAR_MODE) {
                    note[ch] = i;
                    tapSequence[ch].append(uint8_t(i));
                    set_channel_note(ch, note[ch] + BASE_NOTE + oct[ch] * 12 + (ch ? 12 : 0));
                  }
                }

                if (Mode[ch] == CAVE_MODE) {
                  int cave = oct[ch] + 1;
                  if (i < 4 || i > 6) {
                    int v;
                    if (i > 6) v = i - 3;
                    else v = i;
                    if (!(!key[ch][4] || !key[ch][5])) {
                      bool nextMute = false;
                      taskENTER_CRITICAL(&g_deviceMux);
                      cm_ms[ch][cave][v] = !cm_ms[ch][cave][v];
                      nextMute = cm_ms[ch][cave][v];
                      cave_config_revision[ch][cave]++;
                      cave_config_dirty[ch][cave] = true;
                      taskEXIT_CRITICAL(&g_deviceMux);
                      cm_mute_set(ch, v, nextMute);
                    }
                  }
                  if (i == 6) {  // in CAVE MODE: hold E or F and press F# for "mute all" and "unmute all"
                    int mute_unmute = -!key[ch][4] + !key[ch][5];
                    if (mute_unmute == -1 || mute_unmute == 1) {
                      const bool targetMute = (mute_unmute == -1);
                      taskENTER_CRITICAL(&g_deviceMux);
                      for (int v = 0; v < 9; v++) cm_ms[ch][cave][v] = targetMute;
                      cave_config_revision[ch][cave]++;
                      cave_config_dirty[ch][cave] = true;
                      taskEXIT_CRITICAL(&g_deviceMux);
                      for (int v = 0; v < 9; v++) cm_mute_set(ch, v, targetMute);
                    }
                  }
                }

                if (Mode[ch] == POLY_MODE) {
                  cycle_poly_voice_note(ch, i + BASE_NOTE + oct[ch] * 12 + (ch ? POLY_MODE_NOTE_ADD_R : POLY_MODE_NOTE_ADD_L));
                }

                if (Mode[ch] == RATIO_MODE) {
                  cycle_ratio_voice_note(ch, i + BASE_NOTE + oct[ch] * 12 + (ch ? 12 : 0));
                }

              }  // !modeButtonPressed[ch]
            }    // Key Press Action End

            else {  // Key Release Action Start
              if (!allKeys[ch]) firstPress[ch] = true;
              //if (!ch) dsp.setParamValue("/Wingie/left/mode_changed", 0);
              //if (ch) dsp.setParamValue("/Wingie/right/mode_changed", 0);
            }  // Key Release Action End
          }
          keyPrev[ch][i] = key[ch][i];
        }
      }
    }

    //
    // cave mode adjusting
    //
    for (int ch = 0; ch < 2; ch++) {
      int cave = oct[ch] + 1;

      if (Mode[ch] == CAVE_MODE) {
        const int dir = -!key[ch][4] + !key[ch][5];
        if (dir != 0) {
          for (int v = 0; v < 9; v++) {
            const int k = (v > 3) ? (v + 3) : v;
            if (!key[ch][k]) {
              const float prevFreq = cm_freq[ch][cave][v];
              const float delta = dir * fscale(50, 16000, 1, 20, prevFreq, -0.85);  // 指数增长下降
              float nextFreq = prevFreq;
              wingie_config::canonicalizeCaveFrequency(prevFreq + delta, nextFreq);
              if (fabsf(nextFreq - prevFreq) > 0.0001f) {
                taskENTER_CRITICAL(&g_deviceMux);
                cm_freq[ch][cave][v] = nextFreq;
                cave_config_revision[ch][cave]++;
                cave_config_dirty[ch][cave] = true;
                taskEXIT_CRITICAL(&g_deviceMux);
                cm_freq_set(ch, v, nextFreq);
              }
            }
          }
        }
      }
    }


    //
    // Tap Sequencer
    //
    trig[0] = dsp.getParamValue("/Wingie/left_trig");
    trig[1] = dsp.getParamValue("/Wingie/right_trig");

    for (int ch = 0; ch < 2; ch++) {
      if (Mode[ch] != STRING_MODE && Mode[ch] != BAR_MODE) continue;  // Tap Sequencer 仅 STRING/BAR 回放
      if (tapSequence[ch].hasCycle()) {
        if (trig[ch] && !trigged[ch]) {
          trigged[ch] = true;
          uint8_t nextNote;
          if (tapSequence[ch].advance(nextNote)) {
            note[ch] = nextNote;
            set_channel_note(ch, note[ch] + BASE_NOTE + oct[ch] * 12 + (ch ? 12 : 0));
            if (!ch) dsp.setParamValue("/Wingie/left/mode_changed", 1);
            if (ch) dsp.setParamValue("/Wingie/right/mode_changed", 1);
          }
        }
      }
      if (!trig[ch] && trigged[ch]) {
        trigged[ch] = false;
        if (!ch) dsp.setParamValue("/Wingie/left/mode_changed", 0);
        if (ch) dsp.setParamValue("/Wingie/right/mode_changed", 0);
      }
    }

    //
    // save routine
    //
    currentMillis = millis();

    if (modeButtonPressed[0] && modeButtonPressed[1] && !save_routine_flag && !stuff_saved) {
      save_routine_flag = true;
      save_routine_timer = currentMillis;
      taskENTER_CRITICAL(&g_deviceMux);
      led_flash_timer = currentMillis;
      taskEXIT_CRITICAL(&g_deviceMux);
      led_flash_color = 0;
    }

    if (!modeButtonPressed[0] || !modeButtonPressed[1]) {
      if (save_routine_flag) {
        save_routine_flag = false;
        for (int ch = 0; ch < 2; ch++) {
          taskENTER_CRITICAL(&g_deviceMux);
          ratio_led_phase[ch] = 0;
          ratio_led_timer[ch] = currentMillis;
          taskEXIT_CRITICAL(&g_deviceMux);
          set_mode_led(ch);
        }
      }
    }

    if (!modeButtonPressed[0] && !modeButtonPressed[1]) {
      stuff_saved = false;
    }

    if (save_routine_flag) {
      unsigned long flashTimer = 0;
      taskENTER_CRITICAL(&g_deviceMux);
      flashTimer = led_flash_timer;
      taskEXIT_CRITICAL(&g_deviceMux);
      if (static_cast<int32_t>(currentMillis - flashTimer) > LED_FLASH_INTERVAL) {
        taskENTER_CRITICAL(&g_deviceMux);
        led_flash_timer = currentMillis;
        taskEXIT_CRITICAL(&g_deviceMux);
        for (int ch = 0; ch < 2; ch++) {
          for (int i = 0; i < 2; i++) digitalWrite(ledPin[ch][i], !bitRead(led_flash_color, i));
        }
        if (led_flash_color < 3) led_flash_color += 1;
        else led_flash_color = 0;
      }
      if (static_cast<int32_t>(currentMillis - save_routine_timer) > SAVE_DELAY) {
        start_save_led_blink(ledColor[POLY_MODE]);
        save_routine_flag = false;
        stuff_saved = true;
        request_preferences_save();
      }
    }

    bool blinkStepDue = false;
    byte blinkStepCount = 0;
    byte blinkColor = ledColor[POLY_MODE];
    bool blinkActive = false;
    taskENTER_CRITICAL(&g_deviceMux);
    if (led_blink) {
      blinkActive = true;
      if (static_cast<int32_t>(currentMillis - led_flash_timer) > 125) {
        led_flash_timer = currentMillis;
        blinkStepDue = true;
        blinkStepCount = led_blink;
        blinkColor = led_blink_color;
        led_blink -= 1;
        blinkActive = (led_blink != 0);
      }
    }
    taskEXIT_CRITICAL(&g_deviceMux);

    if (blinkStepDue) {
      if (blinkStepCount > 1) {
        // 按 led_blink & 1 奇偶交替闪烁：成功白↔红（复现原行为），失败红↔黄（全模式清晰可见）（B-10）
        const byte altColor = (blinkColor == ledColor[BAR_MODE]) ? ledColor[STRING_MODE] : ledColor[BAR_MODE];
        const byte stepColor = (blinkStepCount & 1) ? blinkColor : altColor;
        for (int ch = 0; ch < 2; ch++) {
          for (int i = 0; i < 2; i++) digitalWrite(ledPin[ch][i], !bitRead(stepColor, i));
        }
      }
      if (!blinkActive) {
        for (int ch = 0; ch < 2; ch++) {
          taskENTER_CRITICAL(&g_deviceMux);
          ratio_led_phase[ch] = 0;
          ratio_led_timer[ch] = currentMillis;
          taskEXIT_CRITICAL(&g_deviceMux);
          set_mode_led(ch);
        }
      }
    }

    if (!save_routine_flag && !blinkActive) {
      for (int ch = 0; ch < 2; ch++) {
        bool advanceRatioLed = false;
        taskENTER_CRITICAL(&g_deviceMux);
        if (Mode[ch] == RATIO_MODE &&
            static_cast<int32_t>(currentMillis - ratio_led_timer[ch]) >= RATIO_LED_INTERVAL) {
          ratio_led_timer[ch] = currentMillis;
          ratio_led_phase[ch] = (ratio_led_phase[ch] + 1) & 3;
          advanceRatioLed = true;
        }
        taskEXIT_CRITICAL(&g_deviceMux);
        if (advanceRatioLed) {
          set_mode_led(ch);
        }
      }
    }
  }
}
