#ifndef WINGIE2_MPE_STATE_H
#define WINGIE2_MPE_STATE_H

#include <math.h>
#include <stdint.h>
#include <string.h>

namespace wingie_mpe {

static const uint8_t kChannelCount = 16;
static const uint8_t kSideCount = 2;
static const uint8_t kVoiceCount = 3;
static const uint8_t kLowerZone = 0;
static const uint8_t kUpperZone = 1;
static const int8_t kNoZone = -1;
static const uint8_t kFullZoneMemberCount = 15;
static const int16_t kPitchBendMinimum = -8192;
static const int16_t kPitchBendMaximum = 8191;

struct PitchBendRange {
  uint8_t semitones;
  uint8_t cents;
};

struct ChannelState {
  uint8_t rpnMsb;
  uint8_t rpnLsb;
  int16_t pitchBend;
  PitchBendRange conventionalRange;
  uint8_t pressure; // 0xD0 channel pressure，行程第一段 decay 增量源
  uint8_t timbre;   // 成员通道 CC74，Osmose 满压后的第二段行程 decay 增量源
};

struct ZoneState {
  uint8_t managerChannel;
  uint16_t memberMask;
  PitchBendRange managerRange;
  PitchBendRange memberRange;
};

struct VoiceState {
  bool active;
  uint8_t channel;
  uint8_t note;
  uint32_t allocatedAt;
  float memberBendSemitones;
};

inline uint16_t channelBit(uint8_t channel) {
  if (channel < 1 || channel > kChannelCount) return 0;
  return static_cast<uint16_t>(1u << (channel - 1));
}

inline float rangeSemitones(const PitchBendRange &range) {
  return range.semitones + range.cents / 100.0f;
}

inline float normalizedPitchBend(int16_t pitchBend) {
  if (pitchBend >= 0) return pitchBend / static_cast<float>(kPitchBendMaximum);
  return pitchBend / static_cast<float>(-kPitchBendMinimum);
}

inline float pitchBendSemitones(int16_t pitchBend, const PitchBendRange &range) {
  return normalizedPitchBend(pitchBend) * rangeSemitones(range);
}

inline float pitchRatio(float semitones) {
  return powf(2.0f, semitones / 12.0f);
}

inline float totalPitchBend(bool mpeOwned, float conventional, float manager, float member) {
  return mpeOwned ? manager + member : conventional;
}

struct State {
  ZoneState zones[2];
  ChannelState channels[kChannelCount];
  VoiceState voices[kSideCount][kVoiceCount];
  uint32_t allocationCounter;

  void reset() {
    memset(this, 0, sizeof(*this));
    zones[kLowerZone].managerChannel = 1;
    zones[kUpperZone].managerChannel = 16;
    for (uint8_t zone = 0; zone < 2; zone++) {
      zones[zone].managerRange.semitones = 2;
      zones[zone].memberRange.semitones = 48;
    }
    for (uint8_t index = 0; index < kChannelCount; index++) {
      channels[index].rpnMsb = 127;
      channels[index].rpnLsb = 127;
      channels[index].conventionalRange.semitones = 2;
    }
  }

  bool zoneIsActive(uint8_t zone) const {
    return zone < 2 && zones[zone].memberMask != 0;
  }

  uint16_t claimedChannels() const {
    uint16_t claimed = 0;
    for (uint8_t zone = 0; zone < 2; zone++) {
      if (!zoneIsActive(zone)) continue;
      claimed |= zones[zone].memberMask;
      claimed |= channelBit(zones[zone].managerChannel);
    }
    return claimed;
  }

  int8_t zoneForChannel(uint8_t channel) const {
    const uint16_t bit = channelBit(channel);
    if (!bit) return kNoZone;
    for (uint8_t zone = 0; zone < 2; zone++) {
      if (!zoneIsActive(zone)) continue;
      if (channel == zones[zone].managerChannel || (zones[zone].memberMask & bit)) return zone;
    }
    return kNoZone;
  }

  bool channelIsManager(uint8_t channel) const {
    const int8_t zone = zoneForChannel(channel);
    return zone != kNoZone && zones[zone].managerChannel == channel;
  }

  uint16_t requestedMemberMask(uint8_t zone, uint8_t memberCount) const {
    if (zone > kUpperZone || memberCount == 0) return 0;
    if (memberCount > 15) memberCount = 15;
    uint16_t mask = 0;
    if (zone == kLowerZone) {
      for (uint8_t offset = 0; offset < memberCount; offset++) mask |= channelBit(2 + offset);
    } else {
      for (uint8_t offset = 0; offset < memberCount; offset++) mask |= channelBit(15 - offset);
    }
    return mask;
  }

  uint16_t configureZone(uint8_t zone, uint8_t memberCount) {
    if (zone > kUpperZone) return 0;
    int8_t beforeZone[kChannelCount];
    bool beforeManager[kChannelCount];
    for (uint8_t channel = 1; channel <= kChannelCount; channel++) {
      beforeZone[channel - 1] = zoneForChannel(channel);
      beforeManager[channel - 1] = channelIsManager(channel);
    }
    const uint8_t otherZone = zone == kLowerZone ? kUpperZone : kLowerZone;
    const uint16_t requested = requestedMemberMask(zone, memberCount);
    zones[zone].memberMask = 0;
    if (requested) {
      if (requested & channelBit(zones[otherZone].managerChannel)) zones[otherZone].memberMask = 0;
      zones[otherZone].memberMask &= ~requested;
      zones[otherZone].memberMask &= ~channelBit(zones[zone].managerChannel);
      zones[zone].memberMask = requested;
      zones[zone].managerRange = {2, 0};
      zones[zone].memberRange = {48, 0};
    }
    uint16_t changed = 0;
    for (uint8_t channel = 1; channel <= kChannelCount; channel++) {
      if (beforeZone[channel - 1] != zoneForChannel(channel) ||
          beforeManager[channel - 1] != channelIsManager(channel)) changed |= channelBit(channel);
    }
    return changed;
  }

  void selectRpn(uint8_t channel, uint8_t controller, uint8_t value) {
    if (channel < 1 || channel > kChannelCount) return;
    ChannelState &state = channels[channel - 1];
    if (controller == 101) state.rpnMsb = value;
    if (controller == 100) state.rpnLsb = value;
  }

  void clearSelectedRpn(uint8_t channel) {
    if (channel < 1 || channel > kChannelCount) return;
    channels[channel - 1].rpnMsb = 127;
    channels[channel - 1].rpnLsb = 127;
  }

  void resetChannelControllers(uint8_t channel) {
    if (channel < 1 || channel > kChannelCount) return;
    ChannelState &state = channels[channel - 1];
    state.pitchBend = 0;
    state.pressure = 0;
    state.timbre = 0;
    state.rpnMsb = 127;
    state.rpnLsb = 127;
  }

  bool selectedRpnIs(uint8_t channel, uint8_t msb, uint8_t lsb) const {
    if (channel < 1 || channel > kChannelCount) return false;
    const ChannelState &state = channels[channel - 1];
    return state.rpnMsb == msb && state.rpnLsb == lsb;
  }

  void setPitchBendRange(uint8_t channel, uint8_t semitones, uint8_t cents) {
    if (channel < 1 || channel > kChannelCount) return;
    if (semitones > 96) semitones = 96;
    if (cents > 99) cents = 99;
    const PitchBendRange range = {semitones, cents};
    const int8_t zone = zoneForChannel(channel);
    if (zone == kNoZone) {
      channels[channel - 1].conventionalRange = range;
    } else if (zones[zone].managerChannel == channel) {
      zones[zone].managerRange = range;
    } else {
      zones[zone].memberRange = range;
    }
  }

  PitchBendRange pitchBendRange(uint8_t channel) const {
    const PitchBendRange fallback = {2, 0};
    if (channel < 1 || channel > kChannelCount) return fallback;
    const int8_t zone = zoneForChannel(channel);
    if (zone == kNoZone) return channels[channel - 1].conventionalRange;
    if (zones[zone].managerChannel == channel) return zones[zone].managerRange;
    return zones[zone].memberRange;
  }

  void setPitchBend(uint8_t channel, int pitchBend) {
    if (channel < 1 || channel > kChannelCount) return;
    if (pitchBend < kPitchBendMinimum) pitchBend = kPitchBendMinimum;
    if (pitchBend > kPitchBendMaximum) pitchBend = kPitchBendMaximum;
    channels[channel - 1].pitchBend = static_cast<int16_t>(pitchBend);
  }

  void setPressure(uint8_t channel, uint8_t value) {
    if (channel < 1 || channel > kChannelCount) return;
    channels[channel - 1].pressure = value;
  }

  uint8_t pressure(uint8_t channel) const {
    if (channel < 1 || channel > kChannelCount) return 0;
    return channels[channel - 1].pressure;
  }

  void setTimbre(uint8_t channel, uint8_t value) {
    if (channel < 1 || channel > kChannelCount) return;
    channels[channel - 1].timbre = value;
  }

  uint8_t timbre(uint8_t channel) const {
    if (channel < 1 || channel > kChannelCount) return 0;
    return channels[channel - 1].timbre;
  }

  float channelPitchBendSemitones(uint8_t channel) const {
    if (channel < 1 || channel > kChannelCount) return 0.0f;
    return pitchBendSemitones(channels[channel - 1].pitchBend, pitchBendRange(channel));
  }

  float managerPitchBendSemitones(uint8_t zone) const {
    if (!zoneIsActive(zone)) return 0.0f;
    return channelPitchBendSemitones(zones[zone].managerChannel);
  }

  float memberPitchBendSemitones(uint8_t channel) const {
    const int8_t zone = zoneForChannel(channel);
    if (zone == kNoZone || zones[zone].managerChannel == channel) return 0.0f;
    return channelPitchBendSemitones(channel);
  }

  int allocateVoice(uint8_t side, uint8_t channel, uint8_t note) {
    if (side >= kSideCount) return -1;
    int selected = -1;
    uint32_t oldestAllocation = UINT32_MAX;
    for (uint8_t voice = 0; voice < kVoiceCount; voice++) {
      const VoiceState &candidate = voices[side][voice];
      if (!candidate.active) {
        selected = voice;
        break;
      }
      if (candidate.allocatedAt < oldestAllocation) {
        oldestAllocation = candidate.allocatedAt;
        selected = voice;
      }
    }
    VoiceState &voice = voices[side][selected];
    voice.active = true;
    voice.channel = channel;
    voice.note = note;
    voice.allocatedAt = ++allocationCounter;
    voice.memberBendSemitones = memberPitchBendSemitones(channel);
    return selected;
  }

  int releaseVoice(uint8_t side, uint8_t channel, uint8_t note) {
    if (side >= kSideCount) return -1;
    int selected = -1;
    uint32_t oldestAllocation = UINT32_MAX;
    for (uint8_t voice = 0; voice < kVoiceCount; voice++) {
      const VoiceState &candidate = voices[side][voice];
      if (!candidate.active || candidate.channel != channel || candidate.note != note) continue;
      if (candidate.allocatedAt < oldestAllocation) {
        oldestAllocation = candidate.allocatedAt;
        selected = voice;
      }
    }
    if (selected >= 0) voices[side][selected].active = false;
    return selected;
  }

  // 同一 member channel 复用触发新 Note On 前，清除双侧所有非活跃槽上该通道的残留归属（B-16）。
  // 返回 6-bit 掩码（bit = side * kVoiceCount + voice）指示被清理的槽位。
  uint8_t clearInactiveChannelOwnership(uint8_t channel) {
    if (channel == 0) return 0;
    uint8_t clearedMask = 0;
    for (uint8_t side = 0; side < kSideCount; side++) {
      for (uint8_t voice = 0; voice < kVoiceCount; voice++) {
        VoiceState &state = voices[side][voice];
        if (!state.active && state.channel == channel) {
          state.channel = 0;
          state.memberBendSemitones = 0.0f;
          clearedMask |= static_cast<uint8_t>(1u << (side * kVoiceCount + voice));
        }
      }
    }
    return clearedMask;
  }

  // CC 123 (All Notes Off)：释放指定通道在双侧的所有活跃声部，保留 channel 供松键表情回落。
  void releaseChannelVoices(uint8_t channel) {
    if (channel == 0) return;
    for (uint8_t side = 0; side < kSideCount; side++) {
      for (uint8_t voice = 0; voice < kVoiceCount; voice++) {
        VoiceState &state = voices[side][voice];
        if (state.active && state.channel == channel) {
          state.active = false;
        }
      }
    }
  }

  // CC 123 on Manager：释放指定 Zone 内所有活跃声部。
  void releaseAllZoneVoices(uint8_t zone) {
    if (!zoneIsActive(zone)) return;
    for (uint8_t side = 0; side < kSideCount; side++) {
      for (uint8_t voice = 0; voice < kVoiceCount; voice++) {
        VoiceState &state = voices[side][voice];
        if (state.active && zoneForChannel(state.channel) == static_cast<int8_t>(zone)) {
          state.active = false;
        }
      }
    }
  }

  // CC 121 (Reset All Controllers) on Member：清零指定通道双侧全部声部（含已释放声部）的成员弯音，
  // 保留 active 与归属通道，避免破坏活跃声部或已释放声部的 Manager 弯音与表情源（B-42）。
  void clearChannelMemberBend(uint8_t channel) {
    if (channel < 1 || channel > kChannelCount) return;
    for (uint8_t side = 0; side < kSideCount; side++) {
      for (uint8_t voice = 0; voice < kVoiceCount; voice++) {
        VoiceState &state = voices[side][voice];
        if (state.channel == channel) {
          state.memberBendSemitones = 0.0f;
        }
      }
    }
  }

  // CC 121 (Reset All Controllers) on Manager：清零指定 Zone 内双侧全部声部（含已释放声部）的成员弯音，
  // 保留 active 与归属通道（B-42）。
  void clearZoneMemberBend(uint8_t zone) {
    if (!zoneIsActive(zone)) return;
    for (uint8_t side = 0; side < kSideCount; side++) {
      for (uint8_t voice = 0; voice < kVoiceCount; voice++) {
        VoiceState &state = voices[side][voice];
        if (zoneForChannel(state.channel) == static_cast<int8_t>(zone)) {
          state.memberBendSemitones = 0.0f;
        }
      }
    }
  }

  void clearVoiceOwnership(uint8_t side) {
    if (side >= kSideCount) return;
    for (uint8_t voice = 0; voice < kVoiceCount; voice++) {
      voices[side][voice].active = false;
      voices[side][voice].channel = 0;
      voices[side][voice].memberBendSemitones = 0.0f;
    }
  }
};

}

#endif
