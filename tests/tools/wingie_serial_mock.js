(() => {
  "use strict";

  try {
    if (typeof localStorage !== "undefined" && !localStorage.getItem("wg-lang")) {
      localStorage.setItem("wg-lang", "zh");
    }
  } catch (_) {}
  try {
    if (typeof navigator !== "undefined") {
      Object.defineProperty(navigator, "language", {configurable: true, value: "zh-CN"});
    }
  } catch (_) {}

  const encoder = new TextEncoder();
  const decoder = new TextDecoder();
  const factoryRatios = [1, 2, 3, 4, 5, 6, 7, 8, 9];
  const writes = [];
  let controller = null;
  let opened = false;
  let inputBuffer = "";
  let flushNewlines = 0;
  let responseDelay = 0;
  let failure = null;
  let silence = null;
  let logPrefixNext = "";
  let serialDisconnectListeners = [];
  let saveCount = 0;
  let ratioRevision = 4;
  let ratios = [0.5, 1, 1.5, 2, 2.5, 3, 4, 5, 7];
  let ratioDirty = false;
  let settingsDirty = false;
  let legacyFirmware = false;

  const settings = {
    source: "mic",
    left: {mode: 4, mix: 0.25, decay: 4.5, volume: 0.5, threshold: 0.165},
    right: {mode: 3, mix: 0.75, decay: 5.5, volume: 0.6, threshold: 0.2475},
    shared: {
      a3_hz: 440,
      tuning: -1,
      pre_clip_gain: 0.495,
      post_clip_gain: 0.55,
      midi: {left: 13, right: 14, both: 15},
      mpe_enabled: false,
      line_input_mono: false
    }
  };

  const status = {
    mode: {left: 4, right: 3},
    note: {left: 60, right: 72},
    fundamental_hz: {left: 261.626, right: 523.251},
    midi_rx: 0,
    cave_active_bank: {left: 0, right: 1}
  };

  const cave = {left: [], right: []};
  for (const side of ["left", "right"]) {
    for (let bank = 0; bank < 3; bank += 1) {
      cave[side][bank] = {
        frequencies: [62, 115, 218, 411, 777, 1500, 2800, 5200, 11000].map((value) => value + bank * 10 + (side === "right" ? 3 : 0)),
        mute: [false, false, bank === 2, false, false, false, false, false, false],
        revision: bank + 1 + (side === "right" ? 10 : 0),
        dirty: false
      };
    }
  }

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function decimalsFor(step) {
    const text = String(step);
    return text.includes(".") ? text.length - text.indexOf(".") - 1 : 0;
  }

  function canonicalize(value, min, max, step) {
    const clipped = Math.min(max, Math.max(min, Number(value)));
    const steps = Math.round((clipped - min) / step);
    return Number((min + steps * step).toFixed(decimalsFor(step)));
  }

  const parameterRanges = {
    left: {
      mode: [0, 4, 1, true], mix: [0, 1, 0.001, false], decay: [0.1, 10, 0.01, false],
      volume: [0, 1, 0.001, false], threshold: [0.0825, 0.99, 0.0825, true]
    },
    right: {
      mode: [0, 4, 1, true], mix: [0, 1, 0.001, false], decay: [0.1, 10, 0.01, false],
      volume: [0, 1, 0.001, false], threshold: [0.0825, 0.99, 0.0825, true]
    },
    shared: {
      a3_hz: [358.08, 521.91, 0.01, true], tuning: [-1, 7, 1, true],
      pre_clip_gain: [0.0825, 0.99, 0.0825, true], post_clip_gain: [0.385, 0.99, 0.055, true],
      midi_left: [1, 16, 1, true], midi_right: [1, 16, 1, true], midi_both: [1, 16, 1, true],
      mpe_enabled: [0, 1, 1, true],
      line_input_mono: [0, 1, 1, true]
    }
  };

  function parameterSpec(target, name) {
    return parameterRanges[target] && parameterRanges[target][name];
  }

  // 与固件 encodeSettings 的 limits 段逐项一致：shared 全部参数 + left/right 的 mode/threshold
  function buildLimits() {
    const limits = {};
    for (const [name, spec] of Object.entries(parameterRanges.shared)) limits[name] = [spec[0], spec[1], spec[2]];
    for (const [name, spec] of Object.entries(parameterRanges.left)) {
      if (name === "mode" || name === "threshold") limits[name] = [spec[0], spec[1], spec[2]];
    }
    return limits;
  }

  function retuneCaves() {
    for (const side of ["left", "right"]) {
      for (const bank of cave[side]) {
        bank.frequencies = bank.frequencies.map((value) => canonicalize(value + 0.01, 16, 16000, 0.01));
        bank.revision += 1;
        bank.dirty = true;
      }
    }
  }

  function setParameter(request) {
    const spec = parameterSpec(request.target, request.name);
    if (!spec) return {v: 1, id: request.id, ok: false, error: {code: "invalid_parameter", field: request.name}};
    const value = canonicalize(request.value, spec[0], spec[1], spec[2]);
    const previousTuning = settings.shared.tuning;
    if (request.target === "shared" && request.name.startsWith("midi_")) settings.shared.midi[request.name.slice(5)] = value;
    else if (request.target === "shared" && (request.name === "mpe_enabled" || request.name === "line_input_mono")) settings.shared[request.name] = Boolean(value);
    else settings[request.target][request.name] = value;
    if (spec[3]) settingsDirty = true;
    const cavesChanged = request.target === "shared" &&
      ((request.name === "tuning" && value !== previousTuning) ||
       (request.name === "a3_hz" && settings.shared.tuning >= 0));
    if (cavesChanged) retuneCaves();
    return {v: 1, id: request.id, ok: true, op: "set_param", value, dirty: settingsDirty, caves_changed: cavesChanged};
  }

  function failIfRequested(request) {
    if (!failure || failure.operation !== request.op) return null;
    const {code, field, message} = failure;
    failure = null;
    const error = {code};
    if (field) error.field = field;
    if (message) error.message = message;
    return {v: 1, id: request.id, ok: false, error};
  }

  function responseFor(request) {
    const failed = failIfRequested(request);
    if (failed) return failed;
    if (request.op === "hello") {
      return {v: 1, id: request.id, ok: true, op: "hello", device: "Wingie2", firmware: "v4.30", capabilities: ["settings", "ratio_mode", "cave_config", "mpe"], config_schema: 6, transport: {baud: 115200, max_frame: 1024}};
    }
    if (request.op === "get_settings") {
      const dirtyAll = settingsDirty || ratioDirty ||
        cave.left.some((bank) => bank.dirty) || cave.right.some((bank) => bank.dirty);
      const response = {v: 1, id: request.id, ok: true, op: "get_settings", source: settings.source, dirty: settingsDirty, dirty_all: dirtyAll, left: clone(settings.left), right: clone(settings.right), shared: clone(settings.shared)};
      if (!legacyFirmware) response.limits = buildLimits();
      return response;
    }
    if (request.op === "get") {
      return {v: 1, id: request.id, ok: true, op: "get", profile: {ratios: ratios.slice(), revision: ratioRevision, dirty: ratioDirty}, factory_profile: {ratios: factoryRatios.slice()}, limits: {min: 0.125, max: 32, step: 0.001, frequency_min: 16, frequency_max: 16000}};
    }
    if (request.op === "status") {
      const response = {v: 1, id: request.id, ok: true, op: "status", ...clone(status), profile_revision: ratioRevision};
      if (!legacyFirmware) response.cave_revision = {left: cave.left.map((bank) => bank.revision), right: cave.right.map((bank) => bank.revision)};
      return response;
    }
    if (request.op === "get_cave") {
      const bank = cave[request.side] && cave[request.side][request.bank];
      if (!bank) return {v: 1, id: request.id, ok: false, error: {code: "invalid_cave_bank"}};
      return {v: 1, id: request.id, ok: true, op: "get_cave", side: request.side, bank: request.bank, active: status.cave_active_bank[request.side] === request.bank, frequencies: bank.frequencies.slice(), mute: bank.mute.slice(), revision: bank.revision, dirty: bank.dirty, limits: {min: 16, max: 16000, step: 0.01}};
    }
    if (request.op === "set_param") return setParameter(request);
    if (request.op === "set") {
      if (Number(request.expected_revision) !== ratioRevision) return {v: 1, id: request.id, ok: false, error: {code: "revision_conflict", field: "expected_revision"}};
      if (!Array.isArray(request.ratios) || request.ratios.length !== 9) return {v: 1, id: request.id, ok: false, error: {code: "invalid_ratio"}};
      ratios = request.ratios.map((value) => canonicalize(value, 0.125, 32, 0.001));
      ratioRevision += 1;
      ratioDirty = true;
      return {v: 1, id: request.id, ok: true, op: "set", state: "queued", revision: ratioRevision};
    }
    if (request.op === "set_cave") {
      const bank = cave[request.side] && cave[request.side][request.bank];
      if (!bank) return {v: 1, id: request.id, ok: false, error: {code: "invalid_cave_bank"}};
      if (Number(request.expected_revision) !== bank.revision) return {v: 1, id: request.id, ok: false, error: {code: "revision_conflict", field: "expected_revision"}};
      if (!Array.isArray(request.frequencies) || request.frequencies.length !== 9 || !Array.isArray(request.mute) || request.mute.length !== 9) return {v: 1, id: request.id, ok: false, error: {code: "invalid_cave_bank", field: "frequencies"}};
      bank.frequencies = request.frequencies.map((value) => canonicalize(value, 16, 16000, 0.01));
      bank.mute = request.mute.map(Boolean);
      bank.revision += 1;
      bank.dirty = true;
      return {v: 1, id: request.id, ok: true, op: "set_cave", state: "queued", revision: bank.revision};
    }
    if (request.op === "reset") {
      if (Number(request.expected_revision) !== ratioRevision) return {v: 1, id: request.id, ok: false, error: {code: "revision_conflict", field: "expected_revision"}};
      ratios = factoryRatios.slice();
      ratioRevision += 1;
      ratioDirty = true;
      return {v: 1, id: request.id, ok: true, op: "reset", state: "queued", revision: ratioRevision};
    }
    if (request.op === "save") {
      saveCount += 1;
      settingsDirty = false;
      ratioDirty = false;
      for (const side of ["left", "right"]) for (const bank of cave[side]) bank.dirty = false;
      return {v: 1, id: request.id, ok: true, op: "save", state: "saved"};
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
      if (opened) throw new DOMException("Port is already open", "InvalidStateError");
      opened = true;
      this.readable = new ReadableStream({start(streamController) { controller = streamController; }});
      this.writable = new WritableStream({write: processChunk});
    },
    async close() {
      const readable = this.readable;
      const writable = this.writable;
      // 与 Chrome WebSerial 一致：close() 等到 readable/writable 的锁全部释放才真正关闭，
      // 等待期间流对象保持存在（可继续被 getReader）。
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
      async requestPort() { return port; },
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

  window.__wingieSerialMock = {
    writes,
    clearWrites() { writes.length = 0; },
    snapshot() {
      return {opened, flushNewlines, settings: clone(settings), settingsDirty, status: clone(status), ratios: ratios.slice(), ratioRevision, ratioDirty, cave: clone(cave), saveCount};
    },
    setSettings(values) {
      if (values.source !== undefined) settings.source = String(values.source);
      if (values.left) Object.assign(settings.left, values.left);
      if (values.right) Object.assign(settings.right, values.right);
      if (values.shared) {
        if (values.shared.midi) Object.assign(settings.shared.midi, values.shared.midi);
        Object.assign(settings.shared, {...values.shared, midi: settings.shared.midi});
      }
      if (values.dirty !== undefined) settingsDirty = Boolean(values.dirty);
    },
    setRatios(values, dirty = true) {
      ratios = values.map(Number);
      ratioRevision += 1;
      ratioDirty = Boolean(dirty);
    },
    setCave(side, bank, values) {
      const target = cave[side][bank];
      if (values.frequencies) target.frequencies = values.frequencies.map(Number);
      if (values.mute) target.mute = values.mute.map(Boolean);
      if (values.dirty !== undefined) target.dirty = Boolean(values.dirty);
      target.revision += 1;
    },
    setStatus(values) {
      if (values.mode) Object.assign(status.mode, values.mode);
      if (values.note) Object.assign(status.note, values.note);
      if (values.fundamental_hz) Object.assign(status.fundamental_hz, values.fundamental_hz);
      if (values.midi_rx !== undefined) status.midi_rx = Number(values.midi_rx);
      if (values.cave_active_bank) Object.assign(status.cave_active_bank, values.cave_active_bank);
    },
    failNext(operation, code = "mock_failure", message = null, field = null) { failure = {operation, code, message, field}; },
    // 模拟面板双键保存：清空所有 dirty 标志，但不递增 ratio/cave revision（与固件 save_all_preferences 一致）
    hardwareSave() {
      saveCount += 1;
      settingsDirty = false;
      ratioDirty = false;
      for (const side of ["left", "right"]) for (const bank of cave[side]) bank.dirty = false;
    },
    // 模拟固件启动期丢帧：收到该操作后不回任何应答（支持连续丢多次），页面请求将按真实超时路径走
    swallowNext(operation, count = 1) { silence = count > 0 ? {operation, remaining: Number(count)} : null; },
    setLogPrefixNext(prefix) { logPrefixNext = String(prefix || ""); },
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
      // 保留 port.readable 为已关闭的流对象（不置空），贴近 WHATWG ReadableStream 纯 EOF 行为
      if (oldController) {
        try { oldController.close(); } catch (_) {}
      }
    },
    setResponseDelay(milliseconds) { responseDelay = Math.max(0, Number(milliseconds) || 0); },
    setLegacyFirmware(value) { legacyFirmware = Boolean(value); },
    // 覆盖单参数 [min,max,step]（get_settings limits 与 set_param 量化同步生效），用于验证页面动态消费 limits
    setLimits(name, min, max, step) {
      for (const target of Object.keys(parameterRanges)) {
        const spec = parameterRanges[target][name];
        if (!spec) continue;
        spec[0] = min;
        spec[1] = max;
        spec[2] = step;
      }
    },
    disconnect() {
      if (controller) {
        try { controller.error(new DOMException("Mock disconnect", "NetworkError")); } catch {
        }
      }
      controller = null;
      opened = false;
      port.readable = null;
      port.writable = null;
    }
  };
})();
