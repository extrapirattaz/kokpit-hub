"use strict";
// The owner's page: it uses the Harness sign-in of this browser.
const FR = (navigator.language || "").toLowerCase().startsWith("fr");
const T = {
  title: ["People and devices", "Personnes et appareils"], back: ["Back to Harness", "Retour à Harness"],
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

  return el("section", { className: "card" },
    el("div", { className: "row spread" }, el("h2", { textContent: m.name }), el("div", { className: "row" },
      button(m.paused ? t("paused") : t("pause"), () => patch({ paused: !m.paused }), { ariaPressed: String(m.paused) }),
      button(t("remove"), () => confirm(t("confirmRemove")) && act(() => api("DELETE", "/members/" + m.id)), { className: "danger" }))),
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
load().catch((e) => { $("error").textContent = e.message; });
