from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
HTML_PATH = REPO_ROOT / "Tools/wingie_prod_test.html"
MOCK_PATH = REPO_ROOT / "tests/tools/wingie_prod_mock.js"
SHIM_PATH = REPO_ROOT / "tests/tools/node_dom_shim.js"


class DocumentParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.external_assets = []
        self.script_count = 0
        self.style_count = 0
        self.i18n_pairs = []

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
        if tag == "link" and values.get("href") and not values["href"].startswith("data:"):
            self.external_assets.append(values["href"])
        if "data-i18n-zh" in values or "data-i18n-en" in values:
            self.i18n_pairs.append((values.get("data-i18n-zh"), values.get("data-i18n-en")))


class WingieProdTestHtmlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = HTML_PATH.read_text(encoding="utf-8")
        cls.mock_source = MOCK_PATH.read_text(encoding="utf-8")
        cls.protocol_source = (REPO_ROOT / "Wingie2/serial_config_protocol.h").read_text(encoding="utf-8")
        cls.config_source = (REPO_ROOT / "Wingie2/serial_config.ino").read_text(encoding="utf-8")
        cls.response_source = (REPO_ROOT / "Wingie2/serial_response.h").read_text(encoding="utf-8")
        cls.main_source = (REPO_ROOT / "Wingie2/Wingie2.ino").read_text(encoding="utf-8")
        cls.control_source = (REPO_ROOT / "Wingie2/control.ino").read_text(encoding="utf-8")
        cls.parser = DocumentParser()
        cls.parser.feed(cls.source)

    def test_is_one_self_contained_document(self):
        external_scripts = [a for a in self.parser.external_assets if a.endswith(".js")]
        self.assertEqual(external_scripts, ["../nav.js"])
        self.assertEqual(self.parser.script_count, 2)
        self.assertEqual(self.parser.style_count, 1)
        self.assertEqual(self.parser.external_assets, ["../nav.js"])
        self.assertEqual(len(self.parser.ids), len(set(self.parser.ids)))
        self.assertEqual(self.source.count("<!-- WINGIE_PROD_TEST_MOCK -->"), 1)
        self.assertNotRegex(self.source, r"https?://")
        self.assertNotIn("WebSocket", self.source)
        self.assertNotIn("wss://", self.source)

    def test_bilingual_copy_is_complete(self):
        for chinese, english in self.parser.i18n_pairs:
            self.assertTrue(chinese and english, f"i18n pair incomplete: {chinese!r} / {english!r}")
        for fragment in ("1 · 刷机与连接", "刷入最新固件并连接", "仅连接（复测）", "2 · MIDI 输入检测", "3 · 控件监视", "4 · 音频 arp 音源（声卡）", "清零计数"):
            self.assertIn(fragment, self.source)
        for fragment in ("1 · Flash &amp; connect", "Install latest &amp; connect", "Connect only (retest)", "2 · MIDI input test", "3 · Control monitor", "4 · Audio arp source (sound card)", "Reset counts"):
            self.assertIn(fragment, self.source)
        # 原 1/2 区已合并为 1 区（全页 4 区），主按钮在左、日志框常驻展开、去重冗余状态节点
        self.assertEqual(self.source.count('<section class="wpt-section">'), 4)
        self.assertLess(self.source.index('id="wpt-flash"'), self.source.index('id="wpt-connect"'))
        self.assertIn('<div id="wpt-log" class="wpt-log"></div>', self.source)
        self.assertNotIn("<details", self.source)
        for removed_id in ("wpt-page-status", "wpt-serial-status", "wpt-flash-status", "wpt-version-status", "wpt-device-version", "wpt-progress-label"):
            self.assertNotIn(removed_id, self.source)

    def test_serial_protocol_matches_firmware(self):
        self.assertIn('"get_controls"', self.protocol_source)
        self.assertIn('strcmp(value, "get_controls")', self.protocol_source)
        self.assertIn("kOperationGetControls", self.protocol_source)
        self.assertIn("encodeControlCounts(", self.response_source)
        self.assertIn(r'op\":\"get_controls\"', self.response_source)
        self.assertIn(r'firmware\":\"%s', self.response_source)
        self.assertIn("encodeHello(", self.response_source)
        self.assertIn("WINGIE_FW_VERSION", self.main_source)
        self.assertIn("volatile uint16_t", self.main_source)
        for field in ("key", "mode_button", "oct_button", "source_switch", "pot"):
            self.assertIn(field, self.response_source)
        self.assertIn(r'"midi_rx\"', self.response_source)
        self.assertIn("request.reset", self.protocol_source)
        self.assertIn('parseBoolean(resetValue, request.reset', self.protocol_source)
        self.assertIn('request("get_controls")', self.source)
        self.assertIn('hello.firmware', self.source)
        self.assertIn("{reset: true}", self.source)

    def test_flash_guardrails_match_flasher_policy(self):
        for fragment in (
            "EXPECTED_CHIP = \"ESP32\"",
            "ESPTOOL_JS_VERSION = \"0.6.0\"",
            "NVS_OFFSET = 0x9000",
            "NVS_SIZE = 0x5000",
            "flash.mode !== \"dio\"",
            "flash.frequency !== \"80m\"",
            "flash.size !== \"4MB\"",
            "flash.eraseAll !== false",
            "preserve.name !== \"nvs\"",
            "manifest.parts.length !== EXPECTED_PARTS.length",
            "part.name === \"app\" && part.size > MAX_APP_SIZE",
            "BAUDRATE = 460800",
            "flashMode: \"dio\"",
            "flashFreq: \"80m\"",
            "flashSize: \"4MB\"",
            "eraseAll: false",
            "calculateMD5Hash: window.md5",
            "hardResetToApplication",
            "loader.main(\"default_reset\")",
        ):
            self.assertIn(fragment, self.source)

    def test_four_expected_parts_present(self):
        self.assertIn("{name: \"bootloader\", offset: 0x1000", self.source)
        self.assertIn("{name: \"partitions\", offset: 0x8000", self.source)
        self.assertIn("{name: \"boot_app0\", offset: 0xe000", self.source)
        self.assertIn("{name: \"app\", offset: 0x10000", self.source)

    def test_control_table_covers_all_34_controls(self):
        controls = set(re.findall(r'data-control="([^"]+)"', self.source))
        expected = set()
        for side in (0, 1):
            for index in range(12):
                expected.add(f"key:{side}:{index}")
        for index in range(2):
            expected.add(f"mode:{index}")
            expected.add(f"oct:0:{index}")
            expected.add(f"oct:1:{index}")
        expected.add("source")
        for index in range(3):
            expected.add(f"pot:{index}")
        self.assertEqual(controls, expected)
        self.assertNotIn("wpt-counts-finish", self.source)
        self.assertNotIn("finishCheck", self.source)
        self.assertNotIn("checkFinished", self.source)
        self.assertNotIn("wpt-counts-result", self.source)
        self.assertIn('cell.dataset.state = count >= 1 ? "pass" : "fail"', self.source)
        self.assertIn("连接后自动开启监视", self.source)
        self.assertIn("实时变绿", self.source)

    def test_midi_test_threshold(self):
        self.assertIn("MIDI_PASS_THRESHOLD = 2", self.source)
        self.assertIn("state.midiRx - state.midiTestBaseline", self.source)

    def test_midi_send_test_uses_web_midi(self):
        self.assertIn('root.querySelector("#wpt-midi-device")', self.source)
        self.assertIn('root.querySelector("#wpt-midi-refresh")', self.source)
        self.assertIn('root.querySelector("#wpt-midi-send")', self.source)
        self.assertIn("navigator.requestMIDIAccess", self.source)
        self.assertIn("state.midiAccess.outputs.forEach", self.source)
        self.assertIn('output.send([0x90, pitch, 100])', self.source)
        self.assertIn('output.send([0x80, pitch, 0])', self.source)
        self.assertIn("MIDI_SEND_NOTES = [60, 64, 67, 72, 76]", self.source)
        self.assertIn("MIDI_SEND_ACCEPT_LOSS = 2", self.source)
        self.assertIn("state.midiRx - pending.baseline", self.source)
        self.assertIn("midiRefresh.addEventListener(\"click\", loadMidiAccess)", self.source)
        self.assertIn("midiSend.addEventListener(\"click\", sendMidiTestSequence)", self.source)
        self.assertIn('localStorage.getItem("wpt-midi-device")', self.source)

    def test_audio_arp_source_uses_web_audio(self):
        self.assertIn('root.querySelector("#wpt-audio-device")', self.source)
        self.assertIn('root.querySelector("#wpt-audio-start")', self.source)
        self.assertIn("navigator.mediaDevices.enumerateDevices", self.source)
        self.assertIn('device.kind === "audiooutput"', self.source)
        self.assertIn("context.setSinkId", self.source)
        self.assertIn("window.AudioContext || window.webkitAudioContext", self.source)
        self.assertIn("ARP_NOTES = [60, 64, 67, 72]", self.source)
        self.assertIn('oscillator.type = "triangle"', self.source)
        self.assertIn("noteToFrequency(pitch)", self.source)
        self.assertIn("context.createStereoPanner", self.source)
        self.assertIn('panner.pan.value = panValue === "left" ? -1 : 1', self.source)
        self.assertIn("state.audioTimer = window.setInterval(scheduleArpNote", self.source)
        self.assertIn("audioStart.addEventListener(\"click\", startArp)", self.source)
        self.assertIn("audioStop.addEventListener(\"click\", stopArp)", self.source)

    def test_version_comparison_handles_unknown_and_numeric(self):
        self.assertIn("function versionNumbers(", self.source)
        self.assertIn("function compareVersions(", self.source)
        self.assertIn("refreshVersionStatus(", self.source)

    def test_footer_text(self):
        self.assertIn("latest/ 目录", self.source)
        self.assertIn("latest/ directory", self.source)

    def test_inline_javascript_and_mock_parse(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        match = re.search(r"<script>(.*)</script>", self.source, re.DOTALL)
        self.assertIsNotNone(match)
        for command, source in (
            ([node, "--check", "-"], match.group(1)),
            ([node, "--check", str(MOCK_PATH)], None),
            ([node, "--check", str(SHIM_PATH)], None),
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

    def test_runtime_flash_failure_releases_port_and_classifies_wrong_chip(self):
        # B-23 + B-43: 刷机失败必须释放 transport 端口锁；错误芯片不得落入按住 BOOT 引导
        self._run_node("""
          for (const [scenario, expectedAlert, forbidBoot] of [
            ["wrong-chip", "错误芯片", true],
            ["boot-fail", "无法进入安装模式", false],
            ["md5-mismatch-once", "校验失败", false],
            ["write-fail-once", "无法进入安装模式", false]
          ]) {
            const env = loadPageInNode({
              htmlPath: HTML_PATH,
              mockPath: MOCK_PATH,
              url: `https://wingie.test/wingie_prod_test.html?scenario=${scenario}`
            });
            try {
              const page = env.window.__WINGIE_PROD_PAGE__;
              const mock = env.window.__WINGIE_PROD_MOCK__;
              await waitFor(() => page.snapshot().packageReady, "packageReady");
              await page.flash();
              const statusText = env.document.querySelector("#wpt-device-status").textContent;
              const alertText = env.document.querySelector("#wpt-alert").textContent;
              assert(statusText.includes("刷机失败"), `${scenario}: bad status ${statusText}`);
              assert(alertText.includes(expectedAlert), `${scenario}: bad alert ${alertText}`);
              if (forbidBoot) assert(!alertText.includes("BOOT"), `wrong-chip misled to BOOT: ${alertText}`);
              assert.strictEqual(mock.snapshot().transportOpen, false, `${scenario}: transport leaked`);
              assert(mock.snapshot().transportDisconnects >= 1, `${scenario}: disconnect not called`);
              // 释放后应可立即重连设备（不再报端口占用）
              env.setUrl("https://wingie.test/wingie_prod_test.html?scenario=current");
              await page.connect();
              assert.strictEqual(page.snapshot().connected, true, `${scenario}: reconnect failed after release`);
              await page.disconnect();
            } finally {
              env.cleanup();
            }
          }
        """)

    def test_runtime_disconnect_clears_state_and_midi_send_requires_connection(self):
        # B-25 + B-47: 断连清空设备级状态杜绝换机假通过；未连接禁用发送按钮；连接后自动开启控件监视；语言键统一 wg-lang
        self._run_node("""
          const env = loadPageInNode({
            htmlPath: HTML_PATH,
            mockPath: MOCK_PATH,
            storage: {"wpt-lang": "zh"},
            url: "https://wingie.test/wingie_prod_test.html?scenario=current"
          });
          try {
            const page = env.window.__WINGIE_PROD_PAGE__;
            const mock = env.window.__WINGIE_PROD_MOCK__;
            await waitFor(() => page.snapshot().packageReady, "packageReady");
            assert.strictEqual(env.document.querySelector("#wpt-device-status").textContent, "未连接");
            assert(env.document.querySelector("#wpt-package-status").textContent.includes("SHA-256"));

            // 未连接时加载 MIDI 设备，发送按钮仍必须禁用且 sendMidi 不应卡死
            await page.loadMidi();
            assert.strictEqual(env.document.querySelector("#wpt-midi-send").disabled, true);
            await page.sendMidi();
            assert.strictEqual(page.snapshot().midiSendActive, false);

            // 多次 loadMidi 不应叠加 statechange 监听，且移除与添加必须是同一函数引用
            const addedStateListeners = [];
            const removedStateListeners = [];
            mock.midiAccess.addEventListener = (t, fn) => { if (t === "statechange") addedStateListeners.push(fn); };
            mock.midiAccess.removeEventListener = (t, fn) => { if (t === "statechange") removedStateListeners.push(fn); };
            await page.loadMidi();
            await page.loadMidi();
            assert.strictEqual(addedStateListeners.length, 2);
            assert.strictEqual(removedStateListeners.length, 2);
            assert.strictEqual(typeof addedStateListeners[0], "function");
            assert.strictEqual(addedStateListeners[0], addedStateListeners[1]);
            assert.strictEqual(removedStateListeners[1], addedStateListeners[0]);

            // 连接 A 机：必须自动开启控件监视，无需手动勾选，直接写入计数即实时变绿
            mock.setDeviceVersion("v1.2.3");
            await page.connect();
            assert.strictEqual(env.document.querySelector("#wpt-midi-send").disabled, false);
            assert.strictEqual(page.snapshot().monitorActive, true, "monitor must auto-enable on connect");
            assert.strictEqual(env.document.querySelector("#wpt-monitor-toggle").checked, true);
            assert.strictEqual(env.document.querySelector("#wpt-counts-reset").disabled, false);
            mock.setCounts({key: {left: [2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]}, pot: [1, 0, 0]});
            mock.setMidi({midiRx: 5, note: {left: 64, right: 67}});
            await page.pollTick();
            assert.strictEqual(env.document.querySelector('[data-control="key:0:0"]').dataset.state, "pass");
            page.startMidiTest();
            assert.strictEqual(page.snapshot().midiTestActive, true);

            // 断开后全部设备级测试状态与 UI 必须复位
            await page.disconnect();
            const snap = page.snapshot();
            assert.strictEqual(snap.connected, false);
            assert.strictEqual(snap.deviceVersion, null);
            assert.strictEqual(snap.counts, null);
            assert.strictEqual(snap.monitorActive, false);
            assert.strictEqual(snap.midiRx, 0);
            assert.strictEqual(snap.midiTestActive, false);
            assert.strictEqual(snap.midiTestPassed, false);
            assert.strictEqual(snap.midiSendActive, false);
            assert.strictEqual(env.document.querySelector("#wpt-monitor-toggle").checked, false);
            assert.strictEqual(env.document.querySelector("#wpt-device-status").textContent, "未连接");
            assert.strictEqual(env.document.querySelector('[data-control="key:0:0"]').dataset.state, "fail");
            assert.strictEqual(env.document.querySelector('[data-control="key:0:0"] .wpt-cell-count').textContent, "0");
            assert.strictEqual(env.document.querySelector("#wpt-midi-send").disabled, true);

            // 旧固件不支持 get_controls 时必须自动关闭自动开启的控件监视并禁用清零
            mock.setLegacyFirmware(true);
            await page.connect();
            assert.strictEqual(page.snapshot().monitorActive, true);
            await page.pollTick();
            assert.strictEqual(page.snapshot().monitorActive, false, "legacy firmware must disable auto-enabled monitor");
            assert.strictEqual(env.document.querySelector("#wpt-monitor-toggle").checked, false);
            assert.strictEqual(env.document.querySelector("#wpt-monitor-toggle").disabled, true);
            assert.strictEqual(env.document.querySelector("#wpt-counts-reset").disabled, true);
            assert.strictEqual(env.document.querySelector("#wpt-counts-status").textContent, "");
            mock.setLegacyFirmware(false);
            await page.disconnect();

            // P1-1 回归：连接态且全部动态状态胶囊与结果文本有值时切换英文，必须全量翻英文无中文残留
            await page.connect();
            await page.loadMidi();
            await page.sendMidi();
            await page.pollTick();
            page.startMidiTest();
            await page.loadAudio();
            await page.startArp();
            env.document.querySelector("#wpt-language").click();
            assert.strictEqual(env.localStorage.getItem("wg-lang"), "en");
            assert.strictEqual(env.localStorage.getItem("wpt-lang"), null);
            for (const selector of [
              "#wpt-device-status",
              "#wpt-package-status",
              "#wpt-counts-status",
              "#wpt-midi-send-status",
              "#wpt-midi-send-result",
              "#wpt-midi-status",
              "#wpt-audio-status"
            ]) {
              const text = env.document.querySelector(selector).textContent;
              assert(text.length > 0, `${selector} unexpectedly empty in English mode`);
              assert(!/[一-龥]/.test(text), `${selector} leaked Chinese after language switch: ${text}`);
            }
            await page.stopArp();
            await page.disconnect();
            assert.strictEqual(env.document.querySelector("#wpt-device-status").textContent, "Not connected");
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_version_compare_and_audio_arp_speed_and_mic_cleanup(self):
        # B-44 + B-45 + B-46: 单段/预发布版本比较；Arp 速度滑块即时重建 timer；getUserMedia 停掉麦克风 track
        self._run_node("""
          const env = loadPageInNode({
            htmlPath: HTML_PATH,
            mockPath: MOCK_PATH,
            url: "https://wingie.test/wingie_prod_test.html?scenario=current"
          });
          try {
            const page = env.window.__WINGIE_PROD_PAGE__;
            const mock = env.window.__WINGIE_PROD_MOCK__;
            await waitFor(() => page.snapshot().packageReady, "packageReady");

            // B-44: 通过真实 UI 验证单段版本、预发布版本及前导空白版本比较（latest 为 v9.9.9-test）
            for (const [ver, expectedSubstring] of [
              ["v9.9.9-test", "已是最新"],
              [" v9.9.9-test ", "已是最新"],
              ["v9.9.9", "比最新包"],
              ["v10", "比最新包"],
              ["v9.9.9-rc1", "可更新"],
              ["v4", "可更新"],
              ["dev", "可更新"]
            ]) {
              mock.setDeviceVersion(ver);
              await page.connect();
              const status = env.document.querySelector("#wpt-device-status").textContent;
              assert(status.includes(expectedSubstring), `${ver} vs v9.9.9-test -> expected "${expectedSubstring}", got "${status}"`);
              await page.disconnect();
            }

            // B-46: loadAudio 调用 getUserMedia 后必须立即 stop() track
            mock.audio.events.length = 0;
            await page.loadAudio();
            assert(mock.audio.events.some((e) => e.type === "getusermedia"), "getUserMedia not called");
            assert(mock.audio.events.some((e) => e.type === "track-stop"), "MediaStream track was leaked");

            // B-45: Arp 播放期间拖动速度滑块立即重建 interval
            const speed = env.document.querySelector("#wpt-audio-speed");
            speed.value = "250";
            env.intervalLog.length = 0;
            await page.startArp();
            assert.strictEqual(page.snapshot().audioPlaying, true);
            const firstInterval = env.intervalLog.find((item) => item.ms === 250);
            assert(firstInterval && !firstInterval.cleared, "initial 250ms arp interval missing");
            speed.value = "600";
            speed.dispatchEvent(new env.window.Event("input", {bubbles: true}));
            assert.strictEqual(env.document.querySelector("#wpt-audio-speed-value").textContent, "600");
            assert.strictEqual(firstInterval.cleared, true, "old arp interval was not cleared");
            const secondInterval = env.intervalLog.find((item) => item.ms === 600 && !item.cleared);
            assert(secondInterval, "new 600ms arp interval was not created");
            await page.stopArp();
            assert.strictEqual(secondInterval.cleared, true, "arp interval not cleared on stop");
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_disconnect_then_immediate_flash_and_leaked_port_guard(self):
        # Round 1 复审回归: 点“断开”后立刻点“一键刷入最新固件”必须等在途 disconnectPromise，不撞端口锁；
        # 存在未释放 leakedPort 时先重试关闭，仍无法释放时直接提示刷新页面而非继续 requestPort
        self._run_node("""
          const env = loadPageInNode({
            htmlPath: HTML_PATH,
            mockPath: MOCK_PATH,
            url: "https://wingie.test/wingie_prod_test.html?scenario=current"
          });
          try {
            const page = env.window.__WINGIE_PROD_PAGE__;
            const mock = env.window.__WINGIE_PROD_MOCK__;
            await waitFor(() => page.snapshot().packageReady, "packageReady");

            env.document.querySelector("#wpt-connect").click();
            await waitFor(() => page.snapshot().connected, "connected");
            mock.esptoolLog.length = 0;

            // 自然产线手势：点断开后同 tick 立即点刷机（刷完后应自动重连）
            env.document.querySelector("#wpt-disconnect").click();
            env.document.querySelector("#wpt-flash").click();
            await waitFor(() => !page.snapshot().busy && page.snapshot().connected && mock.snapshot().esptoolLog.filter((e) => e.type === "write").length === 4, "flash and auto-reconnect after immediate disconnect", 6000);
            const statusText = env.document.querySelector("#wpt-device-status").textContent;
            const alertText = env.document.querySelector("#wpt-alert").textContent;
            assert(statusText.includes("已是最新"), `expected up-to-date status, got status=${statusText}, alert=${alertText}`);
            assert(alertText.includes("刷机完成") && alertText.includes("自动连接"), `disconnect handler clobbered flash alert: ${alertText}`);
            assert.strictEqual(page.snapshot().deviceVersion, "v9.9.9-test");
            assert.strictEqual(page.snapshot().monitorActive, true);
            assert.strictEqual(mock.snapshot().transportOpen, false);
            await page.disconnect();

            // 模拟 port.close() 持续失败留下 leakedPort：flashFirmware 必须拒绝继续 requestPort 并提示刷新页面
            const realRequestPort = env.window.navigator.serial.requestPort;
            let requestPortCalls = 0;
            let rejectClose = true;
            let origClose = null;
            env.window.navigator.serial.requestPort = async () => {
              requestPortCalls += 1;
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
            await page.connect();
            assert.strictEqual(page.snapshot().connected, true);
            await page.disconnect();
            const callsBeforeFlash = requestPortCalls;
            await page.flash();
            assert.strictEqual(requestPortCalls, callsBeforeFlash, "flash called requestPort while leakedPort remained stuck");
            assert(env.document.querySelector("#wpt-alert").textContent.includes("串口未能释放"), env.document.querySelector("#wpt-alert").textContent);

            // 当 leakedPort 可恢复关闭后，flashFirmware 应自动关闭、刷完 4 段并自动重连
            rejectClose = false;
            mock.esptoolLog.length = 0;
            await page.flash();
            assert.strictEqual(mock.snapshot().esptoolLog.filter((e) => e.type === "write").length, 4);
            assert(env.document.querySelector("#wpt-device-status").textContent.includes("已是最新"));
            assert.strictEqual(page.snapshot().connected, true);
            await page.disconnect();
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_hello_fast_retry_and_prefixed_frame_recovery(self):
        # 产测页 hello 首包/次包丢失须以 800ms 短超时快速重发，并兼容清帧换行与开机半行日志粘连
        self._run_node("""
          const env = loadPageInNode({
            htmlPath: HTML_PATH,
            mockPath: MOCK_PATH,
            url: "https://wingie.test/wingie_prod_test.html?scenario=current"
          });
          try {
            const page = env.window.__WINGIE_PROD_PAGE__;
            const mock = env.window.__WINGIE_PROD_MOCK__;
            await waitFor(() => page.snapshot().packageReady, "packageReady");

            mock.clearWrites();
            mock.setDeviceVersion("v4.31");
            mock.swallowNext("hello", 2);
            mock.setLogPrefixNext("control running on core ");
            const startedAt = Date.now();
            await page.connect();
            const elapsed = Date.now() - startedAt;
            assert.strictEqual(page.snapshot().connected, true, "connect failed after two swallowed hellos");
            assert.strictEqual(page.snapshot().deviceVersion, "v4.31");
            const hellos = mock.writes.filter((req) => req.op === "hello");
            assert.strictEqual(hellos.length, 3, `expected 3 hellos (2 swallowed + 1 ok), got ${hellos.length}`);
            assert(mock.snapshot().flushNewlines >= 3, `expected flush newlines before hellos, got ${mock.snapshot().flushNewlines}`);
            assert(elapsed < 4500, `800ms fast retry took too long: ${elapsed}ms`);
            await page.disconnect();
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_flash_reuses_connected_port_and_auto_reconnects(self):
        # 1) 已连接状态点刷机：复用原串口零额外 requestPort，刷完后直接自动连回并识别新版；
        # 2) 未连接状态直接点刷机：弹一次 requestPort，扛过刷后短暂 open 占用与首包丢帧，自动连回；
        # 3) 自动重连失败或未确认复位时，保留“刷机完成”状态不误报“刷机失败”。
        self._run_node("""
          const env = loadPageInNode({
            htmlPath: HTML_PATH,
            mockPath: MOCK_PATH,
            url: "https://wingie.test/wingie_prod_test.html?scenario=current"
          });
          try {
            const page = env.window.__WINGIE_PROD_PAGE__;
            const mock = env.window.__WINGIE_PROD_MOCK__;
            await waitFor(() => page.snapshot().packageReady, "packageReady");

            // 场景 A：已连接旧版 -> 一键刷机（常规刷机不弹 confirm）-> 零额外 requestPort + 自动重连并自动开监视
            let confirmCalls = [];
            env.window.confirm = (msg) => { confirmCalls.push(msg); return false; };
            mock.resetRequestPortCount();
            mock.setDeviceVersion("v4.20");
            await page.connect();
            assert.strictEqual(mock.snapshot().requestPortCount, 1);
            assert(env.document.querySelector("#wpt-device-status").textContent.includes("可更新"));

            mock.esptoolLog.length = 0;
            mock.swallowNext("hello", 1);
            await page.flash();
            assert.strictEqual(confirmCalls.length, 0, "regular flash to latest must not trigger confirm dialog");
            assert.strictEqual(mock.snapshot().requestPortCount, 1, "connected flash + auto-reconnect must not re-open serial picker");
            assert.strictEqual(mock.snapshot().esptoolLog.filter((e) => e.type === "write").length, 4);
            assert.strictEqual(page.snapshot().connected, true, "did not auto-reconnect after flash");
            assert.strictEqual(page.snapshot().monitorActive, true, "monitor must auto-enable after post-flash reconnect");
            assert.strictEqual(page.snapshot().deviceVersion, "v9.9.9-test");
            assert(env.document.querySelector("#wpt-device-status").textContent.includes("已是最新"));
            assert.strictEqual(env.document.querySelector("#wpt-device-status").dataset.state, "pass");

            // 已连接同版本重刷：不弹 confirm、零额外 requestPort，直接复用原串口刷完并自动重连
            mock.esptoolLog.length = 0;
            await page.flash();
            assert.strictEqual(confirmCalls.length, 0, "same-version flash must not trigger confirm dialog");
            assert.strictEqual(mock.snapshot().requestPortCount, 1, "same-version connected flash must reuse port");
            assert.strictEqual(mock.snapshot().esptoolLog.filter((e) => e.type === "write").length, 4);
            assert.strictEqual(page.snapshot().connected, true);
            await page.disconnect();

            // 降级场景：已连接比 latest 更新的版本 -> 必须弹 confirm，拒绝时中止、确认时执行刷机并自动重连
            mock.setDeviceVersion("v10.0.0");
            await page.connect();
            mock.esptoolLog.length = 0;
            await page.flash();
            assert.strictEqual(confirmCalls.length, 1, "downgrade flash must trigger confirm dialog");
            assert(confirmCalls[0].includes("降级"), confirmCalls[0]);
            assert.strictEqual(mock.snapshot().esptoolLog.filter((e) => e.type === "write").length, 0, "cancelled downgrade still wrote flash");
            env.window.confirm = (msg) => { confirmCalls.push(msg); return true; };
            await page.flash();
            assert.strictEqual(confirmCalls.length, 2, "accepted downgrade confirm not recorded");
            assert.strictEqual(mock.snapshot().esptoolLog.filter((e) => e.type === "write").length, 4);
            assert.strictEqual(page.snapshot().connected, true);
            assert.strictEqual(page.snapshot().deviceVersion, "v9.9.9-test");
            await page.disconnect();
            env.window.confirm = () => true;

            // P1-2 回归：connect() 等待在途 disconnectPromise 期间，以及已连接刷机预断连期间，
            // disconnect() 不得把 #wpt-device-status 覆写为“未连接”
            await page.connect();
            let observedStatusDuringBusyDisconnect = null;
            const origReqPortForBusy = env.window.navigator.serial.requestPort;
            env.window.navigator.serial.requestPort = async () => {
              observedStatusDuringBusyDisconnect = {
                state: env.document.querySelector("#wpt-device-status").dataset.state,
                text: env.document.querySelector("#wpt-device-status").textContent
              };
              return origReqPortForBusy();
            };
            const slowDisconnect = page.disconnect();
            const busyReconnect = page.connect();
            await Promise.all([slowDisconnect, busyReconnect]);
            env.window.navigator.serial.requestPort = origReqPortForBusy;
            assert.strictEqual(observedStatusDuringBusyDisconnect.state, "working", `disconnect clobbered connecting status: ${JSON.stringify(observedStatusDuringBusyDisconnect)}`);
            assert(!observedStatusDuringBusyDisconnect.text.includes("未连接"), `disconnect clobbered connecting text: ${observedStatusDuringBusyDisconnect.text}`);
            await page.disconnect();

            // 场景 B：未连接直接点刷机 -> 不弹 confirm、弹 1 次口 -> 扛过 1 次瞬时 open NetworkError + 1 次丢包 -> 自动连回并开启监视
            confirmCalls = [];
            env.window.confirm = (msg) => { confirmCalls.push(msg); return false; };
            mock.resetRequestPortCount();
            mock.setDeviceVersion("v4.10");
            mock.setNextOpenFailures(1, "NetworkError");
            mock.swallowNext("hello", 1);
            await page.flash();
            assert.strictEqual(confirmCalls.length, 0, "disconnected flash must not trigger confirm dialog");
            assert.strictEqual(mock.snapshot().requestPortCount, 1, "disconnected flash + auto-reconnect must prompt once");
            assert.strictEqual(page.snapshot().connected, true);
            assert.strictEqual(page.snapshot().monitorActive, true);
            assert.strictEqual(page.snapshot().deviceVersion, "v9.9.9-test");
            await page.disconnect();

            // 场景 C：自动重连已 open 串口但 helloWhenReady 期间读流致命中断 -> 必须真正释放打开的串口且保留“刷机完成”
            mock.clearWrites();
            mock.swallowNext("hello", 1);
            const flashWithOpenedFail = page.flash();
            await waitFor(() => mock.snapshot().opened && mock.writes.filter((req) => req.op === "hello").length >= 1, "post-flash port opened and hello sent", 5000);
            mock.injectReadError("NetworkError", "Cable lost during post-flash hello");
            await flashWithOpenedFail;
            assert.strictEqual(page.snapshot().connected, false);
            assert.strictEqual(page.snapshot().portReleased, true);
            assert.strictEqual(mock.snapshot().opened, false, "opened port leaked after post-flash hello failure");
            assert.strictEqual(env.document.querySelector("#wpt-device-status").dataset.state, "warning");
            assert(env.document.querySelector("#wpt-device-status").textContent.includes("刷机完成"));
            assert.strictEqual(env.document.querySelector("#wpt-alert").dataset.kind, "warning");
            assert(env.document.querySelector("#wpt-alert").textContent.includes("刷机完成，但自动连接失败"));

            // 场景 D：硬件复位未确认 -> 不做自动重连，保留“刷机完成”并提示拔插 USB
            mock.setFailReset(true);
            await page.flash();
            mock.setFailReset(false);
            assert.strictEqual(page.snapshot().connected, false);
            assert.strictEqual(mock.snapshot().opened, false);
            assert.strictEqual(env.document.querySelector("#wpt-device-status").dataset.state, "warning");
            assert(env.document.querySelector("#wpt-device-status").textContent.includes("刷机完成"));
            assert.strictEqual(env.document.querySelector("#wpt-alert").dataset.kind, "warning");
            assert(env.document.querySelector("#wpt-alert").textContent.includes("拔插 USB"));
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_p1_serial_framing_recovery_and_backoff_abort(self):
        # P1-1 + P2-1 + P2-2:
        # 1) 握手期遇到 ESP32 切波特率触发的 FramingError 必须重建 reader 恢复并连上；
        # 2) <garbage<{"v":1,...} 前缀带 < 的粘连帧与残留半帧触发的首包 invalid_json 均须恢复；
        # 3) 200ms 退避睡眠窗内发生致命读错或无异常 EOF 必须快速退出，不得空转 10 秒报 hello timeout。
        self._run_node("""
          const env = loadPageInNode({
            htmlPath: HTML_PATH,
            mockPath: MOCK_PATH,
            url: "https://wingie.test/wingie_prod_test.html?scenario=current"
          });
          try {
            const page = env.window.__WINGIE_PROD_PAGE__;
            const mock = env.window.__WINGIE_PROD_MOCK__;
            await waitFor(() => page.snapshot().packageReady, "packageReady");

            // 1) FramingError 恢复 + 带 '<' 前缀的粘连帧 + 首包 invalid_json 重发
            mock.clearWrites();
            mock.setDeviceVersion("v4.31");
            mock.swallowNext("hello", 1);
            const connectTask = page.connect();
            await waitFor(() => mock.snapshot().opened && mock.writes.filter((req) => req.op === "hello").length === 1, "first hello sent");
            mock.injectReadError("FramingError", "74880->115200 baud transition");
            mock.failNext("hello", "invalid_json");
            mock.setLogPrefixNext("<noise<junk");
            await connectTask;
            assert.strictEqual(page.snapshot().connected, true, "did not recover after FramingError + invalid_json + < prefix");
            assert.strictEqual(page.snapshot().deviceVersion, "v4.31");
            assert.strictEqual(mock.writes.filter((req) => req.op === "hello").length, 3);
            await page.disconnect();

            // 2) 200ms 退避窗内收到致命 NetworkError：快速失败而非空转 10s
            mock.clearWrites();
            mock.swallowNext("hello", 1);
            const t0 = Date.now();
            const failTask = page.connect();
            await waitFor(() => mock.snapshot().opened && mock.writes.filter((req) => req.op === "hello").length === 1, "first hello sent before backoff fault");
            await sleep(860); // 落在 800ms 超时后的 200ms 退避窗口内
            mock.injectReadError("NetworkError", "USB lost during backoff");
            await failTask;
            const elapsed = Date.now() - t0;
            assert.strictEqual(page.snapshot().connected, false);
            assert.strictEqual(mock.snapshot().opened, false);
            assert(elapsed < 2500, `backoff fatal error stalled instead of failing fast: ${elapsed}ms`);
            assert(!env.document.querySelector("#wpt-alert").textContent.includes("hello timeout"), `misreported timeout: ${env.document.querySelector("#wpt-alert").textContent}`);

            // 3) 200ms 退避窗内发生无异常 readable EOF（port.readable 保持非 null）：必须跳出外层循环、零空转且快速退出
            mock.clearWrites();
            mock.swallowNext("hello", 1);
            const t1 = Date.now();
            const eofTask = page.connect();
            await waitFor(() => mock.snapshot().opened && mock.writes.filter((req) => req.op === "hello").length === 1, "first hello sent before eof");
            await sleep(860);
            mock.endReadableStream();
            await eofTask;
            const eofElapsed = Date.now() - t1;
            assert.strictEqual(page.snapshot().connected, false);
            assert.strictEqual(mock.snapshot().opened, false);
            assert(eofElapsed < 2500, `backoff EOF stalled: ${eofElapsed}ms`);
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_p1_hung_disconnect_timeout_does_not_deadlock(self):
        # Round 2 P1-A + P2-1: 在途 disconnectPromise 挂起超 3s 时，connect() 与 flash() 均不得在 catch 重入
        # disconnect() 死锁，必须释放 busy 并在 alert 中提示“尚未完成”（不得误导按 BOOT 键）。
        self._run_node("""
          const env = loadPageInNode({
            htmlPath: HTML_PATH,
            mockPath: MOCK_PATH,
            url: "https://wingie.test/wingie_prod_test.html?scenario=current"
          });
          try {
            const page = env.window.__WINGIE_PROD_PAGE__;
            await waitFor(() => page.snapshot().packageReady, "packageReady");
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
            await page.connect();
            page.disconnect(); // 挂起在 reader.cancel()
            await sleep(30);
            await page.connect();
            assert.strictEqual(page.snapshot().busy, false, "connect wedged busy on hung disconnect");
            assert(env.document.querySelector("#wpt-alert").textContent.includes("尚未完成"));
            await page.flash();
            assert.strictEqual(page.snapshot().busy, false, "flash wedged busy on hung disconnect");
            const flashAlert = env.document.querySelector("#wpt-alert").textContent;
            assert(flashAlert.includes("尚未完成") && !flashAlert.includes("BOOT"), flashAlert);
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_p1_transport_lock_recovery_and_usb_disconnect_races(self):
        # P1-2 + P1-3 + P1-4:
        # 1) esptool Transport.disconnect 持 reader 锁等待解锁 -> releaseFlashTransport 主动 cancel 解锁并自动重连；
        # 2) Transport.disconnect 彻底挂死 -> 有界超时后释放 state.busy、记录 leakedPort 并提示刷新，不卡死页面；
        # 3) 刷后等待窗内真实触发 navigator.serial disconnect 事件 -> 中止重连、不泄漏端口、保持“刷机完成”；
        # 4) 握手退避窗内拔 USB 且 close() 失败 -> 外层报错必须保留“串口未能释放”提示；
        # 5) 断连过渡期点刷机 -> 旧 disconnect 回调不得覆盖刷机 alert。
        self._run_node("""
          // Part 1: transport 持 reader 锁恢复 + 刷后等待窗拔 USB + 断连过渡期点刷机 + 退避窗拔 USB 保留 leakedPort 提示
          const env = loadPageInNode({
            htmlPath: HTML_PATH,
            mockPath: MOCK_PATH,
            url: "https://wingie.test/wingie_prod_test.html?scenario=current"
          });
          try {
            const page = env.window.__WINGIE_PROD_PAGE__;
            const mock = env.window.__WINGIE_PROD_MOCK__;
            await waitFor(() => page.snapshot().packageReady, "packageReady");

            // 1) Transport.disconnect 持 reader 锁阻塞 -> watchdog 主动 cancel 解锁并顺利自动重连
            mock.setTransportDisconnectBehavior({holdReaderLock: true});
            await page.flash();
            assert.strictEqual(page.snapshot().busy, false);
            assert.strictEqual(page.snapshot().connected, true, "failed to unlock reader and auto-reconnect");
            assert.strictEqual(page.snapshot().deviceVersion, "v9.9.9-test");

            // 2) 刷后冷却窗内收到真实 USB disconnect 事件 -> 不再重连，保持“刷机完成”+ warning
            mock.esptoolLog.length = 0;
            const flashAbortTask = page.flash();
            await waitFor(() => mock.snapshot().esptoolLog.some((e) => e.type === "disconnect"), "transport disconnected");
            mock.dispatchSerialDisconnect();
            await flashAbortTask;
            assert.strictEqual(page.snapshot().busy, false);
            assert.strictEqual(page.snapshot().connected, false);
            assert.strictEqual(mock.snapshot().opened, false);
            assert.strictEqual(env.document.querySelector("#wpt-device-status").dataset.state, "warning");
            assert(env.document.querySelector("#wpt-device-status").textContent.includes("刷机完成"));
            assert.strictEqual(env.document.querySelector("#wpt-alert").dataset.kind, "warning");
            assert(env.document.querySelector("#wpt-alert").textContent.includes("刷机完成，但自动连接失败"));

            // 3) 握手退避窗内拔 USB 且 port.close() 失败 -> 外层告警必须包含“串口未能释放”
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
            const leakConnect = page.connect();
            await waitFor(() => mock.snapshot().opened && mock.writes.filter((req) => req.op === "hello").length === 1, "hello sent before leak disconnect");
            await sleep(840);
            mock.dispatchSerialDisconnect();
            await leakConnect;
            assert.strictEqual(page.snapshot().connected, false);
            assert(env.document.querySelector("#wpt-alert").textContent.includes("串口未能释放"), `lost leakedPort notice: ${env.document.querySelector("#wpt-alert").textContent}`);
            rejectClose = false;
          } finally {
            env.cleanup();
          }

          // Part 2: Transport.disconnect 彻底挂死 -> 必须有界超时返回并释放 busy，不得永久卡死
          const envHang = loadPageInNode({
            htmlPath: HTML_PATH,
            mockPath: MOCK_PATH,
            url: "https://wingie.test/wingie_prod_test.html?scenario=current"
          });
          try {
            const page = envHang.window.__WINGIE_PROD_PAGE__;
            const mock = envHang.window.__WINGIE_PROD_MOCK__;
            await waitFor(() => page.snapshot().packageReady, "packageReady hang");
            mock.setTransportDisconnectBehavior({hang: true});
            const t0 = Date.now();
            await page.flash();
            const elapsed = Date.now() - t0;
            assert.strictEqual(page.snapshot().busy, false, "state.busy wedged after hanging transport.disconnect");
            assert.strictEqual(page.snapshot().connected, false);
            assert(elapsed < 4500, `bounded disconnect timeout exceeded: ${elapsed}ms`);
            assert.strictEqual(envHang.document.querySelector("#wpt-device-status").dataset.state, "warning");
            assert(envHang.document.querySelector("#wpt-device-status").textContent.includes("刷机完成"));
            assert(envHang.document.querySelector("#wpt-alert").textContent.includes("未能释放"), envHang.document.querySelector("#wpt-alert").textContent);
          } finally {
            envHang.cleanup();
          }
        """)


if __name__ == "__main__":
    unittest.main()
