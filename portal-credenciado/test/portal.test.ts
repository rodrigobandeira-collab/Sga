// Portal falso local: o "captcha" é um iframe vazio, e a "pessoa" é o próprio portal aceitando o login depois de um tempo.
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import os from "node:os";
import path from "node:path";
import { after, before, beforeEach, test } from "node:test";
import { rodar } from "../src/acoes";
import { RAIZ, carregarFluxo, carregarItens, carregarPortal, type Fluxo, type PortalConfig } from "../src/config";
import { jaGravado, registrar } from "../src/historico";
import { ErroLogin, Sessao, type OpcoesSessao } from "../src/sessao";

const cache = path.join(os.homedir(), ".cache/ms-playwright");
const navegador = process.env.TESTE_CHROME ?? fs.readdirSync(cache).filter((d) => d.startsWith("chromium-")).sort().reverse()
  .flatMap((d) => ["chrome-linux64/chrome", "chrome-linux/chrome"].map((x) => path.join(cache, d, x))).find((x) => fs.existsSync(x));

const st = { sessoes: new Set<string>(), logins: 0, captcha: true, pessoa: true, cliques: 0, gravou: [] as string[], falhar: 0, semConfirmacao: false, foraDoAr: false, senhaTravada: false, ajax: false };
let srv: http.Server, base: string, dir: string, portal: PortalConfig;

const html = (b: string) => `<!doctype html><meta charset=utf-8><body>${b}</body>`;
const LOGIN = () => html(`<form method=post action=/login><input id=usuario name=u><input id=senha name=s type=password ${st.senhaTravada ? "disabled" : ""}>
  ${st.captcha ? '<iframe src="/recaptcha/x" width=300 height=80></iframe>' : ""}<input type=submit id=login-submit value=ENTRAR></form>
  <script>${st.captcha && st.pessoa ? "setTimeout(()=>document.forms[0].submit(),2500)" : ""}</script>`);
const AREA = html(`<a data-href="/x/atd0021a.asp?ind_forma_abertura=H">Histórico</a><div id=q></div><script>
  function abrirLink(h){document.getElementById('q').innerHTML='<iframe src="'+h+'"></iframe>'}</script>
  <form method=post action=/salvar><input id=num name=n><select id=stt name=v><option>Em análise</option><option>Entregue</option></select>
  <button id=salvar>Salvar</button></form>`);
const AJAX = html(`<input id=num><button id=salvar onclick="fetch('/ajax?n='+num.value).then(r=>{if(r.ok)document.getElementById('m').innerHTML='<p id=ok>Salvo</p>'})">S</button><div id=m></div>`);
const PEDIDO = (n: string) => html(`<form method=post><input id=num_pedido name=num_pedido value="${n}">
  <input name=nom_situacao value="${n ? "Autorizado" : ""}"><input name=nome_associado_cons value="FULANO"></form>
  ${n === "99999999" ? "<div data-notify=message>Pedido não encontrado</div>" : n ? `<table id=tbTodosProcedimentos>
  <tr><td class=grid_cabec>Sequência</td><td class=grid_cabec>Situação</td><td class=grid_cabec>Senha</td></tr><tr><td>1</td><td>Autorizado</td><td>ABC1</td></tr>
  <tr><td class=grid_cabec>Código</td><td class=grid_cabec>Descrição</td><td class=grid_cabec>Situação</td></tr><tr><td>30306027</td><td>FACO</td><td>Aprovado</td></tr></table>` : ""}
  <script>function reexecute(){document.forms[0].submit()}</script>`);

before(async () => {
  srv = http.createServer((q, r) => {
    let corpo = "";
    q.on("data", (c) => (corpo += c)).on("end", () => {
      const p = new URLSearchParams(corpo);
      const id = /sid=(\w+)/.exec(q.headers.cookie ?? "")?.[1] ?? "";
      const url = q.url!.split("?")[0]!;
      const manda = (b: string, h: http.OutgoingHttpHeaders = {}, c = 200) => { r.writeHead(c, { "content-type": "text/html", ...h }); r.end(b); };
      if (url.startsWith("/recaptcha")) return manda(html("<script>onclick=()=>fetch('/clique')</script>"));
      if (url === "/clique") { st.cliques++; return manda(""); }
      if (url === "/login" && q.method === "POST") {
        st.logins++;
        assert.equal(p.get("s"), "segredo");
        const s = `s${st.logins}`;
        st.sessoes.add(s);
        return manda("", { "set-cookie": `sid=${s}; Path=/`, location: "/area" }, 302); // cookie de sessão, como no portal real
      }
      if (st.foraDoAr) return manda(html("manutenção"), {}, 503);
      if (!st.sessoes.has(id)) return manda(LOGIN());
      if (url === "/area") return manda(st.ajax ? AJAX : AREA);
      if (url === "/ajax") { st.gravou.push(q.url!.split("n=")[1]!); return manda("", {}, q.url!.endsWith("222") ? 500 : 200); }
      if (url === "/salvar") {
        st.gravou.push(`${p.get("n")}:${p.get("v")}`);
        return manda(html(st.semConfirmacao ? "erro" : "<p id=ok>Salvo</p>"));
      }
      if (st.falhar-- > 0) return manda(html("fora do ar"), {}, 500);
      const n = p.get("num_pedido") ?? "";
      if (n !== "77777777") return manda(PEDIDO(n));
      // A tabela chega em duas partes; a segunda traz o item negado.
      const [a, b] = PEDIDO(n).split("</table>");
      r.writeHead(200, { "content-type": "text/html" });
      r.write(a + " ".repeat(2000));
      setTimeout(() => r.end(`<tr><td>2</td><td>X</td><td>Negado</td></tr></table>${b}`), 2000);
      return;
    });
  });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
  base = `http://127.0.0.1:${(srv.address() as AddressInfo).port}`;
});
after(() => { srv.closeAllConnections(); srv.close(); });
beforeEach(() => {
  Object.assign(st, { sessoes: new Set(), logins: 0, captcha: true, pessoa: true, cliques: 0, gravou: [], falhar: 0, semConfirmacao: false, foraDoAr: false, senhaTravada: false, ajax: false });
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "portal-"));
  const p = carregarPortal(path.join(RAIZ, "config"));
  portal = { ...p, loginUrl: `${base}/entrar`, areaUrl: `${base}/area`, exigeCaptcha: false, esperaHumanoSegundos: 12 };
});

const abrir = (extra: Partial<OpcoesSessao> = {}) => Sessao.abrir(portal, {
  perfil: path.join(dir, "perfil"), estado: path.join(dir, "estado.json"), usuario: "u", senha: "segredo",
  lancar: { headless: true, executablePath: navegador }, ...extra });
const consulta = (): Fluxo => {
  const { fluxo } = carregarFluxo(path.join(RAIZ, "config"), portal);
  return { ...fluxo, passos: fluxo.passos.map((x) => (x.acao === "ler" ? { ...x, tempoMs: 5000 } : x)) };
};
const gravacao = (): Fluxo => ({ grava: true, preparar: [{ acao: "navegar", url: portal.areaUrl }], passos: [
  { acao: "preencher", seletor: "#num", valor: "{{numero}}" }, { acao: "selecionar", seletor: "#stt", valor: "{{novoStatus}}", tempoMs: 1500 },
  { acao: "clicar", seletor: "#salvar", confirma: true }, { acao: "esperar", seletor: "#ok", tempoMs: 1500 }] });

test("espera a pessoa, nunca toca no captcha, e a segunda rodada não pede login", async () => {
  let s = await abrir();
  try {
    await s.garantir();
    const r = await rodar(s, consulta(), [{ numero: "12345678" }, { numero: "99999999" }]);
    assert.deepEqual(r.map((x) => x.resultado), ["ok", "nao_encontrado"]);
    const d = r[0]!.dados as { senha?: string; sequencias: { senha: string }[]; beneficiario?: string };
    assert.equal(d.sequencias[0]!.senha, "ABC1");
    assert.equal("beneficiario" in d, false);
  } finally { await s.fechar(); }
  s = await abrir({ semHumano: true }); // mesmo perfil: o cookie de sessão volta pela cópia
  try { await s.garantir(); } finally { await s.fechar(); }
  fs.rmSync(path.join(dir, "perfil"), { recursive: true }); // perfil vazio
  s = await abrir({ semHumano: true });
  try { await s.garantir(); } finally { await s.fechar(); }
  assert.equal(st.logins, 1);
  assert.equal(st.cliques, 0);
  if (process.platform !== "win32") assert.equal(fs.statSync(path.join(dir, "estado.json")).mode & 0o777, 0o600);
});

test("sem ninguém: não tenta o login; com captcha e ninguém marca: desiste no prazo", async () => {
  st.pessoa = false;
  portal.esperaHumanoSegundos = 2;
  const s = await abrir({ semHumano: true });
  try { await assert.rejects(s.garantir(), ErroLogin); } finally { await s.fechar(); }
  const t = await abrir();
  try { await assert.rejects(t.garantir(), /não foi concluído no tempo/); } finally { await t.fechar(); }
  assert.equal(st.logins, 0);
});

test("sessão cai no meio: entra de novo e termina; falha passageira é repetida", async () => {
  st.captcha = false;
  const s = await abrir();
  try {
    await s.garantir();
    const r = await rodar(s, consulta(), ["11111111", "22222222", "33333333"].map((numero) => ({ numero })), {
      esperaBaseMs: 50, aoConcluir: (x) => { if (x.numero === "11111111") st.sessoes.clear(); if (x.numero === "22222222") st.falhar = 1; } });
    assert.deepEqual(r.map((x) => x.resultado), ["ok", "ok", "ok"]);
    assert.equal((r[2]!.dados as { numero: string }).numero, "33333333");
    assert.equal(st.logins, 2);
  } finally { await s.fechar(); }
});

test("gravação: salva uma vez; sem confirmação vira incerto e não repete; opção inexistente não salva", async () => {
  st.captcha = false;
  const s = await abrir();
  try {
    await s.garantir();
    const um = (numero: string, novoStatus: string) => rodar(s, gravacao(), [{ numero, novoStatus }], { esperaBaseMs: 20, tentativas: 2 });
    assert.equal((await um("1", "Entregue"))[0]!.resultado, "ok");
    assert.equal((await um("2", "Não existe"))[0]!.resultado, "erro");
    st.semConfirmacao = true;
    assert.equal((await um("3", "Entregue"))[0]!.resultado, "incerto");
    assert.deepEqual(st.gravou, ["1:Entregue", "3:Entregue"]);
  } finally { await s.fechar(); }
});

test("configuração: modelo sem seletores e entrada ruim são recusados antes de abrir o navegador", () => {
  const cfg = path.join(RAIZ, "config");
  assert.throws(() => carregarFluxo(cfg, portal, "atualizarStatus"), /ainda não foi preenchido/);
  const f = path.join(dir, "i.json");
  const ler = (v: unknown, fl = gravacao()) => { fs.writeFileSync(f, JSON.stringify(v)); return carregarItens(f, fl); };
  assert.throws(() => ler([{ numero: "1" }]), /novoStatus/);
  assert.throws(() => ler([{ numero: "1a" }]), /dígitos/);
  assert.throws(() => ler([{ numero: "1" }, { numero: "1" }], consulta()), /mais de uma vez/);
});

test("portal fora do ar não é sessão caída: tenta de novo, guarda os cookies e segue", async () => {
  st.captcha = false;
  const s = await abrir();
  try {
    await s.garantir();
    const r = await rodar(s, consulta(), [{ numero: "11111111" }, { numero: "22222222" }], { esperaBaseMs: 1500, aoConcluir: (x) => {
      if (x.numero === "11111111") { st.foraDoAr = true; st.falhar = 1; setTimeout(() => (st.foraDoAr = false), 6500); } } });
    assert.deepEqual(r.map((x) => x.resultado), ["ok", "ok"]);
    assert.equal(st.logins, 1);
  } finally { await s.fechar(); }
});

test("a senha não aparece no erro; exigeCaptcha nunca envia o formulário sozinho", async () => {
  st.captcha = false;
  st.senhaTravada = true;
  const s = await abrir();
  s.ctx.setDefaultTimeout(1500);
  try {
    await assert.rejects(s.garantir(), (e: Error) => !e.message.includes("segredo") && /não ficou pronta/.test(e.message));
    st.senhaTravada = false;
    portal.exigeCaptcha = true; // o widget não apareceu na tela, mas o portal exige
    portal.esperaHumanoSegundos = 2;
    await assert.rejects(s.garantir(), ErroLogin);
    assert.equal(st.logins, 0);
  } finally { await s.fechar(); }
});

test("espera a tabela inteira antes de ler", async () => {
  st.captcha = false;
  const s = await abrir();
  try {
    await s.garantir();
    const r = await rodar(s, consulta(), [{ numero: "77777777" }]);
    assert.deepEqual((r[0]!.dados as { itens: { situacao: string }[] }).itens.map((i) => i.situacao), ["Aprovado", "Negado"]);
  } finally { await s.fechar(); }
});

test("mensagem de sucesso do pedido anterior não vale; janela fechada após salvar fica anotada", async () => {
  st.captcha = false;
  st.ajax = true;
  portal.loggedInSelector = "#num";
  const s = await abrir();
  const f: Fluxo = { grava: true, preparar: [{ acao: "navegar", url: portal.areaUrl }], passos: [
    { acao: "preencher", seletor: "#num", valor: "{{numero}}" }, { acao: "clicar", seletor: "#salvar", confirma: true },
    { acao: "esperar", seletor: "#ok", tempoMs: 1500 }] };
  try {
    await s.garantir();
    const r = await rodar(s, f, [{ numero: "111" }, { numero: "222" }]);
    assert.deepEqual(r.map((x) => x.resultado), ["ok", "incerto"]);
    const h: string[] = [];
    const p = rodar(s, f, [{ numero: "333222" }], { antesDeConfirmar: (x) => { h.push(`antes:${x.resultado}`); setTimeout(() => void s.pagina.close(), 500); },
      aoConcluir: (x) => h.push(x.resultado) });
    await assert.rejects(p);
    assert.deepEqual(h, ["antes:incerto", "incerto"]);
  } finally { await s.fechar(); }
});

test("conferir número só aceita o número inteiro; histórico vale pelo último registro", async () => {
  st.captcha = false;
  const s = await abrir();
  try {
    await s.garantir();
    await s.pagina.setContent("<p id=r>Pedido 12345678</p>");
    const f = (tempoMs: number): Fluxo => ({ grava: false, preparar: [], passos: [{ acao: "conferirTexto", seletor: "#r", contem: "{{numero}}", tempoMs }] });
    assert.equal((await rodar(s, f(1000), [{ numero: "12345678" }]))[0]!.resultado, "ok");
    assert.equal((await rodar(s, f(500), [{ numero: "2345678" }], { tentativas: 1 }))[0]!.resultado, "erro");
  } finally { await s.fechar(); }
  const h: Parameters<typeof registrar>[0] = [];
  const reg = (novoStatus: string, resultado: "ok" | "incerto") => registrar(h, { numero: "1", novoStatus, resultado, em: "" });
  reg("A", "incerto"); reg("A", "ok"); reg("B", "ok");
  assert.equal(h.length, 2);
  assert.equal(jaGravado(h, { numero: "1", novoStatus: "B" }), true);
  assert.equal(jaGravado(h, { numero: "1", novoStatus: "A" }), false);
});
