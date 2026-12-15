"use strict";
// Mixte: the plan graph of the dashboard (kokpit_graph.py). Loaded after admin.js, whose T, t, $, el, api and button
// it uses. Everything shown goes through textContent or SVG attributes: a step's text is never HTML.
Object.assign(T, {
  mixte: ["Mixte: plans across several models", "Mixte : plans sur plusieurs modèles"],
  mixteHelp: ["Each step has its model. A step waits for the ones it comes after. Ultra runs the read-only steps of a same wave at the same time. The last step is always a review by another model.",
    "Chaque étape a son modèle. Une étape attend celles qu’elle suit. Ultra lance en même temps les étapes en lecture seule d’une même vague. La dernière étape est toujours une relecture par un autre modèle."],
  planName: ["Plan name", "Nom du plan"], topic: ["Project/topic of the session", "Projet/sujet de la session"],
  ultra: ["Ultra (parallel reading)", "Ultra (lecture en parallèle)"], addStep: ["Add a step", "Ajouter une étape"],
  savePlan: ["Save the preset", "Enregistrer le preset"], runPlan: ["Run the plan", "Lancer le plan"],
  newPlan: ["New plan", "Nouveau plan"], deletePlan: ["Delete the preset", "Supprimer le preset"],
  presets: ["Presets", "Presets"], stepTitle: ["Step", "Étape"], model: ["Model", "Modèle"],
  brief: ["What it does, what it hands over", "Ce qu’elle fait, ce qu’elle remet"], after: ["After", "Après"],
  session: ["Session", "Session"], local: ["Local answer", "Réponse locale"], readonly: ["Read-only", "Lecture seule"],
  review: ["Review", "Relecture"], removeStep: ["Remove", "Retirer"], wave: ["Wave", "Vague"],
  confirmRun: ["Start a session that runs this plan now?", "Démarrer maintenant une session qui exécute ce plan ?"],
  confirmReplace: ["A preset already has this name. Replace it?", "Un preset porte déjà ce nom. Le remplacer ?"],
  confirmDelete: ["Delete this preset?", "Supprimer ce preset ?"], saved: ["Saved", "Enregistré"],
  started: ["Session started:", "Session démarrée :"], open: ["open it", "l’ouvrir"], valid: ["Plan valid", "Plan valide"],
});

const CLAUDE = ["opus", "sonnet", "haiku"];
const SVG = "http://www.w3.org/2000/svg";
const BOX_W = 168, BOX_H = 46, GAP_X = 56, GAP_Y = 18;
let plan = null, presetId = "", checkTimer = 0;

function starter() {
  const fr = FR;
  return { name: fr ? "Nouveau plan" : "New plan", ultra: false, nodes: [
    { id: "s1", title: fr ? "Analyse" : "Analysis", model: "sonnet", kind: "session", brief: "", readonly: true, review: false, after: [] },
    { id: "s2", title: fr ? "Réalisation" : "Build", model: "sonnet", kind: "session", brief: "", readonly: false, review: false, after: ["s1"] },
    { id: "s3", title: fr ? "Relecture" : "Review", model: "opus", kind: "session", brief: "", readonly: true, review: true, after: ["s2"] },
  ] };
}

function freeId() {
  for (let i = 1; ; i++) if (!plan.nodes.some((n) => n.id === "s" + i)) return "s" + i;
}

function changed() {
  clearTimeout(checkTimer);
  checkTimer = setTimeout(check, 300);
}

function field(n, key, props, list = "") {
  const input = el("input", { value: n[key], ...props });
  if (list) input.setAttribute("list", list);          // `list` is read-only as a property
  input.oninput = () => { n[key] = input.value; changed(); };
  return input;
}

function flag(n, key) {
  const box = el("input", { type: "checkbox", checked: n[key] });
  box.onchange = () => { n[key] = box.checked; changed(); };
  return el("label", { className: "row" }, box, t(key));
}

function stepCard(n) {
  const kind = el("select", { ariaLabel: t("session") },
    ...["session", "local"].map((k) => el("option", { value: k, textContent: t(k), selected: n.kind === k })));
  kind.onchange = () => { n.kind = kind.value; changed(); };
  const brief = el("textarea", { value: n.brief, maxLength: 2000, rows: 2, placeholder: t("brief"), ariaLabel: t("brief") });
  brief.oninput = () => { n.brief = brief.value; changed(); };
  const after = plan.nodes.filter((o) => o.id !== n.id).map((o) => {
    const box = el("input", { type: "checkbox", checked: n.after.includes(o.id) });
    box.onchange = () => { n.after = box.checked ? [...n.after, o.id] : n.after.filter((x) => x !== o.id); changed(); };
    return el("label", { className: "row" }, box, `${o.id} ${o.title}`);
  });
  const remove = button(t("removeStep"), () => {
    plan.nodes = plan.nodes.filter((o) => o !== n);
    plan.nodes.forEach((o) => { o.after = o.after.filter((x) => x !== n.id); });
    drawSteps();
  }, { className: "danger", disabled: plan.nodes.length < 2 });
  return el("article", { className: "step" },
    el("div", { className: "row" }, el("span", { className: "step-id", textContent: n.id }),
      field(n, "title", { maxLength: 80, placeholder: t("stepTitle"), ariaLabel: t("stepTitle") }),
      field(n, "model", { maxLength: 120, placeholder: t("model"), ariaLabel: t("model") }, "modelList"),
      kind, flag(n, "readonly"), flag(n, "review"), remove),
    brief,
    after.length ? el("div", { className: "row muted" }, t("after"), ...after) : "");
}

function drawSteps() {
  $("planName").value = plan.name;
  $("ultra").checked = plan.ultra;
  $("steps").replaceChildren(...plan.nodes.map(stepCard));
  changed();
}

function svg(tag, attrs, text) {
  const n = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (text !== undefined) n.textContent = text;
  return n;
}

function drawGraph(g, waves) {
  const where = {};
  waves.forEach((wave, x) => wave.forEach((id, y) => { where[id] = { x: 8 + x * (BOX_W + GAP_X), y: 8 + y * (BOX_H + GAP_Y) }; }));
  const width = 16 + waves.length * (BOX_W + GAP_X) - GAP_X;
  const height = 16 + Math.max(...waves.map((w) => w.length)) * (BOX_H + GAP_Y) - GAP_Y;
  const out = $("graph");
  out.setAttribute("viewBox", `0 0 ${width} ${height}`);
  out.setAttribute("width", width);
  out.setAttribute("height", height);
  const kids = [];
  for (const n of g.nodes) for (const a of n.after) {
    const s = where[a], e = where[n.id], mid = (s.x + BOX_W + e.x) / 2;
    kids.push(svg("path", { class: "edge", d: `M${s.x + BOX_W} ${s.y + BOX_H / 2} C${mid} ${s.y + BOX_H / 2} ${mid} ${e.y + BOX_H / 2} ${e.x} ${e.y + BOX_H / 2}` }));
  }
  for (const n of g.nodes) {
    const p = where[n.id];
    kids.push(svg("rect", { class: n.review ? "node review" : n.readonly ? "node read" : "node", x: p.x, y: p.y, width: BOX_W, height: BOX_H, rx: 8 }),
      svg("text", { x: p.x + 10, y: p.y + 19, class: "label" }, `${n.id} · ${n.title}`.slice(0, 26)),
      svg("text", { x: p.x + 10, y: p.y + 36, class: "sub" }, `${n.model} · ${t(n.kind)}`.slice(0, 28)));
  }
  out.replaceChildren(...kids);
  out.setAttribute("aria-label", waves.map((w, i) => `${t("wave")} ${i + 1}: ${w.join(", ")}`).join(". "));
}

async function check() {
  try {
    const res = await api("POST", "/mixte/check", { graph: plan });
    drawGraph(res.graph, res.waves);
    $("mixteNote").textContent = t("valid");
    $("waves").textContent = res.waves.map((w, i) => `${t("wave")} ${i + 1}: ${w.join(" + ")}`).join("  →  ");
  } catch (e) {
    $("graph").replaceChildren();
    $("waves").textContent = "";
    $("mixteNote").textContent = e.message;
  }
}

async function loadMixte() {
  const data = await api("GET", "/mixte");
  $("modelList").replaceChildren(...[...CLAUDE, ...data.models].map((m) => el("option", { value: m })));
  $("presets").replaceChildren(el("option", { value: "", textContent: t("presets") }),
    ...data.presets.map((p) => el("option", { value: p.id, textContent: p.name, selected: p.id === presetId })));
  if (!plan) { plan = starter(); drawSteps(); }
}

async function mixteAct(fn) {
  $("mixteNote").textContent = "";
  try { await fn(); } catch (e) { $("mixteNote").textContent = e.message; }
}

$("planName").oninput = () => { plan.name = $("planName").value; changed(); };
$("ultra").onchange = () => { plan.ultra = $("ultra").checked; changed(); };
$("addStep").onclick = () => {
  const last = plan.nodes[plan.nodes.length - 1];
  plan.nodes.push({ id: freeId(), title: "", model: "", kind: "session", brief: "", readonly: false, review: false, after: last ? [last.id] : [] });
  drawSteps();
};
$("newPlan").onclick = () => { plan = starter(); presetId = ""; $("presets").value = ""; drawSteps(); };
$("presets").onchange = () => mixteAct(async () => {
  if (!$("presets").value) return;
  const found = await api("GET", "/mixte/" + encodeURIComponent($("presets").value));
  presetId = found.id;
  plan = found.graph;
  drawSteps();
});
$("deletePlan").onclick = () => presetId && confirm(t("confirmDelete")) && mixteAct(async () => {
  await api("DELETE", "/mixte/" + encodeURIComponent(presetId));
  presetId = "";
  await loadMixte();
});
$("savePlan").onclick = () => mixteAct(async () => {
  let res = await api("POST", "/mixte", { graph: plan });
  if (res.conflict) {
    if (!confirm(t("confirmReplace"))) return;
    res = await api("POST", "/mixte", { graph: plan, replace: true });
  }
  presetId = res.id;
  await loadMixte();
  $("mixteNote").textContent = t("saved");
});
$("runPlan").onclick = () => confirm(t("confirmRun")) && mixteAct(async () => {
  const res = await api("POST", "/mixte/run", { graph: plan, topic: $("topic").value.trim() });
  $("mixteNote").replaceChildren(`${t("started")} `,
    el("a", { href: "/sessions/" + encodeURIComponent(res.session), target: "_top", textContent: t("open") }));
});
document.querySelectorAll("#mixte [data-t]").forEach((n) => { n.textContent = t(n.dataset.t); });
document.querySelectorAll("#mixte [data-t-placeholder]").forEach((n) => { n.placeholder = t(n.dataset.tPlaceholder); n.ariaLabel = n.placeholder; });
loadMixte().catch((e) => { $("mixteNote").textContent = e.message; });
