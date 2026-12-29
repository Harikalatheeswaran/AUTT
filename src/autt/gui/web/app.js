/* AUTT window logic.
   Python -> page: gui/api.py calls window.autt.receive([...events]) about ten times a second at most.
   Page -> Python: window.pywebview.api.<method>(...) returns a Promise with the method's result.
   Text from Python is always placed with textContent, never parsed as HTML. */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const NEAR_BOTTOM_PX = 48;
  const SPEED = {
    "parakeet": "Fastest. Text usually appears within a second or two.",
    "faster-whisper": "Slower than Parakeet. Choosing your language helps.",
    "openai-whisper": "Slowest of the offline engines.",
    "openai-api": "Depends on your internet connection.",
  };
  const KIND_LABEL = { microphone: "Microphones", system: "Speakers (records what this PC plays)" };
  const ENGINE_COLUMNS = ["parakeet", "faster-whisper", "openai-whisper", "openai-api"];

  const ui = {
    record: $("record"), status: $("status"), timer: $("timer"),
    device: $("device"), deviceNote: $("device-note"), refresh: $("refresh"),
    engine: $("engine"), engineNote: $("engine-note"),
    language: $("language"), languageNote: $("language-note"),
    theme: $("theme"), mode: $("mode"), modeText: $("mode-text"),
    count: $("count"), copy: $("copy"), saveText: $("save-text"), saveAudio: $("save-audio"), clear: $("clear"),
    transcript: $("transcript"), flow: $("flow"), placeholder: $("placeholder"),
    gate: $("gate"), gateTitle: $("gate-title"), gateText: $("gate-text"),
    gateCommand: $("gate-command"), gateCommandText: $("gate-command-text"), gateCopyCommand: $("gate-copy-command"),
    gateDownload: $("gate-download"), gateProgress: $("gate-progress"), gateBar: $("gate-bar"), gateProgressText: $("gate-progress-text"),
    engineTable: $("engine-table"), languageTable: $("language-table"), languageSearch: $("language-search"),
    componentTable: $("component-table"), aboutList: $("about-list"), credits: $("credits"),
    docsPaths: $("docs-paths"), docsDoctor: $("docs-doctor-command"),
    dlgSaveAudio: $("dlg-save-audio"), dlgSaveAudioText: $("dlg-save-audio-text"),
    dlgOnline: $("dlg-online"),
    dlgInstall: $("dlg-install"), dlgInstallTitle: $("dlg-install-title"), dlgInstallText: $("dlg-install-text"),
    dlgInstallCommand: $("dlg-install-command"), dlgInstallCommandText: $("dlg-install-command-text"), dlgInstallCopy: $("dlg-install-copy"),
    dlgInstallNote: $("dlg-install-note"),
    optionsWrap: $("options-wrap"), options: $("options"), optionsMenu: $("options-menu"), menuBuild: $("menu-build"),
    dlgBuild: $("dlg-build"), buildForm: $("build-form"), buildModels: $("build-models"),
    buildTorch: $("build-torch"), buildTorchNote: $("build-torch-note"),
    buildIconPick: $("build-icon-pick"), buildIconName: $("build-icon-name"), buildIconClear: $("build-icon-clear"),
    buildSizes: $("build-sizes"), buildInternet: $("build-internet"), buildWhere: $("build-where"),
    buildStatus: $("build-status"), buildLog: $("build-log"), buildError: $("build-error"),
    buildOpen: $("build-open"), buildCancel: $("build-cancel"), buildStart: $("build-start"),
    toast: $("toast"), toastText: $("toast-text"), toastAction: $("toast-action"),
  };
  const PLACEHOLDER = ui.placeholder.textContent;

  const state = {
    api: null,
    engines: [], languages: [], components: [], about: null,
    engine: "parakeet", language: "auto",
    engineState: { state: "idle", seq: 0, message: "" },
    devices: [], device: null,
    phase: "idle", // idle | starting | recording | stopping
    pending: [], // session events that arrive while start_recording() is still answering
    segments: new Map(), // segment id -> { el, text, final }
    transcript: "", errors: 0,
    hasAudio: false, audioSaved: false, seconds: 0,
    startedAt: 0, timerId: 0, toastTimer: 0,
    download: null, // { id, fraction, text } while a model downloads
    build: { info: null, models: new Set(), torch: false, icon: null, running: false, error: "" },
  };

  // ---- small helpers -----------------------------------------------------------------------------------

  function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key.startsWith("data-") || key.startsWith("aria-")) node.setAttribute(key, value);
      else node[key] = value;
    }
    node.append(...children.filter((child) => child !== null && child !== undefined));
    return node;
  }

  const option = (value, text) => el("option", { value, text });
  const engineRow = (name) => state.engines.find((row) => row.name === name);
  const shortName = (name) => (engineRow(name) || { short: name }).short;
  const wordCount = (text) => (text.trim() ? text.trim().split(/\s+/).length : 0);
  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const fileName = (path) => String(path).split(/[\\/]/).pop();

  function clock(seconds) {
    const s = Math.max(0, Math.floor(seconds));
    const h = Math.floor(s / 3600);
    const mm = String(Math.floor((s % 3600) / 60)).padStart(2, "0");
    const ss = String(s % 60).padStart(2, "0");
    return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
  }

  async function call(name, ...args) {
    try {
      const result = await state.api[name](...args);
      return result === null || result === undefined ? { ok: false, message: "AUTT did not answer." } : result;
    } catch (err) {
      console.error(name, err);
      return { ok: false, message: `Something went wrong in AUTT (${name}): ${err && err.message ? err.message : err}` };
    }
  }

  function setStatus(text, isError = false) {
    ui.status.textContent = text;
    ui.status.classList.toggle("is-error", isError);
  }

  function toast(message, opts = {}) {
    clearTimeout(state.toastTimer);
    ui.toastText.textContent = message;
    ui.toast.classList.toggle("is-error", Boolean(opts.error));
    if (opts.action) {
      ui.toastAction.textContent = opts.action.label;
      ui.toastAction.onclick = () => { hideToast(); opts.action.run(); };
      ui.toastAction.hidden = false;
    } else {
      ui.toastAction.hidden = true;
      ui.toastAction.onclick = null;
    }
    ui.toast.hidden = false;
    state.toastTimer = setTimeout(hideToast, opts.error ? 9000 : opts.action ? 7000 : 3500);
  }

  function hideToast() {
    clearTimeout(state.toastTimer);
    ui.toast.hidden = true;
  }

  // Resolves with the value of the button the user pressed, or "" for Esc.
  function ask(dialog) {
    return new Promise((resolve) => {
      dialog.returnValue = "";
      dialog.addEventListener("close", () => resolve(dialog.returnValue), { once: true });
      dialog.showModal();
    });
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard) {
        await navigator.clipboard.writeText(text);
        return { ok: true };
      }
    } catch (err) {
      console.warn("Browser clipboard failed, using Windows directly", err);
    }
    return call("copy_text", text);
  }

  function flashLabel(button, text, ms = 1600) {
    const original = button.dataset.label || button.textContent;
    button.dataset.label = original;
    button.textContent = text;
    clearTimeout(button._flash);
    button._flash = setTimeout(() => { button.textContent = original; }, ms);
  }

  // ---- theme, tabs, mode badge -------------------------------------------------------------------------

  function applyTheme(name) {
    document.documentElement.dataset.theme = name;
    ui.theme.value = name;
  }

  const tabs = Array.from(document.querySelectorAll('[role="tab"]'));

  function selectTab(tab, focus = false) {
    for (const t of tabs) {
      const on = t === tab;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      $(t.getAttribute("aria-controls")).hidden = !on;
    }
    if (focus) tab.focus();
  }

  function updateMode() {
    const row = engineRow(state.engine);
    const online = Boolean(row && row.online);
    ui.mode.classList.toggle("online", online);
    ui.mode.classList.toggle("offline", !online);
    ui.modeText.textContent = online ? "Online: audio leaves this PC" : "Offline";
    ui.mode.title = online
      ? "The OpenAI API engine sends your recordings to OpenAI."
      : "Your audio and text stay on this PC.";
  }

  // ---- engine state and the record button -------------------------------------------------------------

  function engineStatusText(es) {
    switch (es.state) {
      case "ready": return "Ready. Press the green button and speak.";
      case "needs-model": return state.download && es.model && state.download.id === es.model.id
        ? "Downloading the speech model..."
        : "Download the speech model to start. You only do this once.";
      case "idle": return "Starting AUTT...";
      default: return es.message || "";
    }
  }

  function applyEngineState(es) {
    state.engineState = es;
    if (es.engine && es.engine !== state.engine) {
      state.engine = es.engine;
      ui.engine.value = es.engine;
      renderLanguageSelect();
    }
    updateMode();
    updateRecordButton();
    renderGate();
    if (state.phase === "idle") {
      setStatus(engineStatusText(es), ["needs-install", "unavailable", "error"].includes(es.state));
    }
  }

  function updateRecordButton() {
    const ready = state.engineState.state === "ready";
    const live = state.phase === "recording" || state.phase === "stopping";
    const r = ui.record;
    r.classList.toggle("is-recording", live);
    r.classList.toggle("is-loading", !live && ["idle", "loading"].includes(state.engineState.state));
    r.setAttribute("aria-pressed", String(live));
    r.setAttribute("aria-label", live ? (state.phase === "stopping" ? "Stopping" : "Stop recording") : "Start recording");
    // Busy (starting or stopping) is aria-disabled rather than disabled, so keyboard focus stays on the button.
    r.disabled = state.phase === "idle" && !ready;
    r.setAttribute("aria-disabled", String(state.phase === "starting" || state.phase === "stopping"));
    if (!live) r.style.setProperty("--level", "0");
    const locked = state.phase !== "idle";
    for (const control of [ui.engine, ui.language, ui.device, ui.refresh]) control.disabled = locked;
  }

  function renderGate() {
    const es = state.engineState;
    const g = ui;
    let show = true;
    g.gateCommand.hidden = true;
    g.gateDownload.hidden = true;
    g.gateProgress.hidden = true;
    if (es.state === "needs-model" && es.model) {
      g.gateTitle.textContent = "One download, then AUTT works offline";
      g.gateText.textContent = `${es.message} The file comes from ${es.model.host}. Nothing you say is sent anywhere.`;
      g.gateDownload.textContent = `Download ${es.model.size_mb} MB`;
      g.gateDownload.dataset.model = es.model.id;
      const running = state.download && state.download.id === es.model.id;
      g.gateDownload.hidden = Boolean(running);
      g.gateProgress.hidden = !running;
      if (running) updateProgress();
    } else if (es.state === "needs-install") {
      g.gateTitle.textContent = `${shortName(es.engine)} is not installed`;
      g.gateText.textContent = `${es.message} You can also pick Parakeet V3 in the Engine list.`;
      if (es.command) {
        g.gateCommandText.textContent = es.command;
        g.gateCommand.hidden = false;
      }
    } else if (es.state === "unavailable" || es.state === "error") {
      g.gateTitle.textContent = `${shortName(es.engine)} cannot start`;
      g.gateText.textContent = `${es.message} You can pick another engine in the Engine list.`;
    } else {
      show = false;
    }
    g.gate.hidden = !show;
    updatePlaceholder();
  }

  // ---- recording -------------------------------------------------------------------------------------

  async function onRecordClick() {
    if (state.phase === "idle") await startRecording();
    else if (state.phase === "recording") await stopRecording();
  }

  async function startRecording() {
    state.phase = "starting";
    state.pending = [];
    updateRecordButton();
    setStatus("Opening the input...");
    const result = await call("start_recording");
    if (!result.ok) {
      state.phase = "idle";
      state.pending = [];
      updateRecordButton();
      setStatus(engineStatusText(state.engineState));
      toast(result.message, { error: true });
      return;
    }
    clearTranscript();
    hideToast(); // an Undo still on screen would mix the old text into this recording
    state.phase = "recording";
    state.errors = 0;
    state.hasAudio = false;
    state.audioSaved = false;
    startTimer();
    const lang = result.language ? ` in ${languageName(result.language)}` : "";
    setStatus(`Listening to ${result.device}${lang}.`);
    updateRecordButton();
    updateActions();
    for (const event of state.pending.splice(0)) onSession(event);
  }

  async function stopRecording() {
    state.phase = "stopping";
    updateRecordButton();
    setStatus("Finishing the last sentence...");
    const result = await call("stop_recording");
    if (!result.ok) {
      // The recording already ended by itself; its "stopped" event is on the way. Never leave the button stuck.
      setTimeout(() => {
        if (state.phase === "stopping") {
          state.phase = "idle";
          stopTimer();
          updateRecordButton();
          updateActions();
          setStatus(result.message || engineStatusText(state.engineState));
        }
      }, 2000);
    }
  }

  function startTimer() {
    state.startedAt = performance.now();
    ui.timer.classList.add("is-live");
    const tick = () => { ui.timer.textContent = clock((performance.now() - state.startedAt) / 1000); };
    tick();
    clearInterval(state.timerId);
    state.timerId = setInterval(tick, 250);
  }

  function stopTimer() {
    clearInterval(state.timerId);
    ui.timer.classList.remove("is-live");
  }

  function onSession(event) {
    if (state.phase === "starting") {
      state.pending.push(event);
      return;
    }
    switch (event.kind) {
      case "status":
        if (event.text !== "listening") setStatus(event.text);
        break;
      case "partial":
        showSegment(event.segment, event.text, false);
        break;
      case "final":
        showSegment(event.segment, event.text, true);
        break;
      case "error":
        state.errors += 1;
        setStatus(event.text, true);
        toast(event.text, { error: true });
        break;
      case "stopped":
        onStopped(event);
        break;
    }
  }

  function onStopped(event) {
    state.phase = "idle";
    stopTimer();
    for (const [id, seg] of state.segments) {
      if (!seg.final) { // a preview that was never locked in
        seg.el.remove();
        state.segments.delete(id);
      }
    }
    state.transcript = event.text || "";
    state.hasAudio = Boolean(event.has_audio);
    state.audioSaved = false;
    state.seconds = event.seconds || 0;
    ui.timer.textContent = clock(state.seconds);
    if (!state.transcript) ui.placeholder.textContent = "No speech was detected. Check the Input list, speak a little louder, then try again.";
    refreshTranscript();
    updateRecordButton();
    const problems = state.errors ? ` ${plural(state.errors, "problem")} reported, see the messages.` : "";
    setStatus(state.transcript
      ? `Stopped after ${clock(state.seconds)}. Copy all puts the whole text on your clipboard.${problems}`
      : `Stopped after ${clock(state.seconds)}. No speech was detected.${problems}`, Boolean(state.errors));
    if (state.hasAudio) askToSaveAudio();
  }

  // ---- transcript ------------------------------------------------------------------------------------

  function clearTranscript() {
    state.segments.clear();
    state.transcript = "";
    ui.flow.replaceChildren();
    ui.placeholder.textContent = PLACEHOLDER;
    refreshTranscript();
  }

  function insertInOrder(id, node) {
    for (const child of ui.flow.children) {
      if (Number(child.dataset.seg) > id) {
        ui.flow.insertBefore(node, child);
        return;
      }
    }
    ui.flow.append(node);
  }

  function showSegment(id, text, final) {
    const box = ui.transcript;
    const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < NEAR_BOTTOM_PX;
    let seg = state.segments.get(id);
    if (!text) {
      if (seg && (final || !seg.final)) {
        seg.el.remove();
        state.segments.delete(id);
      }
    } else if (!(seg && seg.final && !final)) { // a late preview never replaces a locked sentence
      if (!seg) {
        seg = { el: el("span", { class: "seg", "data-seg": String(id) }), text: "", final: false };
        state.segments.set(id, seg);
        insertInOrder(id, seg.el);
      }
      seg.text = text;
      seg.final = final;
      seg.el.textContent = `${text} `;
      seg.el.classList.toggle("partial", !final);
      seg.el.classList.toggle("final", final);
    }
    refreshTranscript();
    if (nearBottom) box.scrollTop = box.scrollHeight;
  }

  function refreshTranscript() {
    const ordered = Array.from(state.segments.entries()).sort((a, b) => a[0] - b[0]);
    if (state.phase !== "idle") {
      state.transcript = ordered.filter(([, s]) => s.final).map(([, s]) => s.text).join(" ");
    }
    const shown = ordered.map(([, s]) => s.text).join(" ");
    const words = wordCount(state.phase === "idle" ? state.transcript : shown);
    ui.count.textContent = words ? plural(words, "word") : "No words yet";
    updatePlaceholder();
    updateActions();
  }

  // "Press the green button" makes no sense while a card above says the engine cannot start yet.
  function updatePlaceholder() {
    ui.placeholder.hidden = !ui.gate.hidden || state.segments.size > 0 || Boolean(state.transcript);
  }

  function updateActions() {
    const idle = state.phase === "idle";
    const hasText = Boolean(state.transcript.trim());
    ui.copy.disabled = !(idle && hasText);
    ui.saveText.disabled = !(idle && hasText);
    ui.clear.disabled = !(idle && hasText);
    ui.saveAudio.disabled = !(idle && state.hasAudio);
    ui.saveAudio.textContent = state.audioSaved ? "Audio saved" : "Save audio (WAV)";
  }

  async function copyAll() {
    if (!state.transcript) return;
    const result = await copyText(state.transcript);
    if (!result.ok) {
      toast(result.message, { error: true });
      return;
    }
    flashLabel(ui.copy, "Copied");
    toast(`Copied ${plural(wordCount(state.transcript), "word")} to the clipboard.`);
  }

  // Empties the text only: the recording stays, so Save audio still works.
  function clearText() {
    const before = {
      segments: Array.from(state.segments), text: state.transcript,
      timer: ui.timer.textContent, status: ui.status.textContent, isError: ui.status.classList.contains("is-error"),
    };
    clearTranscript();
    ui.timer.textContent = clock(0);
    setStatus(engineStatusText(state.engineState), ["needs-install", "unavailable", "error"].includes(state.engineState.state));
    ui.transcript.focus(); // the button is disabled now, so keyboard focus needs a new home
    toast("Text cleared.", { action: { label: "Undo", run: () => {
      state.segments = new Map(before.segments);
      state.transcript = before.text;
      ui.flow.replaceChildren(...before.segments.map(([, seg]) => seg.el));
      refreshTranscript();
      if (state.phase !== "idle") return;
      ui.timer.textContent = before.timer;
      setStatus(before.status, before.isError);
    } } });
  }

  async function saveTranscript() {
    const result = await call("save_transcript", state.transcript);
    if (result.cancelled) return;
    if (!result.ok) toast(result.message, { error: true });
    else toast(`Transcript saved: ${fileName(result.path)}`);
  }

  async function askToSaveAudio() {
    const folder = state.about ? state.about.paths.audio.label : "the Audio folder";
    ui.dlgSaveAudioText.textContent = `${clock(state.seconds)} of audio. AUTT saves it as a WAV file in ${folder}.`;
    if ((await ask(ui.dlgSaveAudio)) === "save") await saveAudio();
  }

  async function saveAudio() {
    const result = await call("save_audio");
    if (!result.ok) {
      toast(result.message, { error: true });
      return;
    }
    state.audioSaved = true;
    updateActions();
    toast(`Audio saved: ${fileName(result.path)}`, { action: { label: "Open folder", run: () => openFolder("audio") } });
  }

  // ---- engines, languages, devices ---------------------------------------------------------------------

  function engineOptionLabel(row) {
    if (!row.installed) return `${row.label} - not installed`;
    if (row.model && !row.model.downloaded) return `${row.label} - needs a download`;
    return row.label;
  }

  function renderEngineSelect() {
    ui.engine.replaceChildren(...state.engines.map((row) => option(row.name, engineOptionLabel(row))));
    ui.engine.value = state.engine;
    const row = engineRow(state.engine);
    ui.engineNote.textContent = row ? row.hint : "";
  }

  const languageName = (code) => (state.languages.find((l) => l.code === code) || { name: code }).name;

  function renderLanguageSelect() {
    const covered = state.languages.filter((l) => l.engines.includes(state.engine));
    ui.language.replaceChildren(option("auto", "Auto-detect"), ...covered.map((l) => option(l.code, l.name)));
    if (!covered.some((l) => l.code === state.language)) state.language = "auto";
    ui.language.value = state.language;
    const row = engineRow(state.engine);
    if (!row) ui.languageNote.textContent = "";
    else if (!row.language_hint) ui.languageNote.textContent = `${row.short} detects the language itself (${covered.length} languages). For others, pick faster-whisper.`;
    else if (state.language === "auto") ui.languageNote.textContent = "This engine guesses the language on every update. Pick yours to make updates faster.";
    else ui.languageNote.textContent = "Language detection is skipped, so updates come faster.";
    ui.engineNote.textContent = row ? row.hint : "";
  }

  async function onEngineChange() {
    const name = ui.engine.value;
    const previous = state.engine;
    let result = await call("select_engine", name, false);
    if (result.needs === "confirm-online") {
      if ((await ask(ui.dlgOnline)) !== "send") {
        ui.engine.value = previous;
        return;
      }
      result = await call("select_engine", name, true);
    }
    if (result.needs === "install") {
      ui.engine.value = previous;
      showInstall(name, result);
      return;
    }
    if (!result.ok) {
      ui.engine.value = previous;
      toast(result.message, { error: true });
      return;
    }
    state.engine = result.engine;
    state.language = result.language;
    renderLanguageSelect();
    updateMode();
    if (result.language_note) toast(result.language_note);
  }

  function showInstall(name, result) {
    ui.dlgInstallTitle.textContent = `${shortName(name)} is not installed`;
    const sizeKnown = !result.size_mb || result.message.includes(`${result.size_mb} MB`);
    ui.dlgInstallText.textContent = sizeKnown
      ? result.message
      : `${result.message} It needs about ${result.size_mb} MB of extra space.`;
    ui.dlgInstallCommand.hidden = !result.command;
    ui.dlgInstallCommandText.textContent = result.command || "";
    ui.dlgInstallNote.hidden = !result.command; // a packaged AUTT has no command to run
    ask(ui.dlgInstall);
  }

  async function onLanguageChange() {
    const code = ui.language.value;
    const previous = state.language;
    const result = await call("select_language", code);
    if (!result.ok) {
      ui.language.value = previous;
      toast(result.message, { error: true });
      return;
    }
    state.language = code;
    renderLanguageSelect();
  }

  function renderDevices(devices, chosen, error) {
    state.devices = devices || [];
    state.device = chosen;
    const groups = [];
    for (const kind of ["microphone", "system"]) {
      const items = state.devices.filter((d) => d.kind === kind);
      if (!items.length) continue;
      groups.push(el("optgroup", { label: KIND_LABEL[kind], class: `kind-${kind}` },
        ...items.map((d) => option(d.id, d.default ? `${d.label} (default)` : d.label))));
    }
    ui.device.replaceChildren(...groups);
    if (chosen) ui.device.value = chosen;
    const picked = state.devices.find((d) => d.id === chosen);
    let note = "";
    if (error) note = error;
    else if (!state.devices.length) note = "No microphone or speaker was found. Connect one, then press the refresh button.";
    else if (picked && picked.kind === "system") note = "Records what this PC plays, for example a video call.";
    ui.deviceNote.textContent = note;
    ui.deviceNote.classList.toggle("is-error", Boolean(error) || !state.devices.length);
  }

  async function onDeviceChange() {
    const id = ui.device.value;
    const previous = state.device;
    const result = await call("select_device", id);
    if (!result.ok) {
      ui.device.value = previous;
      toast(result.message, { error: true });
      return;
    }
    renderDevices(state.devices, id, null);
  }

  async function refreshDevices() {
    const result = await call("list_devices");
    if (result.ok === false) {
      toast(result.message, { error: true });
      return;
    }
    renderDevices(result.devices, result.device, result.error);
    if (!result.error) toast(`Found ${plural(result.devices.length, "input")}.`);
  }

  // ---- downloads -------------------------------------------------------------------------------------

  async function startDownload(modelId) {
    const result = await call("download_model", modelId, true);
    if (!result.ok) {
      toast(result.message, { error: true });
      return;
    }
    state.download = { id: result.model_id, fraction: 0, text: "Starting the download..." };
    applyEngineState(state.engineState);
    renderInfo();
  }

  function updateProgress() {
    const d = state.download;
    if (!d) return;
    for (const bar of document.querySelectorAll(`progress[data-model="${d.id}"]`)) bar.value = d.fraction;
    for (const text of document.querySelectorAll(`[data-progress-text="${d.id}"]`)) text.textContent = d.text;
    if (ui.gateDownload.dataset.model === d.id) {
      ui.gateBar.value = d.fraction;
      ui.gateProgressText.textContent = d.text;
    }
  }

  async function onDownload(event) {
    if (event.error) {
      state.download = null;
      applyEngineState(state.engineState);
      renderInfo();
      toast(event.error, { error: true });
      return;
    }
    if (event.done) {
      state.download = null;
      toast(event.text);
      await refreshInfo();
      return;
    }
    state.download = { id: event.model_id, fraction: event.fraction, text: event.text };
    updateProgress();
  }

  async function refreshInfo() {
    const info = await call("info");
    if (info.ok === false) return;
    state.engines = info.engines;
    state.components = info.components;
    state.about = info.about;
    renderEngineSelect();
    renderLanguageSelect();
    renderEngineTable();
    renderInfo();
    renderAbout();
    renderGate();
  }

  // ---- Languages, Info and About tabs -------------------------------------------------------------------

  function renderEngineTable() {
    const rows = state.engines.map((row) => {
      const count = state.languages.filter((l) => l.engines.includes(row.name)).length;
      const examples = row.name === "parakeet" ? "European languages, English included" : "Includes Tamil, Hindi, Japanese, Arabic";
      let disk = "No download";
      if (row.model) disk = `${row.model.size_mb} MB model${row.size_mb ? ` + ${row.size_mb} MB libraries` : ""}`;
      let internet = "Only once, to download the model";
      if (row.online) internet = "Every recording is sent to OpenAI";
      else if (row.install_extra) internet = "Only once, to install it and download the model";
      return el("tr", {},
        el("td", {}, el("strong", { text: row.short }), row.online ? el("span", { class: "sub", text: "Online, optional" }) : null,
          !row.installed ? el("span", { class: "sub", text: "Not installed" }) : null),
        el("td", {}, el("span", { text: `${count} languages` }), el("span", { class: "sub", text: examples })),
        el("td", { text: SPEED[row.name] || "" }),
        el("td", { text: disk }),
        el("td", { text: internet }));
    });
    ui.engineTable.replaceChildren(...rows);
  }

  function renderLanguageTable() {
    const query = ui.languageSearch.value.trim().toLowerCase();
    const rows = state.languages
      .filter((l) => !query || l.name.toLowerCase().includes(query) || l.code === query)
      .map((l) => el("tr", {},
        el("td", { text: l.name }),
        el("td", { text: l.code }),
        ...ENGINE_COLUMNS.map((name) => l.engines.includes(name)
          ? el("td", { class: "yes" }, el("span", { "aria-hidden": "true", text: "\u2713" }), el("span", { class: "sr-only", text: "yes" }))
          : el("td", { class: "no" }, el("span", { "aria-hidden": "true", text: "\u2013" }), el("span", { class: "sr-only", text: "no" })))));
    if (!rows.length) rows.push(el("tr", {}, el("td", { colSpan: 6, text: "No language matches. Try its English name." })));
    ui.languageTable.replaceChildren(...rows);
  }

  function statusCell(c) {
    const cell = el("td");
    const labels = {
      installed: ["Installed", "ok"], missing: [c.kind === "model" ? "Not downloaded" : "Not installed", "warn"],
      "key set": ["Key set", "ok"], "no key": ["No key", ""],
    };
    const [text, tone] = labels[c.status] || [c.status, ""];
    cell.append(el("span", { class: `tag ${tone}`.trim(), text }));
    if (c.kind === "model" && c.status === "missing") {
      const running = state.download && state.download.id === c.id;
      if (running) {
        cell.append(el("progress", { max: 1, value: state.download.fraction, "data-model": c.id }),
          el("span", { class: "sub", "data-progress-text": c.id, text: state.download.text }));
      } else if (c.can_download) {
        const button = el("button", { class: "btn", type: "button", text: `Download ${c.size_mb} MB` });
        button.disabled = Boolean(state.download);
        button.addEventListener("click", () => startDownload(c.id));
        cell.append(el("br"), button);
      }
    }
    if (c.command && c.status === "missing") {
      const button = el("button", { class: "btn", type: "button", text: "Copy install command" });
      button.addEventListener("click", async () => {
        const result = await copyText(c.command);
        if (result.ok) flashLabel(button, "Copied");
      });
      cell.append(el("span", { class: "sub", text: c.command }), button);
    }
    return cell;
  }

  function renderInfo() {
    const rows = state.components.map((c) => el("tr", {},
      el("td", {}, el("strong", { text: c.name }), c.note ? el("span", { class: "sub", text: c.note }) : null),
      el("td", { text: c.required ? "Yes, for the default engine" : "Optional" }),
      el("td", { class: "nowrap", text: c.size_mb ? `${c.size_mb} MB` : "-" }),
      el("td", { text: c.internet }),
      statusCell(c)));
    ui.componentTable.replaceChildren(...rows);
  }

  async function openFolder(kind) {
    const result = await call("open_folder", kind);
    if (!result.ok) toast(result.message, { error: true });
  }

  function renderAbout() {
    const a = state.about;
    if (!a) return;
    const openButton = (kind, term) => {
      const button = el("button", { class: "btn", type: "button", text: "Open", "aria-label": `Open ${term.toLowerCase()}` });
      button.addEventListener("click", () => openFolder(kind));
      return button;
    };
    const fact = (term, ...value) => [el("dt", { text: term }), el("dd", {}, ...value)];
    const location = (term, place, kind) => fact(term,
      el("code", { class: "path-label", text: place.label }), kind ? openButton(kind, term) : null,
      el("span", { class: "path-location", text: place.location }));
    const locationFacts = () => [
      ...location("Audio folder", a.paths.audio, "audio"),
      ...location("Models folder", a.paths.models, "models"),
      ...(a.paths.bundled_models ? location("Models inside this app", a.paths.bundled_models) : []),
      ...location("Settings file", a.paths.settings),
    ];
    ui.aboutList.replaceChildren(
      ...fact("Version", `${a.version} (Python ${a.python})`),
      ...fact("Offline guard", a.offline_guard
        ? "On. AUTT blocks its own internet connections unless you start a download or confirm the OpenAI API."
        : "Off. This window was started without AUTT's offline guard."),
      ...fact("Last internet use", a.last_online || "None since AUTT started."),
      ...fact("The window", "Microsoft Edge WebView2 shows this page from AUTT's own files on this PC (127.0.0.1). The page may not load anything from the internet."),
      ...locationFacts(),
    );
    ui.docsPaths.replaceChildren(...locationFacts());
    ui.docsDoctor.textContent = `${a.cli_command} doctor`;
    ui.credits.replaceChildren(...a.credits.map((c) => el("li", {},
      el("strong", { text: c.name }), ` (${c.license})`,
      el("span", { class: "sub", text: `${c.source}. ${c.note}` }))));
  }

  // ---- Options menu and the Build app dialog -------------------------------------------------------------
  // Only offered when AUTT runs from its source folder. scripts\build.py does the work in its own process;
  // its output arrives here line by line as "build" events.

  const BUILD_LOG_LINES = 400;
  const DISK_HEADROOM = 1.2; // the same margin app_build.py asks for
  const size = (n) => (n >= 10000 ? `${(n / 1000).toFixed(1)} GB` : `${Math.round(n).toLocaleString("en-US")} MB`);

  function setMenu(open) {
    ui.optionsMenu.hidden = !open;
    ui.options.setAttribute("aria-expanded", String(open));
    if (open) ui.menuBuild.focus();
  }

  async function loadBuildInfo() {
    const info = await call("build_info");
    if (info.ok === false) return null;
    state.build.info = info;
    ui.optionsWrap.hidden = !info.out_dir; // no out_dir: a packaged AUTT, which cannot build itself
    return info;
  }

  function buildChoice() {
    const b = state.build;
    const picked = b.info.models.filter((m) => b.models.has(m.id));
    const needsTorch = picked.some((m) => m.needs_torch);
    return { picked, needsTorch, torch: b.torch || needsTorch };
  }

  function renderBuildForm() {
    const b = state.build;
    ui.buildModels.replaceChildren(...b.info.models.map((m) => {
      const box = el("input", { type: "checkbox", value: m.id, checked: b.models.has(m.id) });
      box.addEventListener("change", () => {
        if (box.checked) b.models.add(m.id);
        else b.models.delete(m.id);
        b.error = "";
        updateBuild();
      });
      const details = [`${m.size_mb} MB`, m.downloaded ? "already downloaded" : `downloads first from ${m.host}`];
      if (m.default) details.unshift("AUTT's default");
      if (m.needs_torch) details.push("needs openai-whisper below");
      return el("label", { class: "check" }, box,
        el("span", {}, m.label, el("span", { class: "sub", text: details.join(" \u00b7 ") })));
    }));
    renderBuildIcon();
    updateBuild();
  }

  function renderBuildIcon() {
    const icon = state.build.icon;
    ui.buildIconName.textContent = icon ? icon.name : "No picture: PyInstaller's standard icon";
    ui.buildIconName.title = icon ? icon.path : "";
    ui.buildIconClear.hidden = !icon;
  }

  function updateBuild() {
    const b = state.build;
    const info = b.info;
    const { picked, needsTorch, torch } = buildChoice();
    const whisper = info.openai_whisper;
    ui.buildTorch.checked = torch;
    ui.buildTorch.disabled = needsTorch;
    ui.buildTorchNote.textContent = needsTorch
      ? `Needed by the openai-whisper model you ticked. Adds ${size(whisper.size_mb)}.`
      : `Adds ${size(whisper.size_mb)} to the app.${whisper.installed ? "" : " AUTT installs it first, once."}`;

    const modelsMb = picked.reduce((sum, m) => sum + m.size_mb, 0);
    const torchMb = torch ? whisper.size_mb : 0;
    const total = info.base_mb + modelsMb + torchMb;
    const needed = Math.round(total * DISK_HEADROOM);
    const tooBig = info.free_mb < needed;
    const fact = (term, value) => [el("dt", { text: term }), el("dd", { text: value })];
    ui.buildSizes.replaceChildren(
      ...fact("The app", `about ${size(info.base_mb)}`),
      ...(picked.length ? fact(picked.length === 1 ? "Model" : "Models", size(modelsMb)) : []),
      ...(torchMb ? fact("openai-whisper and torch", `about ${size(torchMb)}`) : []),
      ...fact("Total", `about ${size(total)}`),
      ...fact("Free space", size(info.free_mb)));

    const downloads = picked.filter((m) => !m.downloaded).map((m) => `${m.label} (${size(m.size_mb)})`);
    if (torch && !whisper.installed) downloads.push(`openai-whisper and torch (about ${size(whisper.size_mb)})`);
    if (!info.tools_installed) downloads.push("the build tools PyInstaller and Pillow (a few MB)");
    ui.buildInternet.textContent = downloads.length
      ? `Uses the internet once, to download: ${downloads.join("; ")}. Your recordings are never sent anywhere.`
      : "Works offline: everything the build needs is already on this PC.";
    ui.buildWhere.textContent = info.has_build
      ? `Goes to ${info.out_label}, replacing the build that is there. Close AUTT.exe and autt-cli.exe from that folder first.`
      : `Goes to ${info.out_label}.`;

    let problem = b.error;
    if (!problem && !info.available) problem = info.reason || "Building is not possible here.";
    if (!problem && tooBig) problem = `Not enough free disk space: the build needs about ${size(needed)} but only ${size(info.free_mb)} is free.`;
    ui.buildError.textContent = b.running ? "" : problem;

    ui.buildForm.disabled = b.running || !info.available;
    ui.buildStart.disabled = b.running || !info.available || tooBig;
    ui.buildCancel.hidden = !b.running;
    ui.buildOpen.hidden = b.running || !info.has_build;
  }

  function setBuildStatus(text, isError = false) {
    ui.buildStatus.textContent = text;
    ui.buildStatus.classList.toggle("is-error", isError);
  }

  function appendBuildLog(line) {
    const log = ui.buildLog;
    const nearBottom = log.scrollHeight - log.scrollTop - log.clientHeight < NEAR_BOTTOM_PX;
    log.append(`${line}\n`); // a text node, never parsed as HTML
    while (log.childNodes.length > BUILD_LOG_LINES) log.firstChild.remove();
    if (nearBottom) log.scrollTop = log.scrollHeight;
  }

  async function openBuild() {
    setMenu(false);
    if (!(await loadBuildInfo())) {
      toast("AUTT could not check what a build needs.", { error: true });
      return;
    }
    state.build.running = state.build.running || Boolean(state.build.info.running);
    renderBuildForm();
    if (!ui.dlgBuild.open) ui.dlgBuild.showModal();
  }

  async function pickBuildIcon() {
    const b = state.build;
    const result = await call("pick_icon");
    if (result.cancelled) return;
    b.error = result.ok ? "" : result.message;
    if (result.ok) b.icon = { path: result.path, name: result.name };
    renderBuildIcon();
    updateBuild();
  }

  async function startBuild() {
    const b = state.build;
    if (b.running) return;
    const { picked, torch } = buildChoice();
    const options = { models: picked.map((m) => m.id), openai_whisper: torch, icon: b.icon ? b.icon.path : null };
    // The worker can send logs and even finish before start_build's Promise resolves.
    b.running = true;
    b.error = "";
    ui.buildLog.replaceChildren();
    ui.buildLog.hidden = false;
    setBuildStatus("Starting the build...");
    updateBuild();
    ui.buildCancel.disabled = true;
    // Pressing Build is the confirmation: the dialog already lists the size and every download.
    const result = await call("start_build", options, true);
    ui.buildCancel.disabled = false;
    if (!result.ok) {
      b.running = false;
      b.error = result.message;
      setBuildStatus("");
      updateBuild();
      return;
    }
    ui.buildLog.prepend(`> ${result.command}\n`);
    if (b.running) setBuildStatus("Building. This takes a minute or two, longer when something downloads.");
    updateBuild();
  }

  async function cancelBuild() {
    ui.buildCancel.disabled = true;
    const result = await call("cancel_build");
    ui.buildCancel.disabled = false;
    setBuildStatus(result.ok ? "Stopping the build..." : result.message, !result.ok);
  }

  async function onBuild(event) {
    const b = state.build;
    if (!event.done) {
      ui.buildLog.hidden = false;
      appendBuildLog(event.line);
      return;
    }
    b.running = false;
    let message = `The build failed (exit code ${event.code}). The messages above say why.`;
    if (event.ok) message = "Done. AUTT.exe and autt-cli.exe are ready. Zip the AUTT folder to share it.";
    else if (event.cancelled) message = "The build was stopped. The app in that folder may be incomplete; build again to replace it.";
    const failed = !event.ok && !event.cancelled;
    setBuildStatus(message, failed);
    if (await loadBuildInfo()) renderBuildForm();
    if (!ui.dlgBuild.open) {
      const action = event.ok ? { label: "Open folder", run: () => openFolder("build") } : null;
      toast(message, { error: failed, action });
    }
    if (event.ok) await refreshInfo(); // models the build downloaded now show as downloaded
  }

  // ---- events from Python ----------------------------------------------------------------------------

  function handle(event) {
    switch (event.type) {
      case "engine":
        if (event.seq > state.engineState.seq) applyEngineState(event);
        break;
      case "session":
        onSession(event);
        break;
      case "level":
        if (state.phase === "recording") ui.record.style.setProperty("--level", String(event.value));
        break;
      case "download":
        onDownload(event);
        break;
      case "build":
        onBuild(event);
        break;
    }
  }

  window.autt = {
    receive(batch) {
      for (const event of batch) {
        try {
          handle(event);
        } catch (err) {
          console.error("AUTT event failed", event, err);
        }
      }
    },
  };

  // ---- start-up --------------------------------------------------------------------------------------

  function bridge() {
    return new Promise((resolve) => {
      const api = () => window.pywebview && window.pywebview.api;
      if (api() && typeof api().bootstrap === "function") {
        resolve(api());
        return;
      }
      window.addEventListener("pywebviewready", () => resolve(api()), { once: true });
    });
  }

  function wire() {
    ui.record.addEventListener("click", onRecordClick);
    ui.copy.addEventListener("click", copyAll);
    ui.saveText.addEventListener("click", saveTranscript);
    ui.saveAudio.addEventListener("click", saveAudio);
    ui.clear.addEventListener("click", clearText);
    ui.engine.addEventListener("change", onEngineChange);
    ui.language.addEventListener("change", onLanguageChange);
    ui.device.addEventListener("change", onDeviceChange);
    ui.refresh.addEventListener("click", refreshDevices);
    ui.languageSearch.addEventListener("input", renderLanguageTable);
    ui.gateDownload.addEventListener("click", () => startDownload(ui.gateDownload.dataset.model));
    ui.gateCopyCommand.addEventListener("click", async () => {
      if ((await copyText(ui.gateCommandText.textContent)).ok) flashLabel(ui.gateCopyCommand, "Copied");
    });
    ui.dlgInstallCopy.addEventListener("click", async () => {
      if ((await copyText(ui.dlgInstallCommandText.textContent)).ok) flashLabel(ui.dlgInstallCopy, "Copied");
    });
    $("open-models").addEventListener("click", () => openFolder("models"));
    $("open-audio").addEventListener("click", () => openFolder("audio"));
    $("docs-copy-doctor").addEventListener("click", async () => {
      const result = await copyText(ui.docsDoctor.textContent);
      if (result.ok) flashLabel($("docs-copy-doctor"), "Copied");
      else toast(result.message, { error: true });
    });
    for (const button of document.querySelectorAll("[data-tab]")) {
      button.addEventListener("click", () => selectTab($(button.dataset.tab), true));
    }
    ui.theme.addEventListener("change", () => {
      applyTheme(ui.theme.value);
      call("set_theme", ui.theme.value);
    });
    ui.options.addEventListener("click", () => setMenu(ui.optionsMenu.hidden));
    ui.optionsMenu.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      setMenu(false);
      ui.options.focus();
    });
    ui.menuBuild.addEventListener("click", openBuild);
    ui.buildTorch.addEventListener("change", () => {
      state.build.torch = ui.buildTorch.checked;
      state.build.error = "";
      updateBuild();
    });
    ui.buildIconPick.addEventListener("click", pickBuildIcon);
    ui.buildIconClear.addEventListener("click", () => {
      state.build.icon = null;
      state.build.error = "";
      renderBuildIcon();
      updateBuild();
    });
    ui.buildStart.addEventListener("click", startBuild);
    ui.buildCancel.addEventListener("click", cancelBuild);
    ui.buildOpen.addEventListener("click", async () => {
      const result = await call("open_folder", "build");
      if (!result.ok) setBuildStatus(result.message, true);
    });
    ui.dlgBuild.addEventListener("close", () => {
      if (state.build.running) toast("The build keeps running. Open \u22ef > Build app to watch it.");
    });
    document.addEventListener("click", (event) => {
      if (!ui.optionsMenu.hidden && !ui.optionsWrap.contains(event.target)) setMenu(false);
      const button = event.target.closest("[data-close]");
      if (button) button.closest("dialog").close(button.dataset.close);
    });
    for (const tab of tabs) tab.addEventListener("click", () => selectTab(tab));
    document.querySelector('[role="tablist"]').addEventListener("keydown", (event) => {
      const index = tabs.indexOf(document.activeElement);
      if (index < 0) return;
      const moves = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1 };
      if (!(event.key in moves)) return;
      event.preventDefault();
      selectTab(tabs[(moves[event.key] + tabs.length) % tabs.length], true);
    });
  }

  async function boot() {
    wire();
    // Show the page in the default theme if the Python side takes long to answer.
    const reveal = setTimeout(() => {
      if (!document.documentElement.dataset.theme) applyTheme("dark");
    }, 1500);
    state.api = await bridge();
    const snap = await call("bootstrap");
    clearTimeout(reveal);
    if (snap.ok === false) {
      applyTheme(document.documentElement.dataset.theme || "dark");
      setStatus(snap.message, true);
      return;
    }
    applyTheme(snap.theme);
    state.engines = snap.engines;
    state.languages = snap.languages;
    state.components = snap.components;
    state.about = snap.about;
    state.engine = snap.engine;
    state.language = snap.language;
    renderEngineSelect();
    renderLanguageSelect();
    renderDevices(snap.devices, snap.device, snap.device_error);
    renderEngineTable();
    renderLanguageTable();
    renderInfo();
    renderAbout();
    if (snap.recording) { // the page was reloaded while recording
      state.phase = "recording";
      startTimer();
    }
    // Engine events may have arrived while bootstrap() was answering; never go back to an older state.
    applyEngineState(snap.engine_state.seq >= state.engineState.seq ? snap.engine_state : state.engineState);
    updateActions();
    const build = await loadBuildInfo(); // decides whether the Options menu is shown
    if (build && build.running) state.build.running = true; // the page was reloaded during a build
  }

  boot();
})();
