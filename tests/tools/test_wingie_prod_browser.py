from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import threading
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
HTML_PATH = REPO_ROOT / "Tools/wingie_prod_test.html"
MOCK_PATH = REPO_ROOT / "tests/tools/wingie_prod_mock.js"

WAIT_JS = """
  const sleep = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));
  const waitFor = async (predicate, label, timeout = 5500) => {
    const started = performance.now();
    while (!predicate()) {
      if (performance.now() - started > timeout) throw new Error("Timeout: " + label);
      await sleep(20);
    }
  };
  const assert = (condition, message) => { if (!condition) throw new Error(message); };
  const element = (selector) => document.querySelector(selector);
  const page = () => window.__WINGIE_PROD_PAGE__;
  const mock = window.__WINGIE_PROD_MOCK__;
  const snapshot = () => page().snapshot();
"""


class QuietHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/nav.js" or self.path == "../nav.js":
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript")
            self.end_headers()
            self.wfile.write(b"// test stub")
            return
        super().do_GET()

    def log_message(self, format, *args):
        pass


class WingieProdTestBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent_browser = shutil.which("agent-browser")
        if not cls.agent_browser:
            raise unittest.SkipTest("agent-browser is not installed")

        cls.temporary = tempfile.TemporaryDirectory()
        cls.web_root = Path(cls.temporary.name)
        source = HTML_PATH.read_text(encoding="utf-8")
        mock_source = MOCK_PATH.read_text(encoding="utf-8")
        marker = "  <!-- WINGIE_PROD_TEST_MOCK -->"
        if marker not in source:
            raise AssertionError("Unable to inject the prod test mock before the page script")
        source = source.replace(marker, "  <script>\n" + mock_source + "\n  </script>", 1)
        (cls.web_root / "wingie_prod_test.html").write_text(source, encoding="utf-8")

        handler = partial(QuietHandler, directory=str(cls.web_root))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}/wingie_prod_test.html"
        cls.session = f"wingie-prod-test-{os.getpid()}"

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "agent_browser", None):
            subprocess.run(
                [cls.agent_browser, "--session", cls.session, "close"],
                text=True,
                capture_output=True,
                timeout=30,
            )
        if getattr(cls, "server", None):
            cls.server.shutdown()
            cls.server.server_close()
        if getattr(cls, "temporary", None):
            cls.temporary.cleanup()

    @classmethod
    def browser(cls, *arguments, javascript=None):
        command = [cls.agent_browser, "--session", cls.session, *arguments]
        result = subprocess.run(
            command,
            input=javascript,
            text=True,
            capture_output=True,
            timeout=60,
        )
        if result.returncode != 0:
            raise AssertionError(
                f"agent-browser failed: {' '.join(command)}\n{result.stdout}\n{result.stderr}"
            )
        return result.stdout

    def open_scenario(self, scenario="current"):
        self.browser("open", f"{self.base_url}?scenario={scenario}")
        self.browser(
            "wait",
            "--fn",
            "window.__WINGIE_PROD_PAGE__ && window.__WINGIE_PROD_PAGE__.snapshot().packageReady",
        )

    def evaluate(self, javascript):
        return self.browser("eval", "--stdin", javascript=javascript)

    def test_latest_package_loads_and_version_compare(self):
        self.browser("set", "viewport", "1280", "900")
        self.open_scenario()
        self.evaluate(
            WAIT_JS + """
            (async () => {
              assert(snapshot().packageReady, "latest package did not load");
              assert(element("#wpt-latest-version").textContent === "v9.9.9-test", "latest version label is wrong");
              assert(!element("#wpt-flash").disabled, "flash button should be enabled before connecting");
              assert(element("#wpt-flash").textContent === "刷入最新固件并连接", "primary flash button copy is wrong");
              assert(element("#wpt-connect").textContent === "仅连接（复测）", "default language connect button is wrong");
              assert(element("#wpt-disconnect").hidden, "disconnect should be hidden before connect");
              assert(element("#wpt-auto-start").disabled, "auto start must stay disabled before loading devices");
              assert(element("#wpt-device-status").textContent === "未连接", "pre-connect device status is wrong");
              assert(element("#wpt-package-status").textContent.includes("SHA-256"), "package verification status missing");
              return "PASS";
            })()
            """
        )

    def test_connect_reports_version_and_starts_polling(self):
        self.open_scenario()
        self.evaluate(
            WAIT_JS + """
            (async () => {
              mock.setDeviceVersion("v1.2.3");
              element("#wpt-connect").click();
              await waitFor(() => snapshot().connected, "connection");
              assert(snapshot().deviceVersion === "v1.2.3", "device version not read");
              assert(snapshot().monitorActive === true, "control monitor should auto-enable on connect");
              assert(element("#wpt-device-status").textContent.includes("v1.2.3") && element("#wpt-device-status").textContent.includes("可更新"), "updatable status missing");
              assert(!element("#wpt-flash").disabled, "flash must stay enabled while connected");
              assert(mock.writes.some((request) => request.op === "hello"), "no hello request");
              await waitFor(() => mock.writes.some((request) => request.op === "get_controls"), "first get_controls poll");
              mock.clearWrites();
              await sleep(1200);
              assert(mock.writes.filter((request) => request.op === "get_controls").length >= 2, "500ms polling did not run");
              return "PASS";
            })()
            """
        )

    def test_uptodate_and_downgrade_status(self):
        self.open_scenario()
        self.evaluate(
            WAIT_JS + """
            (async () => {
              mock.setDeviceVersion("v9.9.9-test");
              element("#wpt-connect").click();
              await waitFor(() => snapshot().connected, "connection");
              assert(element("#wpt-device-status").textContent.includes("已是最新"), "up-to-date status missing");
              element("#wpt-disconnect").click();
              await waitFor(() => !snapshot().connected && snapshot().portReleased, "disconnect");
              mock.setDeviceVersion("v10.0.0");
              element("#wpt-connect").click();
              await waitFor(() => snapshot().connected, "reconnect");
              assert(element("#wpt-device-status").textContent.includes("比最新包"), "newer-than-latest status missing");
              return "PASS";
            })()
            """
        )

    def test_automated_full_six_step_pass_and_faults(self):
        self.open_scenario()
        self.evaluate(
            WAIT_JS + """
            (async () => {
              element("#wpt-connect").click();
              await waitFor(() => snapshot().connected, "connection");
              element("#wpt-bench-refresh").click();
              await waitFor(() => snapshot().audioOutputCount === 2 && snapshot().audioInputCount === 2 && snapshot().midiOutputCount === 1, "bench devices loaded");
              assert(!element("#wpt-auto-start").disabled, "auto start should be enabled");

              element("#wpt-auto-start").click();
              await waitFor(() => snapshot().autoWaitingSource === "mic", "waiting for mic switch", 8000);
              assert(!element("#wpt-auto-prompt").hidden, "mic switch prompt should show");
              mock.setSource("mic");
              await waitFor(() => !snapshot().autoRunning, "auto test completed", 8000);

              const snap = snapshot();
              assert(snap.autoStatusState === "pass", "expected full pass, got: " + JSON.stringify(snap.stepStates));
              for (const id of ["midi", "idle", "line", "wet", "soak", "mic"]) {
                assert(element(`tr[data-test="${id}"]`).dataset.state === "pass", `row ${id} did not pass`);
              }

              // Inject dead-right fault and verify UI flags line failure
              mock.audio.setFault("dead-right");
              mock.setSettings({source: "line"});
              element("#wpt-auto-start").click();
              await waitFor(() => snapshot().autoWaitingSource === "mic", "waiting mic on fault", 8000);
              element("#wpt-auto-skip-source").click();
              await waitFor(() => !snapshot().autoRunning, "fault run finished", 8000);
              assert(snapshot().stepStates.line === "fail", "dead-right should fail line step");
              assert(element('tr[data-test="line"] .wpt-step-detail').textContent.includes("右声道无输出"), "missing dead-right hint");
              mock.audio.setFault("healthy");
              return "PASS";
            })()
            """
        )

    def test_offline_audio_mode_runs_without_serial(self):
        self.open_scenario()
        self.evaluate(
            WAIT_JS + """
            (async () => {
              element("#wpt-bench-refresh").click();
              await waitFor(() => snapshot().audioOutputCount === 2 && snapshot().audioInputCount === 2, "bench loaded");
              element("#wpt-auto-start").click();
              await waitFor(() => !snapshot().autoRunning && snapshot().stepStates.soak === "pass", "offline auto run", 8000);
              assert(snapshot().stepStates.line === "pass", "offline line did not pass");
              assert(snapshot().stepStates.midi === "skip", "offline midi should skip");
              assert(snapshot().stepStates.mic === "skip", "offline mic should skip");
              return "PASS";
            })()
            """
        )

    def test_control_monitor_counts_reset_and_live_coloring(self):
        self.open_scenario()
        self.evaluate(
            WAIT_JS + """
            (async () => {
              element("#wpt-connect").click();
              await waitFor(() => snapshot().connected, "connection");
              await waitFor(() => snapshot().monitorActive, "monitor auto-enabled");
              assert(element("#wpt-monitor-toggle").checked, "monitor toggle should be checked automatically");
              assert(element("#wpt-counts-reset").disabled === false, "reset should be enabled while monitoring");
              assert(document.querySelectorAll(".wpt-cell[data-state='fail']").length === 34, "all cells should start red");
              mock.setCounts({key: {left: [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]}, mode_button: [1, 0], source_switch: 1, pot: [2, 0, 0]});
              await sleep(700);
              assert(element('[data-control="key:0:0"]').dataset.state === "pass", "operated control should turn green");
              assert(document.querySelectorAll(".wpt-cell[data-state='pass']").length === 4, "four controls green");
              page().resetCounts();
              await waitFor(() => mock.snapshot().counts.pot[0] === 0, "reset reached device");
              await waitFor(() => element('[data-control="pot:0"] .wpt-cell-count').textContent === "0", "reset rendered");
              assert(document.querySelectorAll(".wpt-cell[data-state='fail']").length === 34, "all red after reset");
              mock.setCounts({key: {left: [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1], right: [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1]}, mode_button: [1, 1], oct_button: {left: [1, 1], right: [1, 1]}, source_switch: 1, pot: [1, 1, 1]});
              await sleep(700);
              assert(document.querySelectorAll(".wpt-cell[data-state='pass']").length === 34, "all 34 controls green");
              return "PASS";
            })()
            """
        )

    def test_flash_flow_writes_four_parts_and_disconnects_first(self):
        self.open_scenario()
        self.evaluate(
            WAIT_JS + """
            (async () => {
              mock.resetRequestPortCount();
              mock.setDeviceVersion("v4.20");
              element("#wpt-connect").click();
              await waitFor(() => snapshot().connected, "connection");
              let confirmation = "";
              window.confirm = (message) => { confirmation = message; return true; };
              mock.clearWrites();
              mock.esptoolLog.length = 0;
              mock.swallowNext("hello", 1);
              element("#wpt-flash").click();
              await waitFor(() => !snapshot().busy && snapshot().connected && mock.snapshot().esptoolLog.length >= 5, "flash auto-reconnect", 8000);
              assert(confirmation === "", "regular flash should not prompt confirm");
              assert(mock.snapshot().requestPortCount === 1, "connected flash must reuse port");
              const writes = mock.snapshot().esptoolLog.filter((entry) => entry.type === "write");
              assert(writes.length === 4, "expected four image writes");
              assert(writes.map((entry) => entry.address).join(",") === "4096,32768,57344,65536", "wrong flash addresses");
              assert(snapshot().deviceVersion === "v9.9.9-test", "auto-reconnected version not refreshed");
              return "PASS";
            })()
            """
        )

    def test_connect_recovers_from_swallowed_hello_and_prefixed_log(self):
        self.open_scenario()
        self.evaluate(
            WAIT_JS + """
            (async () => {
              mock.clearWrites();
              mock.setDeviceVersion("v4.31");
              mock.swallowNext("hello", 2);
              mock.setLogPrefixNext("AW9523 0 : Connected");
              const startedAt = performance.now();
              element("#wpt-connect").click();
              await waitFor(() => snapshot().connected, "fast retry connection", 6000);
              assert(snapshot().deviceVersion === "v4.31", "version mismatch");
              assert(mock.writes.filter((request) => request.op === "hello").length === 3, "expected 3 hello attempts");
              assert(performance.now() - startedAt < 4500, "fast retry took too long");
              return "PASS";
            })()
            """
        )

    def test_flash_downgrade_guard_can_abort(self):
        self.open_scenario()
        self.evaluate(
            WAIT_JS + """
            (async () => {
              mock.setDeviceVersion("v10.0.0");
              element("#wpt-connect").click();
              await waitFor(() => snapshot().connected, "connection");
              let confirmation = "";
              window.confirm = (message) => { confirmation = message; return false; };
              mock.esptoolLog.length = 0;
              element("#wpt-flash").click();
              await waitFor(() => confirmation !== "", "downgrade confirm");
              assert(confirmation.includes("降级"), "downgrade warning missing");
              await sleep(300);
              assert(mock.snapshot().esptoolLog.filter((entry) => entry.type === "write").length === 0, "aborted flash wrote images");
              assert(snapshot().connected, "aborted flash disconnected port");
              return "PASS";
            })()
            """
        )

    def test_old_firmware_warns_and_stops_polling(self):
        self.open_scenario()
        self.evaluate(
            WAIT_JS + """
            (async () => {
              mock.setLegacyFirmware(true);
              element("#wpt-connect").click();
              await waitFor(() => snapshot().connected, "connection");
              assert(element("#wpt-device-status").textContent.includes("未知"), "legacy firmware version should be unknown");
              await waitFor(() => element("#wpt-device-status").textContent.includes("固件过旧") && element("#wpt-monitor-toggle").disabled, "get_controls warning");
              assert(!snapshot().monitorActive, "monitor must auto-disable on old firmware");
              mock.setLegacyFirmware(false);
              element("#wpt-disconnect").click();
              await waitFor(() => !snapshot().connected && snapshot().portReleased, "disconnect");
              return "PASS";
            })()
            """
        )

    def test_flash_failure_scenarios(self):
        for scenario, expected_status, expected_alert in (
            ("md5-mismatch-once", "刷机失败", "校验失败"),
            ("write-fail-once", "刷机失败", "无法进入安装模式"),
            ("boot-fail", "刷机失败", "无法进入安装模式"),
            ("wrong-chip", "刷机失败", "错误芯片"),
        ):
            with self.subTest(scenario=scenario):
                self.open_scenario(scenario)
                self.evaluate(
                    WAIT_JS + f"""
                    (async () => {{
                      window.confirm = () => true;
                      mock.esptoolLog.length = 0;
                      element("#wpt-flash").click();
                      await waitFor(() => !snapshot().busy, "flash finished for {scenario}", 5000);
                      const statusText = element("#wpt-device-status").textContent;
                      const alertText = element("#wpt-alert").textContent;
                      assert(statusText.includes("{expected_status}") && alertText.includes("{expected_alert}"), "failure mismatch");
                      assert(!mock.snapshot().transportOpen, "serial transport lock leaked");
                      assert(mock.snapshot().transportDisconnects >= 1, "transport.disconnect not called");
                      return "PASS";
                    }})()
                    """
                )

    def test_english_toggle(self):
        self.open_scenario()
        self.evaluate(
            WAIT_JS + """
            (async () => {
              element("#wpt-language").click();
              assert(element("h1").textContent === "Wingie2 Production Test", "English H1 missing");
              assert(document.title === "Wingie2 Production Test", "English title missing");
              assert(element("#wpt-flash").textContent === "Install latest & connect", "English flash label missing");
              assert(element("#wpt-connect").textContent === "Connect only (retest)", "English connect label missing");
              assert(document.body.innerText.includes("Flash & connect"), "English section 1 heading missing");
              assert(document.body.innerText.includes("Automated test (MIDI"), "English section 2 heading missing");
              assert(document.body.innerText.includes("Control monitor"), "English section 3 heading missing");
              assert(!document.body.innerText.includes("刷入最新固件"), "Chinese leaked after toggle");
              assert(!document.body.innerText.includes("开始自动检测"), "Chinese leaked in auto section");
              localStorage.removeItem("wg-lang");
              localStorage.removeItem("wpt-lang");
              return "PASS";
            })()
            """
        )


if __name__ == "__main__":
    unittest.main()
