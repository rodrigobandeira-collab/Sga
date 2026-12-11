/* Scroll infinito da listagem.
   O sentinela guarda a URL da próxima página; ao entrar na viewport,
   busca o parcial (só os itens) e concatena no #lista. */
(function () {
  var anterior = null;
  // Também é chamado depois que a busca troca a lista sem recarregar a página
  // (window.sgaScrollInfinito): o sentinela é outro, e o observador do antigo
  // precisa ser desligado.
function iniciar() {
  if (anterior) { anterior.disconnect(); anterior = null; }
  var lista = document.getElementById('lista');
  var sentinel = document.getElementById('scroll-sentinel');
  if (!lista || !sentinel) return;

  var spinner = sentinel.querySelector('.spinner');
  var label = sentinel.querySelector('.scroll-status__label');
  var loading = false;

  // "guias" estava fixo no texto, e a fila de exames conta PEDIDOS. O sentinela
  // diz o substantivo em data-rotulo; sem o atributo, segue "guias".
  var rotulo = sentinel.dataset.rotulo || 'guias';

  function setLabel() {
    var loaded = parseInt(sentinel.dataset.loaded, 10);
    var total = parseInt(sentinel.dataset.total, 10);
    label.textContent = loaded >= total
      ? 'Fim da lista · ' + loaded + ' de ' + total + ' ' + rotulo
      : loaded + ' de ' + total + ' ' + rotulo;
  }

  function load() {
    var next = sentinel.dataset.nextUrl;
    if (loading || !next) return;
    loading = true;
    spinner.hidden = false;
    label.textContent = 'Carregando mais ' + rotulo + '…';

    fetch(next, { headers: { 'X-Partial': '1' }, credentials: 'same-origin' })
      .then(function (r) {
        if (!r.ok) throw new Error(r.status);
        sentinel.dataset.nextUrl = r.headers.get('X-Next-Url') || '';
        return r.text();
      })
      .then(function (html) {
        var tmp = document.createElement('div');
        tmp.innerHTML = html;
        var added = tmp.children.length;
        while (tmp.firstElementChild) lista.appendChild(tmp.firstElementChild);
        sentinel.dataset.loaded = parseInt(sentinel.dataset.loaded, 10) + added;
        loading = false;
        spinner.hidden = true;
        setLabel();
        // Os itens novos precisam entrar no filtro de tela que já estava
        // aplicado; sem este aviso eles apareceriam ignorando a busca.
        document.dispatchEvent(new CustomEvent('sga:itens-carregados'));
        if (!sentinel.dataset.nextUrl) io.disconnect();
      })
      .catch(function () {
        loading = false;
        spinner.hidden = true;
        label.innerHTML = 'Não foi possível carregar. <button type="button" class="link-btn" id="retry">Tentar de novo</button>';
        var retry = document.getElementById('retry');
        if (retry) retry.addEventListener('click', load);
      });
  }

  var io = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) { if (e.isIntersecting) load(); });
  }, { rootMargin: '240px' });

  io.observe(sentinel);
  anterior = io;
  setLabel();
}
  window.sgaScrollInfinito = iniciar;
  iniciar();
})();
