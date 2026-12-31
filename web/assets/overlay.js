/* lunar OBS browser-source overlay — transparent waveform + live caption. */
"use strict";

const params = new URLSearchParams(location.search);
const stage = document.getElementById("stage");
const card = document.getElementById("card");
const wave = document.getElementById("wave");
const caption = document.getElementById("caption");

const pos = params.get("pos") || "bottom";
const align = params.get("align") || "center";
const barCount = Math.min(Math.max(parseInt(params.get("bars") || "36", 10) || 36, 12), 72);
const accentParam = params.get("accent");
let showCaptions = params.get("caption") !== "0";

if (pos === "top" || pos === "center") stage.classList.add("pos-" + pos);
if (align === "left" || align === "right") stage.classList.add("align-" + align);
if (accentParam && /^[0-9a-fA-F]{6}$/.test(accentParam)) {
  document.documentElement.style.setProperty("--accent", "#" + accentParam);
}

for (let i = 0; i < barCount; i++) {
  wave.appendChild(document.createElement("span"));
}
const bars = [...wave.children];

let targetEnergy = 0;
let currentEnergy = 0;
let hideTimer = null;
let decayTimer = null;

function setActive(on) {
  clearTimeout(hideTimer);
  if (on) {
    card.classList.add("active");
  } else {
    hideTimer = setTimeout(() => {
      card.classList.remove("active");
      targetEnergy = 0;
    }, 900);
  }
}

function animate() {
  currentEnergy += (targetEnergy - currentEnergy) * 0.28;
  const mid = (bars.length - 1) / 2;
  for (let i = 0; i < bars.length; i++) {
    const dist = 1 - Math.abs(i - mid) / (mid + 1) * 0.55;
    const jitter = 0.55 + Math.random() * 0.7;
    const h = Math.max(5, Math.min(42, 5 + currentEnergy * 38 * dist * jitter));
    bars[i].style.height = h.toFixed(1) + "px";
  }
  requestAnimationFrame(animate);
}
requestAnimationFrame(animate);

function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.onopen = () => {
    ws.send(JSON.stringify({ type: "subscribe", role: "overlay" }));
  };
  ws.onclose = () => {
    setTimeout(connect, 1500);
  };
  ws.onmessage = (ev) => {
    if (typeof ev.data !== "string") return;
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.type === "hello" || msg.type === "config") {
      if (msg.config && params.get("caption") === null) {
        showCaptions = msg.config.overlay_captions !== false;
        caption.classList.toggle("hidden", !showCaptions);
      }
      return;
    }
    if (msg.type !== "overlay") return;

    if (msg.event === "begin") {
      if (showCaptions) caption.textContent = msg.text || "";
      caption.classList.toggle("hidden", !showCaptions);
      targetEnergy = 0.35;
      setActive(true);
    } else if (msg.event === "chunk") {
      if (showCaptions && msg.text) caption.textContent = msg.text;
      targetEnergy = Math.max(0.25, Math.min(1.0, msg.rms || 0.5));
      setActive(true);
      clearTimeout(decayTimer);
      decayTimer = setTimeout(() => { targetEnergy = 0.15; }, Math.max(200, msg.duration_ms || 500));
      if (msg.clip) {
        /* one-shot clip replay: hide once the known duration has passed */
        clearTimeout(hideTimer);
        hideTimer = setTimeout(() => { targetEnergy = 0; setActive(false); },
          Math.max(300, msg.duration_ms || 800) + 150);
      }
    } else if (msg.event === "end" || msg.event === "stopped") {
      targetEnergy = 0;
      setActive(false);
    }
  };
}

connect();
