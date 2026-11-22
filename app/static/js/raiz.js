/* Prefixo de publicação (ex.: /sga) para o que NÃO passa pelo url_for.

   O Flask já resolve o prefixo sozinho: com SCRIPT_NAME definido, todo
   url_for sai com ele. O que não sai são os caminhos escritos à mão — 116
   fetch() no JS, além de href e action em templates — que apontam para a raiz
   do domínio e, publicados em /sga, cairiam fora da aplicação.

   Reescrever os 150 lugares seria muito mais arriscado do que centralizar
   aqui: este arquivo só age quando HÁ prefixo, e não faz nada no acesso
   direto por IP:porta.

   Trata caminhos que começam com "/" e ainda não têm o prefixo. URL absoluta
   (http://…), âncora, "mailto:" e caminho relativo passam intactos. */
(function () {
  var raiz = (window.SGA_RAIZ || '').replace(/\/$/, '');
  if (!raiz) { window.SGA_URL = function (u) { return u; }; return; }

  function comRaiz(url) {
    if (typeof url !== 'string') return url;
    if (url.charAt(0) !== '/' || url.charAt(1) === '/') return url;
    if (url === raiz || url.indexOf(raiz + '/') === 0) return url;
    return raiz + url;
  }
  window.SGA_URL = comRaiz;                // para quem precisar montar à mão

  var fetchOriginal = window.fetch;
  if (fetchOriginal) {
    window.fetch = function (entrada, opcoes) {
      if (typeof entrada === 'string') {
        entrada = comRaiz(entrada);
      } else if (entrada && typeof entrada.url === 'string'
                 && entrada.url.charAt(0) === '/') {
        entrada = new Request(comRaiz(entrada.url), entrada);
      }
      return fetchOriginal.call(this, entrada, opcoes);
    };
  }

  var abrirOriginal = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (metodo, url) {
    var args = Array.prototype.slice.call(arguments);
    args[1] = comRaiz(url);
    return abrirOriginal.apply(this, args);
  };

  /* href e action escritos à mão no HTML. Roda no DOM pronto e de novo a cada
     bloco inserido depois (a lista de solicitações e os modais chegam por JS). */
  function ajustar(raizDom) {
    var nos = (raizDom || document).querySelectorAll(
      'a[href^="/"]:not([href^="//"]), form[action^="/"]:not([action^="//"])');
    for (var i = 0; i < nos.length; i++) {
      var no = nos[i];
      var attr = no.tagName === 'FORM' ? 'action' : 'href';
      var valor = no.getAttribute(attr);
      var novo = comRaiz(valor);
      if (novo !== valor) no.setAttribute(attr, novo);
    }
  }

  document.addEventListener('DOMContentLoaded', function () {
    ajustar(document);
    new MutationObserver(function (mutacoes) {
      for (var i = 0; i < mutacoes.length; i++) {
        var add = mutacoes[i].addedNodes;
        for (var j = 0; j < add.length; j++) {
          if (add[j].nodeType === 1) ajustar(add[j]);
        }
      }
    }).observe(document.body, { childList: true, subtree: true });
  });
})();
