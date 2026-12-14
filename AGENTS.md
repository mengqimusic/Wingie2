# Repository Guidelines

## Project Structure & Module Organization

`Wingie2/` is the Arduino sketch: `Wingie2.ino` is the entry point, the other `.ino` tabs separate control, MIDI, I2C, tuning, and utility logic, and `AC101.*` drives the codec. The root `Wingie2.dsp` is the Faust DSP source; `Wingie2/Wingie2.cpp` contains generated Faust output. Keep vendored I2C support in `Libraries/I2Cdev/`. `Tools/` contains Pure Data and TouchOSC utilities, while `doc/` and `ALT_TUNING.md` hold tuning references. Treat tracked ZIP files as release artifacts, not routine edit targets.

## Build, Test, and Development Commands

Use the `ESP32 Dev Module` target and ESP32 Arduino Core `2.0.4`. The README flags 2.0.5 as incompatible, and current 3.x cores no longer provide legacy ESP-IDF APIs used here. Install the external libraries named in the README, then compile:

```bash
arduino-cli core install esp32:esp32@2.0.4 --additional-urls https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json
arduino-cli lib install "MIDI Library" "Adafruit AW9523"
arduino-cli compile --fqbn esp32:esp32:esp32 --libraries Libraries Wingie2
```

Flashing always uses `UploadSpeed=460800`; the default 921600 fails intermittently at sync over the desk USB hub / CH340 link:

```bash
arduino-cli upload --fqbn esp32:esp32:esp32:UploadSpeed=460800 -p /dev/cu.usbserial-11410 Wingie2
```

If you bypass arduino-cli and drive esptool directly (e.g. writing a release package's
four images), pass the full trio matching the release manifest, after the `write_flash`
subcommand: `--flash_mode dio --flash_freq 80m --flash_size 4MB`. The released bootloader
carries a QIO header with a 512KB/40MHz size/freq byte; patching only the mode byte makes
the second-stage bootloader crash silently at entry (repeated `rst:0x3` ROM cycles, no IDF
banner), and writing it as-is (QIO) puts the device in a ROM boot loop
(`load:0xa0c263a0` garbage). The web flasher applies all three values from the manifest,
and the v3.1 upload script used the same trio. QIO-as-is verified during the v4.10 gate
run; mode-only-patch failure verified on hardware during the v4.30 gate run.

After changing `Wingie2.dsp`, run `faust2esp32 -ac101 -lib Wingie2.dsp`, replace the generated sketch outputs together, and review the generated diff.

## Coding Style & Naming Conventions

There is no enforced formatter. Match the surrounding file: Arduino tabs generally use two-space indentation, while codec C++ uses four spaces. Preserve established hardware terminology, use `UPPER_SNAKE_CASE` for macros, and retain existing lower-camel names for hardware arrays. Do not hand-format generated Faust C++; make DSP changes in `Wingie2.dsp` and regenerate it.

## Testing Guidelines

The repository has two automated test layers. Run them before considering a change verified:

- **Host unit tests** (`tests/host/*_test.cpp`, 7 files: `alt_tuning_test.cpp`, `tap_sequence_test.cpp`, `mpe_state_test.cpp`, `config_profiles_test.cpp`, `serial_config_protocol_test.cpp`, `serial_response_test.cpp`, `decay_expression_test.cpp`) cover the Arduino-free headers `alt_tuning.h`, `tap_sequence.h`, `mpe_state.h`, `config_profiles.h`, `serial_config_protocol.h`, `serial_response.h`, and `decay_expression.h`. Compile each test directly:
  ```bash
  g++ -std=c++17 -I. tests/host/<name>_test.cpp -o /tmp/<name>_test && /tmp/<name>_test
  ```
- **Python tests** (`tests/dsp/`, `tests/tools/`, 150 collected cases: 129 local/Node-VM tests + 21 optional `agent-browser` tests) cover the web config/flasher/prod-test HTML pages, the firmware release toolchain, the mode-filter flash tool, DSP reference/safety models, and Faust source extraction:
  ```bash
  python3 -m pytest tests/ -q
  ```
- **Unified test runner & CI**: `./run_tests.sh` runs all 7 host C++ tests, `pytest`, and (when `agent-browser` is installed) `tests/tools/wingie_config_browser_test.sh`. GitHub Actions runs the host C++ and Python/Node test suites on push/PR to `main` via `.github/workflows/tests.yml`. There is no `conftest.py` and no coverage threshold. The Faust-generated DSP core (`Wingie2/Wingie2.cpp`) and the main firmware control flow (`Wingie2.ino`, `control.ino`, `MIDI.ino`, `MPE.ino`, `serial_config.ino`) have no host-level tests and rely on compile + hardware validation.

Every firmware change must additionally pass the full Arduino CLI compile above. Hardware-facing changes also require a Wingie2 smoke test covering the affected audio channel, MIDI messages, I2C controls, tuning mode, or saved Preferences. Report compilation and physical-device validation separately; a successful build does not prove hardware behavior.

Do not read back or back up the device's current app0 image before routine product or candidate flashing. If a rollback is needed, check out the known Git commit and rebuild it with the pinned toolchain; Git source and reproducible builds are the recovery source of truth.

## Commit & Pull Request Guidelines

History favors short, imperative summaries such as `Fix typos in tuning readme` and `Retune caves to default`. Keep each commit focused on one concern. Pull requests should explain the behavior and motivation, identify Core or library requirements, link relevant issues, and report build plus hardware results. Include screenshots for Pure Data or TouchOSC changes and attach useful MIDI traces or serial logs when behavior changes.
