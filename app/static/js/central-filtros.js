/* Trocar o recurso recarrega o filtro de médicos.

   A lista de médicos é montada no servidor a partir das agendas daquele
   recurso. Sem este envio automático, quem escolhesse o aparelho continuaria
   vendo no segundo select os médicos do aparelho anterior até clicar em "Ver" —
   e escolheria um nome que não atende ali. */
(function () {
  document.addEventListener('change', function (ev) {
    const sel = ev.target;
    if (!sel.matches || !sel.matches('select[name="recurso"]')) return;
    const form = sel.closest('form.filters');
    if (!form) return;
    // O médico selecionado é do recurso antigo: quem decide o novo é o
    // servidor, que conhece a lista deste aparelho.
    const medico = form.querySelector('select[name="prestador"]');
    if (medico) medico.value = '';
    form.submit();
  });
})();
