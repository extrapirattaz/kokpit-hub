"use strict";
// The owner's page: it uses the Harness sign-in of this browser.
const FR = (navigator.language || "").toLowerCase().startsWith("fr");
const T = {
  title: ["Kokpit Hub", "Kokpit Hub"], back: ["Control room", "Salle de contrôle"],
  signIn: ["Sign in first, then come back to this page:", "Connecte-toi d’abord, puis reviens sur cette page :"],
  name: ["Name", "Nom"], addPerson: ["Add a person", "Ajouter une personne"],
  memberPage: ["Their page:", "Leur page :"], pauseAll: ["Pause everyone", "Mettre tout le monde en pause"],
  pausedAll: ["Everyone is paused", "Tout le monde est en pause"], pause: ["Pause", "Mettre en pause"],
  paused: ["Paused", "En pause"], remove: ["Remove", "Retirer"],
  confirmRemove: ["Remove this person? Their devices are unpaired; their conversations are kept.", "Retirer cette personne ? Ses appareils sont dissociés ; ses conversations sont gardées."],
  features: ["Allowed features", "Fonctions autorisées"], models: ["Allowed models", "Modèles autorisés"],
  all: ["All local models (servers you added: tick them one by one)", "Tous les modèles locaux (serveurs ajoutés : à cocher un par un)"],
  noModels: ["No local model found. Turn on Settings -> Features -> Local models, then install one (Ollama).", "Aucun modèle local trouvé. Active Settings -> Features -> Local models, puis installe un modèle (Ollama)."],
  limit: ["Tokens a day (0: no limit)", "Jetons par jour (0 : sans limite)"], used: ["used today", "utilisés aujourd’hui"],
  save: ["Save", "Enregistrer"], devices: ["Devices", "Appareils"], none: ["No paired device", "Aucun appareil associé"],
  seen: ["last seen", "vu le"], revoke: ["Revoke", "Révoquer"], newCode: ["New pairing code", "Nouveau code d’association"],
  codeHelp: ["Type it on their device. It works once, for 15 minutes.", "À saisir sur son appareil. Il sert une fois, pendant 15 minutes."],
  chat: ["Chat", "Chat"], work: ["Work", "Travail"], code: ["Code", "Code"], advisers: ["Advisers", "Conseillers"],
  machines: ["Machines", "Machines"], refresh: ["Refresh", "Actualiser"],
  machinesHelp: ["This server, the computers paired with Harness Link, and the model servers added in Local models. Name them: maxxing kokpit machine KEY --label NAME --role ROLE.",
    "Ce serveur, les ordinateurs associés par Harness Link et les serveurs de modèles ajoutés dans Local models. Pour les nommer : maxxing kokpit machine CLÉ --label NOM --role RÔLE."],
  sync: ["Synchronisations", "Synchronisations"], noSync: ["No synchronisation watched", "Aucune synchronisation suivie"],
  online: ["online", "en ligne"], offline: ["offline", "hors ligne"], noServer: ["No model server", "Aucun serveur de modèles"],
  modelsCount: ["models", "modèles"], gpuBusy: ["busy", "occupé"], ram: ["GB of memory", "Go de mémoire"],
  localOff: ["Local models are off (Settings -> Features): only paired devices are listed.", "Les modèles locaux sont désactivés (Settings -> Features) : seuls les appareils associés sont listés."],
  server: ["AI server", "Serveur IA"], storage: ["Storage", "Stockage"], center: ["Control center", "Centre de contrôle"],
  phone: ["Phone", "Téléphone"], other: ["Machine", "Machine"], active: ["running", "en marche"],
  nickname: ["Nickname", "Surnom"], priority: ["Priority when several people ask at once", "Priorité quand plusieurs personnes demandent en même temps"],
  first: ["first", "passe en premier"], last: ["last", "passe en dernier"],
  hours: ["Allowed hours (both empty: any time)", "Heures autorisées (les deux vides : à toute heure)"],
  from: ["from", "de"], to: ["to", "à"], anyTime: ["Any time", "À toute heure"],
  minutes: ["Minutes a day (0: no limit)", "Minutes par jour (0 : sans limite)"], minutesUsed: ["min used today", "min utilisées aujourd’hui"],
  writing_: ["the AI is answering", "l’IA lui répond"], waiting: ["waiting, place", "en attente, place"],
};
const t = (k) => (T[k] || [k, k])[FR ? 1 : 0];
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const n = Object.assign(document.createElement(tag), props);
  n.append(...kids);
  return n;
};
const codes = {};       // member id -> the code just created (kept while the page is open)

async function api(method, path, body) {
  const r = await fetch("/api/kokpit" + path, {
    method, headers: { "X-Maxxing": "1", "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401) { $("signIn").hidden = false; $("content").hidden = true; }
    throw new Error(data.message || r.statusText);
  }
  return data;
}

async function act(fn) {
  $("error").textContent = "";
  try { await fn(); await load(); } catch (e) { $("error").textContent = e.message; }
}

const button = (textContent, onclick, props = {}) => el("button", { type: "button", textContent, onclick, ...props });

function card(m, data) {
  const patch = (body) => act(() => api("PATCH", "/members/" + m.id, body));
  const all = m.models === null;
  const names = [...new Set([...data.models, ...(m.models || [])])];
  const modelBox = (name) => {
    const added = data.added.includes(name);          // from a server typed in: never part of "all"
    const box = el("input", { type: "checkbox", checked: all ? !added : m.models.includes(name), disabled: all });
    box.onchange = () => patch({ models: box.checked ? [...m.models, name] : m.models.filter((x) => x !== name) });
    return el("label", {}, box, name);
  };
  const every = el("input", { type: "checkbox", checked: all });
  every.onchange = () => patch({ models: every.checked ? null : [] });
  const limit = el("input", { type: "number", min: 0, step: 1000, value: m.daily_tokens, ariaLabel: t("limit") });
  const nick = el("input", { value: m.name, maxLength: 40, ariaLabel: t("nickname") });
  const rank = el("select", { ariaLabel: t("priority") }, ...[1, 2, 3, 4, 5].map((n) =>
    el("option", { value: n, selected: n === m.priority, textContent: n === 1 ? `1 (${t("first")})` : n === 5 ? `5 (${t("last")})` : String(n) })));
  rank.onchange = () => patch({ priority: Number(rank.value) });
  const [start, end] = m.hours ? m.hours.split("-") : ["", ""];
  const from = el("input", { type: "time", value: start, ariaLabel: t("from") });
  const to = el("input", { type: "time", value: end, ariaLabel: t("to") });
  const minutes = el("input", { type: "number", min: 0, max: 1440, step: 15, value: m.daily_minutes, ariaLabel: t("minutes") });
  const [doing, place] = (m.activity || "").split(" ");
  const busy = doing === "writing" ? t("writing_") : doing === "waiting" ? `${t("waiting")} ${place}` : "";

  return el("section", { className: "card" },
    el("div", { className: "row spread" }, el("div", { className: "row" }, el("h2", { textContent: m.name }),
      busy ? el("span", { className: "badge", textContent: busy }) : ""), el("div", { className: "row" },
      button(m.paused ? t("paused") : t("pause"), () => patch({ paused: !m.paused }), { ariaPressed: String(m.paused) }),
      button(t("remove"), () => confirm(t("confirmRemove")) && act(() => api("DELETE", "/members/" + m.id)), { className: "danger" }))),
    el("div", { className: "section" }, el("h3", { textContent: t("nickname") }), el("div", { className: "row" },
      nick, button(t("save"), () => patch({ name: nick.value })))),
    el("div", { className: "section" }, el("h3", { textContent: t("priority") }), el("div", { className: "row" }, rank)),
    el("div", { className: "section" }, el("h3", { textContent: t("hours") }), el("div", { className: "row" },
      t("from"), from, t("to"), to,
      button(t("save"), () => patch({ hours: from.value && to.value ? `${from.value}-${to.value}` : "" })),
      button(t("anyTime"), () => patch({ hours: "" })))),
    el("div", { className: "section" }, el("h3", { textContent: t("minutes") }), el("div", { className: "row" },
      minutes, button(t("save"), () => patch({ daily_minutes: Number(minutes.value) })),
      el("span", { className: "muted", textContent: `${m.minutes_today} ${t("minutesUsed")}` }))),
    el("div", { className: "section" }, el("h3", { textContent: t("features") }), el("div", { className: "row" },
      ...data.features.map((f) => button(t(f), () => patch({
        features: m.features.includes(f) ? m.features.filter((x) => x !== f) : [...m.features, f] }),
        { ariaPressed: String(m.features.includes(f)) })))),
    el("div", { className: "section" }, el("h3", { textContent: t("models") }), el("div", { className: "models" },
      el("label", {}, every, t("all")), ...names.map(modelBox)),
      data.models.length ? "" : el("p", { className: "muted", textContent: t("noModels") })),
    el("div", { className: "section" }, el("h3", { textContent: t("limit") }), el("div", { className: "row" },
      limit, button(t("save"), () => patch({ daily_tokens: Number(limit.value) })),
      el("span", { className: "muted", textContent: `${m.used_today} ${t("used")}` }))),
    el("div", { className: "section" }, el("h3", { textContent: t("devices") }),
      el("ul", {}, ...(m.devices.length ? m.devices.map((d) => el("li", { className: "row spread" },
        el("span", { textContent: `${d.name} - ${t("seen")} ${new Date(d.seen * 1000).toLocaleString()}` }),
        button(t("revoke"), () => act(() => api("DELETE", "/devices/" + d.id)), { className: "danger" })))
        : [el("li", { className: "muted", textContent: t("none") })])),
      el("div", { className: "row" }, button(t("newCode"), () => act(async () => {
        codes[m.id] = (await api("POST", `/members/${m.id}/code`)).code;
      })), codes[m.id] ? el("span", { className: "code", textContent: codes[m.id] }) : "",
      codes[m.id] ? el("span", { className: "muted", textContent: t("codeHelp") }) : "")));
}

function machineCard(m) {
  const gb = (mb) => (mb / 1024).toFixed(1);
  const facts = [t(m.role), m.os, m.ram_gb ? `${m.ram_gb} ${t("ram")}` : ""].filter(Boolean).join(" · ");
  return el("article", { className: "machine" },
    el("div", { className: "row spread" }, el("h3", { textContent: m.label }),
      el("span", { className: m.online ? "dot on" : "dot", textContent: t(m.online ? "online" : "offline") })),
    el("p", { className: "muted", textContent: facts }),
    el("ul", {}, ...(m.gpus || []).map((g) => el("li", { className: "muted",
      textContent: `${g.name} · ${gb(g.used_mb)}/${gb(g.total_mb)} GB · ${g.busy}% ${t("gpuBusy")}` })),
      ...(m.servers.length ? m.servers.map((s) => el("li", { className: s.ok ? "" : "muted",
        textContent: `${s.source} · ${s.ok ? `${s.count} ${t("modelsCount")}` : t("offline")}` }))
        : [el("li", { className: "muted", textContent: t("noServer") })])));
}

async function loadMachines() {
  const data = await api("GET", "/machines");
  $("machines").replaceChildren(...data.machines.map(machineCard),
    ...(data.local_models ? [] : [el("p", { className: "muted", textContent: t("localOff") })]));
  $("sync").replaceChildren(...(data.sync.length ? data.sync.map((s) => el("li", { className: "row spread" },
    el("span", { textContent: s.unit }),
    el("span", { className: s.state === "active" ? "dot on" : "dot", textContent: s.state === "active" ? t("active") : s.state })))
    : [el("li", { className: "muted", textContent: t("noSync") })]));
}

async function load() {
  const data = await api("GET", "");
  $("content").hidden = false;
  $("pauseAll").hidden = false;
  $("pauseAll").textContent = data.paused_all ? t("pausedAll") : t("pauseAll");
  $("pauseAll").ariaPressed = String(data.paused_all);
  $("pauseAll").onclick = () => act(() => api("PUT", "/pause", { paused: !data.paused_all }));
  $("members").replaceChildren(...data.members.map((m) => card(m, data)));
}

document.documentElement.lang = FR ? "fr" : "en";
document.querySelectorAll("[data-t]").forEach((n) => { n.textContent = t(n.dataset.t); });
document.querySelectorAll("[data-t-placeholder]").forEach((n) => { n.placeholder = t(n.dataset.tPlaceholder); n.ariaLabel = n.placeholder; });
$("memberLink").textContent = location.origin + "/kokpit/";
$("add").onsubmit = (e) => {
  e.preventDefault();
  act(async () => { await api("POST", "/members", { name: $("name").value }); $("name").value = ""; });
};
const showMachines = () => loadMachines().catch((e) => { $("error").textContent = e.message; });
$("refresh").onclick = showMachines;
load().then(showMachines).catch((e) => { $("error").textContent = e.message; });
// who is being answered or waiting: refreshed every 20 s, unless the owner is typing in a card
setInterval(() => {
  const typing = $("members").contains(document.activeElement) && document.activeElement.matches("input, select");
  if (document.visibilityState === "visible" && !typing) load().catch((e) => { $("error").textContent = e.message; });
}, 20000);
