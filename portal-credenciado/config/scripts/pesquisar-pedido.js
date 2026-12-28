// Só pesquisa: preenche o Nº do pedido e chama reexecute(). A tela tem botões que gravam; nenhum é chamado.
({ numero }) => {
  document.getElementById("num_pedido").value = numero;
  window.__sgi_antiga = 1; // marca a página atual, para a leitura saber quando a nova chegou
  setTimeout(() => window.reexecute(), 0);
}
