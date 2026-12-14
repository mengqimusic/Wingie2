#include <assert.h>
#include <math.h>

#include "../../Wingie2/mpe_state.h"

using namespace wingie_mpe;

void testFullZoneClaimsAllChannels() {
  State state;
  state.reset();
  assert(state.claimedChannels() == 0);
  state.configureZone(kLowerZone, kFullZoneMemberCount);
  assert(state.claimedChannels() == 0xFFFF);
  for (uint8_t channel = 1; channel <= 16; channel++) {
    assert(state.zoneForChannel(channel) == kLowerZone);
  }
  assert(state.channelIsManager(1));
  assert(!state.channelIsManager(2));
  assert(!state.channelIsManager(16));
  assert(state.pitchBendRange(1).semitones == 2);
  assert(state.pitchBendRange(2).semitones == 48);
  assert(state.pitchBendRange(16).semitones == 48);
}

void testEmptyZoneClaimsNothing() {
  State state;
  state.reset();
  state.configureZone(kLowerZone, kFullZoneMemberCount);
  assert(state.claimedChannels() == 0xFFFF);
  state.configureZone(kLowerZone, 0);
  assert(state.claimedChannels() == 0);
  assert(state.zoneForChannel(1) == kNoZone);
  assert(state.zoneForChannel(8) == kNoZone);
  assert(state.zoneForChannel(16) == kNoZone);
}

void testRecentZoneConfigurationWins() {
  State state;
  state.reset();
  assert(state.configureZone(kLowerZone, 7) == 0x00FF);
  const uint16_t changed = state.configureZone(kUpperZone, 11);
  assert(changed & channelBit(5));
  assert(changed & channelBit(16));
  assert(!(changed & channelBit(2)));
  assert(state.zoneForChannel(2) == kLowerZone);
  assert(state.zoneForChannel(4) == kLowerZone);
  assert(state.zoneForChannel(5) == kUpperZone);
  assert(state.zoneForChannel(15) == kUpperZone);
  state.configureZone(kLowerZone, 15);
  assert(!state.zoneIsActive(kUpperZone));
  assert(state.zoneForChannel(16) == kLowerZone);
}

void testPitchBendRangesAndEndpoints() {
  State state;
  state.reset();
  state.configureZone(kLowerZone, 6);
  state.setPitchBend(2, kPitchBendMaximum);
  assert(fabsf(state.channelPitchBendSemitones(2) - 48.0f) < 0.0001f);
  state.setPitchBend(2, kPitchBendMinimum);
  assert(fabsf(state.channelPitchBendSemitones(2) + 48.0f) < 0.0001f);
  state.setPitchBendRange(3, 12, 50);
  assert(fabsf(rangeSemitones(state.pitchBendRange(2)) - 12.5f) < 0.0001f);
  state.setPitchBendRange(1, 7, 0);
  assert(fabsf(rangeSemitones(state.pitchBendRange(1)) - 7.0f) < 0.0001f);
  assert(fabsf(pitchRatio(12.0f) - 2.0f) < 0.0001f);
}

void testVoiceOwnershipAndStealing() {
  State state;
  state.reset();
  state.configureZone(kLowerZone, 6);
  state.setPitchBend(2, 4096);
  assert(state.allocateVoice(0, 2, 60) == 0);
  assert(fabsf(state.voices[0][0].memberBendSemitones - 24.0f) < 0.01f);
  assert(state.allocateVoice(1, 3, 62) == 0);
  assert(fabsf(state.voices[1][0].memberBendSemitones - 0.0f) < 0.0001f);
  assert(state.allocateVoice(0, 3, 64) == 1);
  assert(state.allocateVoice(0, 4, 65) == 2);
  assert(state.allocateVoice(0, 2, 67) == 0);
  assert(state.releaseVoice(0, 2, 60) == -1);
  assert(state.releaseVoice(0, 2, 67) == 0);
  assert(!state.voices[0][0].active);
  const float releasedBend = state.voices[0][0].memberBendSemitones;
  state.setPitchBend(2, 0);
  assert(state.voices[0][0].memberBendSemitones == releasedBend);
  state.setPitchBend(1, kPitchBendMaximum);
  assert(fabsf(state.managerPitchBendSemitones(kLowerZone) - 2.0f) < 0.0001f);
}

void testConventionalAndMpePitchRemainIsolated() {
  assert(fabsf(totalPitchBend(false, 2.0f, -1.0f, 6.0f) - 2.0f) < 0.0001f);
  assert(fabsf(totalPitchBend(true, 2.0f, -1.0f, 6.0f) - 5.0f) < 0.0001f);
}

void testChannelExpressionState() {
  State state;
  state.reset();
  assert(state.pressure(2) == 0);
  state.setPressure(2, 127);
  assert(state.pressure(2) == 127);
  assert(state.pressure(1) == 0);
  state.setPressure(0, 99);
  assert(state.pressure(0) == 0);
  state.setPressure(16, 0);
  assert(state.pressure(16) == 0);
  state.reset();
  assert(state.pressure(2) == 0);
}

void testTimbreState() {
  State state;
  state.reset();
  assert(state.timbre(2) == 0);
  state.setTimbre(2, 127);
  assert(state.timbre(2) == 127);
  assert(state.timbre(1) == 0);
  state.setTimbre(0, 99);
  assert(state.timbre(0) == 0);
  state.setTimbre(17, 42);
  assert(state.timbre(17) == 0);
  // 与 pressure 独立存取：互不清零。
  state.setPressure(2, 40);
  assert(state.pressure(2) == 40 && state.timbre(2) == 127);
  state.reset();
  assert(state.timbre(2) == 0);
  assert(state.pressure(2) == 0);
}

void testClearInactiveChannelOwnershipOnReuse() {
  // B-16: same-side & cross-side ghost channel ownership cleared when member channel is reused
  State state;
  state.reset();
  state.configureZone(kLowerZone, kFullZoneMemberCount);

  assert(state.allocateVoice(0, 2, 60) == 0);
  assert(state.allocateVoice(1, 3, 62) == 0);
  assert(state.allocateVoice(0, 4, 64) == 1);
  assert(state.allocateVoice(1, 5, 65) == 1);

  // Release Ch2 (L.v0) and Ch4 (L.v1); both retain .channel for release-tail expression
  assert(state.releaseVoice(0, 2, 60) == 0);
  assert(state.releaseVoice(0, 4, 64) == 1);
  assert(!state.voices[0][0].active && state.voices[0][0].channel == 2);
  assert(!state.voices[0][1].active && state.voices[0][1].channel == 4);

  // Before reusing Ch4 on side 0 (which will take inactive L.v0), clear ghost Ch4 on L.v1
  const uint8_t mask = state.clearInactiveChannelOwnership(4);
  assert(mask == static_cast<uint8_t>(1u << (0 * kVoiceCount + 1)));
  assert(state.voices[0][1].channel == 0);
  assert(state.voices[0][0].channel == 2); // unrelated channel untouched
  assert(state.voices[1][0].active && state.voices[1][0].channel == 3);

  // Cross-side reuse of Ch2 on side 1 clears released Ch2 on side 0 without touching active slots
  const uint8_t crossMask = state.clearInactiveChannelOwnership(2);
  assert(crossMask == static_cast<uint8_t>(1u << (0 * kVoiceCount + 0)));
  assert(state.voices[0][0].channel == 0);

  // Active voices on reused channel are NOT cleared by clearInactiveChannelOwnership
  assert(state.allocateVoice(1, 2, 72) == 2);
  assert(state.clearInactiveChannelOwnership(2) == 0);
  assert(state.voices[1][2].active && state.voices[1][2].channel == 2);
}

void testNrpnClearsSelectedRpn() {
  // B-19: selecting NRPN (CC 98/99) must reset selected RPN to Null (127/127)
  State state;
  state.reset();
  state.configureZone(kLowerZone, kFullZoneMemberCount);
  state.selectRpn(1, 101, 0);
  state.selectRpn(1, 100, 0);
  assert(state.selectedRpnIs(1, 0, 0));

  state.clearSelectedRpn(1);
  assert(!state.selectedRpnIs(1, 0, 0));
  assert(!state.selectedRpnIs(1, 0, 6));
  assert(state.selectedRpnIs(1, 127, 127));
}

void testChannelModeAllNotesOffAndResetControllers() {
  // B-18 & B-42: CC 123 releases active voices; CC 121 resets bend/pressure/timbre/RPN while keeping PB range
  State state;
  state.reset();
  state.configureZone(kLowerZone, kFullZoneMemberCount);
  state.setPitchBendRange(2, 24, 0);
  state.setPitchBendRange(1, 12, 0);
  state.setPitchBend(1, 4096);
  state.setPitchBend(2, 4096);
  state.setPressure(2, 127);
  state.setTimbre(2, 100);
  state.selectRpn(2, 101, 0);
  state.selectRpn(2, 100, 0);

  assert(state.allocateVoice(0, 2, 60) == 0);
  assert(state.allocateVoice(1, 3, 64) == 0);
  assert(state.voices[0][0].active && state.voices[1][0].active);

  // Member CC 123 releases only channel 2
  state.releaseChannelVoices(2);
  assert(!state.voices[0][0].active && state.voices[0][0].channel == 2);
  assert(state.voices[1][0].active && state.voices[1][0].channel == 3);

  // Manager CC 123 releases all remaining active zone voices
  state.releaseAllZoneVoices(kLowerZone);
  assert(!state.voices[1][0].active && state.voices[1][0].channel == 3);

  // CC 121 resets pitch bend, pressure, timbre, selected RPN, preserving pitch bend range
  state.resetChannelControllers(2);
  assert(state.channels[1].pitchBend == 0);
  assert(state.pressure(2) == 0);
  assert(state.timbre(2) == 0);
  assert(state.selectedRpnIs(2, 127, 127));
  assert(state.pitchBendRange(2).semitones == 24);
  assert(state.pitchBendRange(1).semitones == 12);
}

void testNoteOffAndCc123RetainBendUntilCc121() {
  // B-42: normal Note Off and standalone CC 123 retain memberBendSemitones on released voices;
  // Member/Manager CC 121 clears memberBendSemitones across both active and released voices.
  State state;
  state.reset();
  state.configureZone(kLowerZone, kFullZoneMemberCount);
  state.setPitchBendRange(2, 12, 0);
  state.setPitchBendRange(1, 2, 0);

  // 1) Note Off -> Member CC 121: released voice keeps bend across Note Off, clears on Member CC 121
  state.setPitchBend(2, 4096); // ~+6 st
  state.setPressure(2, 120);
  state.setTimbre(2, 90);
  state.setPitchBend(3, 4096); // ~+6 st
  state.setPressure(3, 100);
  state.setTimbre(3, 80);
  assert(state.allocateVoice(0, 2, 69) == 0);
  assert(state.allocateVoice(1, 3, 72) == 0);
  const float ch2Bend = state.voices[0][0].memberBendSemitones;
  const float ch3Bend = state.voices[1][0].memberBendSemitones;
  assert(fabsf(ch2Bend - 6.0f) < 0.01f);
  assert(fabsf(ch3Bend - 6.0f) < 0.01f);

  assert(state.releaseVoice(0, 2, 69) == 0);
  assert(!state.voices[0][0].active && state.voices[0][0].channel == 2);
  assert(state.voices[0][0].memberBendSemitones == ch2Bend);

  // Member CC 121 on channel 2 clears released channel 2 voice bend without disturbing channel 3
  state.resetChannelControllers(2);
  state.clearChannelMemberBend(2);
  assert(!state.voices[0][0].active && state.voices[0][0].channel == 2);
  assert(state.voices[0][0].memberBendSemitones == 0.0f);
  assert(state.channels[1].pitchBend == 0);
  assert(state.pressure(2) == 0 && state.timbre(2) == 0);
  assert(state.pitchBendRange(2).semitones == 12);
  assert(state.voices[1][0].active && state.voices[1][0].channel == 3);
  assert(state.voices[1][0].memberBendSemitones == ch3Bend);
  assert(state.pressure(3) == 100 && state.timbre(3) == 80);

  // 2) Member CC 123 -> Member CC 121
  state.setPitchBend(4, -4096); // -6 st
  assert(state.allocateVoice(0, 4, 60) == 0);
  const float ch4Bend = state.voices[0][0].memberBendSemitones;
  assert(fabsf(ch4Bend + 6.0f) < 0.01f);

  state.releaseChannelVoices(4);
  assert(!state.voices[0][0].active && state.voices[0][0].channel == 4);
  assert(state.voices[0][0].memberBendSemitones == ch4Bend);

  state.resetChannelControllers(4);
  state.clearChannelMemberBend(4);
  assert(!state.voices[0][0].active && state.voices[0][0].channel == 4);
  assert(state.voices[0][0].memberBendSemitones == 0.0f);
  // Active channel 3 voice still untouched
  assert(state.voices[1][0].active && state.voices[1][0].memberBendSemitones == ch3Bend);

  // 3) Manager CC 123 -> Manager CC 121 (DAW Panic): standalone CC 123 preserves bend,
  //    subsequent Manager CC 121 clears all zone voices (both sides, active & released)
  state.setPitchBend(1, kPitchBendMaximum); // +2 st manager
  state.setPitchBend(5, 4096);              // ~+6 st
  assert(state.allocateVoice(0, 5, 64) == 0);
  const float ch5Bend = state.voices[0][0].memberBendSemitones;
  assert(fabsf(ch5Bend - 6.0f) < 0.01f);

  state.releaseAllZoneVoices(kLowerZone);
  assert(!state.voices[0][0].active && state.voices[0][0].channel == 5);
  assert(state.voices[0][0].memberBendSemitones == ch5Bend);
  assert(!state.voices[1][0].active && state.voices[1][0].channel == 3);
  assert(state.voices[1][0].memberBendSemitones == ch3Bend);

  for (uint8_t c = 1; c <= kChannelCount; c++) {
    if (state.zoneForChannel(c) == kLowerZone) state.resetChannelControllers(c);
  }
  state.clearZoneMemberBend(kLowerZone);
  assert(state.managerPitchBendSemitones(kLowerZone) == 0.0f);
  assert(state.pressure(3) == 0 && state.timbre(3) == 0);
  assert(!state.voices[0][0].active && state.voices[0][0].channel == 5);
  assert(state.voices[0][0].memberBendSemitones == 0.0f);
  assert(!state.voices[1][0].active && state.voices[1][0].channel == 3);
  assert(state.voices[1][0].memberBendSemitones == 0.0f);

  // 4) Note Off + held voice mix on Manager CC 121: clears both bends while preserving each active flag
  state.setPitchBend(6, 4096);
  state.setPitchBend(7, -4096);
  assert(state.allocateVoice(0, 6, 67) == 0);
  assert(state.allocateVoice(1, 7, 71) == 0);
  assert(state.releaseVoice(0, 6, 67) == 0);
  assert(!state.voices[0][0].active && fabsf(state.voices[0][0].memberBendSemitones - 6.0f) < 0.01f);
  assert(state.voices[1][0].active && fabsf(state.voices[1][0].memberBendSemitones + 6.0f) < 0.01f);
  for (uint8_t c = 1; c <= kChannelCount; c++) {
    if (state.zoneForChannel(c) == kLowerZone) state.resetChannelControllers(c);
  }
  state.clearZoneMemberBend(kLowerZone);
  assert(!state.voices[0][0].active && state.voices[0][0].channel == 6);
  assert(state.voices[0][0].memberBendSemitones == 0.0f);
  assert(state.voices[1][0].active && state.voices[1][0].channel == 7);
  assert(state.voices[1][0].memberBendSemitones == 0.0f);

  // 5) Held voice stays active & owned on Member CC 121 while its bend clears
  state.setPitchBend(8, 4096);
  assert(state.allocateVoice(0, 8, 69) == 0);
  assert(state.voices[0][0].active && fabsf(state.voices[0][0].memberBendSemitones - 6.0f) < 0.01f);
  state.clearChannelMemberBend(8);
  assert(state.voices[0][0].active && state.voices[0][0].channel == 8);
  assert(state.voices[0][0].memberBendSemitones == 0.0f);
}

void testClearMemberBendZoneIsolationAndGuards() {
  State state;
  state.reset();
  state.configureZone(kLowerZone, 3);  // Ch1 manager, Ch2-4 members
  state.configureZone(kUpperZone, 3);  // Ch16 manager, Ch13-15 members
  state.setPitchBend(2, 4096);
  state.setPitchBend(15, 4096);
  assert(state.allocateVoice(0, 2, 60) == 0);
  assert(state.allocateVoice(1, 15, 72) == 0);
  assert(state.releaseVoice(0, 2, 60) == 0);
  assert(state.releaseVoice(1, 15, 72) == 0);
  const float upperBend = state.voices[1][0].memberBendSemitones;
  assert(fabsf(upperBend - 24.0f) < 0.01f);

  // Clearing lower zone must not affect upper zone released voice
  state.clearZoneMemberBend(kLowerZone);
  assert(state.voices[0][0].memberBendSemitones == 0.0f);
  assert(state.voices[1][0].memberBendSemitones == upperBend);

  // Out-of-range channel / zone guards are safe no-ops
  state.clearChannelMemberBend(0);
  state.clearChannelMemberBend(17);
  state.clearZoneMemberBend(2);
  assert(state.voices[1][0].memberBendSemitones == upperBend);

  state.clearZoneMemberBend(kUpperZone);
  assert(state.voices[1][0].memberBendSemitones == 0.0f);
}

int main() {
  testFullZoneClaimsAllChannels();
  testEmptyZoneClaimsNothing();
  testRecentZoneConfigurationWins();
  testPitchBendRangesAndEndpoints();
  testVoiceOwnershipAndStealing();
  testConventionalAndMpePitchRemainIsolated();
  testChannelExpressionState();
  testTimbreState();
  testClearInactiveChannelOwnershipOnReuse();
  testNrpnClearsSelectedRpn();
  testChannelModeAllNotesOffAndResetControllers();
  testNoteOffAndCc123RetainBendUntilCc121();
  testClearMemberBendZoneIsolationAndGuards();
  return 0;
}
