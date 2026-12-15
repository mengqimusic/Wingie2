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
        for fragment in (
            "1 · 刷机与连接",
            "刷入最新固件并连接",
            "仅连接（复测）",
            "2 · 自动检测（MIDI · 音频 · 双麦）",
            "开始自动检测",
            "3 · 控件监视",
            "清零计数",
        ):
            self.assertIn(fragment, self.source)
        for fragment in (
            "1 · Flash &amp; connect",
            "Install latest &amp; connect",
            "Connect only (retest)",
            "2 · Automated test (MIDI · Audio · Mics)",
            "Start auto test",
            "3 · Control monitor",
            "Reset counts",
        ):
            self.assertIn(fragment, self.source)
        # 全页 3 区：1 刷机连接、2 一键自动检测（合并原 MIDI 与音频）、3 手动控件监视
        self.assertEqual(self.source.count('<section class="wpt-section">'), 3)
        self.assertLess(self.source.index('id="wpt-flash"'), self.source.index('id="wpt-connect"'))
        self.assertIn('<div id="wpt-log" class="wpt-log"></div>', self.source)
        self.assertNotIn("<details", self.source)
        # 手动 arp 音源与外部 MIDI 监听已移除，防止冗余控件
        for removed_id in (
            "wpt-page-status",
            "wpt-serial-status",
            "wpt-flash-status",
            "wpt-version-status",
            "wpt-device-version",
            "wpt-progress-label",
            "wpt-audio-start",
            "wpt-audio-speed",
            "wpt-audio-pan",
            "wpt-midi-start",
            "wpt-midi-stop",
        ):
            self.assertNotIn(removed_id, self.source)

    def test_serial_protocol_matches_firmware(self):
        for op in ("get_controls", "get_settings", "set_param", "status"):
            self.assertIn(f'"{op}"', self.protocol_source)
            self.assertIn(f'request("{op}"', self.source)
        self.assertIn('strcmp(value, "get_controls")', self.protocol_source)
        self.assertIn("kOperationGetControls", self.protocol_source)
        self.assertIn("encodeControlCounts(", self.response_source)
        self.assertIn("encodeSettings(", self.response_source)
        self.assertIn(r'op\":\"get_controls\"', self.response_source)
        self.assertIn(r'firmware\":\"%s', self.response_source)
        self.assertIn("encodeHello(", self.response_source)
        self.assertIn("WINGIE_FW_VERSION", self.main_source)
        self.assertIn("volatile uint16_t", self.main_source)
        for field in ("key", "mode_button", "oct_button", "source_switch", "pot"):
            self.assertIn(field, self.response_source)
        self.assertIn(r'"midi_rx\"', self.response_source)
        self.assertIn("request.reset", self.protocol_source)
        self.assertIn("parseBoolean(resetValue, request.reset", self.protocol_source)
        self.assertIn("hello.firmware", self.source)
        self.assertIn("{reset: true}", self.source)
        # 产测页绝不主动调用 save 写 NVS
        self.assertNotIn('request("save"', self.source)

    def test_flash_guardrails_match_flasher_policy(self):
        for fragment in (
            'EXPECTED_CHIP = "ESP32"',
            'ESPTOOL_JS_VERSION = "0.6.0"',
            "NVS_OFFSET = 0x9000",
            "NVS_SIZE = 0x5000",
            'flash.mode !== "dio"',
            'flash.frequency !== "80m"',
            'flash.size !== "4MB"',
            "flash.eraseAll !== false",
            'preserve.name !== "nvs"',
            "manifest.parts.length !== EXPECTED_PARTS.length",
            'part.name === "app" && part.size > MAX_APP_SIZE',
            "BAUDRATE = 460800",
            'flashMode: "dio"',
            'flashFreq: "80m"',
            'flashSize: "4MB"',
            "eraseAll: false",
            "calculateMD5Hash: window.md5",
            "hardResetToApplication",
            'loader.main("default_reset")',
        ):
            self.assertIn(fragment, self.source)

    def test_four_expected_parts_present(self):
        self.assertIn('{name: "bootloader", offset: 0x1000', self.source)
        self.assertIn('{name: "partitions", offset: 0x8000', self.source)
        self.assertIn('{name: "boot_app0", offset: 0xe000', self.source)
        self.assertIn('{name: "app", offset: 0x10000', self.source)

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
        self.assertIn('cell.dataset.state = count >= 1 ? "pass" : "fail"', self.source)
        self.assertIn("连接后自动开启监视", self.source)
        self.assertIn("实时变绿", self.source)

    def test_auto_test_table_covers_all_six_stages(self):
        stages = re.findall(r'<tr data-test="([a-z]+)"', self.source)
        self.assertEqual(stages, ["midi", "idle", "line", "wet", "soak", "mic"])
        self.assertIn("function fftRadix2(", self.source)
        self.assertIn("function analyzeToneChannel(", self.source)
        self.assertIn("function analyzeNoisePair(", self.source)
        self.assertIn("navigator.requestMIDIAccess", self.source)
        self.assertIn("navigator.mediaDevices.enumerateDevices", self.source)
        self.assertIn("setSinkId", self.source)
        self.assertIn("createChannelMerger", self.source)
        self.assertIn("createChannelSplitter", self.source)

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
        const waitFor = async (fn, label, timeout = 5000) => {{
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
        result = subprocess.run([node, "-e", script], text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_runtime_flash_failure_releases_port_and_classifies_wrong_chip(self):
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
              env.setUrl("https://wingie.test/wingie_prod_test.html?scenario=current");
              await page.connect();
              assert.strictEqual(page.snapshot().connected, true, `${scenario}: reconnect failed after release`);
              await page.disconnect();
            } finally {
              env.cleanup();
            }
          }
        """)

    def test_runtime_disconnect_clears_state_and_midi_listener_dedup(self):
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
            assert.strictEqual(env.document.querySelector("#wpt-auto-start").disabled, true);

            // 多次 loadMidi 不应叠加 statechange 监听，且移除与添加必须是同一函数引用
            await page.loadMidi();
            const addedStateListeners = [];
            const removedStateListeners = [];
            mock.midiAccess.addEventListener = (t, fn) => { if (t === "statechange") addedStateListeners.push(fn); };
            mock.midiAccess.removeEventListener = (t, fn) => { if (t === "statechange") removedStateListeners.push(fn); };
            await page.loadMidi();
            await page.loadMidi();
            assert.strictEqual(addedStateListeners.length, 2);
            assert.strictEqual(removedStateListeners.length, 2);
            assert.strictEqual(addedStateListeners[0], addedStateListeners[1]);
            assert.strictEqual(removedStateListeners[1], addedStateListeners[0]);

            // 连接 A 机：自动开启控件监视
            mock.setDeviceVersion("v1.2.3");
            await page.connect();
            assert.strictEqual(page.snapshot().monitorActive, true);
            assert.strictEqual(env.document.querySelector("#wpt-monitor-toggle").checked, true);
            assert.strictEqual(env.document.querySelector("#wpt-counts-reset").disabled, false);
            mock.setCounts({key: {left: [2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]}, pot: [1, 0, 0]});
            await page.pollTick();
            assert.strictEqual(env.document.querySelector('[data-control="key:0:0"]').dataset.state, "pass");

            // 断开后全部设备级测试状态与 UI 复位
            await page.disconnect();
            const snap = page.snapshot();
            assert.strictEqual(snap.connected, false);
            assert.strictEqual(snap.deviceVersion, null);
            assert.strictEqual(snap.counts, null);
            assert.strictEqual(snap.monitorActive, false);
            assert.strictEqual(env.document.querySelector("#wpt-device-status").textContent, "未连接");
            assert.strictEqual(env.document.querySelector('[data-control="key:0:0"]').dataset.state, "fail");

            // 旧固件不支持 get_controls 时自动关闭监视
            mock.setLegacyFirmware(true);
            await page.connect();
            await page.pollTick();
            assert.strictEqual(page.snapshot().monitorActive, false);
            assert.strictEqual(env.document.querySelector("#wpt-monitor-toggle").disabled, true);
            assert.strictEqual(env.document.querySelector("#wpt-counts-reset").disabled, true);
            mock.setLegacyFirmware(false);
            await page.disconnect();
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_version_compare_and_bench_device_cleanup(self):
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
              assert(status.includes(expectedSubstring), `${ver} -> got "${status}"`);
              await page.disconnect();
            }

            // loadBench 调用 getUserMedia 后必须立即 stop() 所有 track（零麦克风泄漏）
            mock.audio.events.length = 0;
            await page.loadBench();
            const gumCount = mock.audio.events.filter((e) => e.type === "getusermedia").length;
            const stopCount = mock.audio.events.filter((e) => e.type === "track-stop").length;
            assert(gumCount >= 1, "getUserMedia not called");
            assert.strictEqual(stopCount, gumCount, `leaked MediaStream tracks: gum=${gumCount} stop=${stopCount}`);
            assert.strictEqual(page.snapshot().audioOutputCount, 2);
            assert.strictEqual(page.snapshot().audioInputCount, 2);
            assert.strictEqual(env.document.querySelector("#wpt-auto-start").disabled, false);

            // 切换到多通道 Fireface UCX 输出/输入，应自动开放 7/8 与 3/4 通道对
            const outSel = env.document.querySelector("#wpt-audio-out-device");
            outSel.value = "audio-out-ucx";
            outSel.dispatchEvent(new env.window.Event("change", {bubbles: true}));
            await waitFor(() => page.snapshot().audioOutChannels === 8, "ucx out channels");
            assert.strictEqual(env.document.querySelector("#wpt-audio-out-pair").options.length, 4);
            assert.strictEqual(env.document.querySelector("#wpt-audio-out-pair").options[3].textContent, "7/8");

            const inSel = env.document.querySelector("#wpt-audio-in-device");
            inSel.value = "audio-in-ucx";
            inSel.dispatchEvent(new env.window.Event("change", {bubbles: true}));
            await waitFor(() => page.snapshot().audioInChannels === 4, "ucx in channels");
            assert.strictEqual(env.document.querySelector("#wpt-audio-in-pair").options.length, 2);
            assert.strictEqual(env.document.querySelector("#wpt-audio-in-pair").options[1].textContent, "3/4");
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_auto_test_full_pass_and_restore_without_nvs_save(self):
        # 全 6 项自动检测闭环：非默认用户参数（MPE 开、单声道线路开、A3=432Hz、自定义 MIDI 通道 4/5）下仍全部通过，
        # 且测完完整恢复原 RAM 参数、绝不调用 save 写 NVS、无会话泄漏、切英文全量无中文残留。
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

            mock.setSettings({
              source: "line",
              left: {mode: 2, mix: 0.35, decay: 3.2, volume: 0.75},
              right: {mode: 3, mix: 0.65, decay: 1.5, volume: 0.9},
              shared: {a3_hz: 432, tuning: 2, pre_clip_gain: 0.05, post_clip_gain: 0.1, mpe_enabled: true, line_input_mono: true, midi: {left: 4, right: 5, both: 5}}
            });
            await page.connect();
            await page.loadBench();
            mock.clearWrites();

            const task = page.runAutoTest();
            await waitFor(() => page.snapshot().autoWaitingSource === "mic", "wait for mic switch", 5000);
            assert.strictEqual(env.document.querySelector("#wpt-auto-prompt").hidden, false);
            assert.strictEqual(env.document.querySelector("#wpt-auto-skip-source").hidden, false);

            // 模拟用户将物理拨档拨到 MIC -> 自动完成双麦检验
            mock.setSource("mic");
            await task;

            const snap = page.snapshot();
            assert.strictEqual(snap.autoRunning, false);
            assert.strictEqual(snap.autoStatusState, "pass", JSON.stringify(snap.stepStates));
            for (const id of ["midi", "idle", "line", "wet", "soak", "mic"]) {
              assert.strictEqual(snap.stepStates[id], "pass", `step ${id} failed: ${env.document.querySelector('tr[data-test="' + id + '"] .wpt-step-detail').textContent}`);
            }

            // 绝不能发 op:save，且绝不能覆写 tuning / a3_hz（避免固件 tune_caves 抹掉用户 Cave 音色）
            assert(!mock.writes.some((r) => r.op === "save"), "auto test must never call save");
            assert(!mock.writes.some((r) => r.op === "set_param" && (r.name === "tuning" || r.name === "a3_hz")), "must not touch tuning or a3_hz");
            const restored = mock.snapshot().settings;
            assert.strictEqual(restored.left.mode, 2);
            assert.strictEqual(restored.right.mode, 3);
            assert(Math.abs(restored.left.mix - 0.35) < 1e-4);
            assert(Math.abs(restored.right.volume - 0.9) < 1e-4);
            assert.strictEqual(restored.shared.mpe_enabled, true);
            assert.strictEqual(restored.shared.line_input_mono, true);
            assert.strictEqual(restored.shared.tuning, 2);
            assert(Math.abs(restored.shared.a3_hz - 432) < 0.1);
            assert(Math.abs(restored.shared.pre_clip_gain - 0.05) < 1e-4);
            assert(Math.abs(restored.shared.post_clip_gain - 0.1) < 1e-4);

            // AudioBench 会话必须完整关闭
            const audioSnap = mock.audio.snapshot();
            assert.strictEqual(audioSnap.sessionsOpen, audioSnap.sessionsClosed);

            // 切英文：标题、所有动态胶囊、表内状态与实测数据均不得残留中文
            env.document.querySelector("#wpt-language").click();
            assert.strictEqual(env.localStorage.getItem("wg-lang"), "en");
            assert.strictEqual(env.document.querySelector("h1").textContent, "Wingie2 Production Test");
            assert.strictEqual(env.document.title, "Wingie2 Production Test");
            for (const sel of [
              "#wpt-device-status",
              "#wpt-package-status",
              "#wpt-auto-status",
              "#wpt-counts-status"
            ]) {
              const t = env.document.querySelector(sel).textContent;
              assert(t.length > 0 && !/[一-龥]/.test(t), `${sel} leaked Chinese: ${t}`);
            }
            for (const id of ["midi", "idle", "line", "wet", "soak", "mic"]) {
              const st = env.document.querySelector(`tr[data-test="${id}"] .wpt-step-status`).textContent;
              const dt = env.document.querySelector(`tr[data-test="${id}"] .wpt-step-detail`).textContent;
              assert(!/[一-龥]/.test(st) && !/[一-龥]/.test(dt), `${id} leaked Chinese: ${st} / ${dt}`);
            }
            await page.disconnect();
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_auto_test_reverse_mic_first_skip_and_offline_mode(self):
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
            await page.loadBench();

            // 1) 未连串口离线模式：自动测 LINE 干声与拷机，其余 4 项标记 skip
            await page.runAutoTest();
            let snap = page.snapshot();
            assert.strictEqual(snap.stepStates.line, "pass");
            assert.strictEqual(snap.stepStates.soak, "pass");
            for (const id of ["midi", "idle", "wet", "mic"]) {
              assert.strictEqual(snap.stepStates[id], "skip", `offline step ${id} should skip`);
            }
            assert.strictEqual(snap.autoStatusState, "warning");

            // 2) 从 MIC 档启动连接模式：先测双麦，再等待切 LINE，点跳过则平滑结束
            mock.setSettings({source: "mic"});
            await page.connect();
            const task = page.runAutoTest();
            await waitFor(() => page.snapshot().autoWaitingSource === "line", "wait for line switch", 5000);
            assert.strictEqual(page.snapshot().stepStates.mic, "pass");
            page.skipSourceStep();
            await task;
            snap = page.snapshot();
            assert.strictEqual(snap.stepStates.midi, "pass");
            assert.strictEqual(snap.stepStates.idle, "pass");
            assert.strictEqual(snap.stepStates.mic, "pass");
            assert.strictEqual(snap.stepStates.line, "skip");
            assert.strictEqual(snap.stepStates.wet, "skip");
            assert.strictEqual(snap.stepStates.soak, "skip");

            // 3) 拷机/等待期间触发断开：立即中止并释放音频会话
            mock.setSettings({source: "line"});
            const abortTask = page.runAutoTest();
            await waitFor(() => page.snapshot().autoWaitingSource === "mic", "wait mic before disconnect", 5000);
            await page.disconnect();
            await abortTask;
            assert.strictEqual(page.snapshot().autoRunning, false);
            assert.strictEqual(mock.audio.snapshot().sessionsOpen, mock.audio.snapshot().sessionsClosed);
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_auto_test_fault_detection_matrix(self):
        # 逐项注入 9 种真实硬件/接线故障，验证纯 JS FFT 分析与判定全部精确抓出
        self._run_node("""
          const cases = [
            {fault: "dead-right", step: "line", expectText: "右声道无输出"},
            {fault: "mono-short", step: "line", expectText: "立体声隔离不足"},
            {fault: "high-thd", step: "line", expectText: "失真偏高"},
            {fault: "lf-rolloff", step: "line", expectText: "100Hz"},
            {fault: "idle-hum", step: "idle", expectText: "工频哼声"},
            {fault: "soak-dropout", step: "soak", expectText: "断声"},
            {fault: "bad-mic-left", step: "mic", expectText: "低频"},
            {fault: "clipping", step: "line", expectText: "削波"},
            {fault: "no-cable", step: "line", expectText: "未检测到有效音频"}
          ];
          const env = loadPageInNode({
            htmlPath: HTML_PATH,
            mockPath: MOCK_PATH,
            url: "https://wingie.test/wingie_prod_test.html?scenario=current"
          });
          try {
            const page = env.window.__WINGIE_PROD_PAGE__;
            const mock = env.window.__WINGIE_PROD_MOCK__;
            await waitFor(() => page.snapshot().packageReady, "packageReady");
            await page.connect();
            await page.loadBench();

            for (const item of cases) {
              mock.audio.setFault(item.fault);
              mock.setSettings({source: "line"});
              const task = page.runAutoTest();
              await waitFor(() => page.snapshot().autoWaitingSource === "mic" || !page.snapshot().autoRunning, `run ${item.fault}`, 6000);
              if (page.snapshot().autoWaitingSource === "mic") {
                if (item.step === "mic") mock.setSource("mic");
                else page.skipSourceStep();
              }
              await task;
              const snap = page.snapshot();
              const detail = env.document.querySelector(`tr[data-test="${item.step}"] .wpt-step-detail`).textContent;
              assert.strictEqual(snap.stepStates[item.step], "fail", `${item.fault}: expected ${item.step}=fail, got ${snap.stepStates[item.step]} (${detail})`);
              assert(detail.includes(item.expectText), `${item.fault}: expected "${item.expectText}" in "${detail}"`);
              assert.strictEqual(snap.autoStatusState, "fail", `${item.fault}: overall status should be fail`);
            }

            // MIDI 失联独立报红，音频项依然全部通过
            mock.audio.setFault("healthy");
            mock.midi.setAcknowledge(false);
            mock.setSettings({source: "line"});
            const midiFailTask = page.runAutoTest();
            await waitFor(() => page.snapshot().autoWaitingSource === "mic", "wait mic in midi fail", 5000);
            mock.setSource("mic");
            await midiFailTask;
            const snap = page.snapshot();
            assert.strictEqual(snap.stepStates.midi, "fail");
            assert.strictEqual(snap.stepStates.idle, "pass");
            assert.strictEqual(snap.stepStates.line, "pass");
            assert.strictEqual(snap.stepStates.wet, "pass");
            assert.strictEqual(snap.stepStates.soak, "pass");
            assert.strictEqual(snap.stepStates.mic, "pass");
            mock.midi.setAcknowledge(true);
            await page.disconnect();
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_review_regressions_web_audio_dsp_and_races(self):
        # 复审专项回归：
        # 1) 真实 openAudioBenchSession（不走 mock.audioBench）：单声道输入(source.channelCount=2 但 track=1)必报红、
        #    单声道输出必报红、AudioWorklet Blob URL 必 revoke、ScriptProcessor 兜底可采集、并发 close() 幂等零双关；
        # 2) DSP 直接单测：44.1kHz & 48kHz 满幅正弦 -3.01dBFS/0%THD、k=5..9 谐波匹配、空/1样本 fail-closed 绝不返回 NaN；
        # 3) Stop/Disconnect 发生在 openAudioBenchSession 挂起或串口请求在途时：零后续串口写入、零误报“自动检测出错”；
        # 4) 拒绝麦克风权限时禁用自动开始并提示；旧固件 500ms 内点开始自动降级离线音频模式；44.1kHz 全 6 项通过。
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

            // --- 1) DSP 直接单测（44.1kHz / 48kHz / 9 次谐波 / 短缓冲 fail-closed） ---
            const dsp = page.dsp;
            for (const sr of [44100, 48000]) {
              const buf = new Float32Array(sr);
              for (let i = 0; i < buf.length; i += 1) buf[i] = Math.sin(2 * Math.PI * 3100 * i / sr);
              const tone = dsp.analyzeToneChannel(buf, sr, 3100);
              assert.strictEqual(tone.valid, true);
              assert(Math.abs(tone.f0Db - (-3.0103)) < 0.08, `${sr}Hz f0Db=${tone.f0Db}`);
              assert(tone.thdPct < 0.01, `${sr}Hz thd=${tone.thdPct}`);
            }
            // P0 #1: k=5 (1648Hz for E4) 和 k=9 均须合法匹配，偏半音须拒绝
            assert.strictEqual(dsp.matchesHarmonic(1647.95, 329.63), true);
            assert.strictEqual(dsp.matchesHarmonic(1308.1, 261.63), true);
            assert.strictEqual(dsp.matchesHarmonic(329.63 * 9, 329.63), true);
            assert.strictEqual(dsp.matchesHarmonic(349.23, 329.63), false); // F4 != E4
            // 空/单样本必须 fail-closed（valid=false 且无 NaN）
            for (const tiny of [new Float32Array(0), new Float32Array([0.5])]) {
              const sp = dsp.computeSpectrum(tiny, 48000);
              assert.strictEqual(sp.valid, false);
              assert(Number.isFinite(sp.rmsDb) && Number.isFinite(sp.dc));
              assert.strictEqual(dsp.analyzeToneChannel(tiny, 48000, 1000).valid, false);
              assert.strictEqual(dsp.analyzeNoisePair(tiny, tiny, 48000).valid, false);
              assert.strictEqual(dsp.dominantPeakHz(tiny, 48000).valid, false);
            }

            // --- 2) 44.1kHz 全 6 项闭环 ---
            mock.audio.setSampleRate(44100);
            mock.setSettings({source: "line", shared: {midi: {left: 1, right: 2, both: 3}}});
            await page.connect();
            await page.loadBench();
            const run44 = page.runAutoTest();
            await waitFor(() => page.snapshot().autoWaitingSource === "mic", "44.1k wait mic", 5000);
            mock.setSource("mic");
            await run44;
            assert.strictEqual(page.snapshot().autoStatusState, "pass", JSON.stringify(page.snapshot().stepStates));
            mock.audio.setSampleRate(48000);

            // --- 3) Stop 在 openAudioBenchSession 挂起期间：零后续串口写入，状态为已停止而非出错 ---
            let releaseOpen = null;
            mock.audio.setOpenSessionHook(() => new Promise((r) => { releaseOpen = r; }));
            mock.clearWrites();
            const stopTask = page.runAutoTest();
            await waitFor(() => typeof releaseOpen === "function", "openSession pending");
            page.stopAutoTest();
            releaseOpen();
            await stopTask;
            assert.strictEqual(mock.writes.length, 0, `sent serial frames after Stop: ${JSON.stringify(mock.writes)}`);
            assert.strictEqual(page.snapshot().autoStatusState, "idle");
            assert.strictEqual(env.document.querySelector("#wpt-alert").hidden, true);
            assert.strictEqual(mock.audio.snapshot().sessionsOpen, mock.audio.snapshot().sessionsClosed);
            mock.audio.setOpenSessionHook(null);

            // --- 4) Disconnect 发生在在途串口请求期间：不报“自动检测出错：设备已断开” ---
            mock.setResponseDelay(120);
            const discTask = page.runAutoTest();
            await sleep(30);
            await page.disconnect();
            await discTask;
            mock.setResponseDelay(0);
            assert.strictEqual(page.snapshot().autoStatusState, "idle");
            assert(!env.document.querySelector("#wpt-alert").textContent.includes("自动检测出错"), env.document.querySelector("#wpt-alert").textContent);

            // --- 5) 旧固件连接后 <500ms 立即点自动检测：平滑降级离线音频模式，不报 unknown_operation 错 ---
            mock.setSettings({source: "line", left: {mix: 0, volume: 1}, right: {mix: 0, volume: 1}});
            mock.setLegacyFirmware(true);
            await page.connect();
            await page.runAutoTest();
            assert.strictEqual(page.snapshot().stepStates.line, "pass");
            assert.strictEqual(page.snapshot().stepStates.soak, "pass");
            assert.strictEqual(page.snapshot().stepStates.midi, "skip");
            assert.strictEqual(env.document.querySelector("#wpt-alert").hidden, true);
            mock.setLegacyFirmware(false);
            await page.disconnect();

            // --- 6) 真实 openAudioBenchSession（旁路 mock.audioBench）Web Audio 覆盖 ---
            mock.audio.setBypassBenchMock(true);
            const createdBlobUrls = [];
            const revokedBlobUrls = [];
            const origCreateObjUrl = env.window.URL.createObjectURL;
            const origRevokeObjUrl = env.window.URL.revokeObjectURL;
            env.window.URL.createObjectURL = () => {
              const u = `blob:mock-${createdBlobUrls.length + 1}`;
              createdBlobUrls.push(u);
              return u;
            };
            env.window.URL.revokeObjectURL = (u) => { revokedBlobUrls.push(u); };

            let simOutMaxCh = 2;
            let simInTrackCh = 2;
            let simHasWorklet = true;
            let outCloseCount = 0;
            let inCloseCount = 0;
            let lastWorkletPort = null;
            let lastScriptNode = null;

            class RealShapeAudioContext {
              constructor(opts = {}) {
                this.sampleRate = 48000;
                this.sinkId = opts.sinkId || "";
                this._isInput = Boolean(opts.sinkId && opts.sinkId.type === "none");
                this.destination = {maxChannelCount: this._isInput ? 0 : simOutMaxCh, channelCount: 2};
                if (this._isInput && simHasWorklet) {
                  this.audioWorklet = { async addModule() {} };
                }
              }
              async setSinkId(id) { this.sinkId = id; }
              async resume() {}
              async close() { if (this._isInput) inCloseCount += 1; else outCloseCount += 1; }
              createChannelMerger() { return {connect() {}, disconnect() {}}; }
              createChannelSplitter() { return {connect() {}, disconnect() {}}; }
              createGain() { return {gain: {value: 1}, connect() {}, disconnect() {}}; }
              createOscillator() { return {type: "sine", frequency: {value: 0}, connect() {}, disconnect() {}, start() {}, stop() {}}; }
              createBuffer(ch, len) {
                const chans = Array.from({length: ch}, () => new Float32Array(len));
                return {getChannelData: (i) => chans[i]};
              }
              createBufferSource() { return {buffer: null, connect() {}, disconnect() {}, start() {}, stop() {}}; }
              createMediaStreamSource() {
                // W3C 规范下 MediaStreamAudioSourceNode.channelCount 始终默认为 2（即使 track 为单声道 1）
                return {channelCount: 2, connect() {}, disconnect() {}};
              }
              createScriptProcessor() {
                lastScriptNode = {onaudioprocess: null, connect() {}, disconnect() {}};
                return lastScriptNode;
              }
            }
            env.window.AudioWorkletNode = class {
              constructor() {
                this.port = {onmessage: null};
                lastWorkletPort = this.port;
              }
              disconnect() {}
            };
            const origAudioCtx = env.window.AudioContext;
            const origGetUserMedia = env.window.navigator.mediaDevices.getUserMedia;
            env.window.AudioContext = RealShapeAudioContext;
            env.window.webkitAudioContext = RealShapeAudioContext;
            let trackStops = 0;
            env.window.navigator.mediaDevices.getUserMedia = async () => ({
              getAudioTracks: () => [{getSettings: () => ({channelCount: simInTrackCh}), stop: () => { trackStops += 1; }}],
              getTracks: () => [{getSettings: () => ({channelCount: simInTrackCh}), stop: () => { trackStops += 1; }}]
            });

            // 6a) 单声道输入(track=1, source=2) 必报单声道错误并清理资源
            simOutMaxCh = 2; simInTrackCh = 1;
            let monoInErr = null;
            try { await page.openAudioBenchSession("out", 0, "in", 0); } catch (e) { monoInErr = e; }
            assert(monoInErr && monoInErr.message.includes("单声道"), `expected mono input error, got ${monoInErr}`);
            assert(monoInErr.localized && monoInErr.localized.en.includes("mono"));

            // 6b) 单声道输出(maxChannelCount=1) 必报单声道输出错误
            simOutMaxCh = 1; simInTrackCh = 2;
            let monoOutErr = null;
            try { await page.openAudioBenchSession("out", 0, "in", 0); } catch (e) { monoOutErr = e; }
            assert(monoOutErr && monoOutErr.message.includes("单声道"), `expected mono output error, got ${monoOutErr}`);

            // 6c) 正常立体声 + AudioWorklet 采集 + Blob URL 必 revoke + 并发 close() 幂等零双关
            simOutMaxCh = 2; simInTrackCh = 2; simHasWorklet = true;
            outCloseCount = 0; inCloseCount = 0; trackStops = 0;
            const s1 = await page.openAudioBenchSession("out", 0, "in", 0);
            assert.strictEqual(createdBlobUrls.length, 1);
            assert.strictEqual(revokedBlobUrls.length, 1);
            const capPromise = s1.runStimulusAndCapture({type: "burst", burstSec: 0.05, amp: 0.4}, 0.05);
            const chunk = new Float32Array(2500);
            lastWorkletPort.onmessage({data: {left: chunk, right: chunk}});
            const capRes = await capPromise;
            assert.strictEqual(capRes.left.length, 2400);
            await Promise.all([s1.close(), s1.close()]);
            assert.strictEqual(inCloseCount, 1, "inCtx closed more than once");
            assert.strictEqual(outCloseCount, 1, "outCtx closed more than once");
            assert.strictEqual(trackStops, 1, "track stopped more than once");

            // 6d) ScriptProcessor 兜底采集路径
            simHasWorklet = false;
            const s2 = await page.openAudioBenchSession("out", 0, "in", 0);
            const cap2 = s2.runStimulusAndCapture({type: "none"}, 0.05);
            lastScriptNode.onaudioprocess({inputBuffer: {numberOfChannels: 2, getChannelData: () => new Float32Array(2500)}});
            const res2 = await cap2;
            assert.strictEqual(res2.left.length, 2400);
            await s2.close();

            // --- 7) 拒绝麦克风权限：禁用自动开始且不留空选项 ---
            env.window.AudioContext = origAudioCtx;
            env.window.webkitAudioContext = origAudioCtx;
            env.window.URL.createObjectURL = origCreateObjUrl;
            env.window.URL.revokeObjectURL = origRevokeObjUrl;
            mock.audio.setBypassBenchMock(false);
            const origEnum = env.window.navigator.mediaDevices.enumerateDevices;
            env.window.navigator.mediaDevices.getUserMedia = async () => { throw new DOMException("Denied", "NotAllowedError"); };
            env.window.navigator.mediaDevices.enumerateDevices = async () => [
              {deviceId: "", kind: "audioinput", label: ""},
              {deviceId: "", kind: "audiooutput", label: ""}
            ];
            await page.loadBench();
            assert.strictEqual(page.snapshot().audioInputCount, 0);
            assert.strictEqual(page.snapshot().audioOutputCount, 0);
            assert.strictEqual(env.document.querySelector("#wpt-auto-start").disabled, true);
            assert(env.document.querySelector("#wpt-alert").textContent.includes("权限"));
            env.window.navigator.mediaDevices.getUserMedia = origGetUserMedia;
            env.window.navigator.mediaDevices.enumerateDevices = origEnum;
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_disconnect_then_immediate_flash_and_leaked_port_guard(self):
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
            assert.strictEqual(page.snapshot().connected, true);
            assert.strictEqual(page.snapshot().deviceVersion, "v4.31");
            const hellos = mock.writes.filter((req) => req.op === "hello");
            assert.strictEqual(hellos.length, 3);
            assert(mock.snapshot().flushNewlines >= 3);
            assert(elapsed < 4500);
            await page.disconnect();
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_flash_reuses_connected_port_and_auto_reconnects(self):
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
            assert.strictEqual(confirmCalls.length, 0);
            assert.strictEqual(mock.snapshot().requestPortCount, 1);
            assert.strictEqual(mock.snapshot().esptoolLog.filter((e) => e.type === "write").length, 4);
            assert.strictEqual(page.snapshot().connected, true);
            assert.strictEqual(page.snapshot().monitorActive, true);
            assert.strictEqual(page.snapshot().deviceVersion, "v9.9.9-test");
            assert(env.document.querySelector("#wpt-device-status").textContent.includes("已是最新"));
            assert.strictEqual(env.document.querySelector("#wpt-device-status").dataset.state, "pass");

            mock.esptoolLog.length = 0;
            await page.flash();
            assert.strictEqual(confirmCalls.length, 0);
            assert.strictEqual(mock.snapshot().requestPortCount, 1);
            assert.strictEqual(mock.snapshot().esptoolLog.filter((e) => e.type === "write").length, 4);
            await page.disconnect();

            mock.setDeviceVersion("v10.0.0");
            await page.connect();
            mock.esptoolLog.length = 0;
            await page.flash();
            assert.strictEqual(confirmCalls.length, 1);
            assert(confirmCalls[0].includes("降级"));
            assert.strictEqual(mock.snapshot().esptoolLog.filter((e) => e.type === "write").length, 0);
            env.window.confirm = (msg) => { confirmCalls.push(msg); return true; };
            await page.flash();
            assert.strictEqual(confirmCalls.length, 2);
            assert.strictEqual(mock.snapshot().esptoolLog.filter((e) => e.type === "write").length, 4);
            await page.disconnect();
            env.window.confirm = () => true;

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
            assert.strictEqual(observedStatusDuringBusyDisconnect.state, "working");
            assert(!observedStatusDuringBusyDisconnect.text.includes("未连接"));
            await page.disconnect();

            confirmCalls = [];
            env.window.confirm = (msg) => { confirmCalls.push(msg); return false; };
            mock.resetRequestPortCount();
            mock.setDeviceVersion("v4.10");
            mock.setNextOpenFailures(1, "NetworkError");
            mock.swallowNext("hello", 1);
            await page.flash();
            assert.strictEqual(confirmCalls.length, 0);
            assert.strictEqual(mock.snapshot().requestPortCount, 1);
            assert.strictEqual(page.snapshot().connected, true);
            await page.disconnect();

            mock.clearWrites();
            mock.swallowNext("hello", 1);
            const flashWithOpenedFail = page.flash();
            await waitFor(() => mock.snapshot().opened && mock.writes.filter((req) => req.op === "hello").length >= 1, "post-flash hello", 5000);
            mock.injectReadError("NetworkError", "Cable lost during post-flash hello");
            await flashWithOpenedFail;
            assert.strictEqual(page.snapshot().connected, false);
            assert.strictEqual(page.snapshot().portReleased, true);
            assert.strictEqual(env.document.querySelector("#wpt-device-status").dataset.state, "warning");
            assert(env.document.querySelector("#wpt-alert").textContent.includes("刷机完成，但自动连接失败"));

            mock.setFailReset(true);
            await page.flash();
            mock.setFailReset(false);
            assert.strictEqual(page.snapshot().connected, false);
            assert.strictEqual(env.document.querySelector("#wpt-device-status").dataset.state, "warning");
            assert(env.document.querySelector("#wpt-alert").textContent.includes("拔插 USB"));
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_p1_serial_framing_recovery_and_backoff_abort(self):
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
            mock.swallowNext("hello", 1);
            const connectTask = page.connect();
            await waitFor(() => mock.snapshot().opened && mock.writes.filter((req) => req.op === "hello").length === 1, "first hello");
            mock.injectReadError("FramingError", "74880->115200 baud transition");
            mock.failNext("hello", "invalid_json");
            mock.setLogPrefixNext("<noise<junk");
            await connectTask;
            assert.strictEqual(page.snapshot().connected, true);
            assert.strictEqual(mock.writes.filter((req) => req.op === "hello").length, 3);
            await page.disconnect();

            mock.clearWrites();
            mock.swallowNext("hello", 1);
            const t0 = Date.now();
            const failTask = page.connect();
            await waitFor(() => mock.snapshot().opened && mock.writes.filter((req) => req.op === "hello").length === 1, "first hello backoff");
            await sleep(860);
            mock.injectReadError("NetworkError", "USB lost during backoff");
            await failTask;
            assert.strictEqual(page.snapshot().connected, false);
            assert(Date.now() - t0 < 2500);
            assert(!env.document.querySelector("#wpt-alert").textContent.includes("hello timeout"));

            mock.clearWrites();
            mock.swallowNext("hello", 1);
            const t1 = Date.now();
            const eofTask = page.connect();
            await waitFor(() => mock.snapshot().opened && mock.writes.filter((req) => req.op === "hello").length === 1, "first hello eof");
            await sleep(860);
            mock.endReadableStream();
            await eofTask;
            assert.strictEqual(page.snapshot().connected, false);
            assert(Date.now() - t1 < 2500);
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_p1_hung_disconnect_timeout_does_not_deadlock(self):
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
            page.disconnect();
            await sleep(30);
            await page.connect();
            assert.strictEqual(page.snapshot().busy, false);
            assert(env.document.querySelector("#wpt-alert").textContent.includes("尚未完成"));
            await page.flash();
            assert.strictEqual(page.snapshot().busy, false);
            const flashAlert = env.document.querySelector("#wpt-alert").textContent;
            assert(flashAlert.includes("尚未完成") && !flashAlert.includes("BOOT"), flashAlert);
          } finally {
            env.cleanup();
          }
        """)

    def test_runtime_p1_transport_lock_recovery_and_usb_disconnect_races(self):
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

            mock.setTransportDisconnectBehavior({holdReaderLock: true});
            await page.flash();
            assert.strictEqual(page.snapshot().busy, false);
            assert.strictEqual(page.snapshot().connected, true);

            mock.esptoolLog.length = 0;
            const flashAbortTask = page.flash();
            await waitFor(() => mock.snapshot().esptoolLog.some((e) => e.type === "disconnect"), "transport disconnected");
            mock.dispatchSerialDisconnect();
            await flashAbortTask;
            assert.strictEqual(page.snapshot().busy, false);
            assert.strictEqual(page.snapshot().connected, false);
            assert(env.document.querySelector("#wpt-alert").textContent.includes("刷机完成，但自动连接失败"));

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
            assert(env.document.querySelector("#wpt-alert").textContent.includes("串口未能释放"));
            rejectClose = false;
          } finally {
            env.cleanup();
          }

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
            assert.strictEqual(page.snapshot().busy, false);
            assert.strictEqual(page.snapshot().connected, false);
            assert(Date.now() - t0 < 4500);
            assert(envHang.document.querySelector("#wpt-alert").textContent.includes("未能释放"));
          } finally {
            envHang.cleanup();
          }
        """)


if __name__ == "__main__":
    unittest.main()
