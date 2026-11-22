/* "Lançar no MV" — faz o exame prescrito virar pedido.

   O médico prescreve no PEP e, enquanto aquilo não vira PED_RX, o exame não
   existe para o setor: não entra na lista de execução, não recebe laudo, não é
   faturado. Agendar já lançava; mas há exame que precisa ser lançado ANTES —
   para o convênio autorizar, para o setor saber que existe —, e esperar o
   agendamento foi o que produziu a fila invisível.

   Cada exame é independente: um que falhe não impede os outros. É o contrário
   do agendamento, que é tudo-ou-nada — ali o paciente sai com todas as vagas ou
   nenhuma; aqui, cada exame que passa a existir já é ganho. */
(function () {
  "use strict";

  function avisar(tom, titulo, texto) {
    if (window.notificar) { window.notificar({ tom: tom, titulo: titulo, texto: texto || "" }); return; }
    if (typeof showToast === "function") { showToast(titulo + (texto ? " " + texto : ""), tom); return; }
    alert(titulo + (texto ? "\n\n" + texto : ""));
  }

  async function lancar(btn) {
    var qtd = parseInt(btn.dataset.qtd || "1", 10);
    var quantos = qtd === 1 ? "1 exame" : qtd + " exames";
    // Gravação no prontuário do hospital: vale confirmar. O texto diz o que vai
    // acontecer no MV, não "tem certeza?" — quem clica precisa saber o efeito.
    var pergunta = { titulo: "Gerar o pedido no MV para " + quantos + " deste paciente?",
                     texto: "O exame passa a existir para o setor executor, amarrado à "
                          + "prescrição do médico. Isso não agenda.",
                     ok: "Gerar pedido no MV", perigo: false };
    var ok = window.confirmar ? await window.confirmar(pergunta)
                              : window.confirm(pergunta.titulo + "\n\n" + pergunta.texto);
    if (!ok) { return; }

    var rotulo = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Lançando…";

    fetch("/exames/lancar_mv", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Requested-With": "fetch" },
      body: JSON.stringify({ pedido_id: btn.dataset.pedido, tipo_exame: btn.dataset.tipo })
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        var feitos = (res && res.lancados || []).length;
        if (res && res.ok) {
          avisar("ok", feitos + " exame(s) lançado(s) no MV.",
                 "Agora aparecem na lista do setor executor.");
          setTimeout(function () { window.location.reload(); }, 600);
          return;
        }
        // Parcial: o que entrou continua valendo, e a tela precisa dizer as duas
        // coisas — senão a pessoa repete o que já deu certo.
        avisar(feitos ? "aviso" : "erro",
               feitos ? feitos + " lançado(s), " + ((res.resultados || []).length - feitos) + " com problema"
                      : "Não foi possível lançar",
               (res && res.erro) || "");
        btn.disabled = false;
        btn.textContent = rotulo;
        if (feitos) { setTimeout(function () { window.location.reload(); }, 1200); }
      })
      .catch(function () {
        avisar("erro", "Falha de comunicação", "Tente novamente.");
        btn.disabled = false;
        btn.textContent = rotulo;
      });
  }

  document.addEventListener("click", function (ev) {
    var b = ev.target.closest(".js-lancar-mv");
    if (!b) { return; }
    ev.preventDefault();
    lancar(b);
  });
})();
