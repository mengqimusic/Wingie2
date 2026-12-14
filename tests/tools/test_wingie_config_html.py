from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
HTML_PATH = REPO_ROOT / "Tools/wingie_config.html"
MOCK_PATH = REPO_ROOT / "tests/tools/wingie_serial_mock.js"
SHIM_PATH = REPO_ROOT / "tests/tools/node_dom_shim.js"


class DocumentParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.external_assets = []
        self.script_count = 0
        self.style_count = 0

    def handle_starttag(self, tag, attributes):
        values = dict(attributes)
        if "id" in values:
            self.ids.append(values["id"])
        if tag == "script":
            self.script_count += 1
            if values.get("src"):
                self.external_assets.append(values["src"])
        if tag == "style":
            self.style_count += 1
        if tag == "link" and values.get("href"):
            self.external_assets.append(values["href"])


class WingieConfigHtmlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = HTML_PATH.read_text(encoding="utf-8")
        cls.mock_source = MOCK_PATH.read_text(encoding="utf-8")
        cls.firmware_source = (REPO_ROOT / "Wingie2/serial_config.ino").read_text(encoding="utf-8")
        cls.response_source = (REPO_ROOT / "Wingie2/serial_response.h").read_text(encoding="utf-8")
        cls.protocol_source = (REPO_ROOT / "Wingie2/serial_config_protocol.h").read_text(encoding="utf-8")
        cls.control_source = (REPO_ROOT / "Wingie2/control.ino").read_text(encoding="utf-8")
        cls.midi_source = (REPO_ROOT / "Wingie2/MIDI.ino").read_text(encoding="utf-8")
        cls.main_source = (REPO_ROOT / "Wingie2/Wingie2.ino").read_text(encoding="utf-8")
        cls.storage_source = (REPO_ROOT / "Wingie2/stuff.ino").read_text(encoding="utf-8")
        cls.parser = DocumentParser()
        cls.parser.feed(cls.source)

    def test_is_one_self_contained_document(self):
        # nav.js（共享导航栏）是唯一允许的外部 script 引用
        external_scripts = [a for a in self.parser.external_assets if a.endswith(".js")]
        self.assertEqual(external_scripts, ["../nav.js"])
        self.assertEqual(self.parser.script_count, 2)
        self.assertEqual(self.parser.style_count, 1)
        self.assertEqual(self.parser.external_assets, ["../nav.js"])
        self.assertEqual(len(self.parser.ids), len(set(self.parser.ids)))
        self.assertNotRegex(self.source, r"https?://")
        self.assertNotIn("fetch(", self.source)
        self.assertNotIn("WebSocket", self.source)

    def test_uses_schema_six_snapshot_protocol(self):
        self.assertIn("Number(hello.config_schema) !== 6", self.source)
        for operation in (
            "hello",
            "get_settings",
            "get",
            "get_cave",
            "set_param",
            "set",
            "set_cave",
            "reset",
            "save",
        ):
            self.assertRegex(self.source, rf'"{operation}"')
        self.assertIn("navigator.serial.requestPort()", self.source)
        self.assertIn("expected_revision", self.source)
        self.assertIn("setInterval", self.source)
        self.assertNotIn("heartbeat", self.source.lower())
        self.assertNotIn('"changed"', self.source)
        self.assertNotIn("set_ratio_value", self.source)
        self.assertNotIn("set_cave_value", self.source)
        self.assertNotIn("set_cave_mute", self.source)
        self.assertIn('code !== "busy"', self.source)
        self.assertIn("await helloWhenReady();", self.source)

    def test_connect_refresh_and_poll_use_complete_snapshots(self):
        snapshot_reader = re.search(
            r"async function readFullSnapshot\(\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(snapshot_reader)
        snapshot_block = snapshot_reader.group(1)
        self.assertEqual(snapshot_block.count('request("get_settings")'), 1)
        self.assertEqual(snapshot_block.count('request("get")'), 1)
        self.assertEqual(snapshot_block.count("await readCaveResponses()"), 1)

        refresh = re.search(
            r"async function refreshAll\(announce = true\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(refresh)
        block = refresh.group(1)
        self.assertIn("applyFullSnapshot(await readFullSnapshot(), false)", block)

        poll = re.search(
            r"async function pollFullSnapshot\(\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(poll)
        self.assertIn("const snapshot = await readFullSnapshot()", poll.group(1))
        self.assertIn("applyFullSnapshot(snapshot, true)", poll.group(1))
        self.assertIn("window.setInterval", self.source)
        self.assertIn("}, 1000);", self.source)
        cave_reader = re.search(
            r"async function readCaveResponses\(\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(cave_reader)
        self.assertEqual(cave_reader.group(1).count('request("get_cave"'), 1)
        self.assertIn("for (const side of sides)", cave_reader.group(1))
        self.assertIn("for (let bank = 0; bank < bankCount; bank += 1)", cave_reader.group(1))
        self.assertIn("#wg-refresh", self.source)

    def test_poll_status_and_header_controls_are_bilingual(self):
        self.assertIn('id="wg-poll-status"', self.source)
        self.assertIn('class="wg-connect-controls"', self.source)
        self.assertIn("连接后每秒同步设备状态", self.source)
        self.assertIn("Connect to sync device state every second", self.source)
        self.assertIn("正在同步设备状态…", self.source)
        self.assertIn("Syncing device state…", self.source)
        self.assertIn("实时写入期间暂停轮询", self.source)
        self.assertIn("Polling pauses during live writes", self.source)
        self.assertIn("justify-items: end", self.source)
        self.assertIn("text-align: right", self.source)
        self.assertIn("updatePollingStatus()", self.source)

    def test_light_poll_uses_status_with_legacy_fallback(self):
        self.assertIn("lightPolling: true,", self.source)
        tick = re.search(
            r"function pollTick\(\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(tick)
        self.assertIn("state.lightPolling === false ? pollFullSnapshot() : pollLightSnapshot();", tick.group(1))
        starter = re.search(
            r"function startPolling\(\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(starter)
        self.assertIn("pollTick().catch(() => undefined);", starter.group(1))
        light = re.search(
            r"async function pollLightSnapshot\(\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(light)
        block = light.group(1)
        self.assertIn("if (!state.connected || state.polling || state.refreshing || state.saving || pendingUiWriteCount()) return;", block)
        self.assertEqual(block.count('request("status")'), 1)
        self.assertEqual(block.count('request("get_settings")'), 1)
        self.assertIn("statusResponse.cave_revision", block)
        self.assertIn("state.lightPolling = false;", block)
        self.assertIn("if (fallback) await pollFullSnapshot();", block)
        self.assertIn('Number(statusResponse.profile_revision) !== state.ratio.revision', block)
        self.assertIn('ratioSnapshot = normalizeRatio(await request("get"));', block)
        self.assertIn('Number(statusResponse.cave_active_bank[side])', block)
        self.assertIn('normalizeCave(await request("get_cave", {side, bank}))', block)
        self.assertIn("if (!state.connected || epoch !== state.connectionEpoch || pendingUiWriteCount()) return;", block)
        self.assertIn("applyRatioSnapshot(ratioSnapshot, true);", block)
        self.assertIn("applyCaveBankSnapshot(item.side, item.bank, item.normalized, true);", block)
        self.assertIn("if (!parameterEditIsPending(edit)) state.edits.delete(key);", block)
        disconnect = re.search(
            r"async function disconnect\(announce = true\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(disconnect)
        self.assertIn("state.lightPolling = true;", disconnect.group(1))
        self.assertIn("pollTick,", self.source)
        self.assertIn("setLegacyFirmware(value)", self.mock_source)
        self.assertIn("cave_revision", self.mock_source)
        self.assertIn("legacyFirmware", self.mock_source)

    def test_has_complete_controls_and_omits_runtime_status(self):
        for target in ("left", "right"):
            for name in ("mode", "threshold"):
                self.assertIn(f'param:{target}:{name}', self.source)
        for name in (
            "a3_hz",
            "tuning",
            "pre_clip_gain",
            "post_clip_gain",
            "midi_left",
            "midi_right",
            "midi_both",
            "mpe_enabled",
            "line_input_mono",
        ):
            self.assertIn(f'param:shared:{name}', self.source)
        self.assertIn("wg-mpe-enabled", self.source)
        self.assertIn("wg-line-input-mono", self.source)
        self.assertIn("config_schema) !== 6", self.source)
        for stale_item in ("Source", "Note", "Fundamental", "Active Cave", "mix", "decay", "volume"):
            self.assertNotIn(stale_item, self.source)
        for runtime_key in (
            "param:left:mix", "param:left:decay", "param:left:volume",
            "param:right:mix", "param:right:decay", "param:right:volume",
        ):
            self.assertNotIn(runtime_key, self.source)
        self.assertIn("Factory Ratio", self.source)
        self.assertIn("Export JSON", self.source)
        self.assertIn("Import JSON", self.source)
        self.assertNotIn(">Apply", self.source)

    def test_user_facing_copy_uses_explicit_language_fields(self):
        for phrase in (
            "id=\"wg-language\"",
            "state.language === \"zh\" ? \"en\" : \"zh\"",
            "applyLanguage()",
            "data-i18n-zh=\"连接 Wingie2\"",
            "data-i18n-en=\"Connect Wingie2\"",
            "data-i18n-zh=\"Ratio 模式设定\"",
            "data-i18n-en=\"Ratio Mode Profile\"",
            "data-i18n-zh=\"保存到闪存\"",
            "data-i18n-en=\"Save to Flash\"",
        ):
            self.assertIn(phrase, self.source)
        self.assertNotIn("chooseLanguage", self.source)
        self.assertNotIn("bilingualOriginal", self.source)
        self.assertNotIn("硬件左侧", self.source)
        self.assertNotIn("Hardware left", self.source)

    def test_ratio_slot_groups_and_copy_slot_button(self):
        self.assertIn("const ratioSlotSize = 3;", self.source)
        self.assertIn("#wingie-config .wg-ratio-slot td", self.source)
        self.assertIn('slotRow.className = "wg-ratio-slot";', self.source)
        self.assertIn("index % ratioSlotSize === 0", self.source)
        self.assertIn('data-i18n-zh="Voice ${slot}"', self.source)
        self.assertIn('data-i18n-en="Voice ${slot}"', self.source)
        for phrase in (
            'data-i18n-zh="三复音，每复音对应三个共鸣器"',
            'data-i18n-en="Three-voice polyphony, three resonators per voice"',
            'id="wg-copy-slot1"',
            'class="wg-button"',
            'data-i18n-zh="复制 Voice 1 到 Voice 2、3"',
            'data-i18n-en="Copy Voice 1 to Voices 2&amp;3"',
        ):
            self.assertIn(phrase, self.source)
        ratio_section = self.source.split('id="wg-ratio-title"', 1)[1].split("</section>", 1)[0]
        self.assertLess(ratio_section.index('id="wg-copy-slot1"'), ratio_section.index('id="wg-factory"'))
        copy_slot = re.search(r"function copySlot1ToSlots\(\) \{(.*?)\n      \}", self.source, re.DOTALL)
        self.assertIsNotNone(copy_slot)
        block = copy_slot.group(1)
        self.assertIn("state.ratio.draft[index] = state.ratio.draft[index % ratioSlotSize]", block)
        self.assertIn("state.ratio.raw[index] = formatNumber(state.ratio.draft[index], state.ratio.limits.step)", block)
        self.assertIn('scheduleResource("ratio", commitRatio, false)', block)
        self.assertNotIn("request(", block)
        self.assertIn('copySlot1: root.querySelector("#wg-copy-slot1")', self.source)
        self.assertIn("elements.copySlot1.disabled = !ready || busy || state.pendingWrites > 0;", self.source)
        self.assertIn('elements.copySlot1.addEventListener("click", copySlot1ToSlots);', self.source)

    def test_ratio_slider_beside_narrow_text_input(self):
        # 推杆范围是设计定值 0.25–10（设备全范围 0.125–32 仍可经文本框输入），native range 即线性映射
        self.assertIn("const ratioSliderMin = 0.25;", self.source)
        self.assertIn("const ratioSliderMax = 10;", self.source)
        row_markup = re.search(r'ratioRow\.innerHTML = `(<td>.*?</td>)`;', self.source, re.DOTALL)
        self.assertIsNotNone(row_markup)
        row = row_markup.group(1)
        for phrase in (
            'class="wg-ratio-edit"',
            'class="wg-ratio-input"',
            'class="wg-ratio-slider"',
            'type="range"',
            'min="${ratioSliderMin}"',
            'max="${ratioSliderMax}"',
        ):
            self.assertIn(phrase, row)
        ratio_input = re.search(r"function ratioInput\(event\) \{(.*?)\n      \}", self.source, re.DOTALL)
        self.assertIsNotNone(ratio_input)
        block = ratio_input.group(1)
        self.assertIn('event.target.closest(".wg-ratio-slider")', block)
        # 推杆值直接 canonicalize 写入：不加对数/幂映射，位置与数值线性对应
        self.assertIn("canonicalize(slider.value, state.ratio.limits)", block)
        self.assertIn('scheduleResource("ratio", commitRatio, false)', block)
        self.assertNotRegex(block, r"Math\.(pow|log)")
        render_ratio = re.search(r"function renderRatio\(\) \{(.*?)\n      \}\n\n      function renderCave", self.source, re.DOTALL)
        self.assertIsNotNone(render_ratio)
        render = render_ratio.group(1)
        # 设备值超出推杆段时只钳位推杆，文本框仍显示真实值；step 跟随设备 limits
        self.assertIn('querySelectorAll(".wg-ratio-slider")', render)
        self.assertIn("slider.step = ratio.limits.step;", render)
        self.assertIn("Math.min(ratioSliderMax, Math.max(ratioSliderMin, value))", render)
        for phrase in (
            "#wingie-config .wg-ratio-edit {",
            "#wingie-config .wg-ratio-edit .wg-ratio-input {",
            "width: 84px",
            "#wingie-config .wg-ratio-edit input[type=\"range\"] {",
            "min-width: 120px",
        ):
            self.assertIn(phrase, self.source)
        # 音程列与文本框同宽（84px），表宽余量全部流入比例列被推杆吸收
        self.assertIn("#wingie-config .wg-ratio-table th:last-child,", self.source)
        self.assertIn("#wingie-config .wg-ratio-table td[data-cents] {", self.source)
        # 推杆沿用整页 Win95 浮风：无圆角、无阴影，thumb 用 outset/inset 立体感
        self.assertIn("#wingie-config input[type=\"range\"]::-webkit-slider-thumb", self.source)
        self.assertIn("border: 2px outset #cccccc;", self.source)
        self.assertIn("border-radius: 0;", self.source)

    def test_minimal_responsive_visual_contract(self):
        self.assertIn("background: #fff", self.source)
        self.assertIn("width: min(1120px, 100%)", self.source)
        self.assertIn("grid-template-columns: repeat(2, minmax(0, 1fr))", self.source)
        self.assertIn("grid-template-columns: repeat(6, minmax(0, 1fr))", self.source)
        self.assertEqual(self.source.count('class="wg-field wg-field-half"'), 4)
        self.assertEqual(self.source.count('class="wg-field wg-field-third"'), 3)
        self.assertEqual(self.source.count('class="wg-field wg-field-full"'), 2)
        self.assertIn("@media (max-width: 760px)", self.source)
        self.assertIn('data-mobile-side="left"', self.source)
        self.assertIn("overflow-x: auto", self.source)
        # Web 1.0 aesthetic: square corners, no shadows, no gradients.
        self.assertNotIn("border-radius: 4px", self.source)
        self.assertNotIn("box-shadow", self.source)
        self.assertNotIn("linear-gradient", self.source)
        self.assertNotIn("radial-gradient", self.source)

    def test_full_resource_debounce_and_save_flush(self):
        self.assertIn("window.setTimeout(run, 150)", self.source)
        self.assertIn('request("set", {expected_revision:', self.source)
        self.assertIn('request("set_cave", {', self.source)
        self.assertIn("await waitForWrites();", self.source)
        self.assertIn('request("save", {}, 6000)', self.source)
        self.assertIn("state.writeChain", self.source)
        self.assertIn("state.resourceVersions", self.source)
        self.assertIn("await refreshDependentCaves();", self.source)
        self.assertIn("await acknowledge(response", self.source)

    def test_unsaved_changes_red_flag(self):
        # 有未保存改动时状态行与保存按钮标红
        self.assertIn("#wingie-config .wg-button.wg-dirty", self.source)
        self.assertIn("background: #a33a3a", self.source)
        self.assertIn("#wingie-config #wg-state-summary.wg-dirty", self.source)
        self.assertIn("background: #e6c6c0", self.source)
        update_controls = re.search(r"function updateControls\(\) \{(.*?)\n      \}", self.source, re.DOTALL)
        self.assertIsNotNone(update_controls)
        block = update_controls.group(1)
        self.assertIn("const dirty = dirtyCount() > 0;", block)
        self.assertIn('elements.stateSummary.classList.toggle("wg-dirty", dirty);', block)
        self.assertIn('elements.save.classList.toggle("wg-dirty", dirty);', block)

    def test_write_poll_race_guards(self):
        enqueue = re.search(
            r"function enqueueWrite\(key, version, execute, acknowledge, rollback\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(enqueue)
        self.assertIn("if (state.pollPromise) await state.pollPromise;", enqueue.group(1))
        poll = re.search(
            r"async function pollFullSnapshot\(\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(poll)
        self.assertIn(
            "if (!state.connected || epoch !== state.connectionEpoch || pendingUiWriteCount()) return;",
            poll.group(1),
        )
        ratio_apply = re.search(
            r"function applyRatioSnapshot\(ratio, preservePending\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(ratio_apply)
        block = ratio_apply.group(1)
        self.assertIn("ratio.revision = previous.revision;", block)
        self.assertIn("ratio.values = previous.values.slice();", block)
        self.assertIn("ratio.dirty = previous.dirty;", block)
        self.assertIn("ratio.draft = previous.draft.slice();", block)
        cave_apply = re.search(
            r"function applyCaveBankSnapshot\(side, bank, normalized, preservePending\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(cave_apply)
        block = cave_apply.group(1)
        self.assertIn("normalized.revision = current.revision;", block)
        self.assertIn("normalized.frequencies = current.frequencies.slice();", block)
        self.assertIn("normalized.mute = current.mute.slice();", block)
        self.assertIn("normalized.dirty = current.dirty;", block)
        self.assertIn("normalized.draftFrequencies = current.draftFrequencies.slice();", block)
        self.assertIn("applyCaveBankSnapshot(side, bank, normalizeCave(responses[side][bank]), preservePending);", self.source)

    def test_revision_conflict_self_heals(self):
        enqueue = re.search(
            r"function enqueueWrite\(key, version, execute, acknowledge, rollback\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(enqueue)
        block = enqueue.group(1)
        self.assertIn('code === "revision_conflict"', block)
        self.assertIn("!state.conflictRetries.has(key)", block)
        self.assertIn("await resyncConflictedResource(key);", block)
        self.assertIn("state.conflictRetries.delete(key);", block)
        resync = re.search(
            r"async function resyncConflictedResource\(key\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(resync)
        block = resync.group(1)
        self.assertIn("state.conflictRetries.add(key);", block)
        self.assertIn('applyRatioSnapshot(normalizeRatio(await request("get")), true);', block)
        self.assertIn('scheduleResource("ratio", commitRatio, true);', block)
        self.assertIn('applyCaveBankSnapshot(side, bank, normalizeCave(await request("get_cave", {side, bank})), true);', block)
        self.assertIn("scheduleResource(key, (version) => commitCave(side, bank, version), true);", block)
        self.assertIn("conflictRetries: new Set(),", self.source)
        reset = re.search(
            r"async function resetFactoryRatio\(\) \{(.*?)\n      \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(reset)
        block = reset.group(1)
        self.assertIn('code !== "revision_conflict"', block)
        self.assertIn('applyRatioSnapshot(normalizeRatio(await request("get")), true);', block)
        reset_mock = re.search(
            r'if \(request\.op === "reset"\) \{(.*?)\n    \}',
            self.mock_source,
            re.DOTALL,
        )
        self.assertIsNotNone(reset_mock)
        self.assertIn('error: {code: "revision_conflict", field: "expected_revision"}', reset_mock.group(1))

    def test_mock_matches_schema_six_without_events(self):
        self.assertIn("config_schema: 6", self.mock_source)
        for operation in (
            "get_settings",
            "status",
            "set_param",
            "set",
            "set_cave",
            "save",
        ):
            self.assertIn(f'request.op === "{operation}"', self.mock_source)
        self.assertIn("setSettings(values)", self.mock_source)
        self.assertIn("max_frame: 1024", self.mock_source)
        self.assertIn("caves_changed: cavesChanged", self.mock_source)
        self.assertNotIn('event: "changed"', self.mock_source)

    def test_disconnect_releases_read_loop_before_closing(self):
        self.assertIn("state.disconnecting = true;", self.source)
        self.assertIn("!state.disconnecting && state.port && state.port.readable", self.source)
        self.assertIn("await state.readLoop;", self.source)
        self.assertIn("state.disconnecting = false;", self.source)
        disconnect_block = self.source.split("async function disconnect(", 1)[1]
        self.assertLess(disconnect_block.index("await state.readLoop"), disconnect_block.index("closePortQuietly(state.port)"))
        self.assertIn("readable.locked", self.mock_source)

    def test_failed_port_close_is_not_silently_dropped(self):
        # close() 失败后不能照常置空 state.port 让页面显示“未连接”而串口仍被占用（刷机页随之连不上）
        disconnect_block = self.source.split("async function disconnect(", 1)[1].split("function transportLost", 1)[0]
        self.assertNotIn("if (state.port) await state.port.close();", disconnect_block)
        self.assertIn("if (!released) state.leakedPort = state.port;", disconnect_block)
        self.assertIn("return released;", disconnect_block)
        self.assertIn("if (!port.readable && !port.writable) return true;", self.source)
        self.assertIn("if (await closePortQuietly(state.leakedPort)) state.leakedPort = null;", self.source)
        self.assertIn("串口未能释放，本页可能仍占用 Wingie2", self.source)

    def test_connect_failure_explains_outdated_firmware(self):
        # hello 超时（v3.x 无配置协议）与 schema 不符（v4–v4.03）都要提示升级并先关闭本页
        self.assertIn("function connectFailureMessage(error)", self.source)
        self.assertIn("设备可能运行 v3.x 或更早的固件（不支持网页配置）", self.source)
        self.assertIn("本页需要 config schema 6 的固件（v4.10、v4.20、v4.30 及之后的版本）", self.source)
        # 不按版本号比较：v4.11 是 v4.03 的旧编号（schema 5），数字大于 v4.10 却不支持本页
        self.assertNotIn("本页需要 v4.10 及以上固件", self.source)
        self.assertIn("设备固件比本页新", self.source)
        self.assertIn("请先关闭本页，再打开顶部导航中的“最新固件”页面升级。", self.source)
        self.assertIn("setAlert(withReleaseNotice(connectFailureMessage(error), released), \"error\");", self.source)

    def test_registers_usb_disconnect_listener(self):
        # 物理拔 USB 必须触发页面回到断开状态，不能静默失联（flasher 已有此范式）
        self.assertIn('navigator.serial.addEventListener("disconnect"', self.source)
        self.assertIn("event.target === state.port", self.source)

    def test_input_buffer_truncation_respects_line_boundaries(self):
        # 缓冲溢出截断不能从 JSON 行中间切，否则 receiveResponse 永远等不到完整行
        read_block = self.source.split("async function readSerialLoop()", 1)[1]
        self.assertIn("lastIndexOf", read_block)
        self.assertNotIn("slice(-8192)", read_block)

    def test_save_requires_confirmation_dialog(self):
        # README 要求确认后保存；不可逆 flash 写入必须有防误触
        save_block = self.source.split("async function saveConfiguration()", 1)[1]
        self.assertIn("window.confirm", save_block)

    def test_firmware_uses_snapshot_settings_without_runtime_sync(self):
        self.assertIn('"config_schema\\":6', self.response_source)
        self.assertIn("kOperationGetSettings", self.protocol_source)
        self.assertIn("kOperationSetParam", self.protocol_source)
        self.assertIn("void sendSettings(uint32_t id)", self.firmware_source)
        self.assertIn("bool applyScalarParameter", self.firmware_source)
        self.assertIn('"caves_changed\\":%s', self.response_source)
        self.assertIn("generalSettingsAreDirty()", self.firmware_source)
        self.assertIn("cavesChanged = tune_caves();", self.firmware_source)
        self.assertRegex(
            self.midi_source,
            r'if \(use_alt_tuning && alt_tuning_index >= 0\) tune_caves\(\);\s*apply_note_profiles_to_dsp\(\);',
        )
        self.assertIn("bool tune_caves()", self.main_source)
        self.assertIn("> 0.0051f", self.main_source)
        self.assertIn("dsp.getParamValue", self.firmware_source)
        self.assertIn("encodeCaveBank(", self.response_source)
        self.assertIn("#include \"device_state.h\"", self.firmware_source)
        self.assertIn("snapshot_cave_revision(ch, request.bank, &currentRevision);", self.firmware_source)
        self.assertIn("if (!set_cave_bank_atomic(", self.firmware_source)
        self.assertIn("if (!isfinite(value)) return false;", self.firmware_source)
        reset_block = self.firmware_source.split("case wingie_serial::kOperationReset:", 1)[1]
        self.assertIn("request.expectedRevision != ratio_profile.revision", reset_block)
        self.assertIn("apply_channel_mode_change(ch);", self.control_source)
        self.assertIn("void apply_channel_mode_change(byte ch)", self.main_source)
        self.assertIn("bool save_all_preferences()", self.storage_source)
        self.assertIn("void service_preferences_save()", self.storage_source)
        self.assertIn("request_preferences_save();", self.control_source)
        self.assertNotIn("save_stuff();", self.control_source)
        self.assertIn("service_preferences_save();", self.main_source)
        self.assertIn("if (!serial_config_ready) return;", self.main_source)
        self.assertIn("tuning_preferences_dirty", self.storage_source)
        self.assertIn('"mpe_enabled"', self.storage_source)
        self.assertIn("kDirtyMpeEnabled", self.storage_source)
        self.assertIn('"line_input_mono"', self.storage_source)
        self.assertIn("kDirtyLineInputMono", self.storage_source)
        self.assertIn("store.putBool", self.storage_source)
        self.assertIn('"mpe_enabled\\":%s', self.response_source)
        self.assertIn('"line_input_mono\\":%s', self.response_source)
        self.assertIn('"capabilities\\\":[\\\"settings\\\",\\\"ratio_mode\\\",\\\"cave_config\\\",\\\"mpe\\\"]', self.response_source)
        self.assertIn('"config_schema\\":6', self.response_source)
        self.assertRegex(
            self.storage_source,
            r"if \(unq_caves_store\) \{\s*if \(!save_general_preferences\(prefs\)\)",
        )
        for source, index in (
            (self.firmware_source, "performanceIndex"),
            (self.midi_source, "MIX"),
        ):
            sampled = source.index(f"potValSampled[{index}] = potValRealtime[{index}];")
            released = source.index(f"realtime_value_valid[{index}] = false;")
            self.assertLess(sampled, released)
        combined = self.firmware_source + self.protocol_source + self.control_source + self.main_source
        for forbidden in ("config_runtime", "config_event_pending", "sendChangedEvent", "get_state"):
            self.assertNotIn(forbidden, combined)

    def test_parameter_limits_flow_from_firmware_to_page(self):
        # F11：get_settings 由固件下发性能参数 limits，页面按 name 动态消费，消除 parameterSpecs 双份维护
        self.assertIn("applyParameterLimits(response.limits)", self.source)
        self.assertIn("limits[spec.name]", self.source)
        self.assertIn("spec.min = min;", self.source)
        self.assertIn("spec.max = max;", self.source)
        self.assertIn("spec.step = step;", self.source)
        # 回退路径：旧固件无 limits 时 parameterSpecs 硬编码默认值原样保留
        self.assertIn("min: 0.0825, max: 0.99, step: 0.0825", self.source)
        self.assertIn("min: 358.08, max: 521.91, step: 0.01", self.source)
        self.assertIn("min: -1, max: 7, step: 1", self.source)
        self.assertIn("min: 0.385, max: 0.99, step: 0.055", self.source)
        # 固件编码端：named 扁平数组 [min,max,step]，数值单一真值在 config_profiles.h
        self.assertIn('"limits\\":{\\"mode\\":[%g,%g,1]', self.response_source)
        self.assertIn('"threshold\\":[%g,%g,%g]', self.response_source)
        self.assertIn('"a3_hz\\":[%g,%g,%g]', self.response_source)
        self.assertIn('"tuning\\":[%g,%g,1]', self.response_source)
        self.assertIn('"pre_clip_gain\\":[%g,%g,%g]', self.response_source)
        self.assertIn('"post_clip_gain\\":[%g,%g,%g]', self.response_source)
        self.assertIn('"midi_left\\":[%g,%g,1]', self.response_source)
        self.assertIn('"mpe_enabled\\":[%g,%g,1]', self.response_source)
        self.assertIn('"line_input_mono\\":[%g,%g,1]', self.response_source)
        # 量化范围收拢为单一常量源，serial_config.ino 与编码端共用
        self.assertIn("kModeMin", self.firmware_source)
        self.assertIn("kModeMax", self.firmware_source)
        self.assertIn("kMidiChannelMin", self.firmware_source)
        self.assertIn("kMpeEnabledMin", self.firmware_source)
        self.assertIn("kLineInputMonoMin", self.firmware_source)
        self.assertIn("kClipGainMax", self.firmware_source)
        # mock 与固件一致地下发 limits；legacy 模式省略（回退路径由浏览器测试覆盖）
        self.assertIn("if (!legacyFirmware) response.limits = buildLimits();", self.mock_source)
        self.assertIn("function buildLimits()", self.mock_source)
        self.assertIn("setLimits(name, min, max, step)", self.mock_source)
        # 帧预算：1024 承载 named limits，512 只够扁平裸数组
        self.assertIn("kMaxFrameBytes = 1024", self.protocol_source)

    def test_inline_javascript_and_mock_parse(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        match = re.search(r"<script>(.*)</script>", self.source, re.DOTALL)
        self.assertIsNotNone(match)
        for command, source in (
            ([node, "--check", "-"], match.group(1)),
            ([node, "--check", str(MOCK_PATH)], None),
        ):
            result = subprocess.run(
                command,
                input=source,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def _run_node(self, body):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        script = f"""
        const assert = require("assert");
        const {{loadPageInNode}} = require({json.dumps(str(SHIM_PATH))});
        const HTML_PATH = {json.dumps(str(HTML_PATH))};
        const MOCK_PATH = {json.dumps(str(MOCK_PATH))};
        const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
        const waitFor = async (fn, label, timeout = 3000) => {{
          const start = Date.now();
          while (!fn()) {{
            if (Date.now() - start > timeout) throw new Error("Timeout: " + label);
            await sleep(10);
          }}
        }};
        (async () => {{
        {body}
        }})().catch((err) => {{
          console.error(err && err.stack ? err.stack : err);
          process.exit(1);
        }});
        """
        result = subprocess.run([node, "-e", script], text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_runtime_invalid_focusout_resumes_polling_and_dirty_all_clears_red(self):
        # B-26 + B-27 + B-40 + B-47: 非法输入失焦恢复 1s 同步；面板保存清 dirty_all 同步消红；
        # error.message 展示；断连清残红；stale writeErrors 不阻断 reset/import；读循环独立 TextDecoder
        read_loop = self.source.split("async function readSerialLoop()", 1)[1].split("function receiveResponse", 1)[0]
        self.assertIn("new TextDecoder()", read_loop)
        self.assertNotIn("const decoder = new TextDecoder();", self.source.split("async function readSerialLoop()", 1)[0])

        self._run_node("""
          const env = loadPageInNode({htmlPath: HTML_PATH, mockPath: MOCK_PATH});
          try {
            const testApi = env.window.__wingieConfigTest;
            const mock = env.window.__wingieSerialMock;
            env.document.querySelector("#wg-connect").click();
            await waitFor(() => testApi.state().connected, "connected");
            testApi.stopPolling();

            // B-26: 清空参数框并失焦后，edit 复位且后续 poll 必须同步硬件改动
            const a3 = env.document.querySelector("#wg-a3");
            a3.focus();
            a3.value = "";
            a3.dispatchEvent(new env.window.InputEvent("input", {bubbles: true, data: ""}));
            a3.blur();
            assert.strictEqual(a3.value, "440.00");
            assert.strictEqual(testApi.state().edits.has("param:shared:a3_hz"), false);
            mock.setSettings({shared: {a3_hz: 442}});
            await testApi.pollTick();
            assert.strictEqual(a3.value, "442.00", "B-26: polling did not resume after invalid input blur");

            // B-27: 修改 Ratio 与 Cave 标红，硬件双键保存清 dirty_all（不升 revision）后 pollTick 清除红条
            const ratioInput = env.document.querySelector('[data-value-key="ratio:0"]');
            ratioInput.value = "1.25";
            ratioInput.dispatchEvent(new env.window.InputEvent("input", {bubbles: true, data: "1.25"}));
            const caveInput = env.document.querySelector('[data-cave-input="left:0"]');
            caveInput.value = "70.00";
            caveInput.dispatchEvent(new env.window.InputEvent("input", {bubbles: true, data: "70.00"}));
            await testApi.idle();
            assert.strictEqual(testApi.state().ratio.dirty, true);
            assert.strictEqual(testApi.state().cave.left[0].dirty, true);
            assert.strictEqual(env.document.querySelector("#wg-save").classList.contains("wg-dirty"), true);

            mock.hardwareSave();
            await testApi.pollTick();
            assert.strictEqual(testApi.state().settings.dirtyAll, false);
            assert.strictEqual(testApi.state().ratio.dirty, false, "B-27: ratio.dirty stayed true after hardware save");
            assert.strictEqual(testApi.state().cave.left[0].dirty, false, "B-27: cave.dirty stayed true after hardware save");
            assert.strictEqual(env.document.querySelector("#wg-save").classList.contains("wg-dirty"), false);
            assert.strictEqual(env.document.querySelector("#wg-state-summary").classList.contains("wg-dirty"), false);

            // B-40: 固件 error.message 必须出现在提示中
            mock.failNext("set_param", "invalid_parameter", "value out of range", "a3_hz");
            a3.focus();
            a3.value = "443";
            a3.dispatchEvent(new env.window.InputEvent("input", {bubbles: true, data: "443"}));
            a3.blur();
            await waitFor(() => env.document.querySelector("#wg-alert").textContent.includes("value out of range"), "B-40 alert");
            assert(env.document.querySelector("#wg-alert").textContent.includes("invalid_parameter"));

            // B-47: 过期 writeErrors 不得阻断恢复出厂比例和导入配置
            assert(testApi.state().writeErrors.size >= 1);
            env.document.querySelector("#wg-factory").click();
            await waitFor(() => testApi.state().ratio.values[0] === 1 && !testApi.state().busy, "B-47 reset with stale writeErrors");

            testApi.state().writeErrors.set("param:shared:a3_hz", new Error("stale"));
            const exported = testApi.exportObject();
            exported.ratio.ratios[0] = 0.75;
            await testApi.importObject(exported);
            assert.strictEqual(testApi.state().ratio.values[0], 0.75, "B-47 import blocked by stale writeErrors");
            assert.strictEqual(testApi.state().busy, false);

            // B-47: 断连清空残红和模型状态
            assert.strictEqual(env.document.querySelector("#wg-save").classList.contains("wg-dirty"), true);
            env.document.querySelector("#wg-disconnect").click();
            await waitFor(() => !testApi.state().connected && !testApi.state().disconnecting, "disconnect");
            assert.strictEqual(env.document.querySelector("#wg-save").classList.contains("wg-dirty"), false);
            assert.strictEqual(env.document.querySelector("#wg-state-summary").classList.contains("wg-dirty"), false);
            assert.strictEqual(testApi.state().settings, null);
            assert.strictEqual(testApi.state().ratio, null);

            // Round 1 复审回归: 聚焦 Cave/参数输入框期间断连再失焦、或断连态触发 mute change 不得抛 TypeError
            env.document.querySelector("#wg-connect").click();
            await waitFor(() => testApi.state().connected, "reconnect for blur-after-disconnect");
            testApi.stopPolling();
            const caveAfter = env.document.querySelector('[data-cave-input="left:0"]');
            const a3After = env.document.querySelector("#wg-a3");
            const muteAfter = env.document.querySelector('[data-cave-mute="left:0"]');
            caveAfter.focus();
            mock.disconnect();
            await waitFor(() => !testApi.state().connected && !testApi.state().disconnecting, "transport lost while focused");
            caveAfter.blur();
            a3After.blur();
            assert.strictEqual(testApi.state().edits.size, 0);
            muteAfter.checked = true;
            muteAfter.dispatchEvent(new env.window.Event("change", {bubbles: true}));
            assert.strictEqual(testApi.state().cave.left[0], null);
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_fast_hello_retry_and_prefixed_frame_recovery(self):
        # 配置页同步 800ms 短超时快速重发、清帧换行与开机半行日志粘连容错
        self._run_node("""
          const env = loadPageInNode({htmlPath: HTML_PATH, mockPath: MOCK_PATH});
          try {
            const testApi = env.window.__wingieConfigTest;
            const mock = env.window.__wingieSerialMock;
            mock.clearWrites();
            mock.swallowNext("hello", 2);
            mock.setLogPrefixNext("control running on core ");
            const startedAt = Date.now();
            env.document.querySelector("#wg-connect").click();
            await waitFor(() => testApi.state().connected, "fast retry connect", 6000);
            const elapsed = Date.now() - startedAt;
            const hellos = mock.writes.filter((req) => req.op === "hello");
            assert.strictEqual(hellos.length, 3, `expected 3 hellos (2 swallowed + 1 ok), got ${hellos.length}`);
            assert(mock.snapshot().flushNewlines >= 3, `expected flush newlines before hellos, got ${mock.snapshot().flushNewlines}`);
            assert(elapsed < 4500, `800ms fast retry took too long: ${elapsed}ms`);
            testApi.stopPolling();
            env.document.querySelector("#wg-disconnect").click();
            await waitFor(() => !testApi.state().connected && !testApi.state().disconnecting, "disconnect");
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_p1_framing_recovery_and_handshake_disconnect_races(self):
        # P1-1 + P1-3 + P2-1 + P2-2:
        # 1) 握手期 FramingError 恢复 + '<' 前缀粘连帧 + 首包 invalid_json 重发；
        # 2) 200ms 退避窗内致命读错快速失败（不空转 10 秒报 hello timeout）；
        # 3) 握手退避窗内拔 USB：不提前解锁 Connect 按钮（防止旧 connect 拆毁新连接），且 close() 失败保留“串口未能释放”提示。
        self._run_node("""
          const env = loadPageInNode({htmlPath: HTML_PATH, mockPath: MOCK_PATH});
          try {
            const testApi = env.window.__wingieConfigTest;
            const mock = env.window.__wingieSerialMock;

            // 1) FramingError + invalid_json + '<' 前缀粘连帧
            mock.clearWrites();
            mock.swallowNext("hello", 1);
            env.document.querySelector("#wg-connect").click();
            await waitFor(() => mock.snapshot().opened && mock.writes.filter((req) => req.op === "hello").length === 1, "first hello sent");
            mock.injectReadError("FramingError", "baud switch");
            mock.failNext("hello", "invalid_json");
            mock.setLogPrefixNext("<noise<junk");
            await waitFor(() => testApi.state().connected, "connected after framing recovery", 6000);
            assert.strictEqual(mock.writes.filter((req) => req.op === "hello").length, 3);
            testApi.stopPolling();
            env.document.querySelector("#wg-disconnect").click();
            await waitFor(() => !testApi.state().connected && !testApi.state().disconnecting, "disconnect after recovery");

            // 2) 200ms 退避窗内致命 NetworkError 与纯 EOF（不置空 port.readable）：均快速失败且不空转
            mock.clearWrites();
            mock.swallowNext("hello", 1);
            const t0 = Date.now();
            env.document.querySelector("#wg-connect").click();
            await waitFor(() => mock.snapshot().opened && mock.writes.filter((req) => req.op === "hello").length === 1, "hello sent before backoff fault");
            await sleep(860);
            mock.injectReadError("NetworkError", "USB lost during backoff");
            await waitFor(() => !testApi.state().connecting, "connect finished after backoff fault", 3000);
            const elapsed = Date.now() - t0;
            assert.strictEqual(testApi.state().connected, false);
            assert.strictEqual(mock.snapshot().opened, false);
            assert(elapsed < 2500, `config backoff fault stalled: ${elapsed}ms`);
            assert(!env.document.querySelector("#wg-alert").textContent.includes("hello timeout"), env.document.querySelector("#wg-alert").textContent);

            mock.clearWrites();
            mock.swallowNext("hello", 1);
            const tEof = Date.now();
            env.document.querySelector("#wg-connect").click();
            await waitFor(() => mock.snapshot().opened && mock.writes.filter((req) => req.op === "hello").length === 1, "hello sent before pure eof");
            await sleep(860);
            mock.endReadableStream();
            await waitFor(() => !testApi.state().connecting, "connect finished after pure eof", 3000);
            assert(Date.now() - tEof < 2500, "config pure EOF stalled");
            assert.strictEqual(testApi.state().connected, false);
            assert.strictEqual(mock.snapshot().opened, false);

            // 3) 握手退避窗内触发 USB disconnect + close() 失败：disconnect 收尾时旧 connect() 仍在退避，
            // #wg-connect 必须保持禁用（无条件断言），最终收尾后保留“串口未能释放”
            const realRequestPort = env.window.navigator.serial.requestPort;
            let rejectClose = true;
            let origClose = null;
            env.window.navigator.serial.requestPort = async () => {
              const p = await realRequestPort();
              if (!origClose) {
                origClose = p.close.bind(p);
                p.close = async () => {
                  if (rejectClose) throw new Error("close stuck");
                  return origClose();
                };
              }
              return p;
            };
            mock.clearWrites();
            mock.swallowNext("hello", 1);
            env.document.querySelector("#wg-connect").click();
            await waitFor(() => mock.snapshot().opened && mock.writes.filter((req) => req.op === "hello").length === 1, "hello sent before usb unplug");
            await sleep(820);
            mock.dispatchSerialDisconnect();
            await waitFor(() => testApi.state().disconnectPromise !== null, "disconnect started during backoff", 1000);
            assert.strictEqual(testApi.state().connecting, true, "connect should still be in backoff");
            assert.strictEqual(env.document.querySelector("#wg-connect").disabled, true, "#wg-connect must stay disabled during disconnect in backoff");
            await waitFor(() => !testApi.state().connecting, "connect settled after usb unplug", 3000);
            assert.strictEqual(env.document.querySelector("#wg-connect").disabled, false);
            assert(env.document.querySelector("#wg-alert").textContent.includes("串口未能释放"), `lost leakedPort notice: ${env.document.querySelector("#wg-alert").textContent}`);
            rejectClose = false;
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_p1_hung_disconnect_timeout_does_not_deadlock(self):
        # Round 2 P1-A: 在途 disconnectPromise 挂起超 3s 时，connect() 不得在 catch 重入 disconnect() 死锁
        self._run_node("""
          const env = loadPageInNode({htmlPath: HTML_PATH, mockPath: MOCK_PATH});
          try {
            const testApi = env.window.__wingieConfigTest;
            const realReq = env.window.navigator.serial.requestPort;
            env.window.navigator.serial.requestPort = async () => {
              const p = await realReq();
              const origOpen = p.open.bind(p);
              p.open = async (opts) => {
                await origOpen(opts);
                const origGetReader = p.readable.getReader.bind(p.readable);
                p.readable.getReader = () => {
                  const r = origGetReader();
                  r.cancel = () => new Promise(() => {});
                  return r;
                };
              };
              return p;
            };
            env.document.querySelector("#wg-connect").click();
            await waitFor(() => testApi.state().connected, "connected");
            testApi.stopPolling();
            env.document.querySelector("#wg-disconnect").click(); // 挂起在 reader.cancel()
            await sleep(30);
            env.document.querySelector("#wg-connect").dispatchEvent(new env.window.Event("click"));
            await waitFor(() => testApi.state().connecting, "connect entered", 1000);
            await waitFor(() => !testApi.state().connecting, "connect exited after 3s timeout", 5000);
            assert.strictEqual(env.document.querySelector("#wg-connect").disabled, false);
            assert(env.document.querySelector("#wg-alert").textContent.includes("尚未完成"), env.document.querySelector("#wg-alert").textContent);
          } finally {
            env.cleanup();
          }
        """)


if __name__ == "__main__":
    unittest.main()
