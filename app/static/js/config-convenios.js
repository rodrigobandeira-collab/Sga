/* =============================================================================
   SGI — Configuração de convênios
   -----------------------------------------------------------------------------
   A chave grava sozinha, sem botão de salvar: é uma escolha por linha, e um
   "Salvar" no fim da tela obrigaria a lembrar 54 decisões antes de confirmar.

   Em troca, a chave só muda de posição depois que o servidor confirma — e o
   estado exibido é o que o servidor devolveu, não o que foi clicado. Se a
   gravação falhar, a chave volta e o aviso explica; nada de mostrar ligado o
   que está desligado no banco.
============================================================================= */
(function () {
    'use strict';

    const lista = document.getElementById('convenios');
    const massa = document.querySelector('.cv-massa');
    if (!lista && !massa) return;

    async function postar(url, corpo) {
        const r = await fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(corpo),
        });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const dados = await r.json();
        if (!dados.success) throw new Error(dados.error || 'Falha ao gravar');
        return dados;
    }

    if (lista) {
        lista.addEventListener('change', async (ev) => {
            const check = ev.target.closest('.cv-check');
            if (!check) return;

            const linha = check.closest('.cv-linha');
            const cod = linha.dataset.cod;
            const desejado = check.checked;

            check.disabled = true;
            try {
                const dados = await postar('/configuracoes/convenios/alternar',
                                           { cod: cod, trazer: desejado });
                check.checked = !!dados.trazer;
                linha.classList.toggle('cv-linha--off', !dados.trazer);
            } catch (e) {
                check.checked = !desejado;
                (window.avisar || window.alert)('Não foi possível gravar: ' + e.message);
            } finally {
                check.disabled = false;
            }
        });
    }

    if (massa) {
        massa.addEventListener('click', async (ev) => {
            const botao = ev.target.closest('[data-massa]');
            if (!botao) return;

            const trazer = botao.dataset.massa === '1';
            const busca = massa.dataset.q || '';
            const alvo = busca ? `os convênios da busca “${busca}”` : 'TODOS os convênios';
            const acao = trazer ? 'passem a trazer' : 'deixem de trazer';

            const ok = window.confirmar
                ? await window.confirmar(`Fazer com que ${alvo} ${acao} solicitações?`)
                : true;
            if (!ok) return;

            botao.disabled = true;
            try {
                await postar('/configuracoes/convenios/todos', { trazer: trazer, q: busca });
                // Recarrega em vez de mexer em cada linha: os contadores do
                // topo e o filtro "só os ocultos" também mudaram.
                window.location.reload();
            } catch (e) {
                (window.avisar || window.alert)('Não foi possível gravar: ' + e.message);
                botao.disabled = false;
            }
        });
    }
})();
