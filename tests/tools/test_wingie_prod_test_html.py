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
        for fragment in ("串口与固件版本", "一键刷入最新固件", "MIDI 输入检测", "控件监视", "清零计数"):
            self.assertIn(fragment, self.source)
        for fragment in ("Serial &amp; firmware version", "Install latest firmware", "MIDI input test", "Control monitor", "Reset counts"):
            self.assertIn(fragment, self.source)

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
        self.assertIn("格子全部为红", self.source)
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
              const statusText = env.document.querySelector("#wpt-flash-status").textContent;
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
        # B-25 + B-47: 断连清空设备级状态杜绝换机假通过；未连接禁用发送按钮；初始 progressLabel 非空；语言键统一 wg-lang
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
            assert.strictEqual(env.document.querySelector("#wpt-progress-label").textContent, "待机");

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

            // 连接 A 机并写入控件计数与 MIDI 测试态
            mock.setDeviceVersion("v1.2.3");
            await page.connect();
            assert.strictEqual(env.document.querySelector("#wpt-midi-send").disabled, false);
            page.setMonitor(true);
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
            assert.strictEqual(env.document.querySelector("#wpt-device-version").textContent, "—");
            assert.strictEqual(env.document.querySelector('[data-control="key:0:0"]').dataset.state, "fail");
            assert.strictEqual(env.document.querySelector('[data-control="key:0:0"] .wpt-cell-count').textContent, "0");
            assert.strictEqual(env.document.querySelector("#wpt-midi-send").disabled, true);

            // 切换语言写 wg-lang 并清旧 wpt-lang
            env.document.querySelector("#wpt-language").click();
            assert.strictEqual(env.localStorage.getItem("wg-lang"), "en");
            assert.strictEqual(env.localStorage.getItem("wpt-lang"), null);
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
              ["v9.9.9", "更新"],
              ["v10", "更新"],
              ["v9.9.9-rc1", "可更新"],
              ["v4", "可更新"],
              ["dev", "可更新"]
            ]) {
              mock.setDeviceVersion(ver);
              await page.connect();
              const status = env.document.querySelector("#wpt-version-status").textContent;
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

            // 自然产线手势：点断开后同 tick 立即点刷机
            env.document.querySelector("#wpt-disconnect").click();
            env.document.querySelector("#wpt-flash").click();
            await waitFor(() => !page.snapshot().busy && mock.snapshot().esptoolLog.filter((e) => e.type === "write").length === 4, "flash after immediate disconnect");
            const statusText = env.document.querySelector("#wpt-flash-status").textContent;
            const alertText = env.document.querySelector("#wpt-alert").textContent;
            assert(statusText.includes("刷机完成"), `expected flash success, got status=${statusText}, alert=${alertText}`);
            assert(alertText.includes("刷机完成"), `disconnect handler clobbered flash alert: ${alertText}`);
            assert.strictEqual(mock.snapshot().transportOpen, false);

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

            // 当 leakedPort 可恢复关闭后，flashFirmware 应自动关闭并正常刷完 4 段
            rejectClose = false;
            mock.esptoolLog.length = 0;
            await page.flash();
            assert.strictEqual(mock.snapshot().esptoolLog.filter((e) => e.type === "write").length, 4);
            assert(env.document.querySelector("#wpt-flash-status").textContent.includes("刷机完成"));
          } finally {
            env.cleanup();
          }
        """)


if __name__ == "__main__":
    unittest.main()
