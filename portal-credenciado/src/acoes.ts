import fs from "node:fs";
import type { Dialog, Frame, Page } from "playwright";
import { ErroConfig, type Fluxo, type Item, type Passo } from "./config";
import { ErroLogin, type Sessao } from "./sessao";

export interface Resultado {
  numero: string;
  novoStatus?: string;
  /** incerto = o salvar foi acionado e não deu para confirmar: conferir no portal, nunca repetir sozinho. */
  resultado: "ok" | "nao_encontrado" | "erro" | "incerto";
  dados?: unknown;
  erro?: string;
  em: string;
}

const espera = (ms: number) => new Promise((r) => setTimeout(r, ms));
const curto = (e: unknown) => (e as Error).message.split("\n")[0]!.slice(0, 300);
const texto = (v: string, item: Item) =>
  v.replace(/\{\{(numero|novoStatus)\}\}/g, (_m, k: "numero" | "novoStatus") => item[k] ?? "");

async function alvo(pg: Page, passo: Passo): Promise<Page | Frame> {
  if (!passo.quadro) return pg;
  const fim = Date.now() + (passo.tempoMs ?? 30_000);
  do {
    // Caminho, e não a URL inteira: a página que carrega o iframe leva o endereço dele nos parâmetros.
    const f = pg.frames().find((x) => {
      try { return new URL(x.url()).pathname.includes(passo.quadro!); } catch { return false; }
    });
    if (f) return f;
    await espera(300);
  } while (Date.now() < fim);
  throw new Error(`a tela ${passo.quadro} não abriu`);
}

const chamada = (arquivo: string, item: Item) => {
  // Tira os comentários do topo: o que sobra é a expressão da função.
  const codigo = fs.readFileSync(arquivo, "utf8").replace(/^(\s*\/\/[^\n]*\n)+/, "").trim().replace(/;$/, "");
  return `(${codigo})(${JSON.stringify(item)})`;
};

/** Número só bate inteiro: "2345678" não pode aceitar a tela do pedido 12345678. */
const procurado = (v: string) => (/^\d+$/.test(v) ? new RegExp(`(?<!\\d)${v}(?!\\d)`) : v);

interface Andamento { antesDeConfirmar: () => void; confirmou: boolean; dados?: unknown; naoEncontrado?: boolean }

async function executar(pg: Page, passo: Passo, item: Item, a: Andamento): Promise<void> {
  const tempo = passo.tempoMs ?? 30_000;
  if (passo.acao === "navegar") {
    await pg.goto(texto(passo.url, item), { waitUntil: "domcontentloaded", timeout: Math.max(tempo, 60_000) });
    return;
  }
  if (passo.acao === "ler") {
    const fim = Date.now() + tempo;
    let ultimo = "";
    do {
      try {
        const f = await alvo(pg, { ...passo, tempoMs: 1000 });
        const r = (await f.evaluate(chamada(passo.arquivo, item))) as { pronto: boolean; dados?: unknown };
        if (r?.pronto) {
          a.dados = r.dados ?? undefined;
          a.naoEncontrado = r.dados == null;
          return;
        }
      } catch (e) {
        ultimo = curto(e); // a tela está recarregando
      }
      await espera(500);
    } while (Date.now() < fim);
    throw new Error(`o portal não respondeu à consulta${ultimo ? ` (${ultimo})` : ""}`);
  }
  const f = await alvo(pg, passo);
  const confirma = "confirma" in passo && passo.confirma === true;
  const dialogo = "aceitarDialogo" in passo && passo.aceitarDialogo === true;
  const aceitar = (d: Dialog) => void d.accept().catch(() => undefined);
  if (dialogo) { pg.off("dialog", recusar); pg.on("dialog", aceitar); }
  try {
    if (passo.acao === "executar") {
      if (confirma) { a.antesDeConfirmar(); a.confirmou = true; }
      await f.evaluate(chamada(passo.arquivo, item));
      return;
    }
    const el = f.locator(passo.seletor);
    switch (passo.acao) {
      case "clicar":
        if (confirma) {
          await el.click({ timeout: tempo, trial: true }); // botão pronto? Falha aqui ainda não gravou nada
          a.antesDeConfirmar();
          a.confirmou = true;
        }
        await el.click({ timeout: tempo });
        break;
      case "preencher": await el.fill(texto(passo.valor, item), { timeout: tempo }); break;
      case "selecionar": await el.selectOption({ label: texto(passo.valor, item) }, { timeout: tempo }); break;
      case "esperar": await el.first().waitFor({ state: "visible", timeout: tempo }); break;
      case "conferirTexto": await el.filter({ hasText: procurado(texto(passo.contem, item)) }).first().waitFor({ state: "visible", timeout: tempo }); break;
    }
  } finally {
    if (dialogo) { pg.off("dialog", aceitar); pg.on("dialog", recusar); }
  }
}

/** Nenhum confirm() do portal é aceito, a não ser no passo com "aceitarDialogo". */
function recusar(d: Dialog): void { void d.dismiss().catch(() => undefined); }

export interface OpcoesRodada {
  tentativas?: number;
  esperaBaseMs?: number;
  /** Chamado logo antes do clique que salva: anota o "incerto", para uma queda aqui não virar gravação em dobro. */
  antesDeConfirmar?: (r: Resultado) => void;
  aoConcluir?: (r: Resultado) => void;
}

/** Roda o fluxo para cada pedido, com novas tentativas e novo login se a sessão cair no meio. */
export async function rodar(sessao: Sessao, fluxo: Fluxo, itens: Item[], op: OpcoesRodada = {}): Promise<Resultado[]> {
  const pg = sessao.pagina;
  const tentativas = op.tentativas ?? 3;
  const out: Resultado[] = [];
  let preparado = false;
  let quedas = 0;
  pg.on("dialog", recusar);
  try {
    for (const item of itens) {
      const fechar = (r: Omit<Resultado, "numero" | "novoStatus" | "em">) => {
        const x: Resultado = { ...item, ...r, em: new Date().toISOString() };
        out.push(x);
        op.aoConcluir?.(x);
      };
      for (let n = 1; ; n++) {
        const a: Andamento = { confirmou: false, antesDeConfirmar: () =>
          op.antesDeConfirmar?.({ ...item, resultado: "incerto", erro: "interrompido durante a gravação", em: new Date().toISOString() }) };
        let falha: unknown;
        try {
          if (!preparado) {
            for (const p of fluxo.preparar) await executar(pg, p, item, a);
            preparado = true;
          }
          for (const p of fluxo.passos) await executar(pg, p, item, a);
        } catch (e) {
          falha = e;
        }
        // Fora do try: erro ao gravar o arquivo local não pode parecer erro do portal.
        if (!falha) {
          // Quem grava recomeça de tela limpa: a mensagem de sucesso deste pedido não pode valer para o próximo.
          if (fluxo.grava) preparado = false;
          fechar(a.naoEncontrado ? { resultado: "nao_encontrado" } : { resultado: "ok", ...(a.dados ? { dados: a.dados } : {}) });
          break;
        }
        preparado = false;
        if (a.confirmou) {
          fechar({ resultado: "incerto", erro: `o salvar foi acionado, mas não veio a confirmação: ${curto(falha)}. Confira no portal.` });
          if (pg.isClosed()) throw falha;
          break;
        }
        if (falha instanceof ErroConfig || pg.isClosed()) throw falha;
        // Portal fora do ar conta como tentativa, e não como sessão caída.
        try {
          if (!(await sessao.sessaoValida()) && quedas < 2) {
            quedas++;
            console.log("A sessão caiu; entrando de novo.");
            await sessao.garantir();
            n--;
            continue;
          }
        } catch (e) {
          if (e instanceof ErroLogin || pg.isClosed()) throw e;
        }
        if (n >= tentativas) {
          fechar({ resultado: "erro", erro: curto(falha) });
          break;
        }
        await espera((op.esperaBaseMs ?? 2000) * 2 ** (n - 1));
      }
    }
  } finally {
    pg.off("dialog", recusar);
  }
  return out;
}
