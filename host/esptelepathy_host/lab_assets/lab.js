/* Integer visual kernel is deliberately shared in form with effects.py/etp_surface.c.
   Node export enables exact parity tests; browser code never operates hardware. */
(function (global) {
  "use strict";
  const mod = (v, m) => ((v % m) + m) % m;
  function tri(p) { p = mod(p, 256); return p < 128 ? p * 2 : 510 - p * 2; }
  function rotate(x, y, q) { return [[x, y], [-y, x], [-x, -y], [y, -x]][mod(q, 4)]; }
  function pixelRGB(x, y, tick, effect = "waves", brightness = 12) {
    const phase = Math.floor(mod(x * 5 + y * 3 + (tick & 255) * 768, 65536) / 256);
    let values;
    if (effect === "waves") values = [tri(phase + 171), tri(phase + 85), tri(phase)];
    else if (effect === "weave") {
      const crossing = mod(Math.floor(x / 1024) + Math.floor(y / 1024), 2), pulse = tri(phase);
      values = crossing ? [Math.floor(pulse / 3), 180 + Math.floor(pulse / 4), 130 + Math.floor(pulse / 3)] :
        [160 + Math.floor(pulse / 3), Math.floor(pulse / 2), 200 - Math.floor(pulse / 4)];
    } else {
      const dx = Math.abs(mod(x - (tick & 127) * 64, 4096) - 2048);
      const dy = Math.abs(mod(y - (tick & 127) * 32, 4096) - 2048);
      const glow = Math.max(0, 255 - Math.floor((dx + dy) / 4));
      values = [glow, Math.floor(glow * 3 / 4) + Math.floor(tri(phase) / 12), Math.min(255, glow + 12)];
    }
    return values.map(c => Math.floor(Math.min(255, c) * brightness / 255));
  }
  function renderFrame(frame, tick, effect = "waves", brightness = 12) {
    frame = frame || {dx: 0, dy: 0, quarter_turns: 0};
    const pixels = [];
    for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) {
      const p = rotate(x - 3.5, y - 3.5, frame.quarter_turns);
      pixels.push(pixelRGB(Math.round((p[0] + frame.dx + 3.5) * 256),
                           Math.round((p[1] + frame.dy + 3.5) * 256), tick, effect, brightness));
    }
    return pixels;
  }
  global.ETPSurface = {pixelRGB, renderFrame, rotate};
  if (typeof module !== "undefined") module.exports = global.ETPSurface;
  if (typeof document === "undefined") return;

  const $ = id => document.getElementById(id);
  const scene = $("assembly"), trace = $("trace");
  const state = {scenarios: {}, config: null, result: null, selected: "sim-b", pair: 0,
                 busy: false, pending: false, generation: 0, timer: null, dragging: null,
                 paused: global.matchMedia("(prefers-reduced-motion: reduce)").matches,
                 tick: 0, lastFrame: 0, events: [], view: null, replays: 0};
  const colors = {accepted: "#73e4c6", unknown: "#e5b863", ambiguous: "#e5b863", rejected: "#ff879a"};
  const names = {pair: "Two-tile seam", ribbon: "Three-tile ribbon", corner: "Rotated corner",
                 loop: "Four-tile rotating loop", offset: "Offset seams", separated: "Separated peer",
                 contradiction: "Contradictory loop fixture"};
  const copy = value => JSON.parse(JSON.stringify(value));
  const fmt = (value, digits = 3) => Number.isFinite(value) ? value.toFixed(digits) : "—";
  function showError(error) { $("error").hidden = !error; $("error").textContent = error || ""; }
  function logEvent(text, kind = "unknown") {
    state.events.unshift({text, kind}); state.events = state.events.slice(0, 64);
    $("history").replaceChildren(...state.events.slice(0, 16).map(event => {
      const li = document.createElement("li"); li.className = event.kind; li.textContent = event.text; return li;
    }));
  }
  async function request(path, payload) {
    const options = payload === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: typeof payload === "string" ? payload : JSON.stringify(payload)};
    const response = await fetch(path, options);
    const sourceJSON = await response.text(), result = JSON.parse(sourceJSON);
    if (!response.ok) throw new Error(result.error || "Laboratory request failed");
    // Preserve the server's exact numeric representation and capture hashes.
    // JavaScript stringify changes 1.0 to 1 and rounds integers above 2**53.
    Object.defineProperty(result, "_sourceJSON", {value: sourceJSON});
    return result;
  }
  function controlsFromConfig() {
    const c = state.config;
    if (!c) return;
    $("scenario").value = c.scenario; $("noise").value = c.noise; $("coupling").value = c.coupling;
    $("noise-value").textContent = c.noise; $("coupling-value").textContent = c.coupling;
    $("ambiguous").checked = c.ambiguous; $("age").value = c.age_us / 1000;
    $("age-value").textContent = c.age_us / 1000 + " ms";
    for (const input of $("channels").querySelectorAll("input")) input.checked = c.missing_channels.includes(+input.value);
    $("assembly-title").textContent = names[c.scenario] || c.scenario;
    $("fault-note").hidden = c.fault === "none";
    selectionLabel();
  }
  function selectionLabel() {
    if (!state.config) return;
    const node = state.config.nodes.find(n => n.id === state.selected);
    $("selected-label").textContent = node ? `${node.id} · fixture (${node.x}, ${node.y}) · ${node.quarter_turns * 90}°` : "Select a tile";
    $("disconnect").textContent = state.config.missing_nodes.includes(state.selected) ? "Restore selected peer" : "Remove selected peer";
  }
  function changed(immediate = false) {
    state.generation++; state.pending = true; $("download").disabled = true;
    $("replay-status").textContent = "Configuration changed. A new bounded raw-signal analysis will run.";
    clearTimeout(state.timer);
    state.timer = setTimeout(runAnalysis, immediate ? 0 : 250);
    controlsFromConfig();
  }
  async function runAnalysis() {
    if (!state.config || state.busy) return;
    const generation = state.generation, config = copy(state.config);
    state.busy = true; $("busy").hidden = false; showError(null);
    try {
      const result = await request("/api/analyze", config);
      if (generation === state.generation) {
        state.result = result; state.pending = false; state.replays++;
        updatePanels();
        for (const event of result.events) logEvent(`Run ${state.replays} · ${event.pair ? event.pair.join(" → ") + " · " : ""}${event.event}: ${event.reason.replaceAll("_", " ")}`,
          event.event === "accepted" ? "good" : event.event.includes("fault") ? "bad" : "unknown");
      }
    } catch (error) { showError(error.message); logEvent("Analysis rejected · " + error.message, "bad"); }
    finally {
      state.busy = false; $("busy").hidden = true;
      if (generation !== state.generation) runAnalysis();
    }
  }
  function pairRun() { return state.result?.runs[Math.min(state.pair, state.result.runs.length - 1)]; }
  function selectedObservation() { return state.result?.observations[Math.min(state.pair, state.result.observations.length - 1)]; }
  function updatePanels() {
    const result = state.result;
    if (!result) return;
    const topology = result.topology;
    $("node-count").textContent = topology.counts.nodes;
    $("edge-count").textContent = topology.counts.accepted;
    $("component-count").textContent = topology.components.length;
    $("unknown-count").textContent = topology.rejected.length;
    $("pair").replaceChildren(...result.config.pairs.map((pair, index) => new Option(pair.join(" → "), index)));
    state.pair = Math.min(state.pair, result.runs.length - 1); $("pair").value = state.pair;
    $("frames").replaceChildren(...topology.nodes.map(node => {
      const frame = topology.frames[node], div = document.createElement("div"); div.className = "frame-item";
      const title = document.createElement("strong"); title.textContent = node;
      const status = document.createElement("span"); status.textContent = frame.status;
      const p = document.createElement("p"); p.textContent = frame.status === "connected" ?
        `(${frame.transform.dx}, ${frame.transform.dy}) · ${frame.transform.quarter_turns * 90}° · ${frame.component}` : "Independent local fallback";
      div.append(title, status, p); return div;
    }));
    $("peers").replaceChildren(...result.peer_states.map(peer => {
      const div = document.createElement("div"); div.className = "peer-item";
      const title = document.createElement("strong"); title.textContent = peer.label;
      const status = document.createElement("span"); status.textContent = peer.state.replaceAll("_", " ");
      const p = document.createElement("p"); p.textContent = `${peer.rssi} dBm (sim) · age ${peer.age_us / 1000} ms · lost ${peer.lost}`;
      div.append(title, status, p); return div;
    }));
    $("download").disabled = false;
    $("replay-status").textContent = result.replay_verified ? "Verified: raw data, analysis and topology reproduced exactly." :
      `Complete replay ready · ${result.sha256.slice(0, 12)}… · seed ${result.config.seed}`;
    inspectPair();
  }
  function inspectPair() {
    const run = pairRun(), observation = selectedObservation();
    if (!run || !observation) return;
    const diagnostics = run.diagnostics, support = observation.support || {};
    const rejected = state.result.topology.rejected.find(e => e.source === observation.source && e.target === observation.target);
    const status = rejected ? "rejected" : observation.status;
    $("inference-status").className = "status " + status;
    $("inference-status").textContent = rejected ? "GRAPH REJECTED" : status.toUpperCase();
    $("score").textContent = fmt(observation.confidence);
    $("reason").textContent = (rejected?.reason || observation.reason).replaceAll("_", " ");
    const t = observation.transform;
    $("transform").textContent = t ? `(${t.dx}, ${t.dy}) · ${t.quarter_turns * 90}°` : "unknown";
    $("distance").textContent = fmt(support.distance); $("radius").textContent = fmt(support.radius);
    $("margin").textContent = fmt(support.margin);
    const rank = diagnostics.rank || {};
    $("rank").textContent = fmt(rank.effective_rank ?? rank.entropy_effective_rank ?? rank.entropy_rank, 2);
    $("invalid").textContent = diagnostics.invalid_samples;
    $("correct").textContent = fmt(diagnostics.controls.max_correct_abs);
    $("wrong").textContent = fmt(diagnostics.controls.max_wrong_abs);
    $("permutation").textContent = fmt(diagnostics.controls.familywise_permutation_p);
    $("strong").textContent = diagnostics.signal_gate.strong_channels.length + " / 7";
    const oldChannel = $("channel").value;
    $("channel").replaceChildren(...diagnostics.channels.map(ch => new Option("GPIO " + ch, ch)));
    if (diagnostics.channels.includes(+oldChannel)) $("channel").value = oldChannel;
    const qualification = run.qualification;
    const metrics = qualification.metrics || qualification.evaluation?.metrics || qualification.held_out?.metrics || {};
    $("qualification").textContent = Number.isFinite(metrics.count) ?
      `${metrics.accepted}/${metrics.count} held-out samples accepted; ${metrics.false_accepts} wrong among accepted. Error upper 95% bound: ${fmt(metrics.error_upper95)}. Small synthetic sample only.` :
      "Frozen synthetic train/calibration/evaluation groups are independent. Full qualification and rejected cases are included in the replay.";
    $("trace-note").textContent = "Synthetic " + (run.provenance?.model || "field model") +
      " · estimator calibration remains frozen while you change this experiment. Missing or unsupported geometry can return unknown.";
    $("provenance").textContent = JSON.stringify({admission_mode: state.result.admission_mode,
      evidence: state.result.evidence, source_hashes: diagnostics.source_hashes, model_sha256: run.model_sha256,
      truth_source: run.laboratory_fixture.truth_source, limits: state.result.limits, qualification}, null, 2);
    drawTrace();
  }
  function prepareCanvas(canvas) {
    const rect = canvas.getBoundingClientRect(), dpr = global.devicePixelRatio || 1;
    const w = Math.max(1, Math.round(rect.width)), h = Math.max(1, Math.round(rect.height));
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    }
    const context = canvas.getContext("2d"); context.setTransform(dpr, 0, 0, dpr, 0, 0);
    return {ctx: context, w, h};
  }
  function fitView(w, h) {
    const nodes = state.config?.nodes || [];
    if (!nodes.length) return {scale: 12, ox: w / 2, oy: h / 2};
    const xs = nodes.map(n => n.x), ys = nodes.map(n => n.y);
    const minX = Math.min(...xs) - 6, maxX = Math.max(...xs) + 6;
    const minY = Math.min(...ys) - 6, maxY = Math.max(...ys) + 6;
    const scale = Math.min(18, (w - 70) / (maxX - minX), (h - 70) / (maxY - minY));
    return {scale, ox: (w - (minX + maxX) * scale) / 2, oy: (h - (minY + maxY) * scale) / 2};
  }
  function drawAssembly() {
    const {ctx, w, h} = prepareCanvas(scene);
    ctx.clearRect(0, 0, w, h); ctx.fillStyle = "#0b1420"; ctx.fillRect(0, 0, w, h);
    if (!state.config) {
      ctx.fillStyle = "#91a8ba"; ctx.font = "13px system-ui"; ctx.textAlign = "center";
      ctx.fillText("Connecting to the local measurement laboratory…", w / 2, h / 2); return;
    }
    const view = state.dragging?.view || fitView(w, h); state.view = view;
    const {scale, ox, oy} = view;
    ctx.strokeStyle = "#142335"; ctx.lineWidth = 1;
    for (let x = mod(ox, scale * 2); x < w; x += scale * 2) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke(); }
    for (let y = mod(oy, scale * 2); y < h; y += scale * 2) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke(); }
    const topology = !state.pending ? state.result?.topology : null;
    const lookup = Object.fromEntries(state.config.nodes.map(n => [n.id, n]));
    for (const [a, b] of state.config.pairs) {
      const accepted = topology?.accepted.find(e => e.source === a && e.target === b);
      const rejected = topology?.rejected.find(e => e.source === a && e.target === b);
      const status = accepted ? "accepted" : rejected?.reason.startsWith("component_quarantined") ? "rejected" : "unknown";
      const A = lookup[a], B = lookup[b];
      ctx.strokeStyle = colors[status]; ctx.globalAlpha = .7; ctx.lineWidth = status === "accepted" ? 2 : 1;
      ctx.setLineDash(status === "accepted" ? [] : [5, 5]);
      ctx.beginPath(); ctx.moveTo(ox + A.x * scale, oy + A.y * scale); ctx.lineTo(ox + B.x * scale, oy + B.y * scale); ctx.stroke();
      ctx.setLineDash([]); ctx.globalAlpha = 1;
    }
    state.config.nodes.forEach((node, index) => {
      const x = ox + node.x * scale, y = oy + node.y * scale, size = scale * 8;
      const frame = topology?.frames[node.id], connected = frame?.status === "connected";
      const missing = state.config.missing_nodes.includes(node.id);
      const rgb = renderFrame(connected ? frame.transform : null,
                              connected ? state.tick : (state.tick + index * 29) >>> 0, $("effect").value);
      ctx.save(); ctx.translate(x, y); ctx.globalAlpha = missing ? .3 : 1;
      ctx.fillStyle = "#0a111b"; ctx.strokeStyle = node.id === state.selected ? "#a3d4d2" : "#2c4358";
      ctx.lineWidth = node.id === state.selected ? 2 : 1; ctx.beginPath();
      ctx.roundRect(-size / 2 + 1, -size / 2 + 1, size - 2, size - 2, 7); ctx.fill(); ctx.stroke();
      for (let py = 0; py < 8; py++) for (let px = 0; px < 8; px++) {
        const p = rotate(px - 3.5, py - 3.5, node.quarter_turns), color = rgb[py * 8 + px];
        const display = color.map(c => Math.round(255 * Math.pow(c / 16, .55)));
        ctx.fillStyle = `rgb(${display.join(",")})`; ctx.shadowColor = ctx.fillStyle;
        ctx.shadowBlur = Math.max(...color) > 6 ? 5 : 0;
        ctx.beginPath(); ctx.arc(p[0] * scale, p[1] * scale, scale * .28, 0, Math.PI * 2); ctx.fill();
      }
      ctx.shadowBlur = 0;
      const axis = rotate(-4, 0, node.quarter_turns);
      ctx.strokeStyle = "#71b5f0"; ctx.lineWidth = 3; ctx.beginPath();
      const along = rotate(0, 2.3, node.quarter_turns);
      ctx.moveTo(axis[0] * scale + along[0] * scale, axis[1] * scale + along[1] * scale);
      ctx.lineTo(axis[0] * scale - along[0] * scale, axis[1] * scale - along[1] * scale); ctx.stroke();
      ctx.globalAlpha = 1; ctx.textAlign = "center"; ctx.font = "10px ui-monospace,monospace";
      ctx.fillStyle = node.id === state.selected ? "#d5ebea" : "#93aabd";
      ctx.fillText(node.id + " · " + node.quarter_turns * 90 + "°", 0, size / 2 + 16);
      const direction = rotate(1, 0, node.quarter_turns);
      ctx.strokeStyle = "#7c97ab"; ctx.lineWidth = 1; ctx.beginPath();
      ctx.moveTo(-size / 2 + 9, -size / 2 + 9);
      ctx.lineTo(-size / 2 + 9 + direction[0] * 9, -size / 2 + 9 + direction[1] * 9); ctx.stroke();
      ctx.restore();
    });
    ctx.textAlign = "left"; ctx.fillStyle = "#607d97"; ctx.font = "10px system-ui";
    ctx.fillText("Blue bar: modelled left touch edge", 18, 21);
    if (state.pending) { ctx.fillStyle = "#e5b863"; ctx.textAlign = "right"; ctx.fillText("Awaiting new observations · local frames", w - 18, 21); }
  }
  function drawTrace() {
    const {ctx, w, h} = prepareCanvas(trace), run = pairRun(); ctx.clearRect(0, 0, w, h);
    if (!run) return;
    const channel = $("channel").value, selected = run.diagnostics.traces[channel], mode = $("trace-mode").value;
    const values = selected?.[mode] || [], times = selected?.t_us || [];
    if (!values.length) { ctx.fillStyle = "#9cafbf"; ctx.font = "12px system-ui"; ctx.fillText("No valid samples for this channel", 23, 90); return; }
    const lo = Math.min(...values), hi = Math.max(...values), span = Math.max(.01, hi - lo), left = 57, right = w - 22, top = 26, bottom = h - 27;
    const t0 = times[0], dt = Math.max(1, times[times.length - 1] - t0);
    const yy = value => bottom - (value - lo + span * .1) / (span * 1.2) * (bottom - top);
    ctx.font = "9px ui-monospace,monospace"; ctx.textAlign = "right";
    for (let i = 0; i < 4; i++) {
      const v = lo + span * i / 3, y = yy(v); ctx.strokeStyle = "#203043"; ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke();
      ctx.fillStyle = "#7f97ad"; ctx.fillText(mode === "raw" ? v.toFixed(0) : v.toFixed(1), left - 8, y + 3);
    }
    ctx.strokeStyle = "#73e4c6"; ctx.lineWidth = 1.35; ctx.beginPath();
    values.forEach((v, i) => { const x = left + ((times[i] ?? (t0 + dt * i / Math.max(1, values.length - 1))) - t0) / dt * (right - left); if (i) ctx.lineTo(x, yy(v)); else ctx.moveTo(x, yy(v)); }); ctx.stroke();
    ctx.fillStyle = "#7f97ad"; ctx.textAlign = "left"; ctx.fillText("0 ms", left, h - 9);
    ctx.textAlign = "right"; ctx.fillText((dt / 1000).toFixed(1) + " ms · local time", right, h - 9);
  }
  function canvasPoint(event) {
    const rect = scene.getBoundingClientRect(), v = state.dragging?.view || state.view;
    return {x: (event.clientX - rect.left - v.ox) / v.scale, y: (event.clientY - rect.top - v.oy) / v.scale};
  }
  scene.addEventListener("pointerdown", event => {
    if (!state.config || !state.view) return;
    const point = canvasPoint(event);
    const node = [...state.config.nodes].reverse().find(n => Math.abs(n.x - point.x) <= 4 && Math.abs(n.y - point.y) <= 4);
    if (!node) return;
    state.selected = node.id; state.dragging = {id: node.id, dx: point.x - node.x, dy: point.y - node.y, view: {...state.view}, changed: false};
    scene.setPointerCapture(event.pointerId); selectionLabel();
  });
  scene.addEventListener("pointermove", event => {
    if (!state.dragging) return;
    const point = canvasPoint(event), node = state.config.nodes.find(n => n.id === state.dragging.id), grid = event.shiftKey ? .5 : 2;
    const x = Math.max(-64, Math.min(64, Math.round((point.x - state.dragging.dx) / grid) * grid));
    const y = Math.max(-64, Math.min(64, Math.round((point.y - state.dragging.dy) / grid) * grid));
    if (node.x !== x || node.y !== y) { node.x = x; node.y = y; state.dragging.changed = true; state.pending = true; }
    selectionLabel();
  });
  function finishDrag() { if (!state.dragging) return; const edited = state.dragging.changed; state.dragging = null; if (edited) changed(true); }
  scene.addEventListener("pointerup", finishDrag); scene.addEventListener("pointercancel", finishDrag);
  scene.addEventListener("keydown", event => {
    if (event.key.toLowerCase() === "r") $("rotate").click();
  });
  for (let ch = 1; ch <= 7; ch++) {
    const label = document.createElement("label"), input = document.createElement("input");
    input.type = "checkbox"; input.value = ch; label.append(input, document.createTextNode(String(ch))); $("channels").append(label);
    input.addEventListener("change", () => { state.config.missing_channels = [...$("channels").querySelectorAll("input:checked")].map(i => +i.value); changed(); });
  }
  $("scenario").addEventListener("change", () => {
    state.config = copy(state.scenarios[$("scenario").value]); state.pair = 0; state.selected = "sim-b"; changed(true);
  });
  $("reset").addEventListener("click", () => { state.config = copy(state.scenarios[state.config.scenario]); changed(true); });
  $("new-seed").addEventListener("click", () => { state.config.seed = (state.config.seed + 97) % (2**32 - 614); changed(true); });
  for (const name of ["noise", "coupling"]) $(name).addEventListener("input", () => { state.config[name] = +$(name).value; changed(); });
  $("ambiguous").addEventListener("change", () => { state.config.ambiguous = $("ambiguous").checked; changed(true); });
  $("age").addEventListener("input", () => { state.config.age_us = +$("age").value * 1000; changed(); });
  $("rotate").addEventListener("click", () => { const node = state.config?.nodes.find(n => n.id === state.selected); if (node) { node.quarter_turns = (node.quarter_turns + 1) % 4; changed(true); } });
  $("disconnect").addEventListener("click", () => {
    if (!state.config) return;
    const missing = state.config.missing_nodes;
    state.config.missing_nodes = missing.includes(state.selected) ? missing.filter(n => n !== state.selected) : [...missing, state.selected]; changed(true);
  });
  function pauseLabel() { $("pause").textContent = state.paused ? "Resume animation" : "Pause animation"; }
  $("pause").addEventListener("click", () => { state.paused = !state.paused; pauseLabel(); }); pauseLabel();
  $("pair").addEventListener("change", () => { state.pair = +$("pair").value; inspectPair(); });
  $("channel").addEventListener("change", drawTrace); $("trace-mode").addEventListener("change", drawTrace);
  $("download").addEventListener("click", () => {
    if (!state.result || state.pending) return;
    const url = URL.createObjectURL(new Blob([state.result._sourceJSON], {type: "application/json"}));
    const anchor = document.createElement("a"); anchor.href = url; anchor.download = `esptelepathy-${state.result.config.scenario}-${state.result.config.seed}.json`;
    anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  $("load").addEventListener("click", () => $("replay-file").click());
  $("replay-file").addEventListener("change", async () => {
    const file = $("replay-file").files[0]; if (!file || state.busy) return;
    if (file.size > 12 * 1024 * 1024) { showError("Replay exceeds the 12 MiB laboratory input bound."); return; }
    state.busy = true; state.generation++; $("busy").hidden = false; showError(null);
    try {
      const result = await request("/api/replay", await file.text());
      state.result = result; state.config = copy(result.config); state.pending = false; state.selected = state.config.nodes[1].id;
      controlsFromConfig(); updatePanels(); logEvent("Verified replay · identical raw signals, analyses and topology · " + result.sha256.slice(0, 12), "good");
    } catch (error) { showError("Replay rejected: " + error.message); }
    finally { state.busy = false; $("busy").hidden = true; $("replay-file").value = ""; }
  });
  new ResizeObserver(() => { drawAssembly(); drawTrace(); }).observe(document.querySelector(".center-column"));
  function animate(now) {
    if (!state.paused && now - state.lastFrame >= 1000 / 30) { state.tick = (state.tick + 1) >>> 0; state.lastFrame = now; }
    drawAssembly(); requestAnimationFrame(animate);
  }
  requestAnimationFrame(animate);
  (async () => {
    try {
      const data = await request("/api/scenarios"); state.scenarios = data.scenarios;
      state.config = copy(data.scenarios.pair); controlsFromConfig();
      $("connection").textContent = "Local engine ready · no hardware connection";
      logEvent("Preparing frozen synthetic calibration. First analysis can take several seconds.");
      changed(true);
    } catch (error) { $("connection").textContent = "Local engine unavailable"; showError("Start python -m host.esptelepathy_host.lab, then open http://127.0.0.1:8781. " + error.message); }
  })();
})(globalThis);
