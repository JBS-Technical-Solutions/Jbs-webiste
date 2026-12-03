/* Compressor twin frontend — methanol-style shell without case chips / confidence. */
(() => {
  const API_BASE = "/api/compressor";
  const EMBED = new URLSearchParams(window.location.search).get("embed") === "1";

  /** Shown in the form. Molar Flow + Gas Actual Flow stay in state for the API but are not user inputs. */
  const INPUT_META = [
    { key: "Compressor Speed", label: "Compressor speed", unit: "rpm" },
    { key: "Gas MW", label: "Gas MW", unit: "—" },
    { key: "Inlet Gas Mass Density", label: "Inlet gas mass density", unit: "lb/ft³" },
    { key: "Inlet Temp", label: "Inlet temperature", unit: "°F" },
    { key: "Inlet Pressure", label: "Inlet pressure", unit: "psia" },
    { key: "Gas STD Flow", label: "Gas STD flow", unit: "MMSCFD" },
  ];

  const HIDDEN_INPUT_KEYS = ["Molar Flow", "Gas Actual Flow"];

  const OUTPUT_META = [
    { key: "Power", label: "Power", unit: "hp" },
    { key: "Outlet Temp", label: "Outlet temp", unit: "°F" },
    { key: "Outlet Press", label: "Outlet press", unit: "psia" },
    { key: "Polytropic Efficiency", label: "Polytropic η", unit: "%" },
  ];

  const FAULT = {
    Healthy: {
      title: "Healthy",
      blurb: "No clear deterioration — performance matches the healthy baseline.",
      box: "",
    },
    Fouling: {
      title: "Impeller Fouling",
      blurb: "Liquid contamination / deposit on the impeller.",
      box: "foul",
    },
    Seal_Leakage: {
      title: "Seal Leakage",
      blurb: "Hot discharge gas recycling to suction.",
      box: "seal",
    },
  };

  const state = {
    status: "checking",
    info: null,
    inputs: {},
    outputs: {},
    result: null,
    running: false,
    error: null,
    flowPower: null,
    flowPowerRpm: 5500,
    flowEff: null,
    flowEffRpm: 5500,
    dpPower: null,
    dpPowerRpm: 5500,
    dpEff: null,
    dpEffRpm: 5500,
    dpTemp: null,
    dpTempRpm: 5500,
  };

  const CURVE_PANELS = {
    power: {
      endpoint: `${API_BASE}/curves/flow-vs-power`,
      rpmKey: "flowPowerRpm",
      dataKey: "flowPower",
      selectId: "flowPowerRpm",
      legendId: "flowPowerLegend",
      canvasId: "flowPowerCanvas",
      blurbId: "flowPowerBlurb",
      noteId: "flowPowerNote",
      shortName: "flow–power",
    },
    efficiency: {
      endpoint: `${API_BASE}/curves/flow-vs-efficiency`,
      rpmKey: "flowEffRpm",
      dataKey: "flowEff",
      selectId: "flowEffRpm",
      legendId: "flowEffLegend",
      canvasId: "flowEffCanvas",
      blurbId: "flowEffBlurb",
      noteId: "flowEffNote",
      shortName: "flow–efficiency",
    },
    dpPower: {
      endpoint: `${API_BASE}/curves/delta-p-vs-power`,
      rpmKey: "dpPowerRpm",
      dataKey: "dpPower",
      selectId: "dpPowerRpm",
      legendId: "dpPowerLegend",
      canvasId: "dpPowerCanvas",
      blurbId: "dpPowerBlurb",
      noteId: "dpPowerNote",
      shortName: "ΔP–power",
    },
    dpEff: {
      endpoint: `${API_BASE}/curves/delta-p-vs-efficiency`,
      rpmKey: "dpEffRpm",
      dataKey: "dpEff",
      selectId: "dpEffRpm",
      legendId: "dpEffLegend",
      canvasId: "dpEffCanvas",
      blurbId: "dpEffBlurb",
      noteId: "dpEffNote",
      shortName: "ΔP–efficiency",
    },
    dpTemp: {
      endpoint: `${API_BASE}/curves/delta-p-vs-temperature`,
      rpmKey: "dpTempRpm",
      dataKey: "dpTemp",
      selectId: "dpTempRpm",
      legendId: "dpTempLegend",
      canvasId: "dpTempCanvas",
      blurbId: "dpTempBlurb",
      noteId: "dpTempNote",
      shortName: "ΔP–temperature",
    },
  };

  const $ = (id) => document.getElementById(id);

  function fmt(n, digits = 2) {
    if (n == null || !Number.isFinite(n)) return "—";
    return n.toLocaleString(undefined, {
      maximumFractionDigits: digits,
      minimumFractionDigits: digits,
    });
  }

  function setStatus(status) {
    state.status = status;
    const pill = $("statusPill");
    if (pill) {
      pill.className = `pill status ${status}`;
      $("statusText").textContent =
        status === "online"
          ? "Python models online"
          : status === "checking"
            ? "Connecting…"
            : "Backend offline";
    }
    if (!EMBED) {
      $("offlineBanner").hidden = status !== "offline";
      $("runBtn").disabled = state.running || status === "offline";
    }
  }

  function fieldHtml(meta, group) {
    const val = group === "in" ? state.inputs[meta.key] : state.outputs[meta.key];
    return `
      <label class="field">
        <span>${meta.label}</span>
        <div class="field-row">
          <input type="number" step="any" data-group="${group}" data-key="${meta.key}" value="${val ?? ""}" />
          <em>${meta.unit}</em>
        </div>
      </label>`;
  }

  function renderFields() {
    $("fields").innerHTML = `
      <div class="field-group">Conditions</div>
      ${INPUT_META.map((m) => fieldHtml(m, "in")).join("")}
      <div class="field-group">Measured outputs</div>
      ${OUTPUT_META.map((m) => fieldHtml(m, "out")).join("")}
    `;
    $("fields").querySelectorAll("input").forEach((el) => {
      el.addEventListener("input", () => {
        const key = el.dataset.key;
        const num = Number(el.value);
        if (el.dataset.group === "in") state.inputs[key] = num;
        else state.outputs[key] = num;
      });
    });
  }

  function loadDefaults() {
    const fresh = state.info?.examples?.["Data-Fresh"];
    if (fresh) {
      state.inputs = { ...fresh.inputs };
      state.outputs = { ...fresh.outputs };
    } else {
      for (const m of INPUT_META) {
        state.inputs[m.key] = state.info?.input_ranges?.[m.key]?.median ?? 0;
      }
      for (const key of HIDDEN_INPUT_KEYS) {
        state.inputs[key] = state.info?.input_ranges?.[key]?.median ?? 0;
      }
      for (const m of OUTPUT_META) {
        state.outputs[m.key] = state.info?.output_ranges?.[m.key]?.median ?? 0;
      }
    }
    if (!EMBED) renderFields();
  }

  function tempColorF(t) {
    const stops = [
      [40, [62, 207, 207]],
      [80, [95, 211, 160]],
      [120, [240, 199, 94]],
      [180, [255, 138, 61]],
      [260, [255, 77, 61]],
      [350, [214, 32, 74]],
    ];
    if (t == null || !Number.isFinite(t)) return "rgb(120, 140, 160)";
    if (t <= stops[0][0]) return `rgb(${stops[0][1].join(",")})`;
    for (let i = 1; i < stops.length; i++) {
      const [t1, c1] = stops[i];
      if (t <= t1) {
        const [t0, c0] = stops[i - 1];
        const k = (t - t0) / (t1 - t0);
        return `rgb(${c0.map((c, j) => Math.round(c + (c1[j] - c) * k)).join(",")})`;
      }
    }
    return `rgb(${stops[stops.length - 1][1].join(",")})`;
  }

  function chip(label, value, unit, color) {
    const style = color ? ` style="color:${color}"` : "";
    return `<div class="cx-chip"><span>${label}</span><strong${style}>${value}<em>${unit}</em></strong></div>`;
  }

  function compressorDiagram(live) {
    const tin = state.inputs["Inlet Temp"];
    const pin = state.inputs["Inlet Pressure"];
    const tout = state.outputs["Outlet Temp"];
    const pout = state.outputs["Outlet Press"];
    const etaMeas = state.outputs["Polytropic Efficiency"];
    const cIn = tempColorF(tin);
    const cOut = tempColorF(tout);
    return `
      <div class="cx-stage">
        <div class="cx-stream in">
          <p class="cx-kicker">Suction</p>
          ${chip("Speed", fmt(state.inputs["Compressor Speed"], 0), "rpm")}
          ${chip("Temp", fmt(tin, 1), "°F", cIn)}
          ${chip("Pressure", fmt(pin, 1), "psia")}
          ${chip("STD flow", fmt(state.inputs["Gas STD Flow"], 2), "MMSCFD")}
        </div>
        <figure class="hx-diagram cx-diagram ${live ? "is-live" : ""}">
          <svg viewBox="0 0 720 260" role="img" aria-label="Centrifugal compressor process schematic">
            <defs>
              <linearGradient id="cx-shell" x1="0" x2="0" y1="0" y2="1">
                <stop offset="0" stop-color="#2a3a4d" />
                <stop offset="0.5" stop-color="#16212e" />
                <stop offset="1" stop-color="#2a3a4d" />
              </linearGradient>
              <linearGradient id="cx-flow-grad" gradientUnits="userSpaceOnUse" x1="40" y1="0" x2="620" y2="0">
                <stop offset="0" stop-color="${cIn}" />
                <stop offset="1" stop-color="${cOut}" />
              </linearGradient>
              <radialGradient id="cx-eye" cx="50%" cy="50%" r="50%">
                <stop offset="0" stop-color="#0b1118" />
                <stop offset="1" stop-color="#1b2837" />
              </radialGradient>
            </defs>

            <rect x="170" y="208" width="360" height="14" rx="3" class="cx-skid" />
            <rect x="210" y="198" width="28" height="18" rx="2" class="cx-skid" />
            <rect x="460" y="198" width="28" height="18" rx="2" class="cx-skid" />

            <path d="M28 130 H150" class="hx-nozzle" stroke="${cIn}" />
            <path d="M28 118 H70 V142 H28" class="cx-flange" />
            <text x="48" y="108" text-anchor="middle" fill="${cIn}" class="hx-label">Suction</text>
            <text x="48" y="162" text-anchor="middle" class="hx-tag">gas in</text>

            <ellipse cx="310" cy="130" rx="118" ry="78" fill="url(#cx-shell)" class="hx-shell" />
            <ellipse cx="310" cy="130" rx="96" ry="58" class="cx-inner-case" />

            <circle cx="310" cy="130" r="46" fill="url(#cx-eye)" class="cx-impeller-hub" />
            <g class="cx-impeller-vanes">
              <path d="M310 130 L310 88 L332 96 Z" />
              <path d="M310 130 L346 112 L348 136 Z" />
              <path d="M310 130 L338 158 L316 168 Z" />
              <path d="M310 130 L292 168 L274 150 Z" />
              <path d="M310 130 L268 136 L274 110 Z" />
              <path d="M310 130 L286 96 L308 88 Z" />
            </g>
            <circle cx="310" cy="130" r="14" class="cx-hub-core" />
            <text x="310" y="186" text-anchor="middle" class="hx-tag">impeller</text>

            <circle cx="310" cy="130" r="62" class="cx-diffuser" />
            <text x="392" y="118" class="hx-tag">diffuser</text>

            <line x1="404" y1="130" x2="560" y2="130" class="cx-shaft-line" />
            <rect x="404" y="118" width="36" height="24" rx="4" class="cx-seal" />
            <text x="422" y="108" text-anchor="middle" class="hx-tag">seal</text>
            <rect x="500" y="112" width="70" height="36" rx="8" class="hx-body" />
            <text x="535" y="134" text-anchor="middle" class="hx-tag">drive</text>

            <path d="M310 52 V28" class="hx-nozzle" stroke="${cOut}" />
            <path d="M292 28 H328 V12 H292 Z" class="cx-flange" style="stroke:${cOut}" />
            <text x="360" y="24" fill="${cOut}" class="hx-label">Discharge</text>
            <text x="360" y="40" class="hx-tag">gas out</text>

            <path d="M70 130 H214" class="hx-tube" stroke="url(#cx-flow-grad)" />
            <path d="M214 130 A96 58 0 0 0 310 72" class="hx-tube" stroke="url(#cx-flow-grad)" />
            <path d="M310 72 V36" class="hx-tube" stroke="${cOut}" />
            <path d="M70 130 H214 M214 130 A96 58 0 0 0 310 72 V36" class="hx-flow hx-flow-air" />

            <line x1="180" y1="130" x2="180" y2="78" class="cx-probe" />
            <circle cx="180" cy="78" r="3.2" fill="${cIn}" />
            <text x="180" y="68" text-anchor="middle" fill="${cIn}" class="hx-label">${fmt(tin, 0)}°F</text>

            <circle cx="310" cy="48" r="3.2" fill="${cOut}" />
            <text x="310" y="42" text-anchor="middle" fill="${cOut}" class="hx-label">${fmt(tout, 0)}°F</text>
          </svg>
        </figure>
        <div class="cx-stream out">
          <p class="cx-kicker">Discharge</p>
          ${chip("Power", fmt(state.outputs.Power, 1), "hp")}
          ${chip("Temp", fmt(tout, 1), "°F", cOut)}
          ${chip("Pressure", fmt(pout, 1), "psia")}
          ${chip("Efficiency", fmt(etaMeas, 2), "%")}
        </div>
      </div>`;
  }

  function ensureDemoInputs() {
    if (state.inputs["Compressor Speed"] != null) return;
    state.inputs = {
      "Compressor Speed": 5500,
      "Molar Flow": 12000,
      "Gas MW": 18.5,
      "Inlet Gas Mass Density": 0.55,
      "Inlet Temp": 80,
      "Inlet Pressure": 214.7,
      "Gas STD Flow": 48.2,
      "Gas Actual Flow": 6200,
    };
    state.outputs = {
      Power: 1842,
      "Outlet Temp": 168,
      "Outlet Press": 812.4,
      "Polytropic Efficiency": 78.4,
    };
  }

  function renderEmbed() {
    ensureDemoInputs();
    const host = $("embedBody");
    if (!host) return;
    host.innerHTML = compressorDiagram(state.status === "online");
  }

  function renderResult() {
    const r = state.result;
    if (!r) return;
    const fault = FAULT[r.fault_type] || FAULT.Healthy;
    const rate = r.severity_continuous ?? r.severity ?? 0;

    if (EMBED) {
      renderEmbed();
      return;
    }

    $("resultTitle").textContent = fault.title;
    $("resultBlurb").textContent = fault.blurb;

    $("resultsBody").innerHTML = `
      ${compressorDiagram(true)}
      <div class="metrics metrics-two">
        <div class="metric hero-metric">
          <span>Diagnosis</span>
          <strong>${fault.title}</strong>
          <em>${fault.blurb}</em>
        </div>
        <div class="metric">
          <span>Deterioration</span>
          <strong>${fmt(rate, 1)}%</strong>
          <em>Residual fingerprint severity</em>
        </div>
      </div>
      <div class="conclusion-box ${fault.box}">
        <div class="conclusion-grid">
          <div class="conclusion-cell">
            <span>Deteriorating</span>
            <strong>${r.deteriorating ? "Yes" : "No"}</strong>
          </div>
          <div class="conclusion-cell">
            <span>Cause</span>
            <strong>${r.deteriorating ? fault.title : "None"}</strong>
          </div>
          <div class="conclusion-cell">
            <span>Rate</span>
            <strong>${fmt(rate, 1)}%</strong>
          </div>
        </div>
        ${r.rule_hint ? `<p class="conclusion-note">${r.rule_hint}</p>` : ""}
      </div>
    `;

    $("comparePanel").hidden = false;
    $("compareBody").innerHTML = OUTPUT_META.map((m) => {
      const exp = r.expected_outputs[m.key];
      const meas = r.measured_outputs[m.key];
      const delta = r.delta_by_output[m.key];
      const dev = r.deviation_pct[m.key];
      return `<tr>
        <td>${m.label}</td>
        <td>${fmt(exp, 3)}</td>
        <td>${fmt(meas, 3)}</td>
        <td>${fmt(delta, 3)}</td>
        <td>${fmt(dev, 2)}%</td>
      </tr>`;
    }).join("");
  }

  function nearestCurveRpm(rpm, available) {
    const options = available || state.flowPower?.available_rpms || state.flowEff?.available_rpms || [5200, 5500, 5800];
    let best = Number(options[0]);
    let bestDist = Infinity;
    for (const v of options) {
      const d = Math.abs(Number(v) - Number(rpm));
      if (d < bestDist) {
        bestDist = d;
        best = Number(v);
      }
    }
    return best;
  }

  function fillRpmSelect(selectId, rpms, selected) {
    const sel = $(selectId);
    if (!sel) return;
    sel.innerHTML = (rpms || [5200, 5500, 5800])
      .map((v) => {
        const n = Number(v);
        return `<option value="${n}" ${n === Number(selected) ? "selected" : ""}>${n.toLocaleString()} rpm</option>`;
      })
      .join("");
  }

  function renderCurveLegend(legendId, series) {
    const el = $(legendId);
    if (!el) return;
    el.innerHTML = (series || [])
      .map(
        (s) =>
          `<span style="color:${s.color}"><i style="background:${s.color}"></i>${s.label}</span>`
      )
      .join("");
  }

  function pointValue(point, key) {
    if (!point || key == null) return null;
    if (point[key] != null) return point[key];
    return null;
  }

  function curveBlurb(payload) {
    const rpmTxt = `Constant ${fmt(payload.rpm, 0)} rpm`;
    const cases = "Fresh / fouling 100% / seal 10%";
    if (payload.constraint === "constant_rpm_constant_actual_flow") {
      return `${rpmTxt} · actual flow held at ${fmt(payload.flow, 0)} ACFM (±${fmt(payload.flow_tol, 0)}) · ${cases}`;
    }
    return `${rpmTxt} · ΔP held at ${fmt(payload.delta_p, 0)} psi (±${fmt(payload.delta_p_tol, 0)}) · ${cases}`;
  }

  function curveNote(payload) {
    if (payload.constraint === "constant_rpm_constant_actual_flow") {
      return "Curves are sliced from the labeled plant sheets at fixed speed and fixed gas actual flow.";
    }
    return "Curves are sliced from the labeled plant sheets at fixed speed and fixed compressor pressure rise (Outlet − Inlet).";
  }

  function drawFlowCurveChart(canvasId, payload) {
    const canvas = $(canvasId);
    if (!canvas || !payload) return;
    const xKey = payload.x_key || "flow";
    const yKey = payload.y_key || "power";
    const xLabel = `${payload.x || "X"} (${payload.x_unit || ""})`.trim();
    const yLabel = `${payload.y || "Y"} (${payload.y_unit || ""})`.trim();
    const ctx = canvas.getContext("2d");
    const dpr = window.devicePixelRatio || 1;
    const cssW = canvas.clientWidth || 960;
    const cssH = Math.max(320, Math.round(cssW * 0.42));
    canvas.width = Math.round(cssW * dpr);
    canvas.height = Math.round(cssH * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);

    const pad = { t: 22, r: 22, b: 48, l: 58 };
    const plotW = cssW - pad.l - pad.r;
    const plotH = cssH - pad.t - pad.b;
    const series = (payload.series || []).filter((s) => s.points?.length);
    const allPts = series.flatMap((s) => s.points);
    if (!allPts.length) {
      ctx.fillStyle = "rgba(154,172,192,0.9)";
      ctx.font = "500 13px DM Sans, sans-serif";
      ctx.fillText("No curve points for this RPM / hold window.", pad.l, cssH / 2);
      return;
    }

    let xMin = Math.min(...allPts.map((p) => pointValue(p, xKey)));
    let xMax = Math.max(...allPts.map((p) => pointValue(p, xKey)));
    let yMin = Math.min(...allPts.map((p) => pointValue(p, yKey)));
    let yMax = Math.max(...allPts.map((p) => pointValue(p, yKey)));
    const xPad = (xMax - xMin) * 0.04 || 10;
    const yPad = (yMax - yMin) * 0.08 || 1;
    xMin -= xPad;
    xMax += xPad;
    yMin -= yPad;
    yMax += yPad;
    if (yKey === "power") yMin = Math.max(0, yMin);

    const xScale = (v) => pad.l + ((v - xMin) / (xMax - xMin)) * plotW;
    const yScale = (v) => pad.t + plotH - ((v - yMin) / (yMax - yMin)) * plotH;
    const yDigits = yKey === "efficiency" || yKey === "temperature" ? 1 : 0;

    ctx.strokeStyle = "rgba(232,238,246,0.08)";
    ctx.lineWidth = 1;
    const xTicks = 6;
    const yTicks = 5;
    ctx.font = "500 11px JetBrains Mono, monospace";
    ctx.fillStyle = "rgba(154,172,192,0.85)";
    for (let i = 0; i <= xTicks; i++) {
      const v = xMin + ((xMax - xMin) * i) / xTicks;
      const x = xScale(v);
      ctx.beginPath();
      ctx.moveTo(x, pad.t);
      ctx.lineTo(x, pad.t + plotH);
      ctx.stroke();
      ctx.textAlign = "center";
      ctx.fillText(Math.round(v).toLocaleString(), x, cssH - 18);
    }
    for (let i = 0; i <= yTicks; i++) {
      const v = yMin + ((yMax - yMin) * i) / yTicks;
      const y = yScale(v);
      ctx.beginPath();
      ctx.moveTo(pad.l, y);
      ctx.lineTo(pad.l + plotW, y);
      ctx.stroke();
      ctx.textAlign = "right";
      ctx.fillText(Number(v).toFixed(yDigits), pad.l - 8, y + 3);
    }

    ctx.strokeStyle = "rgba(232,238,246,0.28)";
    ctx.beginPath();
    ctx.moveTo(pad.l, pad.t);
    ctx.lineTo(pad.l, pad.t + plotH);
    ctx.lineTo(pad.l + plotW, pad.t + plotH);
    ctx.stroke();

    ctx.fillStyle = "rgba(154,172,192,0.95)";
    ctx.textAlign = "center";
    ctx.font = "600 12px DM Sans, sans-serif";
    ctx.fillText(xLabel, pad.l + plotW / 2, cssH - 4);
    ctx.save();
    ctx.translate(14, pad.t + plotH / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillText(yLabel, 0, 0);
    ctx.restore();

    for (const s of series) {
      const pts = [...s.points].sort(
        (a, b) => pointValue(a, xKey) - pointValue(b, xKey)
      );
      ctx.strokeStyle = s.color;
      ctx.lineWidth = 2.4;
      ctx.lineJoin = "round";
      ctx.beginPath();
      pts.forEach((p, i) => {
        const x = xScale(pointValue(p, xKey));
        const y = yScale(pointValue(p, yKey));
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();

      ctx.fillStyle = s.color;
      for (let i = 0; i < pts.length; i += Math.max(1, Math.floor(pts.length / 8))) {
        const p = pts[i];
        ctx.beginPath();
        ctx.arc(
          xScale(pointValue(p, xKey)),
          yScale(pointValue(p, yKey)),
          2.6,
          0,
          Math.PI * 2
        );
        ctx.fill();
      }
    }
  }

  async function loadCurvePanel(kind, rpm) {
    const cfg = CURVE_PANELS[kind];
    if (!cfg) return;

    const targetRpm = nearestCurveRpm(
      rpm ?? state[cfg.rpmKey] ?? state.inputs["Compressor Speed"] ?? 5500
    );
    state[cfg.rpmKey] = targetRpm;
    try {
      const res = await fetch(`${cfg.endpoint}?rpm=${encodeURIComponent(targetRpm)}`);
      if (!res.ok) throw new Error(await res.text());
      const payload = await res.json();
      state[cfg.dataKey] = payload;
      fillRpmSelect(cfg.selectId, payload.available_rpms, payload.rpm);
      renderCurveLegend(cfg.legendId, payload.series);
      $(cfg.blurbId).textContent = curveBlurb(payload);
      $(cfg.noteId).textContent = curveNote(payload);
      drawFlowCurveChart(cfg.canvasId, payload);
    } catch (e) {
      $(cfg.noteId).textContent = `Could not load ${cfg.shortName} curves: ${e.message || e}`;
    }
  }

  function loadFlowPowerCurve(rpm) {
    return loadCurvePanel("power", rpm);
  }

  function loadFlowEffCurve(rpm) {
    return loadCurvePanel("efficiency", rpm);
  }

  function loadDpPowerCurve(rpm) {
    return loadCurvePanel("dpPower", rpm);
  }

  function loadDpEffCurve(rpm) {
    return loadCurvePanel("dpEff", rpm);
  }

  function loadDpTempCurve(rpm) {
    return loadCurvePanel("dpTemp", rpm);
  }

  async function runTwin() {
    state.running = true;
    state.error = null;
    $("formError").hidden = true;
    $("runBtn").disabled = true;
    $("runBtn").textContent = "Computing…";
    try {
      const res = await fetch(`${API_BASE}/diagnose`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ inputs: state.inputs, outputs: state.outputs }),
      });
      if (!res.ok) throw new Error(await res.text());
      state.result = await res.json();
      setStatus("online");
      renderResult();
    } catch (e) {
      state.error = e.message || String(e);
      $("formError").hidden = false;
      $("formError").textContent = state.error;
      if (/Failed to fetch|NetworkError|offline/i.test(state.error)) setStatus("offline");
    } finally {
      state.running = false;
      $("runBtn").disabled = state.status === "offline";
      $("runBtn").textContent = "Run model";
    }
  }

  async function connect() {
    setStatus("checking");
    try {
      const res = await fetch(`${API_BASE}/info`);
      if (!res.ok) throw new Error("info failed");
      state.info = await res.json();
      setStatus("online");
      loadDefaults();
      const rpm0 = state.inputs["Compressor Speed"] ?? 5500;
      if (EMBED) {
        await runTwin();
        renderEmbed();
        return;
      }
      await Promise.all([
        runTwin(),
        loadFlowPowerCurve(rpm0),
        loadFlowEffCurve(rpm0),
        loadDpPowerCurve(rpm0),
        loadDpEffCurve(rpm0),
        loadDpTempCurve(rpm0),
      ]);
    } catch (e) {
      setStatus("offline");
      state.error = e.message || String(e);
      if (EMBED) renderEmbed();
    }
  }

  function initEmbedMode() {
    if (!EMBED) return;
    document.documentElement.classList.add("comp-embed");
    $("app")?.classList.add("is-embed");
    document.querySelectorAll("[data-full-ui]").forEach((el) => {
      el.hidden = true;
    });
    const embed = $("embedSim");
    if (embed) embed.hidden = false;
    renderEmbed();
  }

  if (!EMBED) {
    $("inputForm").addEventListener("submit", (e) => {
      e.preventDefault();
      runTwin();
    });
    $("retryBtn").addEventListener("click", connect);
    $("flowPowerRpm").addEventListener("change", (e) => {
      loadFlowPowerCurve(Number(e.target.value));
    });
    $("flowEffRpm").addEventListener("change", (e) => {
      loadFlowEffCurve(Number(e.target.value));
    });
    $("dpPowerRpm").addEventListener("change", (e) => {
      loadDpPowerCurve(Number(e.target.value));
    });
    $("dpEffRpm").addEventListener("change", (e) => {
      loadDpEffCurve(Number(e.target.value));
    });
    $("dpTempRpm").addEventListener("change", (e) => {
      loadDpTempCurve(Number(e.target.value));
    });
    window.addEventListener("resize", () => {
      if (state.flowPower) drawFlowCurveChart("flowPowerCanvas", state.flowPower);
      if (state.flowEff) drawFlowCurveChart("flowEffCanvas", state.flowEff);
      if (state.dpPower) drawFlowCurveChart("dpPowerCanvas", state.dpPower);
      if (state.dpEff) drawFlowCurveChart("dpEffCanvas", state.dpEff);
      if (state.dpTemp) drawFlowCurveChart("dpTempCanvas", state.dpTemp);
    });
  }

  initEmbedMode();
  connect();
})();
