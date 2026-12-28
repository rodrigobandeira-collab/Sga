import fs from "node:fs";
import path from "node:path";
import { parseArgs } from "node:util";
import dotenv from "dotenv";
import { rodar, type Resultado } from "./acoes";
import { RAIZ, ErroConfig, carregarFluxo, carregarItens, carregarPortal, lerJson } from "./config";
import { jaGravado, registrar } from "./historico";
import { ErroLogin, Sessao } from "./sessao";

const AJUDA = `npm start -- [opções]
  --fluxo NOME      fluxo de config/actions.json (sem ele, o fluxoPadrao)
  --gravar          autoriza um fluxo que grava no portal
  --so-login        só abre a sessão (o mesmo que npm run login)
  --sem-humano      para tarefa agendada: se a sessão expirou, para sem tentar o login
Saída: 0 tudo certo · 1 algum pedido com erro · 2 configuração · 3 precisa de login`;

const gravarJson = (arquivo: string, v: unknown) => {
  fs.writeFileSync(`${arquivo}.tmp`, JSON.stringify(v, null, 2), { mode: 0o600 });
  fs.renameSync(`${arquivo}.tmp`, arquivo);
};

async function main(): Promise<number> {
  const { values: o } = parseArgs({ options: {
    fluxo: { type: "string" }, gravar: { type: "boolean" }, "so-login": { type: "boolean" },
    "sem-humano": { type: "boolean" }, ajuda: { type: "boolean" },
  } });
  if (o.ajuda) { console.log(AJUDA); return 0; }
  dotenv.config({ path: path.join(RAIZ, ".env"), quiet: true });
  const dir = path.join(RAIZ, "config");
  const dados = path.join(RAIZ, "data");
  const portal = carregarPortal(dir);

  // Tudo é conferido antes de abrir o navegador e pedir o captcha a alguém.
  const { nome, fluxo } = carregarFluxo(dir, portal, o.fluxo);
  let itens = o["so-login"] ? [] : carregarItens(path.join(dados, "input.json"), fluxo);
  const historico = path.join(dados, `gravados-${nome}.json`);
  const gravados: Resultado[] = fluxo.grava && fs.existsSync(historico) ? lerJson<Resultado[]>(historico) : [];
  if (fluxo.grava && !o["so-login"]) {
    // Rodar de novo com a mesma lista não pode gravar duas vezes.
    const antes = itens.length;
    itens = itens.filter((i) => !jaGravado(gravados, i));
    if (itens.length < antes) console.log(`${antes - itens.length} pedido(s) já gravado(s) ou incerto(s) em ${path.basename(historico)}: pulados.`);
    if (!itens.length) return 0;
    if (!o.gravar) {
      console.log(`O fluxo "${nome}" GRAVA no portal. Seria feito:`);
      for (const i of itens) console.log(`  ${i.numero} -> ${i.novoStatus ?? "(sem status)"}`);
      console.log("Nada foi feito. Para valer: acrescente --gravar.");
      return 0;
    }
  }

  const sessao = await Sessao.abrir(portal, {
    perfil: path.join(RAIZ, ".browser-profile"), estado: path.join(RAIZ, "storage-state.json"),
    usuario: process.env.PORTAL_USUARIO ?? "", senha: process.env.PORTAL_SENHA ?? "", semHumano: o["sem-humano"] ?? false,
  });
  try {
    await sessao.garantir();
    if (o["so-login"]) { console.log("Sessão pronta."); return 0; }
    const saida = path.join(dados, "resultado.json");
    const parcial: Resultado[] = [];
    const inicio = new Date().toISOString();
    const salvar = (completo: boolean) => gravarJson(saida, { portal: portal.nome, fluxo: nome, inicio, completo, pedidos: parcial });
    salvar(false); // o resultado da rodada anterior não pode passar por desta
    const anotar = (x: Resultado) => { registrar(gravados, x); gravarJson(historico, gravados); };
    const r = await rodar(sessao, fluxo, itens, { antesDeConfirmar: anotar, aoConcluir: (x) => {
      // Primeiro o histórico: é ele que impede gravar em dobro.
      if (fluxo.grava && (x.resultado === "ok" || x.resultado === "incerto")) anotar(x);
      parcial.push(x);
      salvar(false);
      console.log(`${x.numero}: ${x.resultado}${x.erro ? ` — ${x.erro}` : ""}`);
    } });
    salvar(true);
    await sessao.salvar();
    const ruins = r.filter((x) => x.resultado === "erro" || x.resultado === "incerto").length;
    console.log(`${r.length} pedido(s), ${ruins} com problema. Resultado em ${saida}`);
    return ruins ? 1 : 0;
  } finally {
    await sessao.fechar();
  }
}

main().then((c) => { process.exitCode = c; }, (e: unknown) => {
  console.error(`\n${(e as Error).message.split("\n")[0]}`);
  process.exitCode = e instanceof ErroLogin ? 3 : e instanceof ErroConfig ? 2 : 1;
});
