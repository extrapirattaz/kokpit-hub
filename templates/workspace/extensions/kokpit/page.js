// Kokpit: the Kokpit Hub dashboard (members, machines, Mixte plans) inside the control room. It is the page
// /kokpit/admin of this server, framed here (same origin only); pin this page to get it in the sidebar.

export function mount(el, ctx) {
  const fr = (ctx.lang || "").startsWith("fr");
  el.innerHTML = `
    <div class="ui-page" style="max-width:none;height:100%;display:flex;flex-direction:column;gap:8px">
      <div class="ui-row" style="justify-content:flex-end"><a class="ui-btn" href="/kokpit/admin" target="_blank" rel="noopener"></a></div>
      <iframe title="Kokpit" src="/kokpit/admin" style="flex:1;min-height:75vh;width:100%;border:0;border-radius:12px"></iframe>
    </div>`;
  const open = el.querySelector("a");
  open.textContent = fr ? "Ouvrir dans un onglet" : "Open in a tab";
  open.prepend(ctx.icon("external-link"));
  return () => { el.replaceChildren(); };
}
