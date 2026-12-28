"use strict";
// A member's page. Everything shown comes through textContent: model output is never HTML.
const LANG = ["fr", "cs"].find((l) => (navigator.language || "").toLowerCase().startsWith(l)) || "en";
const T = {
  pairHelp: ["Ask the owner of this server for a pairing code.", "Demande un code d’association au propriétaire de ce serveur."],
  code: ["Pairing code", "Code d’association"], deviceName: ["Name of this device", "Nom de cet appareil"],
  pairButton: ["Pair this device", "Associer cet appareil"], conversations: ["Conversations", "Conversations"],
  newChat: ["New conversation", "Nouvelle conversation"], forget: ["Unpair this device", "Dissocier cet appareil"],
  model: ["Model", "Modèle"], adviser: ["Adviser", "Conseiller"], documents: ["Documents", "Documents"],
  write: ["Write your message", "Écris ton message"], send: ["Send", "Envoyer"], stop: ["Stop", "Arrêter"],
  localOnly: ["Local model on this server. It can be wrong.", "Modèle local sur ce serveur. Il peut se tromper."],
  chat: ["Chat", "Chat"], work: ["Work", "Travail"], code_: ["Code", "Code"], advisers: ["Advisers", "Conseillers"],
  ideas: ["Ideas", "Idées"], reading: ["Reading", "Lecture"], planning: ["Planning", "Organisation"],
  writing: ["Writing critic", "Critique d’écriture"], models: ["Model guide", "Guide des modèles"],
  noModel: ["No model is allowed yet: ask the owner.", "Aucun modèle n’est encore autorisé : demande au propriétaire."],
  noFeature: ["The owner switched everything off for you.", "Le propriétaire a tout désactivé pour toi."],
  tokens: ["tokens today", "jetons aujourd’hui"], hide: ["Remove from the list", "Retirer de la liste"],
  confirmForget: ["Unpair this device?", "Dissocier cet appareil ?"],
  dictate: ["Dictate", "Dicter"], listening: ["Stop dictation", "Arrêter la dictée"],
  hearing: ["Transcribing…", "Transcription…"],
  queued: ["Waiting for the AI, place", "En attente de l’IA, place"], minutes: ["min today", "min aujourd’hui"],
  tooBig: ["Documents are too large (200,000 characters at most, 5 files).", "Documents trop gros (200 000 caractères et 5 fichiers au plus)."],
  voiceLang: ["Dictation", "Dictée"], textSize: ["Text size", "Taille du texte"], normal: ["Normal", "Normal"],
  large: ["Large", "Grand"], huge: ["Largest", "Très grand"],
  orLogin: ["Or sign in with the account the owner made for you.", "Ou connecte-toi avec le compte que le propriétaire t’a créé."],
  account: ["Account name", "Nom du compte"], password: ["Password", "Mot de passe"], loginButton: ["Sign in", "Se connecter"],
  hello: ["How can I help?", "Comment puis-je t’aider ?"],
  tools: ["Sandbox", "Bac à sable"],
  toolsNote: ["Work with tools in a sandbox: it can search the web, run commands and make files there. Everything is deleted when you start a new conversation or leave.",
    "Travail avec outils dans un bac à sable : il peut chercher sur Internet, lancer des commandes et créer des fichiers dedans. Tout est effacé à la nouvelle conversation ou quand tu pars."],
  working: ["Working in its sandbox…", "Travaille dans son bac à sable…"],
  converting: ["Converting the conversation: the model reads all of it again. A long one can take a few minutes; nothing is lost.",
    "Conversion de la conversation : le modèle la relit en entier. Si elle est longue, cela peut prendre quelques minutes ; rien n’est perdu."],
  web_search: ["Searching the Internet:", "Cherche sur Internet :"], open_page: ["Reading a page:", "Lit une page :"],
  search_conversation: ["Searching the conversation:", "Cherche dans la conversation :"],
  read_conversation: ["Reading the conversation again", "Relit la conversation"],
  files: ["Files to download before you leave:", "Fichiers à télécharger avant de partir :"],
  ready: ["already loaded, faster", "déjà chargé, plus rapide"],
};
const CS = {
  pairHelp: "Požádej správce serveru o párovací kód.", code: "Párovací kód", deviceName: "Název zařízení",
  pairButton: "Spárovat zařízení", conversations: "Konverzace", newChat: "Nová konverzace",
  forget: "Zrušit spárování", model: "Model", adviser: "Poradce", documents: "Dokumenty",
  write: "Napiš zprávu", send: "Odeslat", stop: "Zastavit",
  localOnly: "Místní model na tomto serveru. Může se mýlit.", chat: "Chat", work: "Práce", code_: "Kód",
  advisers: "Poradci", ideas: "Nápady", reading: "Čtení", planning: "Plánování", writing: "Kritika textu",
  models: "Průvodce modely", noModel: "Zatím není povolený žádný model: požádej správce.",
  noFeature: "Správce ti vše vypnul.", tokens: "tokenů dnes", hide: "Odebrat ze seznamu",
  confirmForget: "Zrušit spárování tohoto zařízení?", dictate: "Diktovat", listening: "Ukončit diktování",
  hearing: "Přepisuji…", queued: "Čekám na AI, pořadí", minutes: "min dnes",
  tooBig: "Dokumenty jsou příliš velké (nejvýše 200 000 znaků a 5 souborů).",
  voiceLang: "Diktování", textSize: "Velikost textu", normal: "Normální", large: "Velký", huge: "Největší",
  orLogin: "Nebo se přihlas účtem, který ti správce vytvořil.", account: "Název účtu", password: "Heslo",
  loginButton: "Přihlásit se", hello: "Jak ti mohu pomoci?", tools: "Pískoviště",
  toolsNote: "Práce s nástroji v pískovišti: může hledat na internetu, spouštět příkazy a vytvářet soubory. Vše se smaže s novou konverzací nebo po odchodu.",
  working: "Pracuje ve svém pískovišti…",
  converting: "Převádím konverzaci: model ji celou znovu čte. U dlouhé to může trvat několik minut; nic se neztratí.",
  web_search: "Hledám na internetu:", open_page: "Čtu stránku:", search_conversation: "Hledám v konverzaci:",
  read_conversation: "Znovu čtu konverzaci", files: "Soubory ke stažení, než odejdeš:",
  ready: "již načteno, rychlejší",
};
const t = (k) => (LANG === "cs" && CS[k]) || (T[k] || [k, k])[LANG === "fr" ? 1 : 0];
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const n = Object.assign(document.createElement(tag), props);
  n.append(...kids);
  return n;
};
const state = { me: null, mode: "", chat: null, abort: null, box: "", follow: null };   // box: the open sandbox (tools); follow: the answer it may still add to
const TOOLS_POLL_MS = 2000;
// leaving the sandbox (new conversation, other tab, page closed): it is deleted with all it holds
function closeBox() {
  if (state.box) fetch("/kokpit/api/tools/" + state.box, { method: "DELETE", headers: { "X-Kokpit": "1" }, keepalive: true }).catch(() => {});
  state.box = "";
}
const svg = (d) => `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const ICON = {
  menu: svg('<path d="M4 7h16M4 12h16M4 17h10"/>'), plus: svg('<path d="M12 5v14M5 12h14"/>'),
  mic: svg('<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>'),
  stop: svg('<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/>'),
  wait: svg('<path d="M6 12h.01M12 12h.01M18 12h.01"/>'), send: svg('<path d="M12 19V5M5 12l7-7 7 7"/>'),
  clip: svg('<path d="M21 11.5l-8.6 8.6a5 5 0 0 1-7.1-7.1l8.6-8.6a3.3 3.3 0 0 1 4.7 4.7l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l7.9-7.9"/>'),
};

async function api(method, path, body) {
  const r = await fetch("/kokpit/api/" + path, {
    method, headers: { "X-Kokpit": "1", "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401 && path !== "pair" && path !== "login") showPair();
    throw Object.assign(new Error(data.message || r.statusText), { status: r.status });
  }
  return data;
}

function fail(e) { $("error").textContent = e.message || String(e); }

function showPair() {
  $("app").hidden = true;
  $("pair").hidden = false;
}

function rich(node, text) {
  node.textContent = "";
  text.split(/^```[^\n]*$/m).forEach((part, i) => {
    if (i % 2) node.append(el("pre", { textContent: part.replace(/^\n|\n$/g, "") }));
    else part.split(TABLE).forEach((p, j) => { if (p) node.append(...(j % 2 ? [table(p)] : inline(p))); });
  });
}

// a table: a row of titles, a row of dashes, then the rows, all between bars
const TABLE = /((?:^|(?<=\n))\|[^\n]+\|[ \t]*\n\|[-:| \t]+\|[ \t]*(?:\n\|[^\n]+\|[ \t]*)*)/;
function table(text) {
  const [head, , ...rows] = text.split("\n").map((l) => l.trim().slice(1, -1).split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|")));
  const row = (cells, tag) => el("tr", {}, ...cells.map((c) => el(tag, {}, ...inline(c))));
  return el("div", { className: "table", tabIndex: 0 }, el("table", {}, el("thead", {}, row(head, "th")), el("tbody", {}, ...rows.map((r) => row(r, "td")))));
}

// headings, bold, inline code, links and bullets, built as nodes (never HTML); the rest stays as written
function inline(text) {
  const out = [];
  let from = 0;
  const marks = /^#{1,6} +(.+)$|\*\*(\S(?:[^\n]*?\S)?)\*\*|`([^`\n]+)`|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>")\]]*[^\s<>")\].,;:!?*])|^( *)[-*] (?=\S)/gm;
  for (const m of text.matchAll(marks)) {
    out.push(text.slice(from, m.index));
    from = m.index + m[0].length;
    if (m[1] || m[2]) out.push(el("strong", {}, ...(m[1] ? inline(m[1].replace(/\*\*/g, "")) : inline(m[2]))));
    else if (m[3]) out.push(el("code", { textContent: m[3] }));
    else if (m[5] || m[6]) out.push(el("a", { href: m[5] || m[6], textContent: m[4] || m[6], target: "_blank", rel: "noopener noreferrer" }));
    else out.push(`${m[7]}• `);
  }
  out.push(text.slice(from));
  return out.filter(Boolean);
}

function bubble(role, content) {
  const node = el("div", { className: "msg " + role });
  // attached documents are sent to the model; the bubble only names them
  const parts = content.split(/\n\n\[Attached document: ([^\]]*)\]\n<<<\n[\s\S]*?\n>>>/);
  if (role === "user" && parts.length > 1) {
    node.textContent = parts[0];
    parts.forEach((p, i) => { if (i % 2) node.append(el("div", { className: "muted", textContent: p })); });
  } else rich(node, content);
  $("messages").append(node);
  node.scrollIntoView({ block: "end" });
  return node;
}

function showUsage() {
  const m = state.me;
  const tokens = m.daily_tokens
    ? `${m.used_today} / ${m.daily_tokens} ${t("tokens")}` : `${m.used_today} ${t("tokens")}`;
  const time = m.daily_minutes ? ` · ${m.minutes_today} / ${m.daily_minutes} ${t("minutes")}` : "";
  $("usage").textContent = tokens + time;
}

// open time counts toward the owner's daily minutes: one call a minute while the page is in front
setInterval(async () => {
  if (document.visibilityState !== "visible" || !state.me) return;
  try { Object.assign(state.me, await api("GET", "ping")); showUsage(); } catch (e) { fail(e); }
}, 60000);

async function refreshMe() {
  state.me = await api("GET", "me");
  const me = state.me;
  $("who").textContent = me.name;
  showUsage();
  $("tabs").replaceChildren(...me.features.map((f) => el("button", {
    type: "button", textContent: t(f === "code" ? "code_" : f), onclick: () => setMode(f).catch(fail),
    ariaPressed: String(f === state.mode),
  })));
  [...$("tabs").children].forEach((b, i) => { b.dataset.mode = me.features[i]; });
  const chosen = $("model").value || localStorage.getItem("kokpit-model");
  $("model").replaceChildren(...me.models.map((m) => el("option", { value: m.id, textContent: (m.name || m.id) + (m.loaded ? " · " + t("ready") : "") })));
  if (me.models.some((m) => m.id === chosen)) $("model").value = chosen;
  $("adviser").replaceChildren(...me.advisers.map((a) => el("option", { value: a.id, textContent: T[a.id] ? t(a.id) : a.name })));     // an adviser an administrator wrote keeps its name
}

async function setMode(mode) {
  if (mode !== state.mode) closeBox();
  state.mode = mode;
  state.chat = null;
  $("model").hidden = mode === "tools";               // the sandbox works with the server's Work model
  $("attach").hidden = mode === "tools";
  $("toolsNote").hidden = mode !== "tools";
  [...$("tabs").children].forEach((b) => {
    b.ariaPressed = String(b.dataset.mode === mode);
    if (b.dataset.mode === mode) b.scrollIntoView({ block: "nearest", inline: "nearest" });
  });
  $("adviser").hidden = mode !== "advisers";
  $("messages").replaceChildren();
  $("error").textContent = state.me.models.length || mode === "tools" ? "" : t("noModel");
  await refreshList();
}

async function refreshList() {
  const chats = state.mode === "tools" ? [] : (await api("GET", "chats")).filter((c) => c.mode === state.mode);
  $("list").replaceChildren(...chats.map((c) => el("div", { className: "item" },
    el("button", { type: "button", textContent: c.title, ariaCurrent: String(c.id === state.chat?.id),
      onclick: () => openChat(c.id).catch(fail) }),
    el("button", { type: "button", textContent: "×", title: t("hide"), ariaLabel: t("hide"), onclick: async () => {
      try {
        await api("DELETE", "chats/" + c.id);
        if (state.chat?.id === c.id) { state.chat = null; $("messages").replaceChildren(); }
        await refreshList();
      } catch (e) { fail(e); }
    } }))));
}

async function openChat(id) {
  const chat = await api("GET", "chats/" + id);
  state.chat = chat;
  if (chat.adviser) $("adviser").value = chat.adviser;
  $("messages").replaceChildren();
  chat.messages.forEach((m) => bubble(m.role, m.content));
  drawer(false);
  await refreshList();
}

function drawer(open) {
  $("side").classList.toggle("open", open);
  $("menu").ariaExpanded = String(open);
}

async function documents() {
  const files = [...$("files").files];
  if (files.length > 5 || files.reduce((n, f) => n + f.size, 0) > 800000) throw new Error(t("tooBig"));
  return Promise.all(files.map(async (f) => ({ name: f.name, text: await f.text() })));
}

// Work with tools: one message at a time in the member's sandbox; the answer is read when its turn ends
async function sendTools(text) {
  const mine = bubble("user", text), node = bubble("assistant", t("working"));
  let r;
  try { r = await api("POST", "tools", { text, sid: state.box }); } catch (e) {   // refused: the words are still in their field
    mine.remove(); node.remove();
    if (e.status === 404) state.box = "";      // closed since, on another device: the next message opens another
    throw e;
  }
  if ($("text").value.trim() === text) { $("text").value = ""; $("text").style.height = ""; }   // else: the next message, being typed
  if (state.abort?.signal.aborted) { state.box = r.sid; closeBox(); return; }
  state.box = r.sid;
  state.follow = null;
  for (;;) {
    await new Promise((ok) => setTimeout(ok, TOOLS_POLL_MS));
    if (state.abort?.signal.aborted || state.box !== r.sid) { if (state.box === r.sid) closeBox(); node.textContent = ""; return; }
    const got = await api("GET", "tools/" + r.sid);
    if (!got.given) continue;
    showTools(node, r.sid, got);
    node.scrollIntoView({ block: "end" });
    if (got.state === "running") followTools(node, r.sid, got.answer);
    return;
  }
}

function showTools(node, sid, got) {
  rich(node, got.answer || got.error || "");
  if (got.files && got.files.length) node.append(el("div", { className: "muted", textContent: t("files") }),
    ...got.files.map((f) => el("div", {}, el("a", { textContent: f.path, download: "",
      href: `/kokpit/api/tools/${sid}/files/${f.path.split("/").map(encodeURIComponent).join("/")}` }))));
}

// the answer is given and a command still runs in the background: what is said when it ends, until the next message
async function followTools(node, sid, said) {
  state.follow = node;
  for (;;) {
    await new Promise((ok) => setTimeout(ok, TOOLS_POLL_MS));
    if (state.follow !== node || state.box !== sid) return;
    if (state.abort) continue;                 // a message leaves: it may still be refused
    const got = await api("GET", "tools/" + sid).catch(() => null);
    if (!got || state.follow !== node || state.box !== sid) return;
    if (state.abort) continue;
    if (got.given && got.answer !== said) {    // under what was said first
      said = got.answer;
      node = state.follow = bubble("assistant", "");
    }
    if (got.given) showTools(node, sid, got);
    if (got.state !== "running") return;
  }
}

// reads the lines of an answer as they come; a line that is not JSON (a proxy's keep-alive) is skipped
async function readLines(r, onLine) {
  let buffer = "";
  const take = (line) => { let data; try { data = JSON.parse(line); } catch { return; } onLine(data); };
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop();
    lines.filter(Boolean).forEach(take);
  }
  if (buffer.trim()) take(buffer);
}

// what the wait is about, in the bubble until the first word
function progress(node, data) {
  if (data.error) $("error").textContent = data.message;
  if (data.queued) node.textContent = `${t("queued")} ${data.queued}…`;
  if (data.converting) node.textContent = t("converting") + (data.converting[1] > 1 ? ` (${Math.min(data.converting[0] + 1, data.converting[1])}/${data.converting[1]})` : "");
  if (data.tool) {
    let about = "";
    try { about = Object.values(JSON.parse(data.about))[0]; } catch { /* cut short: the name is enough */ }
    node.textContent = `${t(data.tool)} ${typeof about === "string" ? about : ""}…`;
  }
}

// another model picked in a conversation: it reads a long one again now, and the page says so
async function prepare() {
  if (!state.chat || state.mode === "tools" || state.abort || !$("model").value) return;
  localStorage.setItem("kokpit-model", $("model").value);
  $("error").textContent = "";
  state.abort = new AbortController();
  $("sendButton").disabled = $("model").disabled = true;
  $("stop").hidden = false;
  const node = bubble("assistant", "");
  node.hidden = true;                          // a short conversation is ready at once: nothing to show
  try {
    const r = await fetch(`/kokpit/api/chats/${state.chat.id}/prepare`, {
      method: "POST", signal: state.abort.signal, headers: { "X-Kokpit": "1", "Content-Type": "application/json" },
      body: JSON.stringify({ model: $("model").value }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).message || r.statusText);
    await readLines(r, (data) => {
      progress(node, data);
      if (!data.done && !data.error && node.hidden) { node.hidden = false; node.scrollIntoView({ block: "end" }); }
    });
  } catch (e) { if (e.name !== "AbortError") fail(e); } finally {
    node.remove();
    state.abort = null;
    $("sendButton").disabled = $("model").disabled = false;
    $("stop").hidden = true;
  }
}

async function send(event) {
  event.preventDefault();
  if (state.abort) return;
  const text = $("text").value.trim();
  if (state.mode === "tools") {
    if (!text) return;
    $("error").textContent = "";
    state.abort = new AbortController();
    $("sendButton").disabled = true;
    $("stop").hidden = false;
    try { await sendTools(text); } catch (e) { fail(e); } finally {
      state.abort = null;
      $("sendButton").disabled = false;
      $("stop").hidden = true;
    }
    return;
  }
  const model = $("model").value;
  if (!text || !model) { if (!model) $("error").textContent = t("noModel"); return; }
  $("error").textContent = "";
  state.abort = new AbortController();
  $("sendButton").disabled = true;
  $("stop").hidden = false;
  try {
    const docs = await documents();
    const adviser = state.mode === "advisers" ? $("adviser").value : "";
    if (!state.chat || state.chat.adviser !== adviser) {
      state.chat = await api("POST", "chats", { mode: state.mode, adviser });
      $("messages").replaceChildren();
    }
    localStorage.setItem("kokpit-model", model);
    const r = await fetch(`/kokpit/api/chats/${state.chat.id}/messages`, {
      method: "POST", signal: state.abort.signal, headers: { "X-Kokpit": "1", "Content-Type": "application/json" },
      body: JSON.stringify({ text, model, documents: docs }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).message || r.statusText);
    bubble("user", text + docs.map((d) => `\n\n[Attached document: ${d.name.replace(/\]/g, ")")}]\n<<<\n\n>>>`).join(""));
    $("text").value = ""; $("text").style.height = "";
    $("files").value = ""; $("attach").dataset.n = "";
    const node = bubble("assistant", "");
    let answer = "";
    await readLines(r, (data) => {
      progress(node, data);
      if (data.delta) { answer += data.delta; rich(node, answer); node.scrollIntoView({ block: "end" }); }
    });
  } catch (e) {
    if (e.name !== "AbortError") fail(e);
  } finally {
    state.abort = null;
    $("sendButton").disabled = false;
    $("stop").hidden = true;
    try { state.me = await api("GET", "me"); showUsage(); await refreshList(); } catch (e) { fail(e); }
  }
}

async function start() {
  try { await refreshMe(); } catch (e) {
    if ($("pair").hidden) { showPair(); }
    if (e.status !== 401) $("pairError").textContent = e.message;    // a new device needs no error
    return;
  }
  $("pair").hidden = true;
  $("app").hidden = false;
  if (state.me.features.length) await setMode(state.me.features[0]);
  else $("error").textContent = t("noFeature");
}

document.documentElement.lang = LANG;
// choices kept on this device: dictation language and text size
function remembered(id, key, initial, apply) {
  const box = $(id);
  box.value = localStorage.getItem(key) || initial;
  box.onchange = () => { localStorage.setItem(key, box.value); apply(box.value); };
  apply(box.value);
}
remembered("voiceLang", "kokpit-voice-lang", LANG, () => {});
remembered("textSize", "kokpit-text-size", "16px", (px) => {
  document.documentElement.style.fontSize = document.body.style.fontSize = px;
});
document.querySelectorAll("[data-t]").forEach((n) => { n.textContent = t(n.dataset.t); });
// icon buttons: their name is a label, their face a fixed icon of this file (never text from the server)
document.querySelectorAll("[data-t-label]").forEach((n) => { n.ariaLabel = n.title = t(n.dataset.tLabel); });
for (const [id, icon] of [["menu", "menu"], ["newChatTop", "plus"], ["mic", "mic"], ["stop", "stop"], ["sendButton", "send"]]) $(id).innerHTML = ICON[icon];
$("attach").insertAdjacentHTML("afterbegin", ICON.clip);
$("files").onchange = () => { $("attach").dataset.n = $("files").files.length || ""; };
$("newChatTop").onclick = () => $("newChat").click();
$("messages").dataset.empty = t("hello");
const grow = () => { const x = $("text"); x.style.height = "auto"; x.style.height = Math.min(x.scrollHeight, innerHeight * 0.4) + "px"; };
$("text").addEventListener("input", grow);
document.querySelectorAll("[data-t-placeholder]").forEach((n) => { n.placeholder = t(n.dataset.tPlaceholder); n.ariaLabel = n.placeholder; });
$("pairForm").onsubmit = async (e) => {
  e.preventDefault();
  $("pairError").textContent = "";
  try {
    await api("POST", "pair", { code: $("code").value, name: $("deviceName").value });
    location.reload();                 // lets the Android app save the new cookie at once
  } catch (err) { $("pairError").textContent = err.message; }
};
$("loginForm").onsubmit = async (e) => {
  e.preventDefault();
  $("loginError").textContent = "";
  try {
    await api("POST", "login", { name: $("loginName").value, password: $("loginPassword").value, device: $("deviceName").value });
    location.reload();
  } catch (err) { $("loginError").textContent = err.message; }
};
$("composer").onsubmit = send;
$("model").onchange = () => prepare();
$("text").onkeydown = (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) $("composer").requestSubmit(); };
$("stop").onclick = () => state.abort?.abort();
// Dictation: recorded here, transcribed by the server's local Whisper, added to the message (two minutes at most).
const MIC_LIMIT_MS = 115000;           // the server takes 130 s at most
let recorder = null;
function micLabel(key) {
  const mic = $("mic");
  mic.innerHTML = ICON[key === "listening" ? "stop" : key === "hearing" ? "wait" : "mic"];
  mic.ariaLabel = mic.title = t(key);
  mic.setAttribute("aria-pressed", String(key === "listening"));
}
async function dictate() {
  if (recorder) { recorder.stop(); return; }
  $("error").textContent = "";
  let stream;
  $("mic").disabled = true;                    // a second tap during the permission prompt starts nothing
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (e) { fail(e); return; }
  finally { $("mic").disabled = false; }
  const parts = [];
  recorder = new MediaRecorder(stream);
  const limit = setTimeout(() => recorder && recorder.stop(), MIC_LIMIT_MS);
  recorder.ondataavailable = (e) => { if (e.data.size) parts.push(e.data); };
  recorder.onstop = async () => {
    clearTimeout(limit);
    stream.getTracks().forEach((tr) => tr.stop());
    const type = recorder.mimeType || "audio/webm";
    recorder = null;
    micLabel("hearing");
    $("mic").disabled = true;
    try {
      const r = await fetch("/kokpit/api/transcribe?lang=" + $("voiceLang").value, { method: "POST", headers: { "X-Kokpit": "1", "Content-Type": type },
                                                         body: new Blob(parts, { type }) });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.message || r.statusText);
      const box = $("text");
      box.value = (box.value ? box.value.replace(/\s*$/, " ") : "") + data.text.trim();
      box.focus();
    } catch (e) { fail(e); }
    $("mic").disabled = false;
    micLabel("dictate");
  };
  recorder.start();
  micLabel("listening");
}
if (navigator.mediaDevices && window.MediaRecorder) { $("mic").hidden = false; $("mic").onclick = dictate; }
addEventListener("pagehide", (e) => { if (!e.persisted) closeBox(); });
$("newChat").onclick = () => { closeBox(); state.chat = null; $("messages").replaceChildren(); drawer(false); $("text").focus(); };
$("menu").onclick = () => drawer(!$("side").classList.contains("open"));
$("forget").onclick = async () => {
  if (!confirm(t("confirmForget"))) return;
  try { await api("POST", "forget", {}); location.reload(); } catch (e) { fail(e); }
};
start().catch(fail);
