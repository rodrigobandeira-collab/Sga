/* Painel por etapa: recolher filtros, tela cheia e atualização automática.

   A tela cheia é feita para ficar aberta numa TV. Por isso ela se atualiza
   sozinha — e recarregando SÓ o miolo (#etapas), nunca a página:
   `location.reload()` derruba o fullscreen, e o navegador só devolve o modo
   depois de um gesto do usuário, que num painel de parede não existe.

   O miolo vem de painel.etapas_cards, que roda os mesmos cálculos da página
   (ver _dados_etapas) com os filtros já embutidos em data-cards-url. */
(function () {
  var filtros = document.getElementById('filtros');
  var toggle = document.getElementById('toggle-filtros');
  if (toggle && filtros) {
    toggle.addEventListener('click', function () {
      var oculto = filtros.hasAttribute('hidden');
      if (oculto) { filtros.removeAttribute('hidden'); toggle.textContent = 'Ocultar filtros'; }
      else { filtros.setAttribute('hidden', ''); toggle.textContent = 'Filtros'; }
    });
  }

  var etapas = document.getElementById('etapas');
  var abrir = document.getElementById('btn-fullscreen');
  if (!etapas || !abrir) return;

  var INTERVALO_MS = 60000;   // um minuto: os números não mudam mais rápido
  var timer = null;
  var buscando = false;

  // ---------------------------------------------------------------- atualizar
  function repintarContadores(barra) {
    if (!barra) return;
    var total = document.getElementById('pc-total');
    var atras = document.getElementById('pc-atrasadas');
    if (total) total.textContent = barra.getAttribute('data-total') || total.textContent;
    if (atras) atras.textContent = barra.getAttribute('data-atrasadas') || atras.textContent;
  }

  function marcarVivo() {
    var live = document.getElementById('painel-live');
    if (!live) return;
    live.hidden = false;
    var hora = document.getElementById('painel-live-hora');
    if (hora) {
      var agora = new Date();
      hora.textContent =
        String(agora.getHours()).padStart(2, '0') + ':' +
        String(agora.getMinutes()).padStart(2, '0');
    }
    // Reinicia a animação do ponto: sem remover e readicionar a classe, o
    // navegador ignora o segundo disparo e o ponto só pisca uma vez.
    live.classList.remove('is-batendo');
    void live.offsetWidth;
    live.classList.add('is-batendo');
  }

  function atualizar() {
    if (buscando) return;                       // rede lenta: não empilha
    var url = etapas.getAttribute('data-cards-url');
    if (!url) return;
    buscando = true;
    fetch(window.SGA_URL ? window.SGA_URL(url) : url,
          { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.ok ? r.text() : null; })
      .then(function (html) {
        if (html === null) return;              // erro: mantém o que está na tela
        // Sessão expirada devolve a tela de login com status 200 (é um
        // redirecionamento seguido pelo fetch). Sem esta checagem, o painel da
        // parede amanheceria exibindo o formulário de entrada.
        if (html.indexOf('etapas__fsbar') === -1) return;
        etapas.innerHTML = html;
        repintarContadores(etapas.querySelector('.etapas__fsbar'));
        marcarVivo();
      })
      .catch(function () { /* queda de rede não pode apagar o painel */ })
      .then(function () { buscando = false; });
  }

  function ligarAtualizacao() {
    if (timer) return;
    timer = setInterval(function () {
      // Aba escondida não desenha nada; buscar seria gastar banco à toa. Ao
      // voltar, o visibilitychange abaixo atualiza na hora.
      if (!document.hidden) atualizar();
    }, INTERVALO_MS);
    marcarVivo();
  }

  function desligarAtualizacao() {
    if (timer) { clearInterval(timer); timer = null; }
    var live = document.getElementById('painel-live');
    if (live) live.hidden = true;
  }

  document.addEventListener('visibilitychange', function () {
    if (!document.hidden && timer) atualizar();
  });

  // ---------------------------------------------------------------- tela cheia
  function entrar() {
    document.body.classList.add('is-fullpanel');
    if (document.documentElement.requestFullscreen) {
      document.documentElement.requestFullscreen().catch(function () {});
    }
    ligarAtualizacao();
  }
  function fechar() {
    document.body.classList.remove('is-fullpanel');
    if (document.fullscreenElement && document.exitFullscreen) {
      document.exitFullscreen().catch(function () {});
    }
    desligarAtualizacao();
  }

  abrir.addEventListener('click', entrar);

  // Delegação: o botão de sair vive DENTRO do miolo, que é trocado a cada
  // atualização — um listener preso ao elemento morreria na primeira troca.
  document.addEventListener('click', function (e) {
    if (e.target.closest && e.target.closest('#btn-sair-fullscreen')) fechar();
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') fechar();
  });
  document.addEventListener('fullscreenchange', function () {
    if (!document.fullscreenElement) {
      document.body.classList.remove('is-fullpanel');
      desligarAtualizacao();
    }
  });
})();
