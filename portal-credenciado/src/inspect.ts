import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { RAIZ, carregarPortal } from "./config";

// playwright codegen com a sessão salva, para descobrir seletores já dentro do portal.
const portal = carregarPortal(path.join(RAIZ, "config"));
const estado = path.join(RAIZ, "storage-state.json");
const cli = path.join(path.dirname(require.resolve("playwright/package.json")), "cli.js");
const args = ["codegen", "--channel=chrome"];
if (fs.existsSync(estado)) args.push(`--load-storage=${estado}`);
else console.log("Sem sessão salva: rode npm run login antes, para a sua senha não aparecer no código gerado.");
console.log("Os cliques aqui valem de verdade no portal: não clique em nada que grave.");
process.exitCode = spawnSync(process.execPath, [cli, ...args, portal.areaUrl], { stdio: "inherit" }).status ?? 1;
