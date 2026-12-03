function openModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.add("open");
}

function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("open");
}

function formatSoles(amount) {
  const num = Number(amount || 0);
  return "S/ " + num.toFixed(2);
}

async function apiJson(url, method = "GET", body = null) {
  const opts = {
    method,
    headers: { "Content-Type": "application/json" },
  };
  if (body !== null) {
    opts.body = JSON.stringify(body);
  }
  const resp = await fetch(url, opts);
  const contentType = resp.headers.get("content-type") || "";
  if (resp.status === 401) {
    window.location.href = "/login";
    throw new Error("Tu sesión expiró. Redirigiendo al login...");
  }
  const data = contentType.includes("application/json")
    ? await resp.json()
    : { ok: false, error: `Error del servidor (HTTP ${resp.status}).` };
  if (!resp.ok || data.ok === false) {
    throw new Error(data.error || "Error al procesar la solicitud.");
  }
  return data;
}

function renderPeakHoursChart(canvasId, data) {
  const canvas = document.getElementById(canvasId);
  if (!canvas || !Array.isArray(data)) return;
  const ctx = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 600;
  const height = 270;
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  ctx.scale(dpr, dpr);

  ctx.clearRect(0, 0, width, height);

  const padL = 36, padR = 14, padT = 22, padB = 38;
  const chartW = width - padL - padR;
  const chartH = height - padT - padB;

  const maxVal = Math.max(4, ...data.map((d) => d.cantidad));
  const barGap = 6;
  const barW = Math.max(10, (chartW / data.length) - barGap);

  // Líneas guía horizontales
  ctx.strokeStyle = "#e2e8f0";
  ctx.fillStyle = "#64748b";
  ctx.font = "11px Segoe UI, sans-serif";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = padT + chartH - (chartH * i) / 4;
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(width - padR, y);
    ctx.stroke();
    const labelVal = Math.round((maxVal * i) / 4);
    ctx.fillText(String(labelVal), 8, y + 4);
  }

  const picoMax = Math.max(...data.map((d) => d.cantidad));

  data.forEach((item, idx) => {
    const x = padL + idx * (barW + barGap) + barGap / 2;
    const barH = (item.cantidad / maxVal) * chartH;
    const y = padT + chartH - barH;

    const isPeak = picoMax > 0 && item.cantidad === picoMax;
    ctx.fillStyle = isPeak ? "#059669" : "#38bdf8";

    const radius = Math.min(5, barW / 2);
    ctx.beginPath();
    ctx.roundRect(x, y, barW, Math.max(barH, 2), [radius, radius, 0, 0]);
    ctx.fill();

    if (item.cantidad > 0) {
      ctx.fillStyle = "#0f172a";
      ctx.font = "bold 11px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(String(item.cantidad), x + barW / 2, y - 5);
    }

    ctx.fillStyle = "#475569";
    ctx.font = "11px Segoe UI, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(item.etiqueta.slice(0, 2) + "h", x + barW / 2, height - 14);
  });
}

document.addEventListener("click", (e) => {
  if (e.target.classList.contains("modal-backdrop")) {
    e.target.classList.remove("open");
  }
});

function playAccessTone(allowed) {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.connect(gain);
    gain.connect(ctx.destination);
    if (allowed) {
      osc.type = "sine";
      osc.frequency.setValueAtTime(660, ctx.currentTime);
      osc.frequency.setValueAtTime(880, ctx.currentTime + 0.09);
      gain.gain.setValueAtTime(0.14, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.25);
      osc.start();
      osc.stop(ctx.currentTime + 0.26);
    } else {
      osc.type = "sawtooth";
      osc.frequency.setValueAtTime(210, ctx.currentTime);
      gain.gain.setValueAtTime(0.14, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.35);
      osc.start();
      osc.stop(ctx.currentTime + 0.36);
    }
  } catch (_) {
    // Ignorar si el navegador bloquea audio sin interacción previa
  }
}
