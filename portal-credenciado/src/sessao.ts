import fs from "node:fs";
import path from "node:path";
import { chromium, type BrowserContext, type Page } from "playwright";
import type { PortalConfig } from "./config";

/** A sessão caiu e ninguém está aí (ou não deu tempo) para marcar o captcha. */
export class ErroLogin extends Error {}

export interface OpcoesSessao {
  perfil: string;
  estado: string;
  usuario: string;
  senha: string;
  semHumano?: boolean;
  /** Só os testes trocam (navegador sem tela, contra um portal falso local). */
  lancar?: Parameters<typeof chromium.launchPersistentContext>[1];
}

type Estado = Awaited<ReturnType<BrowserContext["storageState"]>>;
const espera = (ms: number) => new Promise((r) => setTimeout(r, ms));

export class Sessao {
  private constructor(readonly ctx: BrowserContext, readonly pagina: Page,
                      private readonly portal: PortalConfig, private readonly op: OpcoesSessao) {}

  static async abrir(portal: PortalConfig, op: OpcoesSessao): Promise<Sessao> {
    fs.mkdirSync(op.perfil, { recursive: true, mode: 0o700 });
    let ctx: BrowserContext;
    try {
      ctx = await chromium.launchPersistentContext(op.perfil, op.lancar ?? {
        headless: false, channel: "chrome", viewport: null, args: ["--start-maximized"],
      });
    } catch (e) {
      throw new Error(`Não consegui abrir o Chrome. Feche a janela da automação, se já houver uma aberta, e confira se o Chrome está instalado. (${(e as Error).message.split("\n")[0]})`);
    }
    return new Sessao(ctx, ctx.pages()[0] ?? (await ctx.newPage()), portal, op);
  }

  /** Logado = loggedInSelector presente E loggedOutSelector ausente, na página atual. */
  async isLoggedIn(): Promise<boolean> {
    try {
      const [dentro, fora] = await Promise.all([
        this.pagina.locator(this.portal.loggedInSelector).count(), this.pagina.locator(this.portal.loggedOutSelector).count(),
      ]);
      return dentro > 0 && fora === 0;
    } catch {
      return false; // a página está navegando
    }
  }

  /** Abre a área logada: true = logado, false = o portal mostrou que não está. Sem resposta clara (portal fora do
   *  ar), dá erro: não é sessão vencida e não pode apagar os cookies nem chamar alguém para logar à toa. */
  async sessaoValida(limiteMs = 20_000): Promise<boolean> {
    const { portal, pagina } = this;
    const r = await pagina.goto(portal.areaUrl, { waitUntil: "domcontentloaded", timeout: 60_000 });
    if (r && r.status() >= 500) throw new Error(`o portal está fora do ar (HTTP ${r.status()})`);
    const fim = Date.now() + limiteMs;
    do {
      if (await this.isLoggedIn()) return true;
      if (portal.loggedOutUrl && pagina.url().includes(portal.loggedOutUrl)) return false;
      if (await pagina.locator(portal.loggedOutSelector).count().catch(() => 0)) return false;
      await espera(300);
    } while (Date.now() < fim);
    throw new Error("o portal não abriu nem a área logada nem o login");
  }

  /** Garante a sessão: a do perfil; senão a do storage-state.json; senão, login com uma pessoa no captcha. */
  async garantir(): Promise<void> {
    if (await this.sessaoValida()) return this.salvar();
    // O Chrome não guarda no perfil os cookies "de sessão": por isso a cópia vale também com o perfil já usado.
    if (await this.restaurar()) {
      if (await this.sessaoValida()) {
        console.log("Sessão restaurada do storage-state.json.");
        return this.salvar();
      }
      await this.ctx.clearCookies(); // cópia vencida: não pode atrapalhar o login novo
    }
    if (this.op.semHumano) throw new ErroLogin("A sessão expirou. Rode npm run login com uma pessoa na frente do computador.");
    await this.login();
    await this.salvar();
  }

  private async login(): Promise<void> {
    if (!this.op.usuario || !this.op.senha) throw new ErroLogin("Preencha PORTAL_USUARIO e PORTAL_SENHA no .env.");
    const { pagina, portal } = this;
    const s = portal.selectors;
    await pagina.goto(portal.loginUrl, { waitUntil: "domcontentloaded", timeout: 60_000 });
    try {
      await pagina.locator(s.usuario!).fill(this.op.usuario);
      await pagina.locator(s.senha!).fill(this.op.senha);
    } catch {
      throw new Error("a tela de login não ficou pronta"); // a mensagem original do Playwright traz a senha
    }
    // O widget do captcha é montado por script, depois da página.
    const captcha = portal.exigeCaptcha || await pagina.locator(s.recaptcha!).first().waitFor({ state: "attached", timeout: 5_000 }).then(() => true, () => false);
    if (captcha) {
      // O código NUNCA toca no captcha nem envia o formulário: quem faz as duas coisas é a pessoa.
      await pagina.bringToFront();
      const linha = "=".repeat(68);
      console.log(`\x07\n${linha}\n  AÇÃO NECESSÁRIA na janela do Chrome — ${portal.nome}\n` +
        `  1. Marque "Não sou um robô"   2. Clique em ENTRAR\n  Aguardando até ${portal.esperaHumanoSegundos} segundos...\n${linha}\n`);
    } else {
      await pagina.locator(s.entrar!).click();
    }
    const fim = Date.now() + (captcha ? portal.esperaHumanoSegundos : 45) * 1000;
    while (Date.now() < fim) {
      if (pagina.isClosed()) throw new ErroLogin("A janela do portal foi fechada antes do login.");
      if (await this.isLoggedIn()) {
        console.log("Login confirmado.");
        return;
      }
      await espera(1000);
    }
    // Uma tentativa por vez: repetir senha errada sozinho poderia bloquear o usuário.
    throw new ErroLogin(captcha ? "O login não foi concluído no tempo. Rode de novo quando houver alguém no computador."
      : "O portal não aceitou o login. Confira usuário e senha antes de tentar de novo.");
  }

  /** Guarda a cópia da sessão. Vale como a senha: só o dono do arquivo lê. */
  async salvar(): Promise<void> {
    const tmp = `${this.op.estado}.tmp`;
    const estado = await this.ctx.storageState();
    fs.writeFileSync(tmp, JSON.stringify(estado), { mode: 0o600 });
    fs.renameSync(tmp, this.op.estado);
  }

  private async restaurar(): Promise<boolean> {
    let e: Estado;
    try {
      e = JSON.parse(fs.readFileSync(this.op.estado, "utf8")) as Estado;
      if (!e.cookies?.length && !e.origins?.length) return false;
      await this.ctx.addCookies(e.cookies ?? []);
    } catch {
      if (fs.existsSync(this.op.estado)) console.warn(`${path.basename(this.op.estado)} ilegível; ignorado.`);
      return false;
    }
    for (const o of e.origins ?? []) {
      // Página vazia servida aqui mesmo: grava o localStorage da origem sem acessar o site.
      const pg = await this.ctx.newPage();
      try {
        await pg.route("**/*", (r) => r.fulfill({ contentType: "text/html", body: "<html></html>" }));
        await pg.goto(o.origin);
        await pg.evaluate((itens) => itens.forEach((i) => localStorage.setItem(i.name, i.value)), o.localStorage);
      } finally {
        await pg.close();
      }
    }
    return true;
  }

  async fechar(): Promise<void> {
    await this.ctx.close().catch(() => undefined);
  }
}
