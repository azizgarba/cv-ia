const $ = (s) => document.querySelector(s);
const $$ = (s) => document.querySelectorAll(s);
let state = { profile: null, rephrase: null };
let registerMode = false;

function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = err ? "err" : "";
  clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.add("hidden"), 3500);
}

async function api(method, url, body) {
  const r = await fetch(url, { method, headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || "Erreur serveur");
  return data;
}

function esc(s) { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; }

async function busy(btn, fn) {
  btn.disabled = true; const old = btn.textContent; btn.textContent = "⏳ …";
  try { await fn(); } catch (e) { toast(e.message, true); }
  finally { btn.disabled = false; btn.textContent = old; }
}

// ---------------------------------------------------------------- chargement
async function load() {
  const me = await api("GET", "/api/me");
  const badge = $("#ai-badge");
  badge.textContent = me.ai_mode === "mock" ? "IA : mode démo" : "IA : " + me.ai_mode;
  badge.className = "badge" + (me.ai_mode === "mock" ? " demo" : "");
  $("#view-auth").classList.toggle("hidden", me.authenticated);
  $("#view-app").classList.toggle("hidden", !me.authenticated);
  $("#btn-logout").classList.toggle("hidden", !me.authenticated);
  if (me.authenticated) { state.profile = me.profile; render(); }
}

function render() {
  const p = state.profile;
  for (const k of ["full_name", "headline", "phone", "city", "summary"]) $("#p-" + k).value = p[k] || "";
  $("#template").value = p.template;
  $("#list-experiences").innerHTML = p.experiences.map((e) =>
    `<div class="item"><div><b>${esc(e.title)}</b> ${esc(e.company)} <span class="muted">${esc(e.period)}</span>
     <small>${esc(e.description)}</small></div><button class="del" data-del="experiences:${e.id}">✕</button></div>`).join("")
    || '<p class="muted">Aucune expérience.</p>';
  $("#list-education").innerHTML = p.education.map((e) =>
    `<div class="item"><div><b>${esc(e.degree)}</b> ${esc(e.school)} <span class="muted">${esc(e.period)}</span></div>
     <button class="del" data-del="education:${e.id}">✕</button></div>`).join("")
    || '<p class="muted">Aucune formation.</p>';
  $("#list-skills").innerHTML = p.skills.map((s) =>
    `<span class="chip">${esc(s.name)} <b data-del="skills:${s.id}">✕</b></span>`).join("");
  $("#rephrase-select").innerHTML = p.experiences.map((e) =>
    `<option value="${e.id}">${esc(e.title)} ${esc(e.company)}</option>`).join("") || "<option value=''>— aucune expérience —</option>";
  refreshPreview();
}

function refreshPreview() { $("#cv-frame").src = "/cv?t=" + Date.now(); }

// ---------------------------------------------------------------- auth
$("#auth-switch").onclick = (e) => {
  e.preventDefault(); registerMode = !registerMode;
  $("#auth-title").textContent = registerMode ? "Inscription" : "Connexion";
  $("#auth-submit").textContent = registerMode ? "Créer mon compte" : "Se connecter";
  $("#auth-switch").textContent = registerMode ? "Déjà un compte ? Se connecter" : "Pas de compte ? S'inscrire";
};
$("#auth-form").onsubmit = (e) => {
  e.preventDefault();
  busy($("#auth-submit"), async () => {
    await api("POST", registerMode ? "/api/register" : "/api/login",
      { email: $("#a-email").value, password: $("#a-pass").value });
    await load();
  });
};
$("#btn-logout").onclick = async () => { await api("POST", "/api/logout"); location.reload(); };

// ---------------------------------------------------------------- tabs
$$(".tab").forEach((b) => b.onclick = () => {
  $$(".tab").forEach((x) => x.classList.toggle("active", x === b));
  $$(".pane").forEach((p) => p.classList.toggle("hidden", p.id !== b.dataset.tab));
  if (b.dataset.tab === "m2") refreshPreview();
});

// ---------------------------------------------------------------- module 1
function profileBody() {
  return Object.fromEntries(["full_name", "headline", "phone", "city", "summary"].map((k) => [k, $("#p-" + k).value]));
}
$("#btn-save-profile").onclick = (e) => busy(e.target, async () => {
  await api("PUT", "/api/profile", profileBody()); await load(); toast("Profil enregistré ✔");
});
$$("form.inline").forEach((f) => f.onsubmit = (e) => {
  e.preventDefault();
  busy(f.querySelector("button"), async () => {
    await api("PUT", "/api/profile", profileBody());
    await api("POST", "/api/" + f.dataset.section, Object.fromEntries(new FormData(f)));
    f.reset(); await load();
  });
});
document.addEventListener("click", async (e) => {
  const d = e.target.dataset?.del; if (!d) return;
  const [sec, id] = d.split(":");
  try { await api("DELETE", `/api/${sec}/${id}`); await load(); } catch (err) { toast(err.message, true); }
});
$("#btn-ai-summary").onclick = (e) => busy(e.target, async () => {
  await api("PUT", "/api/profile", profileBody());
  const r = await api("POST", "/api/ai/summary", { tone: $("#tone").value });
  $("#p-summary").value = r.resume;
  $("#summary-keywords").innerHTML = r.mots_cles.map((k) => `<span class="chip">${esc(k)}</span>`).join("");
  await api("PUT", "/api/profile", { summary: r.resume });
  toast(r.mode === "demo" ? "Résumé généré (mode démo, sans clé API)" : "Résumé généré par l'IA ✔");
  await load();
});

// ---------------------------------------------------------------- module 2
$("#template").onchange = async () => { await api("PUT", "/api/profile", { template: $("#template").value }); refreshPreview(); };
$("#btn-preview").onclick = refreshPreview;
$("#btn-open-cv").onclick = () => window.open("/cv", "_blank");

$("#btn-ai-rephrase").onclick = (e) => busy(e.target, async () => {
  const id = $("#rephrase-select").value; if (!id) throw new Error("Ajoutez d'abord une expérience.");
  const r = await api("POST", "/api/ai/rephrase/" + id);
  state.rephrase = { id, puces: r.puces };
  $("#rephrase-list").innerHTML = r.puces.map((p) => `<li>${esc(p)}</li>`).join("");
  $("#rephrase-result").classList.remove("hidden");
});
$("#btn-apply-rephrase").onclick = (e) => busy(e.target, async () => {
  await api("PUT", `/api/experiences/${state.rephrase.id}`, { description: state.rephrase.puces.join("\n") });
  $("#rephrase-result").classList.add("hidden"); await load(); toast("Description mise à jour ✔");
});

$("#btn-ai-match").onclick = (e) => busy(e.target, async () => {
  const r = await api("POST", "/api/ai/match", { offer: $("#offer").value });
  $("#score").textContent = r.score + " / 100";
  const fill = (id, arr) => $(id).innerHTML = arr.map((x) => `<li>${esc(x)}</li>`).join("") || "<li class='muted'>—</li>";
  fill("#m-strong", r.points_forts); fill("#m-missing", r.manquants); fill("#m-tips", r.conseils);
  $("#match-result").classList.remove("hidden");
});

load();
