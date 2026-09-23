/* Utilitários compartilhados pelas telas do painel. */

/* ── Tema ────────────────────────────────────────────────────────────── */
(function tema() {
  const salvo = (() => { try { return localStorage.getItem("cc-tema"); } catch { return null; } })();
  if (salvo) document.documentElement.setAttribute("data-theme", salvo);
  document.addEventListener("click", (e) => {
    if (!e.target.closest("#btn-tema")) return;
    const atual = document.documentElement.getAttribute("data-theme");
    const escuro = atual ? atual === "dark"
      : window.matchMedia("(prefers-color-scheme: dark)").matches;
    const novo = escuro ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", novo);
    try { localStorage.setItem("cc-tema", novo); } catch {}
  });
})();

/* ── HTTP ────────────────────────────────────────────────────────────── */
async function api(url, opcoes = {}) {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    ...opcoes,
    body: opcoes.corpo ? JSON.stringify(opcoes.corpo) : opcoes.body,
  });
  if (resp.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname); return; }
  const texto = await resp.text();
  let dados;
  try { dados = texto ? JSON.parse(texto) : {}; }
  catch { throw new Error("Resposta inválida do servidor (não é JSON)."); }
  if (!resp.ok && dados.erro) throw new Error(dados.erro);
  if (!resp.ok) throw new Error(`Erro ${resp.status}`);
  return dados;
}

const post = (url, corpo) => api(url, { method: "POST", corpo: corpo || {} });

/* ── Notificações ────────────────────────────────────────────────────── */
function notificar(msg, tipo = "ok", ms = 6000) {
  const caixa = document.getElementById("notificacoes");
  const nota = document.createElement("div");
  nota.className = `nota ${tipo}`;
  nota.textContent = msg;
  caixa.appendChild(nota);
  setTimeout(() => nota.remove(), ms);
}

/* Trata o retorno padrão das operações de escrita (ok / simulado / erro). */
function tratarResultado(r) {
  if (r.ok === false) { notificar(r.erro || "Falhou.", r.simulado ? "alerta" : "erro"); return false; }
  notificar(r.mensagem || "Pronto.", r.simulado ? "alerta" : "ok");
  return true;
}

/* ── Modal ───────────────────────────────────────────────────────────── */
function modal({ titulo, corpo, acoes = [], largura }) {
  const fundo = document.createElement("div");
  fundo.className = "fundo-modal";
  fundo.innerHTML = `
    <div class="modal" ${largura ? `style="max-width:${largura}"` : ""} role="dialog" aria-modal="true">
      <header><h3></h3><button class="fechar" aria-label="Fechar">×</button></header>
      <div class="corpo"></div>
      <footer></footer>
    </div>`;
  fundo.querySelector("h3").textContent = titulo;
  const areaCorpo = fundo.querySelector(".corpo");
  if (typeof corpo === "string") areaCorpo.innerHTML = corpo; else areaCorpo.appendChild(corpo);
  const rodape = fundo.querySelector("footer");
  const fechar = () => fundo.remove();
  acoes.forEach((a) => {
    const b = document.createElement("button");
    b.className = `btn ${a.classe || ""}`;
    b.textContent = a.rotulo;
    b.onclick = async () => {
      if (a.aoClicar) {
        b.disabled = true;
        try { const manter = await a.aoClicar(areaCorpo, fechar); if (manter !== "manter") fechar(); }
        catch (e) { notificar(e.message, "erro"); }
        finally { b.disabled = false; }
      } else fechar();
    };
    rodape.appendChild(b);
  });
  fundo.querySelector(".fechar").onclick = fechar;
  fundo.addEventListener("click", (e) => { if (e.target === fundo) fechar(); });
  document.addEventListener("keydown", function esc(e) {
    if (e.key === "Escape") { fechar(); document.removeEventListener("keydown", esc); }
  });
  document.body.appendChild(fundo);
  const primeiro = areaCorpo.querySelector("input,select,textarea");
  if (primeiro) primeiro.focus();
  return { fundo, corpo: areaCorpo, fechar };
}

function confirmar(titulo, mensagem, aoConfirmar, rotulo = "Confirmar") {
  modal({
    titulo,
    corpo: `<div class="aviso alerta">${mensagem}</div>`,
    acoes: [{ rotulo: "Voltar" },
            { rotulo, classe: "primario", aoClicar: aoConfirmar }],
  });
}

/* ── Formatação ──────────────────────────────────────────────────────── */
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const ROTULO_STATUS = { livre: "Livre", marcado: "Marcado", bloqueado: "Bloqueado",
                        atendido: "Atendido", falta: "Falta" };

function barraOcupacao(ocup, bloq, livre) {
  const total = (ocup + bloq + livre) || 1;
  const p = (n) => (n * 100 / total).toFixed(1) + "%";
  return `<span class="barra" title="${ocup} marcado(s), ${bloq} bloqueado(s), ${livre} livre(s)">
    <i class="b-ocup" style="width:${p(ocup)}"></i>
    <i class="b-bloq" style="width:${p(bloq)}"></i>
    <i class="b-livre" style="width:${p(livre)}"></i></span>`;
}

function campo(rotulo, html) {
  return `<div class="campo"><label>${esc(rotulo)}</label>${html}</div>`;
}

function opcoes(lista, chave, texto, selecionado, vazio = "—") {
  return `<option value="">${vazio}</option>` + lista.map((o) =>
    `<option value="${esc(o[chave])}" ${String(o[chave]) === String(selecionado) ? "selected" : ""}>${esc(o[texto])}</option>`
  ).join("");
}

/* Listas de apoio (convênios, tipos de bloqueio…), carregadas uma vez. */
let _lookups = null;
async function lookups() {
  if (!_lookups) _lookups = await api("/api/lookups");
  return _lookups;
}

const podeEscrever = () => ["operador", "admin"].includes(window.PERFIL);
const ehAdmin = () => window.PERFIL === "admin";
