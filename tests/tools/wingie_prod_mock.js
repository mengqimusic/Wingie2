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

  function failIfRequested(request) {
    if (!failure || failure.operation !== request.op) return null;
    const code = failure.code;
    failure = null;
    return {v: 1, id: request.id, ok: false, error: {code}};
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

  function installMidiAccess() {
    const access = {
      outputs: midiOutputs,
      addEventListener() {}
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
        if (midiAcknowledge) {
          if (data[0] === 0x80 || (data[0] & 0xf0) === 0x80) live.midiRx += 1;
          if ((data[0] & 0xf0) === 0x90) live.midiRx += 1;
        }
      }
    };
  }

  window.__WINGIE_PROD_MOCK__ = {
    esptool: {Transport: MockTransport, ESPLoader: MockESPLoader},
    md5: mockMd5,
    writes,
    clearWrites() { writes.length = 0; },
    setDeviceVersion(value) { firmwareVersion = String(value); },
    setLegacyFirmware(value) { legacyFirmware = Boolean(value); },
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
        // 模拟 Web Serial 规范：可恢复帧错使当前 stream error，同时浏览器立刻重建新的 port.readable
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
      // 保留 port.readable 为已关闭的流对象（不置空），贴近 WHATWG ReadableStream 纯 EOF 行为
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
    snapshot() {
      return {
        opened,
        transportOpen,
        transportDisconnects,
        requestPortCount,
        flushNewlines,
        firmwareVersion,
        legacyFirmware,
        counts: clone(counts),
        midiRx: live.midiRx,
        note: clone(live.note),
        esptoolLog: esptoolLog.slice()
      };
    }
  };

  window.__WINGIE_PROD_MOCK__.midi.installDevice("midi-out-1", "USB MIDI DevicePort 1");

  // ---- Web Audio mock ----

  const audioEvents = [];
  const audioDevices = [
    {deviceId: "audio-out-1", kind: "audiooutput", label: "USB Audio CODEC"},
    {deviceId: "audio-out-default", kind: "audiooutput", label: "Default"}
  ];

  class MockAudioContext {
    constructor() {
      audioEvents.push({type: "create"});
      this.currentTime = 0;
      this.destination = {mock: "destination"};
      this.sinkId = null;
    }

    async setSinkId(deviceId) {
      this.sinkId = deviceId;
      audioEvents.push({type: "sink", deviceId});
    }

    async resume() {
      audioEvents.push({type: "resume"});
    }

    async close() {
      audioEvents.push({type: "close"});
    }

    createOscillator() {
      return {
        type: "",
        frequency: {value: 0},
        connect() {},
        start(time) { audioEvents.push({type: "osc-start", time}); },
        stop(time) { audioEvents.push({type: "osc-stop", time}); }
      };
    }

    createGain() {
      return {
        gain: {
          value: 0,
          setValueAtTime(value, time) { audioEvents.push({type: "gain-set", value, time}); },
          linearRampToValueAtTime(value, time) { audioEvents.push({type: "gain-ramp", value, time}); },
          exponentialRampToValueAtTime(value, time) { audioEvents.push({type: "gain-exp", value, time}); }
        },
        connect() {}
      };
    }

    createStereoPanner() {
      return {
        pan: {value: 0},
        connect() {}
      };
    }
  }

  const mediaDevicesMock = {
    async getUserMedia() {
      audioEvents.push({type: "getusermedia"});
      return {
        mock: "stream",
        getTracks() {
          return [{
            stop() {
              audioEvents.push({type: "track-stop"});
            }
          }];
        }
      };
    },
    async enumerateDevices() {
      return audioDevices.map((device) => ({...device}));
    }
  };

  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: mediaDevicesMock
  });

  window.__WINGIE_PROD_MOCK__.audio = {
    events: audioEvents,
    setAudioContext(value) {
      window.AudioContext = value || MockAudioContext;
      window.webkitAudioContext = value || MockAudioContext;
    }
  };
  window.__WINGIE_PROD_MOCK__.audio.setAudioContext(null);
})();
