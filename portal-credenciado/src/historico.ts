import type { Item } from "./config";
import type { Resultado } from "./acoes";

/** Só o ÚLTIMO registro do pedido conta: ele pode voltar, de propósito, a um status que já teve. */
const ultimo = (h: Resultado[], numero: string) => h.findLastIndex((x) => x.numero === numero);

export function jaGravado(h: Resultado[], item: Item): boolean {
  const u = h[ultimo(h, item.numero)];
  return !!u && (u.novoStatus ?? "") === (item.novoStatus ?? "");
}

/** O "incerto" anotado antes de salvar dá lugar à resposta definitiva; o resto do histórico fica. */
export function registrar(h: Resultado[], x: Resultado): void {
  const i = ultimo(h, x.numero);
  if (i >= 0 && h[i]!.resultado === "incerto" && jaGravado(h, x)) h[i] = x;
  else h.push(x);
}
