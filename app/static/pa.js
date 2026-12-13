const $ = (s) => document.querySelector(s);
let S = { speakers: [], groups: {}, messages: [], sel: new Set(JSON.parse(localStorage.paSel || '["all"]')) };
const status = (t, cls = "") => { const e = $("#status"); e.textContent = t; e.className = cls; };
const vol = () => Number($("#vol").value);
const targets = () => [...S.sel];

async function load() {
  const r = await fetch("api/state"); const d = await r.json();
  Object.assign(S, d); $("#title").textContent = d.title; document.title = d.title;
  if (!localStorage.paVol) $("#vol").value = d.volume; $("#volv").textContent = vol();
  if (d.error) status(d.error, "err"); else status(`${d.speakers.filter((s) => s.online).length} speakers online`);
  render();
}

function chip(key, label, cls, online = true) {
  const b = document.createElement("button");
  b.className = `chip ${cls} ${S.sel.has(key) ? "sel" : ""} ${online ? "" : "off"}`;
  b.textContent = label; b.title = online ? "" : "offline";
  b.onclick = () => {
    if (key === "all") S.sel = new Set(["all"]);
    else { S.sel.delete("all"); S.sel.has(key) ? S.sel.delete(key) : S.sel.add(key); if (!S.sel.size) S.sel.add("all"); }
    localStorage.paSel = JSON.stringify([...S.sel]); render();
  };
  return b;
}

function render() {
  const t = $("#targets"); t.innerHTML = "";
  t.append(chip("all", "Everywhere", "grp"));
  for (const g of Object.keys(S.groups)) t.append(chip(`group:${g}`, g, "grp"));
  for (const s of S.speakers) t.append(chip(s.id, s.name, "", s.online));
  const m = $("#msgs"); m.innerHTML = "";
  const cats = {}; for (const x of S.messages) (cats[x.category || "Messages"] ||= []).push(x);
  for (const [c, xs] of Object.entries(cats)) {
    const h = document.createElement("div"); h.className = "cat"; h.textContent = c; m.append(h);
    const row = document.createElement("div"); row.className = "msgs";
    for (const x of xs) { const b = document.createElement("button"); b.className = "msg"; b.textContent = x.label; b.title = x.text || x.file;
      b.onclick = () => send("api/play", { id: x.id, targets: targets(), volume: vol() }, x.label); row.append(b); }
    m.append(row);
  }
}

async function send(url, body, what) {
  status(`Sending ${what}...`);
  const r = await fetch(url, body instanceof FormData ? { method: "POST", body } :
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) return status(d.detail || d.error || `failed (${r.status})`, "err");
  const f = Object.keys(d.failed || {});
  status(`${what} → ${d.sent.join(", ") || "nobody"}${f.length ? ` · failed: ${f.join(", ")}` : ""}`, f.length ? "err" : "ok");
}

// Hold to talk
let rec, chunks, stream, t0;
async function start() {
  if (rec) return;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }); }
  catch (e) { return status("Microphone blocked: open the page over HTTPS and allow the mic", "err"); }
  chunks = []; rec = new MediaRecorder(stream); rec.ondataavailable = (e) => chunks.push(e.data);
  rec.onstop = upload; rec.start(); t0 = Date.now(); $("#ptt").classList.add("rec"); $("#ptt").textContent = "Talking... let go to send";
}
function stop() { if (rec && rec.state === "recording") rec.stop(); }
async function upload() {
  stream.getTracks().forEach((t) => t.stop()); $("#ptt").classList.remove("rec"); $("#ptt").textContent = "Hold to talk";
  const ms = Date.now() - t0; const r = rec; rec = null;
  if (ms < 600) return status("Too short: hold the button while you speak", "err");
  const fd = new FormData(); fd.append("audio", new Blob(chunks, { type: r.mimeType }), "talk.webm");
  fd.append("targets", JSON.stringify(targets())); fd.append("volume", vol());
  $("#ptt").classList.add("busy"); await send("api/talk", fd, `${(ms / 1000).toFixed(1)} s message`); $("#ptt").classList.remove("busy");
}
const ptt = $("#ptt");
ptt.addEventListener("pointerdown", (e) => { e.preventDefault(); ptt.setPointerCapture(e.pointerId); start(); });
ptt.addEventListener("pointerup", stop); ptt.addEventListener("pointercancel", stop);
document.addEventListener("keydown", (e) => { if (e.code === "Space" && e.target.tagName !== "INPUT" && !e.repeat) { e.preventDefault(); start(); } });
document.addEventListener("keyup", (e) => { if (e.code === "Space" && e.target.tagName !== "INPUT") stop(); });

$("#sayf").onsubmit = (e) => { e.preventDefault(); const t = $("#sayt").value.trim(); if (!t) return;
  send("api/say", { text: t, targets: targets(), volume: vol() }, `"${t.slice(0, 30)}"`); $("#sayt").value = ""; };
$("#vol").value = localStorage.paVol || 50;
$("#vol").oninput = () => { localStorage.paVol = vol(); $("#volv").textContent = vol(); };
load(); setInterval(load, 60000);
