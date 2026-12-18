/* MyHome: interface ao vivo (Visão geral, Dispositivos, página do aparelho e Energia).
   Os dados vêm da mesma API do app Android (/api/...) e as mudanças chegam por /api/events. */
"use strict";

const M = window.MYHOME || {};

// ------------------------------------------------------------------ utilitários

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style" && typeof v === "object") {
      // variáveis CSS (--c) só entram por setProperty
      for (const [sk, sv] of Object.entries(v)) sk.startsWith("--") ? el.style.setProperty(sk, sv) : (el.style[sk] = sv);
    }
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "html") el.innerHTML = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

function ic(name, size = 24) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", size);
  svg.setAttribute("height", size);
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", (window.ICONS || {})[name] || (window.ICONS || {}).gauge || "");
  svg.append(path);
  return svg;
}

async function api(method, url, body) {
  const opts = {method, headers: {"X-CSRF-Token": M.csrf || ""}};
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(url, opts);
  if (res.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname); throw new Error("sessão encerrada"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `erro ${res.status}`);
  return data;
}

let toastTimer;
function toast(msg) {
  let el = document.getElementById("toast");
  if (!el) {
    el = h("div", {id: "toast", style: {position: "fixed", left: "50%", bottom: "24px", transform: "translateX(-50%)",
      background: "#323232", color: "#fff", padding: "10px 18px", borderRadius: "10px", zIndex: 50,
      boxShadow: "0 4px 16px rgba(0,0,0,.3)", fontSize: ".92rem", maxWidth: "90vw"}});
    document.body.append(el);
  }
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 3500);
}

function nf(v, digits) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  const n = Number(v);
  const d = digits !== undefined ? digits : Math.abs(n) >= 100 ? 0 : Math.abs(n) >= 10 ? 1 : 2;
  return n.toLocaleString("pt-BR", {maximumFractionDigits: d});
}

function fmtSensor(s) {
  const unit = s.unit ? (s.unit === "%" || s.unit.startsWith("°") ? s.unit : " " + s.unit) : "";
  return nf(s.value) + unit;
}

function fmtDate(iso, withTime = true) {
  if (!iso) return "—";
  const d = new Date(iso);
  const opts = withTime ? {day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit"}
                        : {day: "2-digit", month: "2-digit", year: "numeric"};
  return d.toLocaleString("pt-BR", {...opts, timeZone: M.tz});
}

function ago(iso) {
  if (!iso) return "nunca";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "agora";
  if (s < 3600) return `há ${Math.floor(s / 60)} min`;
  if (s < 86400) return `há ${Math.floor(s / 3600)} h`;
  return `há ${Math.floor(s / 86400)} d`;
}

function rssiText(wifi) {
  if (!wifi || wifi.rssi === null || wifi.rssi === undefined) return "—";
  return `${wifi.rssi}%` + (wifi.signal ? ` (${wifi.signal} dBm)` : "") + (wifi.ssid ? ` · ${wifi.ssid}` : "");
}

// ------------------------------------------------------------------ eventos ao vivo

const Live = {
  handlers: {},
  source: null,
  on(type, fn) { (this.handlers[type] = this.handlers[type] || []).push(fn); this.start(); },
  emit(type, data) { (this.handlers[type] || []).forEach((fn) => fn(data)); },
  start() {
    if (this.source) return;
    const es = new EventSource("/api/events");
    this.source = es;
    for (const type of ["hello", "device", "removed", "log", "mqtt", "raw"]) {
      es.addEventListener(type, (e) => {
        const data = JSON.parse(e.data);
        if (type === "mqtt" || type === "hello") setMqtt(type === "mqtt" ? data.connected : data.mqtt);
        this.emit(type, type === "device" ? data.device : data);
      });
    }
    // Ao reconectar (servidor reiniciado, celular acordou), as páginas recarregam os dados.
    let wasOpen = false;
    es.onopen = () => { if (wasOpen) this.emit("reconnect", {}); wasOpen = true; };
  },
};

function setMqtt(connected) {
  const chip = document.getElementById("mqtt-chip");
  if (chip) chip.hidden = !!connected;
}

// ------------------------------------------------------------------ entidades (tiles)

const MAIN_SENSORS = ["Temperature", "Humidity", "Illuminance", "Pressure", "CarbonDioxide", "PM2.5", "Distance"];

function relayIsLight(dev, r) {
  return r.type === "light" || (dev.light && dev.light.relay === r.index);
}

function entities(dev) {
  const out = [];
  if (dev.kind === "appliance") {
    // Aparelho de nuvem (LG, SmartThings): um cartão só, com o resumo (e liga/desliga, quando o aparelho permite)
    const r = dev.relays[0];
    const on = r ? r.state === "ON" : !["—", "Desligado", "Em espera", "Fim"].includes((dev.status || "").split(" · ")[0]);
    out.push({id: `${dev.id}-a`, dev, kind: r && r.type === "light" ? "light" : "appliance", icon: dev.icon || "appliance", name: dev.name,
              state: dev.status || "—", on, relay: r ? r.index : undefined});
    return out;
  }
  for (const r of dev.relays) {
    const light = relayIsLight(dev, r);
    const on = r.state === "ON";
    let state = r.state === "ON" ? "Ligado" : r.state === "OFF" ? "Desligado" : "—";
    if (light) {
      state = on ? "Acesa" : r.state === "OFF" ? "Apagada" : "—";
      if (on && dev.light && dev.light.dimmer !== undefined && dev.light.caps.includes("dimmer")) state += ` · ${dev.light.dimmer}%`;
    }
    out.push({id: `${dev.id}-r${r.index}`, dev, kind: light ? "light" : "switch", icon: light ? "lightbulb" : "plug",
              name: r.name, state, on, relay: r.index});
  }
  for (const [idx, pos] of Object.entries(dev.shutters || {})) {
    out.push({id: `${dev.id}-s${idx}`, dev, kind: "shutter", icon: "shutter", shutter: Number(idx),
              name: Object.keys(dev.shutters).length > 1 ? `${dev.name} ${idx}` : dev.name,
              state: pos === null || pos === undefined ? "—" : pos >= 100 ? "Aberta" : pos <= 0 ? "Fechada" : `${pos}% aberta`});
  }
  let sensors = dev.sensors.filter((s) => MAIN_SENSORS.includes(s.key.split(".").pop()));
  const power = dev.sensors.find((s) => s.key === "ENERGY.Power");
  if (!sensors.length && !power && !dev.relays.length && dev.sensors.length) sensors = [dev.sensors[0]];
  // Com mais de um cartão no aparelho, o nome é a medida e o aparelho vai junto do valor.
  const many = dev.relays.length > 0 || sensors.length + (power ? 1 : 0) > 1;
  for (const s of [...sensors, ...(power ? [power] : [])]) {
    out.push({id: `${dev.id}-${s.key}`, dev, kind: s === power ? "energy" : "sensor", icon: s.icon, sensorKey: s.key,
              name: many ? s.name : dev.name, state: many ? `${fmtSensor(s)} · ${dev.name}` : fmtSensor(s)});
  }
  if (!out.length) {
    out.push({id: `${dev.id}-dev`, dev, kind: "sensor", icon: "devices", name: dev.name, state: dev.online ? "Online" : "Offline"});
  }
  return out;
}

const busy = new Set();

async function sendPower(dev, relay, state = "TOGGLE") {
  const key = `${dev.id}-r${relay}`;
  busy.add(key);
  document.querySelectorAll(`[data-ent="${key}"]`).forEach((t) => t.classList.add("busy"));
  try {
    await api("POST", `/api/devices/${dev.id}/power`, {relay, state});
  } catch (e) {
    toast(`Não foi possível enviar: ${e.message}`);
  } finally {
    setTimeout(() => {
      busy.delete(key);
      document.querySelectorAll(`[data-ent="${key}"]`).forEach((t) => t.classList.remove("busy"));
    }, 4000);
  }
}

async function sendShutter(dev, index, body) {
  try { await api("POST", `/api/devices/${dev.id}/shutter`, {index, ...body}); }
  catch (e) { toast(`Não foi possível enviar: ${e.message}`); }
}

function tile(ent) {
  const dev = ent.dev;
  const cls = ["tile", ent.kind, ent.on ? "on" : "", dev.online ? "" : "unavailable", busy.has(ent.id) ? "busy" : ""].join(" ");
  const toggles = ent.relay !== undefined;
  const iconEl = h(toggles ? "button" : "span", {class: "ti", "aria-label": toggles ? `Alternar ${ent.name}` : null,
    title: toggles ? "Ligar/desligar" : null}, ic(ent.icon));
  if (toggles) iconEl.addEventListener("click", (e) => { e.stopPropagation(); sendPower(dev, ent.relay); });
  const el = h("div", {class: cls, "data-ent": ent.id, title: dev.name, role: "button", tabindex: "0"},
    iconEl,
    h("div", {class: "tt"}, h("div", {class: "tn"}, ent.name), h("div", {class: "ts"}, dev.online ? ent.state : "Indisponível")));
  if (ent.shutter !== undefined) {
    const btn = (name, label, body) => {
      const b = h("button", {class: "icon-btn", title: label, "aria-label": label}, ic(name, 20));
      b.addEventListener("click", (e) => { e.stopPropagation(); sendShutter(dev, ent.shutter, body); });
      return b;
    };
    el.append(h("div", {class: "mini"}, btn("chevron-up", "Abrir", {action: "open"}), btn("stop", "Parar", {action: "stop"}),
      btn("chevron-down", "Fechar", {action: "close"})));
  }
  const open = () => { location.href = `/dispositivos/${dev.id}`; };
  el.addEventListener("click", open);
  el.addEventListener("keydown", (e) => { if (e.key === "Enter") open(); if (e.key === " " && toggles) { e.preventDefault(); sendPower(dev, ent.relay); } });
  return el;
}

// ------------------------------------------------------------------ Visão geral

async function overview(root) {
  let data;
  const devices = new Map();
  const load = async () => {
    data = await api("GET", "/api/devices");
    devices.clear();
    data.devices.forEach((d) => devices.set(d.id, d));
    setMqtt(data.mqtt);
    render();
  };
  const render = () => {
    const visible = [...devices.values()].filter((d) => !d.hidden);
    root.replaceChildren();
    if (!visible.length) {
      root.append(h("div", {class: "card empty"},
        h("p", {}, "Nenhum aparelho ainda."),
        h("p", {class: "muted"}, M.admin
          ? "Configure o MQTT dos seus Tasmota para o mesmo broker do MyHome (veja Configurações) ou adicione um aparelho por IP em Dispositivos."
          : "Peça ao administrador para configurar os aparelhos.")));
      return;
    }
    // Resumo (como os "badges" do Home Assistant)
    const ents = visible.flatMap(entities);
    const lightsOn = ents.filter((e) => e.kind === "light" && e.on && e.dev.online).length;
    const isSwitch = (e) => e.kind === "switch" || (e.kind === "appliance" && e.relay !== undefined);
    const switchesOn = ents.filter((e) => isSwitch(e) && e.on && e.dev.online).length;
    const power = visible.reduce((s, d) => s + ((d.energy && d.online && d.energy.power) || 0), 0);
    const offline = visible.filter((d) => !d.online).length;
    const chips = h("div", {class: "chips"});
    chips.append(h("span", {class: "chip"}, ic("lightbulb"), lightsOn === 1 ? "1 luz acesa" : `${lightsOn} luzes acesas`));
    if (ents.some(isSwitch)) chips.append(h("span", {class: "chip"}, ic("plug"), switchesOn === 1 ? "1 ligado" : `${switchesOn} ligados`));
    if (visible.some((d) => d.energy)) chips.append(h("a", {class: "chip", href: "/energia"}, ic("flash"), `${nf(power, 0)} W`));
    if (offline) chips.append(h("a", {class: "chip warn", href: "/dispositivos"}, ic("wifi-off"), `${offline} offline`));
    root.append(chips);

    const groups = data.rooms.map((r) => ({name: r.name, devs: visible.filter((d) => d.room_id === r.id)}));
    groups.push({name: data.rooms.length ? "Sem cômodo" : "", devs: visible.filter((d) => !d.room_id)});
    for (const g of groups) {
      if (!g.devs.length) continue;
      const grid = h("div", {class: "tiles"});
      g.devs.flatMap(entities).forEach((e) => grid.append(tile(e)));
      root.append(h("section", {class: "room"}, g.name ? h("h2", {}, g.name) : null, grid));
    }
  };
  Live.on("device", (d) => { devices.set(d.id, d); render(); });
  Live.on("removed", (e) => { devices.delete(e.id); render(); });
  Live.on("reconnect", load);
  await load();
}

// ------------------------------------------------------------------ Dispositivos

async function deviceList(root, search) {
  const devices = new Map();
  let rooms = [];
  const load = async () => {
    const data = await api("GET", "/api/devices");
    rooms = data.rooms;
    devices.clear();
    data.devices.forEach((d) => devices.set(d.id, d));
    render();
  };
  const kindIcon = {light: "lightbulb", switch: "plug", sensor: "thermometer", shutter: "shutter"};
  const kindName = {light: "Luz", switch: "Interruptor", sensor: "Sensor", shutter: "Persiana"};
  const render = () => {
    const q = (search && search.value || "").trim().toLowerCase();
    const list = [...devices.values()].filter((d) => !q || [d.name, d.room, d.ip, d.topic, d.model].join(" ").toLowerCase().includes(q));
    if (!devices.size) {
      root.replaceChildren(h("div", {class: "empty"}, "Nenhum aparelho encontrado ainda."));
      return;
    }
    const tbody = h("tbody");
    for (const d of list) {
      const tr = h("tr", {class: "clickable", onclick: () => { location.href = `/dispositivos/${d.id}`; }},
        h("td", {}, h("div", {class: "name"}, ic(kindIcon[d.kind] || "devices", 20), d.name,
          d.hidden ? h("span", {class: "chip", title: "Fora da Visão geral"}, "oculto") : null)),
        h("td", {}, d.room || "—"),
        h("td", {}, kindName[d.kind] || "—"),
        h("td", {}, h("span", {style: {display: "inline-flex", alignItems: "center", gap: "6px"}},
          h("span", {class: `dot ${d.online ? "on" : "off"}`}), d.online ? "Online" : "Offline")),
        h("td", {}, d.ip || "—"),
        h("td", {}, d.model || "—"),
        h("td", {}, d.firmware || "—"),
        h("td", {class: "num"}, d.wifi && d.wifi.rssi !== null && d.wifi.rssi !== undefined ? `${d.wifi.rssi}%` : "—"),
        h("td", {title: fmtDate(d.last_seen)}, ago(d.last_seen)));
      tbody.append(tr);
    }
    root.replaceChildren(h("table", {},
      h("thead", {}, h("tr", {}, ["Nome", "Cômodo", "Tipo", "Estado", "IP", "Modelo", "Firmware", "Wi-Fi", "Visto"].map(
        (t, i) => h("th", {class: i === 7 ? "num" : null}, t)))), tbody));
  };
  if (search) search.addEventListener("input", render);
  Live.on("device", (d) => { devices.set(d.id, d); render(); });
  Live.on("removed", (e) => { devices.delete(e.id); render(); });
  Live.on("reconnect", load);
  setInterval(render, 60000);
  await load();
}

// ------------------------------------------------------------------ página do aparelho

function slider(cls, min, max, value, onChange, fill) {
  const input = h("input", {type: "range", class: cls || null, min, max, value: value ?? min});
  const paint = () => {
    input.style.setProperty("--pct", `${((input.value - min) / (max - min)) * 100}%`);
    if (fill) input.style.setProperty("--fill", fill);
  };
  paint();
  input.addEventListener("input", paint);
  input.addEventListener("change", () => onChange(Number(input.value)));
  return input;
}

function hexToHue(hex) {
  const r = parseInt(hex.slice(0, 2), 16) / 255, g = parseInt(hex.slice(2, 4), 16) / 255, b = parseInt(hex.slice(4, 6), 16) / 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  if (!d) return 0;
  let hue = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return Math.round(((hue * 60) + 360) % 360);
}

async function sendProperty(dev, id, value) {
  try { await api("POST", `/api/devices/${dev.id}/property`, {id, value}); toast("Enviado. O aparelho atualiza em alguns segundos."); }
  catch (e) { toast(`Não foi possível enviar: ${e.message}`); }
}

// Uma propriedade de aparelho LG: lista de opções, liga/desliga, número ou só o valor.
function propertyRow(dev, p, setBusy) {
  let control;
  const disabled = !dev.online;
  if (p.writable && p.type === "boolean") {
    const sw = h("input", {type: "checkbox", role: "switch", "aria-label": p.name, disabled});
    sw.checked = p.value === true;
    sw.addEventListener("change", () => sendProperty(dev, p.id, sw.checked));
    control = h("label", {class: "toggle"}, sw);
  } else if (p.writable && p.type === "enum") {
    const sel = h("select", {"aria-label": p.name, disabled},
      (p.options || []).map((o) => h("option", {value: JSON.stringify(o.value)}, o.label)));
    sel.value = JSON.stringify(p.value);
    if (sel.selectedIndex < 0) sel.prepend(h("option", {value: "", selected: true, disabled: true}, p.text));
    sel.addEventListener("focus", () => setBusy(true));
    sel.addEventListener("blur", () => setBusy(false));
    sel.addEventListener("change", () => { setBusy(false); sendProperty(dev, p.id, JSON.parse(sel.value)); });
    control = sel;
  } else if (p.writable && (p.type === "range" || p.type === "number")) {
    const input = h("input", {type: "number", value: p.value ?? "", min: p.min, max: p.max, step: p.step || 1, disabled, "aria-label": p.name});
    input.addEventListener("focus", () => setBusy(true));
    input.addEventListener("blur", () => setBusy(false));
    const send = () => { if (input.value !== "") { setBusy(false); sendProperty(dev, p.id, Number(input.value)); } };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") send(); });
    control = h("span", {class: "prop-num"}, input, p.unit ? h("span", {class: "muted"}, p.unit) : null,
      h("button", {class: "secondary", disabled, onclick: send}, "OK"));
  } else {
    control = h("div", {class: "value"}, p.text);
  }
  return h("div", {class: "ctrl-row prop-row"}, h("div", {class: "grow"}, h("div", {}, p.name),
    p.writable && p.type !== "boolean" ? h("div", {class: "muted"}, p.text) : null), control);
}

async function devicePage(id, els) {
  let dev;
  let dragging = false;
  const load = async () => { dev = await api("GET", `/api/devices/${id}`); render(); };

  const lightCmd = async (body) => {
    try { await api("POST", `/api/devices/${id}/light`, body); }
    catch (e) { toast(`Não foi possível enviar: ${e.message}`); }
  };

  const render = () => {
    if (dragging) return; // não redesenha enquanto o usuário arrasta um controle
    const ents = entities(dev);
    const main = ents[0];
    const anyOn = ents.some((e) => e.on);
    const color = !dev.online ? "var(--muted)" : main.kind === "light" && anyOn ? "var(--light-on)"
      : main.kind === "switch" && anyOn ? "var(--switch-on)" : main.kind === "energy" ? "var(--energy)"
      : main.kind === "shutter" ? "var(--shutter)" : main.kind === "appliance" && anyOn ? "var(--switch-on)" : "var(--sensor)";
    els.head.replaceChildren(h("div", {class: "dev-head", style: {"--c": color}},
      h("div", {class: "ti"}, ic(main.icon)),
      h("div", {style: {flex: 1, minWidth: 0}},
        h("div", {class: "title"}, dev.name),
        h("div", {class: "muted", style: {display: "flex", alignItems: "center", gap: "6px", flexWrap: "wrap"}},
          h("span", {class: `dot ${dev.online ? "on" : "off"}`}), dev.online ? "Online" : "Offline",
          dev.room ? ` · ${dev.room}` : "", dev.model ? ` · ${dev.model}` : "")),
      dev.web_url ? h("a", {class: "icon-btn", href: dev.web_url, target: "_blank", rel: "noopener", title: "Abrir a página do Tasmota"}, ic("open-in-new")) : null,
      h("button", {class: "icon-btn", title: "Atualizar", onclick: async () => {
        try { await api("POST", `/api/devices/${id}/refresh`); toast("Pedido enviado."); } catch (e) { toast(e.message); }
      }}, ic("refresh"))));

    // Controles
    const ctrl = els.controls;
    ctrl.replaceChildren();
    const hasControls = dev.relays.length || dev.light || Object.keys(dev.shutters || {}).length || (dev.properties || []).length;
    ctrl.closest(".card").hidden = !hasControls;
    for (const r of dev.relays) {
      const light = relayIsLight(dev, r);
      const sw = h("input", {type: "checkbox", role: "switch", "aria-label": r.name, disabled: !dev.online});
      sw.checked = r.state === "ON";
      sw.addEventListener("change", () => sendPower(dev, r.index, sw.checked ? "ON" : "OFF"));
      ctrl.append(h("div", {class: `ctrl-row${r.state === "ON" ? " on" : ""}`, style: {"--c": light ? "var(--light-on)" : "var(--switch-on)"}},
        ic(dev.kind === "appliance" ? (dev.icon || (light ? "lightbulb" : "appliance")) : light ? "lightbulb" : "plug"),
        h("div", {class: "grow"}, h("div", {}, r.name), h("div", {class: "muted"}, r.state === "ON" ? (light ? "Acesa" : "Ligado") : r.state === "OFF" ? (light ? "Apagada" : "Desligado") : "—")),
        h("label", {class: "toggle"}, sw)));
    }
    for (const p of dev.properties || []) ctrl.append(propertyRow(dev, p, (v) => { dragging = v; }));
    if (dev.light) {
      const L = dev.light;
      const box = h("div", {});
      const withDrag = (input) => {
        input.addEventListener("pointerdown", () => { dragging = true; });
        input.addEventListener("change", () => { dragging = false; });
        input.addEventListener("pointerup", () => setTimeout(() => { dragging = false; }, 300));
        return input;
      };
      if (L.caps.includes("dimmer")) {
        const label = h("span", {}, `${L.dimmer ?? 0}%`);
        const s = withDrag(slider("", 0, 100, L.dimmer ?? 0, (v) => lightCmd({dimmer: v}), "var(--light-on)"));
        s.addEventListener("input", () => { label.textContent = `${s.value}%`; });
        box.append(h("div", {class: "slider-label"}, h("span", {}, "Brilho"), label), s);
      }
      if (L.caps.includes("ct")) {
        const s = withDrag(slider("ct", 153, 500, L.ct ?? 326, (v) => lightCmd({ct: v})));
        box.append(h("div", {class: "slider-label"}, h("span", {}, "Temperatura de cor"), h("span", {}, "frio ↔ quente")), s);
      }
      if (L.caps.includes("color")) {
        const current = L.color || "FFFFFF";
        const picker = h("input", {type: "color", value: `#${current.toLowerCase()}`, title: "Escolher cor"});
        picker.addEventListener("change", () => lightCmd({color: picker.value.slice(1)}));
        const hue = withDrag(slider("hue", 0, 359, hexToHue(current), (v) => {
          const c = hsvToHex(v, 1, 1);
          picker.value = `#${c.toLowerCase()}`;
          lightCmd({color: c});
        }));
        const swatches = ["FF0000", "FF8000", "FFD000", "00C000", "00C0FF", "0040FF", "8000FF", "FF00A0", "FFFFFF"].map((c) =>
          h("button", {class: "icon-btn", title: `#${c}`, style: {background: `#${c}`, border: "1px solid var(--line)", width: "32px", height: "32px"},
            onclick: () => { picker.value = `#${c.toLowerCase()}`; lightCmd({color: c}); }}));
        box.append(h("div", {class: "slider-label"}, h("span", {}, "Cor"), h("span", {}, `#${current}`)), hue,
          h("div", {style: {display: "flex", gap: "6px", alignItems: "center", flexWrap: "wrap", marginTop: "10px"}}, picker, swatches));
      }
      if (L.caps.includes("white") && L.white !== undefined) {
        const s = withDrag(slider("", 0, 100, L.white ?? 0, (v) => lightCmd({white: v}), "#ddd"));
        box.append(h("div", {class: "slider-label"}, h("span", {}, "Branco"), h("span", {}, `${L.white}%`)), s);
      }
      ctrl.append(box);
    }
    for (const [idx, pos] of Object.entries(dev.shutters || {})) {
      const i = Number(idx);
      const s = slider("", 0, 100, pos ?? 0, (v) => sendShutter(dev, i, {position: v}), "var(--shutter)");
      s.addEventListener("pointerdown", () => { dragging = true; });
      s.addEventListener("change", () => { dragging = false; });
      const b = (name, label, body) => h("button", {class: "icon-btn", title: label, onclick: () => sendShutter(dev, i, body)}, ic(name));
      ctrl.append(h("div", {class: "ctrl-row"}, ic("shutter"), h("div", {class: "grow"},
        h("div", {class: "slider-label", style: {marginTop: 0}}, h("span", {}, `Persiana ${idx}`), h("span", {}, pos === null || pos === undefined ? "—" : `${pos}%`)), s),
        h("div", {class: "big-buttons"}, b("chevron-up", "Abrir", {action: "open"}), b("stop", "Parar", {action: "stop"}), b("chevron-down", "Fechar", {action: "close"}))));
    }

    // Sensores
    els.sensors.closest(".card").hidden = !dev.sensors.length;
    els.sensors.replaceChildren(...dev.sensors.map((s) => h("div", {class: "ctrl-row", style: {cursor: "pointer"},
      onclick: () => els.chart.select(s.key)},
      ic(s.icon), h("div", {class: "grow"}, s.name, s.source && s.source !== "ENERGY" ? h("span", {class: "muted"}, ` · ${s.source}`) : ""),
      h("div", {class: "value"}, fmtSensor(s)))));

    // Informações
    const kv = dev.source === "thinq" || dev.source === "smartthings" ? [
      ["Estado", dev.online ? "Online" : "Offline"],
      ["Tipo", dev.type_name || "—"],
      ["Modelo", dev.model || "—"],
      ["Última leitura", `${fmtDate(dev.last_seen)} (${ago(dev.last_seen)})`],
      ["Conexão", dev.source === "thinq" ? "LG ThinQ (nuvem da LG, leitura a cada 2 minutos)"
        : "SmartThings (nuvem da Samsung, leitura a cada 90 segundos)"],
    ] : [
      ["Estado", dev.online ? "Online" : "Offline"],
      ["Visto por último", `${fmtDate(dev.last_seen)} (${ago(dev.last_seen)})`],
      ["IP", dev.web_url ? h("a", {href: dev.web_url, target: "_blank", rel: "noopener"}, dev.ip) : (dev.ip || "—")],
      ["MAC", dev.mac || "—"],
      ["Modelo", dev.model || "—"],
      ["Firmware", dev.firmware || "—"],
      ["Wi-Fi", rssiText(dev.wifi)],
      ["Ligado há", dev.uptime ? dev.uptime.replace("T", " d ") : "—"],
      ["Conexão", dev.source === "http" ? "HTTP (consulta a cada 30 s)" : `MQTT · tópico ${dev.topic}`],
    ];
    els.info.replaceChildren(h("dl", {class: "kv"}, kv.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])));
  };

  Live.on("device", (d) => { if (d.id === id) { dev = d; render(); } });
  Live.on("removed", (e) => { if (e.id === id) location.href = "/dispositivos"; });
  Live.on("reconnect", load);
  Live.on("log", (e) => {
    if (e.device_id !== id || !els.log) return;
    els.log.prepend(h("div", {class: "log-item"}, h("time", {}, new Date(e.at).toLocaleTimeString("pt-BR", {hour: "2-digit", minute: "2-digit", timeZone: M.tz})), h("span", {}, e.text)));
  });
  if (els.console) {
    Live.on("raw", (e) => {
      if (e.device_id !== id) return;
      els.consoleOut.textContent += `${new Date().toLocaleTimeString("pt-BR", {timeZone: M.tz})} ${e.topic} = ${e.payload}\n`;
      els.consoleOut.scrollTop = els.consoleOut.scrollHeight;
    });
    els.console.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const input = els.console.querySelector("input");
      const cmd = input.value.trim();
      if (!cmd) return;
      els.consoleOut.textContent += `> ${cmd}\n`;
      try { await api("POST", `/api/devices/${id}/command`, {command: cmd}); input.value = ""; }
      catch (e) { els.consoleOut.textContent += `erro: ${e.message}\n`; }
    });
  }
  await load();
}

function hsvToHex(hue, s, v) {
  const f = (n) => { const k = (n + hue / 60) % 6; return v - v * s * Math.max(Math.min(k, 4 - k, 1), 0); };
  return [f(5), f(3), f(1)].map((x) => Math.round(x * 255).toString(16).padStart(2, "0")).join("").toUpperCase();
}

// ------------------------------------------------------------------ gráficos (SVG)

function axisTime(t, spanMs) {
  const d = new Date(t);
  const opts = spanMs <= 2 * 86400000 ? {hour: "2-digit", minute: "2-digit"} : {day: "2-digit", month: "2-digit"};
  return d.toLocaleString("pt-BR", {...opts, timeZone: M.tz});
}

function niceRange(lo, hi) {
  if (lo === hi) { lo -= 1; hi += 1; }
  const pad = (hi - lo) * 0.08;
  return [lo - pad, hi + pad];
}

function svgEl(tag, attrs) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}

/** Linha no tempo. points: [[iso, valor]]; step: degraus (liga/desliga). */
function lineChart(svg, tip, points, {step = false, unit = "", until = Date.now(), since} = {}) {
  svg.replaceChildren();
  const W = svg.clientWidth || 600, H = svg.clientHeight || 240;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const L = step ? 72 : 48, R = 12, T = 12, B = 26;
  if (!points.length) {
    svg.append(Object.assign(svgEl("text", {x: W / 2, y: H / 2, "text-anchor": "middle", class: "axis"}), {textContent: "Sem dados no período"}));
    tip.textContent = "";
    return;
  }
  const pts = points.map(([t, v]) => [new Date(t).getTime(), v]);
  if (step) pts.push([until, pts[pts.length - 1][1]]);
  const x0 = since ?? pts[0][0], x1 = Math.max(until, pts[pts.length - 1][0]);
  let [y0, y1] = step ? [-0.1, 1.1] : niceRange(Math.min(...pts.map((p) => p[1])), Math.max(...pts.map((p) => p[1])));
  const X = (t) => L + ((t - x0) / Math.max(1, x1 - x0)) * (W - L - R);
  const Y = (v) => T + (1 - (v - y0) / (y1 - y0)) * (H - T - B);
  const ticks = step ? [0, 1] : [0, 1, 2, 3, 4].map((i) => y0 + ((y1 - y0) * i) / 4);
  for (const v of ticks) {
    svg.append(svgEl("line", {x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: "grid-line"}));
    const label = step ? (v ? "Ligado" : "Desligado") : nf(v);
    svg.append(Object.assign(svgEl("text", {x: L - 6, y: Y(v) + 4, "text-anchor": "end", class: "axis"}), {textContent: label}));
  }
  for (let i = 0; i <= 4; i++) {
    const t = x0 + ((x1 - x0) * i) / 4;
    svg.append(Object.assign(svgEl("text", {x: X(t), y: H - 6, "text-anchor": i === 0 ? "start" : i === 4 ? "end" : "middle", class: "axis"}),
      {textContent: axisTime(t, x1 - x0)}));
  }
  let d = "";
  pts.forEach(([t, v], i) => {
    if (i === 0) d += `M${X(t)},${Y(v)}`;
    else d += step ? `H${X(t)}V${Y(v)}` : `L${X(t)},${Y(v)}`;
  });
  if (step) {
    svg.append(svgEl("path", {d: `${d}V${Y(0)}H${X(pts[0][0])}Z`, class: "area"}));
  }
  svg.append(svgEl("path", {d, class: "line"}));
  const cursor = svgEl("line", {y1: T, y2: H - B, class: "cursor", visibility: "hidden"});
  const marker = svgEl("circle", {r: 4, class: "marker", visibility: "hidden"});
  svg.append(cursor, marker);
  const fmt = (v) => step ? (v ? "Ligado" : "Desligado") : `${nf(v)}${unit ? " " + unit : ""}`;
  const last = points[points.length - 1];
  const idle = () => `Último: ${fmt(last[1])} em ${fmtDate(last[0])}`;
  tip.textContent = idle();
  svg.onpointermove = (e) => {
    const rect = svg.getBoundingClientRect();
    const t = x0 + ((e.clientX - rect.left) * (W / rect.width) - L) / (W - L - R) * (x1 - x0);
    let best = 0;
    for (let i = 0; i < points.length; i++) {
      const pt = new Date(points[i][0]).getTime();
      if (step ? pt <= t : Math.abs(pt - t) < Math.abs(new Date(points[best][0]).getTime() - t)) best = i;
    }
    const [bt, bv] = points[best];
    const bx = step ? X(Math.min(Math.max(t, x0), x1)) : X(new Date(bt).getTime());
    cursor.setAttribute("x1", bx); cursor.setAttribute("x2", bx); cursor.setAttribute("visibility", "visible");
    marker.setAttribute("cx", bx); marker.setAttribute("cy", Y(bv)); marker.setAttribute("visibility", "visible");
    tip.textContent = `${fmtDate(step ? new Date(Math.min(Math.max(t, x0), x1)).toISOString() : bt)}: ${fmt(bv)}`;
  };
  svg.onpointerleave = () => { cursor.setAttribute("visibility", "hidden"); marker.setAttribute("visibility", "hidden"); tip.textContent = idle(); };
}

/** Barras por dia. labels: ["2026-12-01", ...]. */
function barChart(svg, tip, labels, values, unit = "kWh") {
  svg.replaceChildren();
  const W = svg.clientWidth || 600, H = svg.clientHeight || 240;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const L = 48, R = 8, T = 12, B = 26;
  const max = Math.max(0.001, ...values) * 1.1;
  const Y = (v) => T + (1 - v / max) * (H - T - B);
  for (let i = 0; i <= 4; i++) {
    const v = (max * i) / 4;
    svg.append(svgEl("line", {x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: "grid-line"}));
    svg.append(Object.assign(svgEl("text", {x: L - 6, y: Y(v) + 4, "text-anchor": "end", class: "axis"}), {textContent: nf(v)}));
  }
  const bw = (W - L - R) / Math.max(1, labels.length);
  const day = (s) => { const [y, m, d] = s.split("-"); return `${d}/${m}`; };
  const every = Math.ceil(labels.length / 8);
  labels.forEach((lab, i) => {
    const x = L + i * bw;
    const bar = svgEl("rect", {x: x + bw * 0.15, width: Math.max(1, bw * 0.7), y: Y(values[i]), height: Math.max(0, Y(0) - Y(values[i])), rx: 3, class: "bar"});
    bar.addEventListener("pointerenter", () => { tip.textContent = `${day(lab)}: ${nf(values[i])} ${unit}`; });
    svg.append(bar);
    if (i % every === 0) svg.append(Object.assign(svgEl("text", {x: x + bw / 2, y: H - 6, "text-anchor": "middle", class: "axis"}), {textContent: day(lab)}));
  });
  svg.onpointerleave = () => { tip.textContent = ""; };
}

/** Cartão de histórico da página do aparelho: escolha da medida e do período. */
function historyCard(id, svg, tip, select, periods) {
  let hours = 24, key = "", keys = [];
  const draw = async () => {
    if (!key) { lineChart(svg, tip, []); return; }
    const data = await api("GET", `/api/devices/${id}/history?key=${encodeURIComponent(key)}&hours=${hours}`);
    lineChart(svg, tip, data.points, {step: data.step, unit: data.unit, since: Date.now() - hours * 3600000});
  };
  const ctl = {
    async init() {
      keys = (await api("GET", `/api/devices/${id}/history`)).keys;
      select.replaceChildren(...keys.map((k) => h("option", {value: k.key}, k.unit ? `${k.name} (${k.unit})` : k.name)));
      select.closest(".card").hidden = !keys.length;
      key = (keys.find((k) => !k.step) || keys[0] || {}).key || "";
      select.value = key;
      await draw();
    },
    select(k) {
      if (!keys.some((x) => x.key === k)) return;
      key = k; select.value = k; draw();
      select.closest(".card").scrollIntoView({behavior: "smooth", block: "nearest"});
    },
  };
  select.addEventListener("change", () => { key = select.value; draw(); });
  periods.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
    periods.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    hours = Number(b.dataset.hours);
    draw();
  }));
  let resize;
  window.addEventListener("resize", () => { clearTimeout(resize); resize = setTimeout(draw, 200); });
  return ctl;
}

// ------------------------------------------------------------------ Energia

async function energyPage(els) {
  let days = 30;
  const load = async () => {
    const data = await api("GET", `/api/energy?days=${days}`);
    const today = data.devices.reduce((s, d) => s + ((d.energy && d.energy.today) || 0), 0);
    const stat = (label, value, unit) => h("div", {class: "card stat"}, h("div", {class: "label"}, ic("flash"), label),
      h("div", {class: "value"}, value, h("small", {}, unit)));
    els.stats.replaceChildren(stat("Potência agora", nf(data.power, 0), "W"), stat("Hoje", nf(today), "kWh"),
      stat(`Últimos ${days} dias`, nf(data.total), "kWh"));
    const totals = data.days.map((_, i) => data.devices.reduce((s, d) => s + d.days[i], 0));
    barChart(els.chart, els.tip, data.days, totals);
    if (!data.devices.length) {
      els.table.replaceChildren(h("div", {class: "empty"}, "Nenhum aparelho com medição de energia (ex.: tomadas com medidor)."));
      return;
    }
    const tbody = h("tbody");
    for (const d of data.devices) {
      const e = d.energy || {};
      tbody.append(h("tr", {class: "clickable", onclick: () => { location.href = `/dispositivos/${d.id}`; }},
        h("td", {}, h("div", {class: "name"}, h("span", {class: `dot ${d.online ? "on" : "off"}`}), d.name)),
        h("td", {}, d.room || "—"),
        h("td", {class: "num"}, e.power !== undefined && e.power !== null ? `${nf(e.power, 0)} W` : "—"),
        h("td", {class: "num"}, e.voltage ? `${nf(e.voltage, 0)} V` : "—"),
        h("td", {class: "num"}, e.today !== undefined && e.today !== null ? `${nf(e.today)} kWh` : "—"),
        h("td", {class: "num"}, e.yesterday !== undefined && e.yesterday !== null ? `${nf(e.yesterday)} kWh` : "—"),
        h("td", {class: "num"}, `${nf(d.total)} kWh`),
        h("td", {class: "num"}, e.total !== undefined && e.total !== null ? `${nf(e.total, 1)} kWh` : "—")));
    }
    els.table.replaceChildren(h("table", {}, h("thead", {}, h("tr", {},
      ["Aparelho", "Cômodo", "Agora", "Tensão", "Hoje", "Ontem", `${days} dias`, "Total"].map((t, i) => h("th", {class: i >= 2 ? "num" : null}, t)))), tbody));
  };
  els.periods.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
    els.periods.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    days = Number(b.dataset.days);
    load();
  }));
  let timer;
  Live.on("device", (d) => { if (d.energy) { clearTimeout(timer); timer = setTimeout(load, 2000); } });
  let resize;
  window.addEventListener("resize", () => { clearTimeout(resize); resize = setTimeout(load, 200); });
  await load();
}

// ------------------------------------------------------------------ agendamentos (formulário)

function scheduleForm(form, devices) {
  const devSel = form.querySelector("[name=device_id]");
  const actSel = form.querySelector("[name=action]");
  const relaySel = form.querySelector("[name=relay]");
  const valueBox = form.querySelector(".value-box");
  const valueInput = form.querySelector("[name=value]");
  const update = () => {
    const dev = devices.find((d) => String(d.id) === devSel.value);
    const acts = [["on", "Ligar"], ["off", "Desligar"], ["toggle", "Alternar"]];
    if (dev && dev.light && dev.light.caps.includes("dimmer")) acts.push(["dimmer", "Brilho (%)"]);
    if (dev && dev.light && dev.light.caps.includes("ct")) acts.push(["ct", "Temperatura de cor (153–500)"]);
    if (dev && dev.light && dev.light.caps.includes("color")) acts.push(["color", "Cor (#RRGGBB)"]);
    if (dev && Object.keys(dev.shutters || {}).length) acts.push(["shutter", "Posição da persiana (%)"]);
    if (M.admin) acts.push(["command", "Comando Tasmota"]);
    const prev = actSel.value;
    actSel.replaceChildren(...acts.map(([v, t]) => h("option", {value: v}, t)));
    if (acts.some(([v]) => v === prev)) actSel.value = prev;
    const relays = dev ? (actSel.value === "shutter" ? Object.keys(dev.shutters).map((i) => ({index: Number(i), name: `Persiana ${i}`})) : dev.relays) : [];
    relaySel.replaceChildren(...relays.map((r) => h("option", {value: r.index}, r.name)));
    relaySel.closest("label").hidden = !["on", "off", "toggle", "shutter"].includes(actSel.value) || relays.length < 2;
    const needs = ["dimmer", "ct", "color", "shutter", "command"].includes(actSel.value);
    valueBox.hidden = !needs;
    valueInput.required = needs && actSel.value !== "command";
    form.querySelector(".command-box").hidden = actSel.value !== "command";
  };
  devSel.addEventListener("change", update);
  actSel.addEventListener("change", update);
  update();
}

window.MyHome = {api, toast, Live, overview, deviceList, devicePage, historyCard, energyPage, scheduleForm, lineChart, barChart, fmtDate, ago};
