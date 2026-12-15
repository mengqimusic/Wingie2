(() => {
  "use strict";

  try {
    if (typeof localStorage !== "undefined" && !localStorage.getItem("wg-lang") && !localStorage.getItem("wpt-lang")) {
      localStorage.setItem("wg-lang", "zh");
    }
  } catch (_) {}

  const encoder = new TextEncoder();
  const decoder = new TextDecoder();
  const writes = [];
  let controller = null;
  let opened = false;
  let transportOpen = false;
  let transportDisconnects = 0;
  let requestPortCount = 0;
  let flushNewlines = 0;
  let inputBuffer = "";
  let responseDelay = 0;
  let failure = null;
  let silence = null;
  let logPrefixNext = "";
  let openFailuresRemaining = 0;
  let openFailureName = "NetworkError";
  let failReset = false;
  let disconnectBehavior = null;
  let serialDisconnectListeners = [];
  let firmwareVersion = "dev";
  let legacyFirmware = false;

  const counts = {
    key: {left: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], right: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]},
    mode_button: [0, 0],
    oct_button: {left: [0, 0], right: [0, 0]},
    source_switch: 0,
    pot: [0, 0, 0]
  };

  const live = {
    midiRx: 0,
    note: {left: 48, right: 60}
  };

  const deviceSettings = {
    source: "line",
    left: {mode: 0, mix: 0.5, decay: 2.0, volume: 0.8, threshold: 0.4125},
    right: {mode: 0, mix: 0.5, decay: 2.0, volume: 0.8, threshold: 0.4125},
    shared: {
      a3_hz: 440.0,
      tuning: -1,
      pre_clip_gain: 0.2475,
      post_clip_gain: 0.825,
      midi: {left: 1, right: 2, both: 3},
      mpe_enabled: false,
      line_input_mono: false
    }
  };

  const imageSpecs = [
    {name: "bootloader", path: "Wingie2-v9.9.9.bootloader.bin", offset: 0x1000, length: 512, seed: 0x11},
    {name: "partitions", path: "Wingie2-v9.9.9.partitions.bin", offset: 0x8000, length: 256, seed: 0x22},
    {name: "boot_app0", path: "boot_app0-v9.9.9.bin", offset: 0xe000, length: 128, seed: 0x33},
    {name: "app", path: "Wingie2-v9.9.9.bin", offset: 0x10000, length: 2048, seed: 0x44}
  ];
  const images = new Map();
  const failureCount = new Map();
  const esptoolLog = [];

  for (const spec of imageSpecs) {
    const bytes = new Uint8Array(spec.length);
    for (let index = 0; index < bytes.length; index += 1) bytes[index] = (spec.seed + index * 13) & 0xff;
    images.set(spec.path, bytes);
  }

  function scenario() {
    return new URLSearchParams(location.search).get("scenario") || "current";
  }

  function hex(bytes) {
    return Array.from(bytes, value => value.toString(16).padStart(2, "0")).join("");
  }

  async function sha256(bytes) {
    return hex(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)));
  }

  async function manifest() {
    const parts = [];
    for (const spec of imageSpecs) {
      const bytes = images.get(spec.path);
      parts.push({
        name: spec.name,
        path: spec.path,
        offset: spec.offset,
        size: bytes.length,
        sha256: await sha256(bytes)
      });
    }
    return {
      schema: 1,
      name: "Wingie2 Mock Firmware",
      version: "v9.9.9-test",
      chipFamily: "ESP32",
      esptoolJs: "0.6.0",
      flash: {mode: "dio", frequency: "80m", size: "4MB", eraseAll: false},
      preserve: [{name: "nvs", offset: 0x9000, size: 0x5000}],
      parts
    };
  }

  const originalFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const href = typeof input === "string" ? input : input.href || input.url;
    const url = new URL(href, location.href);
    const path = decodeURIComponent(url.pathname.split("/").pop());
    if (path === "manifest.json") {
      return new Response(JSON.stringify(await manifest()), {
        status: 200,
        headers: {"Content-Type": "application/json"}
      });
    }
    if (images.has(path)) {
      return new Response(images.get(path).slice(), {status: 200});
    }
    return originalFetch(input, init);
  };

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function noteHz(note) {
    return deviceSettings.shared.a3_hz * Math.pow(2, (note - 69) / 12);
  }

  function failIfRequested(request) {
    if (!failure || failure.operation !== request.op) return null;
    const code = failure.code;
    failure = null;
    return {v: 1, id: request.id, ok: false, error: {code}};
  }

  function applyMockSetParam(request) {
    const t = request.target;
    const n = request.name;
    const v = Number(request.value);
    if (t === "left" || t === "right") {
      if (n === "mode") deviceSettings[t].mode = Math.round(v);
      else if (n === "mix") deviceSettings[t].mix = Math.max(0, Math.min(1, v));
      else if (n === "decay") deviceSettings[t].decay = Math.max(0.1, Math.min(10, v));
      else if (n === "volume") deviceSettings[t].volume = Math.max(0, Math.min(1, v));
      else if (n === "threshold") deviceSettings[t].threshold = v;
      else return null;
      return deviceSettings[t][n];
    }
    if (t === "shared") {
      if (n === "mpe_enabled") { deviceSettings.shared.mpe_enabled = Boolean(Math.round(v)); return deviceSettings.shared.mpe_enabled ? 1 : 0; }
      if (n === "line_input_mono") { deviceSettings.shared.line_input_mono = Boolean(Math.round(v)); return deviceSettings.shared.line_input_mono ? 1 : 0; }
      if (n === "tuning") { deviceSettings.shared.tuning = Math.round(v); return deviceSettings.shared.tuning; }
      if (n === "a3_hz") { deviceSettings.shared.a3_hz = v; return deviceSettings.shared.a3_hz; }
      if (n === "pre_clip_gain") { deviceSettings.shared.pre_clip_gain = v; return deviceSettings.shared.pre_clip_gain; }
      if (n === "post_clip_gain") { deviceSettings.shared.post_clip_gain = v; return deviceSettings.shared.post_clip_gain; }
      if (n === "midi_left") { deviceSettings.shared.midi.left = Math.round(v); return deviceSettings.shared.midi.left; }
      if (n === "midi_right") { deviceSettings.shared.midi.right = Math.round(v); return deviceSettings.shared.midi.right; }
      if (n === "midi_both") { deviceSettings.shared.midi.both = Math.round(v); return deviceSettings.shared.midi.both; }
    }
    return null;
  }

  function responseFor(request) {
    const failed = failIfRequested(request);
    if (failed) return failed;
    if (request.op === "hello") {
      const response = {
        v: 1, id: request.id, ok: true, op: "hello", device: "Wingie2",
        capabilities: ["settings", "ratio_mode", "cave_config", "mpe"], config_schema: 6,
        transport: {baud: 115200, max_frame: 1024}
      };
      if (!legacyFirmware) response.firmware = firmwareVersion;
      return response;
    }
    if (request.op === "get_controls") {
      if (legacyFirmware) return {v: 1, id: request.id, ok: false, error: {code: "unknown_operation"}};
      if (request.reset === true) {
        counts.key.left = counts.key.left.map(() => 0);
        counts.key.right = counts.key.right.map(() => 0);
        counts.mode_button = [0, 0];
        counts.oct_button.left = [0, 0];
        counts.oct_button.right = [0, 0];
        counts.source_switch = 0;
        counts.pot = [0, 0, 0];
      }
      return {
        v: 1, id: request.id, ok: true, op: "get_controls",
        midi_rx: live.midiRx,
        note: clone(live.note),
        counts: clone(counts)
      };
    }
    if (request.op === "get_settings") {
      if (legacyFirmware) return {v: 1, id: request.id, ok: false, error: {code: "unknown_operation"}};
      return {
        v: 1, id: request.id, ok: true, op: "get_settings",
        source: deviceSettings.source,
        dirty: false,
        dirty_all: false,
        left: clone(deviceSettings.left),
        right: clone(deviceSettings.right),
        shared: clone(deviceSettings.shared)
      };
    }
    if (request.op === "set_param") {
      if (legacyFirmware) return {v: 1, id: request.id, ok: false, error: {code: "unknown_operation"}};
      const canonical = applyMockSetParam(request);
      if (canonical === null) return {v: 1, id: request.id, ok: false, error: {code: "invalid_parameter"}};
      return {v: 1, id: request.id, ok: true, op: "set_param", value: canonical, dirty: true, caves_changed: false};
    }
    if (request.op === "status") {
      if (legacyFirmware) return {v: 1, id: request.id, ok: false, error: {code: "unknown_operation"}};
      return {
        v: 1, id: request.id, ok: true, op: "status",
        mode: {left: deviceSettings.left.mode, right: deviceSettings.right.mode},
        note: clone(live.note),
        fundamental_hz: {left: noteHz(live.note.left), right: noteHz(live.note.right)},
        midi_rx: live.midiRx
      };
    }
    return {v: 1, id: request.id, ok: false, error: {code: "unknown_operation"}};
  }

  function emit(response) {
    if (controller) {
      const prefix = logPrefixNext;
      logPrefixNext = "";
      controller.enqueue(encoder.encode(`${prefix}<${JSON.stringify(response)}\n`));
    }
  }

  async function processChunk(chunk) {
    inputBuffer += decoder.decode(chunk, {stream: true});
    let newline = inputBuffer.indexOf("\n");
    while (newline >= 0) {
      const line = inputBuffer.slice(0, newline).trim();
      inputBuffer = inputBuffer.slice(newline + 1);
      if (line === "") {
        flushNewlines += 1;
      } else if (line.startsWith("@")) {
        const request = JSON.parse(line.slice(1));
        writes.push(clone(request));
        const response = responseFor(request);
        if (responseDelay) await new Promise((resolve) => window.setTimeout(resolve, responseDelay));
        if (silence && silence.operation === request.op && silence.remaining > 0) {
          silence.remaining -= 1;
          if (silence.remaining <= 0) silence = null;
          newline = inputBuffer.indexOf("\n");
          continue;
        }
        emit(response);
      }
      newline = inputBuffer.indexOf("\n");
    }
  }

  const port = {
    readable: null,
    writable: null,
    async open() {
      if (openFailuresRemaining > 0) {
        openFailuresRemaining -= 1;
        throw new DOMException("Mock open failure", openFailureName);
      }
      if (opened || transportOpen) throw new DOMException("Port is already open", "InvalidStateError");
      opened = true;
      this.readable = new ReadableStream({start(streamController) { controller = streamController; }});
      this.writable = new WritableStream({write: processChunk});
    },
    async close() {
      const readable = this.readable;
      const writable = this.writable;
      while ((readable && readable.locked) || (writable && writable.locked)) {
        await new Promise((resolve) => setTimeout(resolve, 5));
      }
      if (controller) {
        try { controller.close(); } catch {
        }
      }
      controller = null;
      opened = false;
      inputBuffer = "";
      this.readable = null;
      this.writable = null;
    }
  };

  Object.defineProperty(navigator, "serial", {
    configurable: true,
    value: {
      async requestPort() {
        requestPortCount += 1;
        const current = scenario();
        if (current === "no-port") throw new DOMException("No port selected", "NotFoundError");
        if (current === "port-busy") throw new DOMException("Port is already open", "NetworkError");
        return port;
      },
      addEventListener(type, listener) {
        if (type === "disconnect" && typeof listener === "function" && !serialDisconnectListeners.includes(listener)) {
          serialDisconnectListeners.push(listener);
        }
      },
      removeEventListener(type, listener) {
        if (type === "disconnect") {
          serialDisconnectListeners = serialDisconnectListeners.filter((fn) => fn !== listener);
        }
      }
    }
  });

  class MockTransport {
    constructor(selectedPort, tracing) {
      this.port = selectedPort;
      this.connected = false;
      this.reader = null;
      this._lockHeld = false;
      this._unlockResolve = null;
    }

    async connect() {
      if (opened || transportOpen) {
        throw new DOMException("Port is already open", "NetworkError");
      }
      transportOpen = true;
      this.connected = true;
    }

    async setDTR(value) {}
    async setRTS(value) {
      if (failReset) throw new Error("Mock RTS reset failed");
    }

    async disconnect() {
      transportDisconnects += 1;
      esptoolLog.push({type: "disconnect"});
      const behavior = disconnectBehavior;
      disconnectBehavior = null;
      if (behavior && behavior.holdReaderLock) {
        this._lockHeld = true;
        this.port.readable = {locked: true};
        this.port.writable = {locked: false};
        this.reader = {
          cancel: async () => {
            this._lockHeld = false;
            this.port.readable = {locked: false};
            if (this._unlockResolve) this._unlockResolve();
          }
        };
        await new Promise((resolve) => {
          this._unlockResolve = resolve;
          if (!this._lockHeld) resolve();
        });
        this.port.readable = null;
        this.port.writable = null;
        this.reader = null;
        transportOpen = false;
        this.connected = false;
        return;
      }
      if (behavior && behavior.hang) {
        this.port.readable = {locked: true};
        this.port.writable = {locked: false};
        await new Promise(() => {});
      }
      if (behavior && behavior.fail) {
        this.port.readable = {locked: false};
        this.port.writable = {locked: false};
        transportOpen = false;
        this.connected = false;
        throw new Error(behavior.message || "Mock transport disconnect failed");
      }
      transportOpen = false;
      this.connected = false;
    }
  }

  class MockESPLoader {
    constructor(options) {
      this.options = options;
      this.chip = null;
      esptoolLog.push({type: "loader", baudrate: options.baudrate});
    }

    async main(mode) {
      const current = scenario();
      await this.options.transport.connect();
      esptoolLog.push({type: "main", mode, scenario: current});
      if (current === "boot-fail") throw new Error("Failed to connect to ESP32: Timed out waiting for packet header");
      this.chip = {CHIP_NAME: current === "wrong-chip" ? "ESP32-S3" : "ESP32"};
      return current === "wrong-chip" ? "ESP32-S3 (revision 0)" : "ESP32-D0WDQ6 (revision 1)";
    }

    async writeFlash(options) {
      const address = options.fileArray[0].address;
      const current = scenario();
      esptoolLog.push({
        type: "write",
        address,
        flashMode: options.flashMode,
        flashFreq: options.flashFreq,
        flashSize: options.flashSize,
        eraseAll: options.eraseAll,
        compress: options.compress
      });
      options.reportProgress(0, 0, options.fileArray[0].data.length);
      options.reportProgress(0, options.fileArray[0].data.length, options.fileArray[0].data.length);

      const key = `${current}:${address}`;
      const failures = failureCount.get(key) || 0;
      if (current === "md5-mismatch-once" && address === 0x8000 && failures === 0) {
        failureCount.set(key, failures + 1);
        throw new Error("MD5 of file does not match data in flash!");
      }
      if (current === "write-fail-once" && address === 0xe000 && failures === 0) {
        failureCount.set(key, failures + 1);
        throw new Error("Serial data write failed");
      }
      if (address === 0x10000) {
        firmwareVersion = "v9.9.9-test";
        legacyFirmware = false;
      }
    }

    async after(mode) {}
  }

  function mockMd5(bytes) {
    let sum = 0;
    for (const value of bytes) sum = (sum + value) >>> 0;
    return sum.toString(16).padStart(32, "0").slice(-32);
  }

  // ---- Web MIDI mock ----

  const midiOutputs = new Map();
  const midiSent = [];
  let midiAcknowledge = true;
  let midiPolyFlip = false;

  function installMidiAccess() {
    const access = {
      outputs: midiOutputs,
      addEventListener() {},
      removeEventListener() {}
    };
    Object.defineProperty(navigator, "requestMIDIAccess", {
      configurable: true,
      value: async () => access
    });
    return access;
  }

  navigator.requestMIDIAccess = navigator.requestMIDIAccess || (() => Promise.reject(new Error("not installed")));

  function mockOutput(id, name) {
    return {
      id,
      name,
      send(data) {
        midiSent.push({id, data: Array.from(data)});
        if (!midiAcknowledge) return;
        const status = data[0] & 0xf0;
        const ch = (data[0] & 0x0f) + 1;
        if (status === 0x80 || status === 0x90) {
          live.midiRx += 1;
        }
        if (status === 0x90 && data[2] > 0 && !deviceSettings.shared.mpe_enabled) {
          if (ch === deviceSettings.shared.midi.left) live.note.left = data[1];
          if (ch === deviceSettings.shared.midi.right) live.note.right = data[1];
          if (ch === deviceSettings.shared.midi.both) {
            if (midiPolyFlip) live.note.right = data[1];
            else live.note.left = data[1];
            midiPolyFlip = !midiPolyFlip;
          }
        }
      }
    };
  }

  // ---- Web Audio + Synthetic Wingie2 Physics Mock ----

  const audioEvents = [];
  let audioFault = "healthy";
  let audioSampleRate = 48000;
  let audioSessionOpenCount = 0;
  let audioSessionCloseCount = 0;
  let openSessionHook = null;

  const audioDevices = [
    {deviceId: "audio-out-1", kind: "audiooutput", label: "USB Audio CODEC", maxChannels: 2},
    {deviceId: "audio-out-ucx", kind: "audiooutput", label: "Fireface UCX", maxChannels: 8},
    {deviceId: "audio-in-1", kind: "audioinput", label: "USB Audio CODEC", maxChannels: 2},
    {deviceId: "audio-in-ucx", kind: "audioinput", label: "Fireface UCX", maxChannels: 4}
  ];

  class MockAudioContext {
    constructor(options = {}) {
      audioEvents.push({type: "create", sinkId: options && options.sinkId !== undefined ? options.sinkId : null});
      this.sampleRate = audioSampleRate;
      this.currentTime = 0;
      this.sinkId = options && typeof options.sinkId === "string" ? options.sinkId : "";
      const dev = this.sinkId ? audioDevices.find((d) => d.kind === "audiooutput" && d.deviceId === this.sinkId) : null;
      this.destination = {maxChannelCount: dev ? dev.maxChannels : 2, channelCount: 2};
    }
    async setSinkId(deviceId) {
      this.sinkId = deviceId;
      const dev = audioDevices.find((d) => d.kind === "audiooutput" && d.deviceId === deviceId);
      this.destination.maxChannelCount = dev ? dev.maxChannels : 2;
      audioEvents.push({type: "sink", deviceId, maxChannels: this.destination.maxChannelCount});
    }
    async resume() { audioEvents.push({type: "resume"}); }
    async close() { audioEvents.push({type: "close"}); }
  }

  const mediaDevicesMock = {
    async getUserMedia(constraints) {
      const id = constraints && constraints.audio && constraints.audio.deviceId && constraints.audio.deviceId.exact;
      const dev = audioDevices.find((d) => d.kind === "audioinput" && d.deviceId === id);
      const chCount = dev ? dev.maxChannels : 2;
      audioEvents.push({type: "getusermedia", deviceId: id || "default", channels: chCount});
      const track = {
        getSettings() { return {channelCount: chCount}; },
        stop() { audioEvents.push({type: "track-stop", deviceId: id || "default"}); }
      };
      return {
        mock: "stream",
        getTracks() { return [track]; },
        getAudioTracks() { return [track]; }
      };
    },
    async enumerateDevices() {
      return audioDevices.map((d) => ({deviceId: d.deviceId, kind: d.kind, label: d.label}));
    }
  };

  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: mediaDevicesMock
  });

  function synthesizeWingieAudio(stimulus, durationSec, soakWindowIndex) {
    const sr = audioSampleRate;
    const n = Math.max(4096, Math.floor(sr * durationSec));
    const left = new Float32Array(n);
    const right = new Float32Array(n);
    const volL = opened ? deviceSettings.left.volume : 1.0;
    const volR = opened ? deviceSettings.right.volume : 1.0;
    const mixL = opened ? deviceSettings.left.mix : 0.0;
    const mixR = opened ? deviceSettings.right.mix : 0.0;
    const isMic = opened && deviceSettings.source === "mic";
    const isMonoLine = opened && deviceSettings.shared.line_input_mono && !isMic;

    let seed = 0x2468ace1 + soakWindowIndex * 9973 + Math.round((stimulus.freq || 0) * 17);
    const noise = () => {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      return ((seed / 0x80000000) - 1) * 1e-5; // ~-100 dBFS thermal floor
    };

    const gain = audioFault === "clipping" ? 30.0 : (audioFault === "no-cable" ? 0.0 : 0.72);
    const deadRight = audioFault === "dead-right";
    const dropoutNow = audioFault === "soak-dropout" && soakWindowIndex >= 3;

    for (let i = 0; i < n; i += 1) {
      const t = i / sr;
      let sL = noise();
      let sR = noise();

      if (audioFault === "idle-hum") {
        const hum = 0.011 * Math.sin(2 * Math.PI * 50 * t); // ~-42 dBFS
        sL += hum;
        sR += hum;
      }

      if (isMic && volL > 0.05) {
        // Real healthy room ambiance: correlated 64 Hz + 110 Hz + mic self-noise (~-63 dBFS)
        const room = 0.00045 * Math.sin(2 * Math.PI * 64.3 * t) + 0.00028 * Math.sin(2 * Math.PI * 112.0 * t);
        const selfL = noise() * 75;
        const selfR = noise() * 72;
        sL += (room + selfL) * volL;
        sR += (room * 0.96 + selfR) * volR;
        if (audioFault === "bad-mic-left") {
          // Uncorrelated strong low-frequency rumble only on MIC1
          sL += (0.005 * Math.sin(2 * Math.PI * 33 * t) + 0.004 * Math.sin(2 * Math.PI * 77 * t) + 0.003 * Math.sin(2 * Math.PI * 141 * t)) * volL;
        }
      } else if (stimulus.type === "sine" && audioFault !== "no-cable") {
        const freq = stimulus.freq || 1000;
        const amp = (stimulus.amp || 0.35) * gain;
        const chMode = stimulus.channels || "LR";
        let lfScale = 1.0;
        if (freq <= 150) {
          lfScale = audioFault === "lf-rolloff" ? 0.25 : 0.94; // -12dB fault vs -0.54dB healthy
        }
        const raw = Math.sin(2 * Math.PI * freq * t);
        const dist = audioFault === "high-thd"
          ? 0.05 * Math.sin(4 * Math.PI * freq * t) + 0.03 * Math.sin(6 * Math.PI * freq * t)
          : 0.00002 * Math.sin(4 * Math.PI * freq * t);
        let inL = (chMode === "L" || chMode === "LR") ? amp * lfScale * (raw + dist) : 0;
        let inR = (chMode === "R" || chMode === "LR") ? amp * lfScale * (raw + dist) : 0;
        if (isMonoLine || audioFault === "mono-short") {
          const mono = 0.5 * (inL + inR);
          inL = mono;
          inR = mono;
        } else {
          // 76 dB natural stereo isolation
          const leak = 0.00016;
          const origL = inL;
          inL += inR * leak;
          inR += origL * leak;
        }
        sL += inL * (1 - mixL) * volL;
        sR += inR * (1 - mixR) * volR;
      } else if (stimulus.type === "burst" && audioFault !== "no-cable") {
        const fL = noteHz(live.note.left);
        const fR = noteHz(live.note.right);
        const clipScale = Math.min(1.0, (deviceSettings.shared.pre_clip_gain / 0.2475) * (deviceSettings.shared.post_clip_gain / 0.825));
        const env = Math.exp(-t * 1.4) * clipScale;
        // 模拟真实 Wingie2 String 9 次谐波，其中 5 次谐波最强（复现评审 P0 #1 反例）
        sL += 0.12 * env * (0.6 * Math.sin(2 * Math.PI * fL * t) + 0.8 * Math.sin(4 * Math.PI * fL * t) + 1.0 * Math.sin(10 * Math.PI * fL * t)) * mixL * volL;
        sR += 0.12 * env * (0.7 * Math.sin(2 * Math.PI * fR * t) + 1.0 * Math.sin(4 * Math.PI * fR * t) + 0.5 * Math.sin(6 * Math.PI * fR * t)) * mixR * volR;
      }

      if (deadRight || dropoutNow) sR = noise();
      left[i] = Math.max(-1, Math.min(1, sL));
      right[i] = Math.max(-1, Math.min(1, sR));
    }
    return {sampleRate: sr, left, right};
  }

  const audioBenchMock = {
    async openSession(config) {
      if (typeof openSessionHook === "function") {
        await openSessionHook(config);
      }
      audioSessionOpenCount += 1;
      audioEvents.push({type: "session-open", ...config});
      let currentStimulus = {type: "none"};
      let soakWindowIdx = 0;
      let closed = false;
      return {
        sampleRate: audioSampleRate,
        async runStimulusAndCapture(stimulus, durationSec, signal) {
          if (signal && signal.aborted) throw new Error("aborted");
          if (closed) throw new Error("session closed");
          audioEvents.push({type: "capture", stimulus: stimulus.type, freq: stimulus.freq || 0, channels: stimulus.channels || "-", durationSec});
          await new Promise((r) => window.setTimeout(r, 4));
          if (signal && signal.aborted) throw new Error("aborted");
          return synthesizeWingieAudio(stimulus, durationSec, 0);
        },
        startContinuousSine(freq, amp, channels = "LR") {
          soakWindowIdx = 0;
          currentStimulus = {type: "sine", freq, amp, channels};
          audioEvents.push({type: "sine-start", freq, amp, channels});
        },
        stopStimulus() {
          currentStimulus = {type: "none"};
          audioEvents.push({type: "sine-stop"});
        },
        async captureWindow(durationSec, signal) {
          if (signal && signal.aborted) throw new Error("aborted");
          if (closed) throw new Error("session closed");
          soakWindowIdx += 1;
          await new Promise((r) => window.setTimeout(r, 4));
          if (signal && signal.aborted) throw new Error("aborted");
          return synthesizeWingieAudio(currentStimulus, durationSec, soakWindowIdx);
        },
        async close() {
          if (!closed) {
            closed = true;
            audioSessionCloseCount += 1;
            audioEvents.push({type: "session-close"});
          }
        }
      };
    }
  };

  window.__WINGIE_PROD_MOCK__ = {
    esptool: {Transport: MockTransport, ESPLoader: MockESPLoader},
    md5: mockMd5,
    timing: {sleepScale: 0.02},
    audioBench: audioBenchMock,
    writes,
    clearWrites() { writes.length = 0; },
    setDeviceVersion(value) { firmwareVersion = String(value); },
    setLegacyFirmware(value) { legacyFirmware = Boolean(value); },
    setSource(value) {
      const next = value === "mic" ? "mic" : "line";
      if (deviceSettings.source !== next) {
        deviceSettings.source = next;
        counts.source_switch += 1;
      }
    },
    setSettings(patch) {
      if (patch.source) deviceSettings.source = patch.source;
      if (patch.left) Object.assign(deviceSettings.left, patch.left);
      if (patch.right) Object.assign(deviceSettings.right, patch.right);
      if (patch.shared) {
        if (patch.shared.midi) Object.assign(deviceSettings.shared.midi, patch.shared.midi);
        const rest = {...patch.shared};
        delete rest.midi;
        Object.assign(deviceSettings.shared, rest);
      }
    },
    setCounts(values) {
      if (values.key) {
        if (values.key.left) counts.key.left = values.key.left.map(Number);
        if (values.key.right) counts.key.right = values.key.right.map(Number);
      }
      if (values.mode_button) counts.mode_button = values.mode_button.map(Number);
      if (values.oct_button) {
        if (values.oct_button.left) counts.oct_button.left = values.oct_button.left.map(Number);
        if (values.oct_button.right) counts.oct_button.right = values.oct_button.right.map(Number);
      }
      if (values.source_switch !== undefined) counts.source_switch = Number(values.source_switch);
      if (values.pot) counts.pot = values.pot.map(Number);
    },
    setMidi(values) {
      if (values.midiRx !== undefined) live.midiRx = Number(values.midiRx);
      if (values.note) Object.assign(live.note, values.note);
    },
    failNext(operation, code = "mock_failure") { failure = {operation, code}; },
    swallowNext(operation, count = 1) { silence = count > 0 ? {operation, remaining: Number(count)} : null; },
    setLogPrefixNext(prefix) { logPrefixNext = String(prefix || ""); },
    setNextOpenFailures(count, errorName = "NetworkError") {
      openFailuresRemaining = Math.max(0, Number(count) || 0);
      openFailureName = String(errorName || "NetworkError");
    },
    setFailReset(value) { failReset = Boolean(value); },
    setTransportDisconnectBehavior(behavior) { disconnectBehavior = behavior || null; },
    dispatchSerialDisconnect() {
      const event = {type: "disconnect", target: port};
      serialDisconnectListeners.slice().forEach((listener) => listener(event));
    },
    injectReadError(name = "NetworkError", message = "Mock serial read error") {
      const recoverable = ["FramingError", "BreakError", "BufferOverrunError", "ParityError"].includes(name);
      const err = new DOMException(message, name);
      const oldController = controller;
      if (recoverable && opened) {
        port.readable = new ReadableStream({start(streamController) { controller = streamController; }});
      } else {
        controller = null;
        port.readable = null;
      }
      if (oldController) {
        try { oldController.error(err); } catch (_) {}
      }
    },
    endReadableStream() {
      const oldController = controller;
      controller = null;
      if (oldController) {
        try { oldController.close(); } catch (_) {}
      }
    },
    resetRequestPortCount() { requestPortCount = 0; },
    setResponseDelay(milliseconds) { responseDelay = Math.max(0, Number(milliseconds) || 0); },
    esptoolLog,
    midiAccess: installMidiAccess(),
    midi: {
      installDevice(id, name) {
        midiOutputs.set(id, mockOutput(id, name));
      },
      sent: midiSent,
      setAcknowledge(value) {
        midiAcknowledge = Boolean(value);
      },
      snapshot() {
        return {outputs: Array.from(midiOutputs.keys()), sent: midiSent.slice()};
      }
    },
    audio: {
      events: audioEvents,
      setFault(name) { audioFault = String(name || "healthy"); },
      setSampleRate(sr) { audioSampleRate = Number(sr) || 48000; },
      setOpenSessionHook(fn) { openSessionHook = fn || null; },
      setBypassBenchMock(bypass) {
        window.__WINGIE_PROD_MOCK__.audioBench = bypass ? null : audioBenchMock;
      },
      setAudioContext(value) {
        window.AudioContext = value || MockAudioContext;
        window.webkitAudioContext = value || MockAudioContext;
      },
      snapshot() {
        return {
          fault: audioFault,
          sampleRate: audioSampleRate,
          sessionsOpen: audioSessionOpenCount,
          sessionsClosed: audioSessionCloseCount
        };
      }
    },
    snapshot() {
      return {
        opened,
        transportOpen,
        transportDisconnects,
        requestPortCount,
        flushNewlines,
        firmwareVersion,
        legacyFirmware,
        settings: clone(deviceSettings),
        counts: clone(counts),
        midiRx: live.midiRx,
        note: clone(live.note),
        esptoolLog: esptoolLog.slice()
      };
    }
  };

  window.__WINGIE_PROD_MOCK__.midi.installDevice("midi-out-1", "USB MIDI DevicePort 1");
  window.__WINGIE_PROD_MOCK__.audio.setAudioContext(null);
})();
