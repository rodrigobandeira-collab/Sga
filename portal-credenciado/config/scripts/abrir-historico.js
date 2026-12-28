// Abre Autorização › Histórico de Pedido pela função do próprio menu do portal.
() => {
  const a = document.querySelector("a[data-href*='atd0021a.asp?ind_forma_abertura=H']");
  if (!a) throw new Error("menu Histórico de Pedido não encontrado");
  window.abrirLink(a.getAttribute("data-href"), "Histórico de Pedido");
}
