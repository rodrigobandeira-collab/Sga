// ======================================================
// 🔹 Carregar lembretes do servidor
// ======================================================
async function carregarLembretes() {
  try {
    const resp = await fetch("/lembretes/ativos");
    const data = await resp.json();
    if (!data.success) return [];
    return data.lembretes || [];
  } catch (e) {
    console.warn("❌ Erro ao carregar lembretes:", e);
    return [];
  }
}

// ======================================================
// 🔔 Atualização dos lembretes (CORRETA — usando timestamp do banco)
// ======================================================
async function atualizarCardsLembretes() {
  const lembretes = await carregarLembretes();
  const agora = Date.now(); // timestamp local (ms)

  // Remove estados antigos
  document.querySelectorAll(".card").forEach(c => c.classList.remove("lembrete-ativo"));
  document.querySelectorAll(".btn-lembrete").forEach(b => b.classList.remove("ativo", "definido"));

  for (const l of lembretes) {

    // ======================================================
    // 🔥 Conversão correta — sempre usar timestamp (l.ts)
    // ======================================================
    const dt = l.ts ? l.ts * 1000 : null; // converte para ms

    if (!dt) {
      console.warn("❌ Lembrete sem timestamp:", l);
      continue;
    }

    // Localiza o card correspondente
    let card = [...document.querySelectorAll(".card")].find(c =>
      String(c.dataset.solicitacao).trim() === String(l.SolicitacaoID).trim()
    );
    if (!card && dt <= agora) {
      // tenta carregar do backend quando não está no DOM
      const cardInfo = await obterCardAlerta(l);
      if (!cardInfo || !cardInfo.card) {
        continue;
      }
      const statusCard = String(cardInfo.statusId || "");
      const statusAtivo = obterStatusAtivo();
      if (statusAtivo && statusCard && statusCard !== statusAtivo) {
        // Não insere no tab errado; cria toast para navegar
        if (typeof criarToast === "function") {
          criarToast(
            `🔔 ${l.Mensagem || "Lembrete ativo!"} — ${cardInfo.nomePaciente || ""}`,
            () => {
              navegarParaStatus(statusCard, l);
            }
          );
        } else {
          criarToastComMenu(
            `🔔 ${l.Mensagem || "Lembrete ativo!"} — ${cardInfo.nomePaciente || ""}`,
            l
          );
        }
        continue;
      }
      inserirCardPorDuracao(cardInfo.card);
      card = cardInfo.card;
    }
    if (!card) continue;

    const btn = card.querySelector(".btn-lembrete");
    if (!btn) continue;

    const chegouHora = dt <= agora;

    // ======================================================
    // 🔥 CHEGOU A HORA — alerta + piscar + som + TOAST CLICÁVEL
    // ======================================================
    if (chegouHora) {

      // Só ativa se ainda não estiver ativo
      if (!card.classList.contains("lembrete-ativo")) {
        card.classList.add("lembrete-ativo");

        const nomePaciente = card.dataset.paciente
          ? card.dataset.paciente.replace(/\b\w/g, c => c.toUpperCase())
          : "";

        // --- TOAST CLICÁVEL COM MENU RÁPIDO ---
        criarToastComMenu(
          `🔔 ${l.Mensagem || "Lembrete ativo!"} — ${nomePaciente}`,
          l
        );

        // --- SOM ---
        const audio = new Audio("/static/sounds/alert.mp3");
        audio.play().catch(err => {
          console.warn("⚠️ Som bloqueado até interação do usuário:", err.message);
        });

        // Ordem dos cards vem do backend (duração menor → maior). Não reordenar.
      }

      // Prepara botão com clique direto para ações rápidas
      btn.classList.add("ativo");
      btn.textContent = "Reagendar / Desativar";
      btn.dataset.lembrete = l.DataHora;
      btn.dataset.lembreteid = l.LembreteID;
      btn.dataset.mensagem = l.Mensagem || "";
      
      // Adiciona evento de clique no card para abrir menu rápido
      if (!card.dataset.lembreteClickHandler) {
        card.dataset.lembreteClickHandler = "true";
        card.addEventListener("click", (e) => {
          // Não abre menu se clicou em botão ou link
          if (e.target.closest("a, button, .btn-lembrete")) return;
          abrirMenuRapidoLembrete(l, card);
        });
      }
    }

    // ======================================================
    // 🕒 LEMBRETE AGENDADO PARA O FUTURO
    // ======================================================
    else {
      const dtObj = new Date(dt);

      const horaFormatada = dtObj.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      const dataFormatada = dtObj.toLocaleDateString("pt-BR", {
        day: "2-digit",
        month: "2-digit",
        year: "numeric"
      });

      btn.classList.add("definido");
      btn.textContent = "Lembrete agendado";
      btn.title = `Agendado para ${dataFormatada} às ${horaFormatada}`;
      btn.dataset.lembrete = l.DataHora;
      btn.dataset.lembreteid = l.LembreteID;
      btn.dataset.mensagem = l.Mensagem || "";

      // Badge no card
      if (!card.querySelector(".badge-lembrete")) {
        const badge = document.createElement("span");
        badge.className = "badge-lembrete";
        badge.textContent = "🔔";
        badge.title = `Agendado para ${dataFormatada} às ${horaFormatada}`;
        badge.style.position = "absolute";
        badge.style.top = "6px";
        badge.style.right = "8px";
        badge.style.fontSize = "18px";
        badge.style.color = "#f39c12";
        card.appendChild(badge);
      }
    }
  }
}

// ======================================================
// 🔹 Função para criar toast com menu rápido
// ======================================================
// Toasts de lembrete: uma pilha fixa no canto (lembrete-alerta.css). Antes cada
// toast entrava solto no fim do <body>, sem estilo, e aparecia embaixo da tela,
// fora do layout. No máximo 3 de uma vez: o resto já está no aviso do canto.
function caixaToastsLembrete() {
  let c = document.getElementById("toastsLembrete");
  if (!c) {
    c = document.createElement("div");
    c.id = "toastsLembrete";
    c.className = "toasts-lembrete";
    document.body.appendChild(c);
  }
  while (c.children.length >= 3) { c.firstElementChild.remove(); }
  return c;
}
window.caixaToastsLembrete = window.caixaToastsLembrete || caixaToastsLembrete;

function criarToastComMenu(texto, lembrete) {
  const toast = document.createElement("div");
  toast.className = "toast-lembrete";
  toast.innerHTML = `
    <div style="display: flex; flex-direction: column; gap: 8px;">
      <div style="display: flex; justify-content: space-between; align-items: center; gap: 10px; cursor: pointer;">
        <span>${texto}</span>
        <span style="font-size: 12px; color: #fff; opacity: 0.8;">Clique para ações</span>
      </div>
      <div class="toast-menu-rapido" style="display: flex; gap: 5px; flex-wrap: wrap;">
        <button class="btn-toast-rapido" data-acao="adiar" style="padding: 4px 8px; background: #3498db; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 12px;" title="Adiar 15 minutos">⏰ +15min</button>
        <button class="btn-toast-rapido" data-acao="adiar1h" style="padding: 4px 8px; background: #3498db; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 12px;" title="Adiar 1 hora">⏰ +1h</button>
        <button class="btn-toast-rapido" data-acao="desativar" style="padding: 4px 8px; background: #e74c3c; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 12px;" title="Desativar">✖ Desativar</button>
        <button class="btn-toast-rapido" data-acao="gerenciar" style="padding: 4px 8px; background: #95a5a6; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 12px;" title="Gerenciar">⚙️ Gerenciar</button>
      </div>
    </div>
  `;
  
  // Adiciona eventos aos botões
  toast.addEventListener("click", (e) => {
    const btn = e.target.closest(".btn-toast-rapido");
    if (btn) {
      const acao = btn.dataset.acao;
      executarAcaoRapida(acao, lembrete);
      toast.remove();
    }
  });
  
  window.caixaToastsLembrete().appendChild(toast);
  setTimeout(() => toast.remove(), 30000);
}

// ======================================================
// 🔹 Menu rápido ao clicar no card com lembrete ativo
// ======================================================
function abrirMenuRapidoLembrete(lembrete, card) {
  // Remove menu anterior se existir
  const menuAnterior = document.querySelector(".menu-rapido-lembrete");
  if (menuAnterior) menuAnterior.remove();
  
  const menu = document.createElement("div");
  menu.className = "menu-rapido-lembrete";
  menu.style.cssText = `
    position: absolute;
    background: white;
    border: 2px solid #f39c12;
    border-radius: 8px;
    padding: 10px;
    box-shadow: 0 4px 12px rgba(0,0,0,0.3);
    z-index: 1000;
    min-width: 200px;
  `;
  
  menu.innerHTML = `
    <div style="font-weight: bold; margin-bottom: 8px; color: #f39c12;">Ações Rápidas</div>
    <button class="btn-acao-rapida" data-acao="adiar" style="width: 100%; padding: 8px; margin: 4px 0; background: #3498db; color: white; border: none; border-radius: 4px; cursor: pointer;">
      ⏰ Adiar 15 minutos
    </button>
    <button class="btn-acao-rapida" data-acao="adiar1h" style="width: 100%; padding: 8px; margin: 4px 0; background: #3498db; color: white; border: none; border-radius: 4px; cursor: pointer;">
      ⏰ Adiar 1 hora
    </button>
    <button class="btn-acao-rapida" data-acao="desativar" style="width: 100%; padding: 8px; margin: 4px 0; background: #e74c3c; color: white; border: none; border-radius: 4px; cursor: pointer;">
      ✖ Desativar
    </button>
    <button class="btn-acao-rapida" data-acao="gerenciar" style="width: 100%; padding: 8px; margin: 4px 0; background: #95a5a6; color: white; border: none; border-radius: 4px; cursor: pointer;">
      ⚙️ Gerenciar
    </button>
  `;
  
  // Posiciona o menu próximo ao card
  const rect = card.getBoundingClientRect();
  menu.style.top = `${rect.bottom + 5}px`;
  menu.style.left = `${rect.left}px`;
  
  // Adiciona eventos
  menu.addEventListener("click", (e) => {
    const btn = e.target.closest(".btn-acao-rapida");
    if (btn) {
      const acao = btn.dataset.acao;
      executarAcaoRapida(acao, lembrete);
      menu.remove();
    }
  });
  
  // Remove menu ao clicar fora
  setTimeout(() => {
    document.addEventListener("click", function fecharMenu(e) {
      if (!menu.contains(e.target) && !card.contains(e.target)) {
        menu.remove();
        document.removeEventListener("click", fecharMenu);
      }
    });
  }, 100);
  
  document.body.appendChild(menu);
}

// ======================================================
// 🔹 Executar ação rápida
// ======================================================
async function executarAcaoRapida(acao, lembrete) {
  const lembreteId = lembrete.LembreteID;
  
  try {
    if (acao === "desativar") {
      if (!await confirmar("Deseja realmente desativar este lembrete?")) return;
      
      const resp = await fetch("/lembretes/finalizar", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ LembreteID: lembreteId })
      });
      
      const data = await resp.json();
      if (data.success) {
        alert("Lembrete desativado!");
        if (typeof atualizarCardsLembretes === "function") {
          atualizarCardsLembretes();
        }
        // Desligar e reagendar sao as DUAS acoes que tiram o aviso do canto da
        // tela (static/js/lembretes-alerta.js). Avisar aqui faz ele sumir na
        // hora, em vez de so no proximo ciclo de 1 minuto.
        if (typeof window.SGA_LEMBRETES_RECARREGAR === "function") {
          window.SGA_LEMBRETES_RECARREGAR();
        }
      } else {
        alert("Erro: " + (data.error || "Erro desconhecido"));
      }
    } 
    else if (acao === "adiar" || acao === "adiar1h") {
      const minutos = acao === "adiar" ? 15 : 60;
      const dataAtual = new Date(lembrete.ts * 1000);
      const novaData = new Date(dataAtual.getTime() + minutos * 60000);
      
      const dataFormatada = novaData.toISOString().slice(0, 16).replace("T", " ");
      
      const resp = await fetch("/lembretes/finalizar", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({
          LembreteID: lembreteId,
          NovaDataHora: dataFormatada
        })
      });
      
      const data = await resp.json();
      if (data.success) {
        alert(`Lembrete adiado em ${minutos} minutos!`);
        if (typeof atualizarCardsLembretes === "function") {
          atualizarCardsLembretes();
        }
        // Desligar e reagendar sao as DUAS acoes que tiram o aviso do canto da
        // tela (static/js/lembretes-alerta.js). Avisar aqui faz ele sumir na
        // hora, em vez de so no proximo ciclo de 1 minuto.
        if (typeof window.SGA_LEMBRETES_RECARREGAR === "function") {
          window.SGA_LEMBRETES_RECARREGAR();
        }
      } else {
        alert("Erro: " + (data.error || "Erro desconhecido"));
      }
    }
    else if (acao === "gerenciar") {
      if (typeof abrirModalLembrete === "function") {
        abrirModalLembrete({
          solicitacaoID: lembrete.SolicitacaoID,
          lembreteID: lembrete.LembreteID,
          mensagem: lembrete.Mensagem || "",
          dataHora: new Date(lembrete.ts * 1000)
        });
      }
    }
  } catch (err) {
    alert("Erro ao executar ação: " + err.message);
  }
}

// ======================================================
// 🔹 Inicialização
// ======================================================
document.addEventListener("DOMContentLoaded", () => {
  console.log("🟢 DOM carregado — iniciando lembretes.");
  atualizarCardsLembretes();
  // A cada 30 s, só com a aba visível; ao voltar para ela, atualiza na hora.
  setInterval(() => { if (!document.hidden) atualizarCardsLembretes(); }, 30000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) atualizarCardsLembretes();
  });
});

// ======================================================
// 🔹 Mover card ao topo (safe)
// ======================================================
function moverCardParaTopo(card) {
  if (!card) return;
  const container =
    card.closest(".cards-container") ||
    document.getElementById("cardsContainer") ||
    document.querySelector(".cards-container");
  if (!container) return;
  const primeiro = container.firstElementChild;
  if (primeiro && primeiro !== card) {
    container.insertBefore(card, primeiro);
  }
  card.scrollIntoView({ behavior: "smooth", block: "start" });
}

// ======================================================
// 🔹 Carregar card de alerta do backend
// ======================================================
function obterStatusAtivo() {
  const tabAtiva = document.querySelector(".tab.active");
  if (tabAtiva && tabAtiva.dataset.status) return String(tabAtiva.dataset.status);
  const container = document.getElementById("cardsContainer");
  if (container && container.dataset.statusId) return String(container.dataset.statusId);
  return "";
}

function inserirCardPorDuracao(card) {
  if (!card) return;
  const container =
    document.querySelector(".cards-container") ||
    document.getElementById("cardsContainer");
  if (!container) return;
  const jaExiste = container.querySelector(
    `.card[data-solicitacao="${card.dataset.solicitacao}"]`
  );
  if (jaExiste) return;
  const duracao = parseInt(card.dataset.duracao || "0", 10);
  const cards = container.querySelectorAll(".card");
  let inserido = false;
  for (const c of cards) {
    const d = parseInt(c.dataset.duracao || "0", 10);
    if (d > duracao) {
      container.insertBefore(card, c);
      inserido = true;
      break;
    }
  }
  if (!inserido) container.appendChild(card);
  if (typeof window.bindCardEvents === "function") {
    window.bindCardEvents();
  }
}

function navegarParaStatus(statusId, lembrete) {
  const tab = document.querySelector(`.tab[data-status="${statusId}"]`);
  if (tab) {
    tab.click();
    // Após trocar a aba, tenta inserir o card no tab correto
    setTimeout(async () => {
      const cardInfo = await obterCardAlerta(lembrete);
      const statusAtivo = obterStatusAtivo();
      if (cardInfo && cardInfo.card && String(cardInfo.statusId || "") === String(statusAtivo || "")) {
        inserirCardPorDuracao(cardInfo.card);
      }
    }, 600);
    return;
  }
  const baseUrl = window.ORIENTADOR_BASE_URL || window.AUTORIZACAO_URL || "/autorizacao";
  window.location.href = `${baseUrl}?status_id=${encodeURIComponent(statusId)}`;
}

async function obterCardAlerta(lembrete) {
  try {
    const baseUrl = window.ORIENTADOR_BASE_URL || window.AUTORIZACAO_URL || "/autorizacao";
    // não filtra por status para garantir alerta
    const params = new URLSearchParams({
      partial: "1",
      page: "1",
      per_page: "1",
      solicitacao_id: String(lembrete.SolicitacaoID || "")
    });
    // Ignora filtros locais para garantir alerta sempre

    const resp = await fetch(`${baseUrl}?${params.toString()}`);
    if (!resp.ok) return null;
    const data = await resp.json();
    if (!data || !data.html) return null;

    const temp = document.createElement("div");
    temp.innerHTML = data.html;
    const selector = `.card[data-solicitacao="${String(lembrete.SolicitacaoID || "").trim()}"]`;
    const newCard = temp.querySelector(selector);
    if (!newCard) return null;

    const statusId = newCard.dataset.status || "";
    const nomePaciente = (newCard.dataset.paciente || "").replace(/\b\w/g, c => c.toUpperCase());
    return { card: newCard, statusId, nomePaciente };
  } catch (e) {
    console.warn("⚠️ Erro ao carregar card de alerta:", e);
    return null;
  }
}
