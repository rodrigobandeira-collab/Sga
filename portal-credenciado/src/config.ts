import fs from "node:fs";
import path from "node:path";

export const RAIZ = path.resolve(__dirname, "..");

/** Configuração ou entrada errada: não adianta tentar de novo. */
export class ErroConfig extends Error {}

export interface PortalConfig {
  nome: string;
  loginUrl: string;
  areaUrl: string;
  esperaHumanoSegundos: number;
  loggedInSelector: string;
  loggedOutSelector: string;
  /** Trecho do endereço para onde o portal manda quem não está logado. */
  loggedOutUrl?: string;
  /** true = sempre espera uma pessoa; false = só se o captcha aparecer na tela. */
  exigeCaptcha: boolean;
  selectors: Record<string, string>;
}

interface Base { quadro?: string; tempoMs?: number }
export type Passo = Base & (
  | { acao: "navegar"; url: string }
  | { acao: "clicar"; seletor: string; confirma?: boolean; aceitarDialogo?: boolean }
  | { acao: "preencher" | "selecionar"; seletor: string; valor: string }
  | { acao: "esperar"; seletor: string }
  | { acao: "conferirTexto"; seletor: string; contem: string }
  | { acao: "executar"; arquivo: string; confirma?: boolean; aceitarDialogo?: boolean }
  | { acao: "ler"; arquivo: string }
);

export interface Fluxo { descricao?: string; grava: boolean; preparar: Passo[]; passos: Passo[] }
export interface AcoesConfig { fluxoPadrao: string; fluxos: Record<string, Fluxo> }
export interface Item { numero: string; novoStatus?: string }

const CAMPOS: Record<Passo["acao"], string[]> = {
  navegar: ["url"], clicar: ["seletor"], preencher: ["seletor", "valor"], selecionar: ["seletor", "valor"],
  esperar: ["seletor"], conferirTexto: ["seletor", "contem"], executar: ["arquivo"], ler: ["arquivo"],
};

export function lerJson<T>(arquivo: string): T {
  let texto: string;
  try {
    texto = fs.readFileSync(arquivo, "utf8").replace(/^\uFEFF/, "");
  } catch {
    throw new ErroConfig(`Arquivo não encontrado: ${arquivo}`);
  }
  try {
    return JSON.parse(texto) as T;
  } catch (e) {
    throw new ErroConfig(`JSON inválido em ${arquivo}: ${(e as Error).message}`);
  }
}

export function carregarPortal(dir: string): PortalConfig {
  const p = lerJson<PortalConfig>(path.join(dir, "portal.json"));
  for (const k of ["nome", "loginUrl", "areaUrl", "loggedInSelector", "loggedOutSelector"] as const)
    if (typeof p[k] !== "string" || !p[k]) throw new ErroConfig(`portal.json: falta "${k}"`);
  for (const k of ["usuario", "senha", "entrar", "recaptcha"])
    if (!p.selectors?.[k]) throw new ErroConfig(`portal.json: falta selectors.${k}`);
  if (typeof p.exigeCaptcha !== "boolean") throw new ErroConfig("portal.json: informe exigeCaptcha: true ou false");
  if (!(p.esperaHumanoSegundos > 0)) throw new ErroConfig("portal.json: esperaHumanoSegundos deve ser maior que zero");
  return p;
}

/** "@nome" vira o seletor (ou a URL) de portal.json, para nenhum seletor ficar espalhado. */
export function resolver(valor: string, portal: PortalConfig): string {
  if (!valor.startsWith("@")) return valor;
  const nome = valor.slice(1);
  const v = nome === "areaUrl" || nome === "loginUrl" ? portal[nome] : portal.selectors[nome];
  if (!v) throw new ErroConfig(`portal.json não tem "${nome}"`);
  if (v === "PREENCHER") throw new ErroConfig(`O seletor "${nome}" ainda não foi preenchido em config/portal.json (use npm run inspect)`);
  return v;
}

export function carregarFluxo(dir: string, portal: PortalConfig, nome?: string): { nome: string; fluxo: Fluxo } {
  const a = lerJson<AcoesConfig>(path.join(dir, "actions.json"));
  const n = nome ?? a.fluxoPadrao;
  const fluxo = a.fluxos?.[n];
  if (!fluxo) throw new ErroConfig(`actions.json não tem o fluxo "${n}"`);
  if (typeof fluxo.grava !== "boolean") throw new ErroConfig(`${n}: informe "grava": true ou false`);
  const validar = (p: Passo): Passo => {
    const campos = CAMPOS[p.acao];
    if (!campos) throw new ErroConfig(`${n}: ação desconhecida "${p.acao}"`);
    const r = { ...p } as Record<string, unknown>;
    for (const c of campos) {
      if (typeof r[c] !== "string" || !r[c]) throw new ErroConfig(`${n}/${p.acao}: falta "${c}"`);
      if (c === "seletor" || c === "url") r[c] = resolver(r[c] as string, portal);
      if (c === "arquivo") {
        r[c] = path.resolve(dir, r[c] as string);
        if (!fs.existsSync(r[c] as string)) throw new ErroConfig(`${n}: não achei ${r[c] as string}`);
      }
    }
    return r as unknown as Passo;
  };
  const pronto: Fluxo = { ...fluxo, preparar: (fluxo.preparar ?? []).map(validar), passos: (fluxo.passos ?? []).map(validar) };
  if (!pronto.passos.length) throw new ErroConfig(`${n}: sem passos`);
  const confirma = (p: Passo) => "confirma" in p && p.confirma === true;
  if (pronto.preparar.some(confirma)) throw new ErroConfig(`${n}: "confirma" só pode ficar em passos`);
  const quantos = pronto.passos.filter(confirma).length;
  if (fluxo.grava && quantos !== 1) throw new ErroConfig(`${n}: fluxo que grava precisa de exatamente um passo com "confirma": true`);
  if (!fluxo.grava && quantos) throw new ErroConfig(`${n}: tem passo que confirma, então "grava" precisa ser true`);
  return { nome: n, fluxo: pronto };
}

export function carregarItens(arquivo: string, fluxo: Fluxo): Item[] {
  const lista = lerJson<unknown>(arquivo);
  if (!Array.isArray(lista) || !lista.length) throw new ErroConfig(`${arquivo}: esperada uma lista com pelo menos um pedido`);
  const usaStatus = JSON.stringify(fluxo.passos).includes("{{novoStatus}}");
  const vistos = new Set<string>();
  return lista.map((x: { numero?: unknown; novoStatus?: unknown }, i) => {
    const numero = String(x?.numero ?? "").trim();
    if (!/^\d{1,20}$/.test(numero)) throw new ErroConfig(`${arquivo}, item ${i + 1}: "numero" deve ter só dígitos`);
    if (vistos.has(numero)) throw new ErroConfig(`${arquivo}: o pedido ${numero} aparece mais de uma vez`);
    vistos.add(numero);
    const novoStatus = typeof x.novoStatus === "string" ? x.novoStatus.trim() : "";
    if (usaStatus && !novoStatus) throw new ErroConfig(`${arquivo}, pedido ${numero}: falta "novoStatus"`);
    return novoStatus ? { numero, novoStatus } : { numero };
  });
}
