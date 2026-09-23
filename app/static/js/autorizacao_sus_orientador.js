(() => {
    window.AUTORIZACAO_URL = window.AUTORIZACAO_URL || "/autorizacao";
    const baseUrl = window.ORIENTADOR_BASE_URL || "/autorizacao_sus_orientador";
    const contadoresUrl = window.ORIENTADOR_CONTADORES_URL || "/autorizacao_sus_orientador/contadores";

    let statusAtivo = null;
    let contadoresOriginais = {};
    const loadState = {
        container: null,
        sentinel: null,
        loadingEl: null,
        contadorEl: null,
        cardsCarregadosEl: null,
        cardsTotalEl: null,
        page: 1,
        totalPages: 1,
        perPage: 50, // Maior para carregar mais cards por requisição e reduzir lentidão
        totalRegistros: 0,
        query: "",
        statusId: null,
        endNotice: null,
        isLoading: false,
        loadingAll: false,
        observer: null,
        requestToken: 0,
        abortController: null
    };

    // ======================================================
    // 🔹 INICIALIZAÇÃO PRINCIPAL
    // ======================================================
    document.addEventListener("DOMContentLoaded", () => {
        inicializarInfiniteScroll();
        inicializarFiltros();
        vincularBotaoLimpar(); // 🔹 Chama a função de vinculo do botão no HTML
        
        // Verifica se há status_id na URL (pode indicar redirecionamento após mudança de status)
        const urlParams = new URLSearchParams(window.location.search);
        const statusIdFromUrl = urlParams.get('status_id');
        if (statusIdFromUrl) {
            console.log(`[INICIALIZACAO] 🔍 StatusID na URL detectado: ${statusIdFromUrl} - pode ser redirecionamento após mudança de status`);
            // Aguarda apenas o tempo necessário para garantir que a aba foi carregada
            setTimeout(() => {
                console.log(`[INICIALIZACAO] 🔄 Atualizando contadores após detecção de status_id na URL...`);
                carregarContadores().then(() => {
                    console.log(`[INICIALIZACAO] ✅ Contadores atualizados após inicialização`);
                }).catch(err => {
                    console.error(`[INICIALIZACAO] ❌ Erro ao atualizar contadores:`, err);
                });
            }, 300); // Reduzido para atualização mais rápida
        }
    });

    // ======================================================
    // 🔹 INICIALIZAR FILTROS E ABAS
    // ======================================================
    function inicializarFiltros() {
        // 🟢 BOTÕES DE ANEXAR
        document.querySelectorAll(".btn-anexar").forEach(btn => {
            btn.addEventListener("click", () => {
                const autID = btn.dataset.autorizacao;
                const getUrl = btn.dataset.getUrl;
                const postUrl = btn.dataset.postUrl;
                // Nota: A função 'abrirModalAnexar' não está definida neste snippet.
                // Recomenda-se defini-la globalmente ou importá-la.
                // abrirModalAnexar(autID, getUrl, postUrl); 
                console.log(`Abrir modal de anexar para Autorização ID: ${autID}`);
            });
        });

        // 🟢 BUSCA E ABAS (debounce ao digitar; change ao sair do campo para evitar resultado desatualizado)
        const buscaInput = document.getElementById("buscaInput");
        let debounceBusca = null;
        if (buscaInput) {
            const aplicarBusca = () => {
                clearTimeout(debounceBusca);
                debounceBusca = setTimeout(() => {
                    if (typeof window.filtrarCards === "function") window.filtrarCards();
                }, 250);
            };
            buscaInput.addEventListener("input", aplicarBusca);
            buscaInput.addEventListener("change", () => {
                clearTimeout(debounceBusca);
                debounceBusca = null;
                if (typeof window.filtrarCards === "function") window.filtrarCards();
            });
        }

        // IMPORTANTE: Verifica primeiro o status_id da URL (prioridade máxima)
        const urlParams = new URLSearchParams(window.location.search);
        const statusIdFromUrl = urlParams.get('status_id');
        console.log(`[TAB] 🔍 StatusID da URL: ${statusIdFromUrl || 'não encontrado'}`);
        
        let abaAtiva = null;
        const todasAbas = document.querySelectorAll(".tab");
        
        // PRIORIDADE 1: Se há status_id na URL, usa essa aba
        if (statusIdFromUrl) {
            abaAtiva = document.querySelector(`.tab[data-status="${statusIdFromUrl}"]`);
            if (abaAtiva) {
                console.log(`[TAB] ✅ Aba encontrada pelo status_id da URL: status=${statusIdFromUrl}`);
            } else {
                console.log(`[TAB] ⚠️ StatusID ${statusIdFromUrl} da URL não encontrado nas abas disponíveis`);
            }
        }
        
        // PRIORIDADE 2: Se não encontrou pela URL, verifica aba ativa no HTML
        if (!abaAtiva) {
            abaAtiva = document.querySelector(".tab.active");
            console.log(`[TAB] Verificando aba ativa no HTML: ${abaAtiva ? `status=${abaAtiva.dataset.status}` : 'nenhuma'}`);
            
            // Se há uma aba ativa no HTML, verifica se ela tem cards
            if (abaAtiva) {
                const match = abaAtiva.textContent.match(/\((\d+)\)/);
                const count = match ? parseInt(match[1]) : 0;
                const status = abaAtiva.dataset.status;
                console.log(`[TAB] Aba ativa encontrada: status=${status}, texto="${abaAtiva.textContent.trim()}", count=${count}`);
                
                if (count > 0) {
                    // Aba ativa tem cards, usa ela
                    console.log(`[TAB] ✅ Usando aba ativa do HTML (tem ${count} cards): status=${status}`);
                } else {
                    // Aba ativa não tem cards, procura primeira com cards
                    console.log(`[TAB] ⚠️ Aba ativa não tem cards, procurando primeira aba com cards...`);
                    abaAtiva = null;
                }
            }
        }
        
        // PRIORIDADE 3: Se não há aba ativa válida, procura primeira aba com cards > 0
        if (!abaAtiva) {
            console.log(`[TAB] Procurando primeira aba com cards > 0 entre ${todasAbas.length} abas`);
            for (const tab of todasAbas) {
                const match = tab.textContent.match(/\((\d+)\)/);
                const count = match ? parseInt(match[1]) : 0;
                const status = tab.dataset.status;
                console.log(`[TAB] Verificando aba: status=${status}, texto="${tab.textContent.trim()}", count=${count}`);
                if (count > 0) {
                    abaAtiva = tab;
                    console.log(`[TAB] ✅ Selecionando primeira aba com cards: status=${status}, count=${count}`);
                    break;
                }
            }
        }
        
        // PRIORIDADE 4: Se nenhuma aba tem cards, usa a primeira da lista
        if (!abaAtiva) {
            abaAtiva = document.querySelector(".tab");
            console.log(`[TAB] ⚠️ Nenhuma aba com cards encontrada, usando primeira aba: status=${abaAtiva?.dataset.status}`);
        }
        if (abaAtiva) {
            const statusSelecionado = abaAtiva.dataset.status;
            const match = abaAtiva.textContent.match(/\((\d+)\)/);
            const count = match ? parseInt(match[1]) : 0;
            statusAtivo = statusSelecionado;
            loadState.statusId = statusSelecionado; // Garante que loadState.statusId está sincronizado
            
            // Remove active de todas e adiciona na selecionada
            document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
            abaAtiva.classList.add("active");
            
            console.log(`[TAB] ✅ Aba inicial selecionada: status=${statusAtivo}, texto="${abaAtiva.textContent.trim()}", count=${count}`);
            console.log(`[TAB] ✅ loadState.statusId definido como: ${loadState.statusId}`);
            console.log(`[TAB] 🚀 Iniciando carregamento da aba status=${statusSelecionado}...`);
            
            atualizarOpcoesFiltros();
            
            // IMPORTANTE: Passa o status explicitamente para garantir que seja usado
            // Usa await para garantir que o carregamento seja concluído antes de continuar
            carregarEtapa(statusSelecionado, 1, true).then(() => {
                console.log(`[TAB] ✅ Carregamento da aba status=${statusSelecionado} concluído`);
                // Atualiza contadores IMEDIATAMENTE após carregar (sem delay adicional)
                console.log(`[TAB] 🔄 Atualizando contadores imediatamente após carregar aba...`);
                // Não espera o resultado, atualiza em paralelo para não bloquear
                carregarContadores().catch(err => {
                    console.error(`[TAB] ⚠️ Erro ao atualizar contadores:`, err);
                });
            }).catch(err => {
                console.error(`[TAB] ❌ Erro ao carregar aba:`, err);
            });
        } else {
            console.error(`[TAB] ❌ Nenhuma aba encontrada!`);
        }

        // Armazena contadores originais (uma vez, por etapa — independentes)
        document.querySelectorAll(".tab").forEach(tab => {
            const status = tab.dataset.status;
            const match = tab.textContent.match(/\((\d+)\)/);
            contadoresOriginais[status] = match ? parseInt(match[1]) : 0;
        });

        // Clique nas abas - sem debounce desnecessário, apenas previne múltiplos cliques simultâneos
        const tabs = document.querySelectorAll(".tab");
        console.log(`[TAB] Inicializando ${tabs.length} abas`);
        
        // Armazena listeners para poder removê-los se necessário
        const tabListeners = new Map();
        
        tabs.forEach((tab, index) => {
            const statusAba = tab.dataset.status;
            console.log(`[TAB] Configurando aba ${index + 1}: status=${statusAba}, texto="${tab.textContent.trim()}"`);
            
            // Remove listener anterior se existir
            if (tabListeners.has(tab)) {
                tab.removeEventListener("click", tabListeners.get(tab));
            }
            
            // Cria novo listener
            const novoListener = async (e) => {
                e.preventDefault();
                e.stopPropagation();
                
                const statusClicado = tab.dataset.status;
                console.log(`[TAB] Clique detectado na aba: status=${statusClicado}, texto="${tab.textContent.trim()}"`);
                
                if (!statusClicado) {
                    console.warn(`[TAB] Aba sem data-status`);
                    return;
                }
                
                // Verifica se já está na mesma aba
                if (statusClicado === statusAtivo) {
                    console.log(`[TAB] Já está na aba ${statusClicado}, ignorando`);
                    return;
                }
                
                // Se já está carregando, CANCELA a requisição anterior e carrega a nova aba
                if (loadState.isLoading) {
                    console.log(`[TAB] Cancelando carregamento anterior para trocar para aba ${statusClicado}`);
                    if (loadState.abortController) {
                        loadState.abortController.abort();
                    }
                    loadState.isLoading = false;
                }
                
                console.log(`[TAB] Troca de aba: ${statusAtivo} → ${statusClicado}`);
                
                // Feedback visual: indica carregamento nas abas
                const tabsContainer = document.querySelector(".tabs");
                if (tabsContainer) tabsContainer.classList.add("tabs-loading");
                
                // Atualiza aba ativa IMEDIATAMENTE (feedback visual)
                document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
                tab.classList.add("active");
                statusAtivo = statusClicado;
                loadState.statusId = statusClicado;
                
                // Scroll para o topo
                if (loadState.container) {
                    loadState.container.scrollTop = 0;
                }
                
                // Carrega nova aba
                try {
                    console.log(`[TAB] Iniciando carregamento da aba ${statusClicado}`);
                    await carregarEtapa(statusClicado, 1, true);
                    console.log(`[TAB] Carregamento da aba ${statusClicado} concluído`);
                    // Atualiza contadores IMEDIATAMENTE após carregar (sem await para não bloquear)
                    carregarContadores().catch(err => {
                        console.error(`[TAB] ⚠️ Erro ao atualizar contadores:`, err);
                    });
                } catch (err) {
                    console.error(`[TAB] Erro ao carregar aba ${statusClicado}:`, err);
                } finally {
                    if (tabsContainer) tabsContainer.classList.remove("tabs-loading");
                }
                // Segurança: remove tabs-loading após timeout (evita travamento se finally não rodar)
                setTimeout(() => {
                    if (tabsContainer && tabsContainer.classList.contains("tabs-loading")) {
                        tabsContainer.classList.remove("tabs-loading");
                    }
                }, 5000);
            };
            
            // Armazena e adiciona listener
            tabListeners.set(tab, novoListener);
            tab.addEventListener("click", novoListener);
        });
        
        console.log(`[TAB] ${tabs.length} abas configuradas com sucesso`);

        // Clique fora → fecha dropdowns e aplica filtros (ignora botão limpar)
        document.addEventListener("click", e => {
            if (e.target.closest(".btn-limpar-filtros")) return;

            let clickedInside = false;
            let hadActive = false;
            document.querySelectorAll(".multiselect").forEach(ms => {
                if (ms.contains(e.target)) clickedInside = true;
                else {
                    if (ms.classList.contains("active")) hadActive = true;
                    ms.classList.remove("active");
                }
            });
            if (!clickedInside && hadActive && typeof window.filtrarCards === "function") {
                window.filtrarCards();
            }
        });
    }

    // ======================================================
    // 🔹 INFINITE SCROLL (CARREGAR POR ROLAGEM) - OTIMIZADO
    // ======================================================
    let debounceTimer = null;
    
    function criarObserver() {
        const root = null; // usa viewport para garantir disparo no scroll da página
        loadState.observer = new IntersectionObserver(entries => {
            if (entries.some(e => e.isIntersecting)) {
                // Verifica se ainda precisa carregar antes de chamar
                const cardsAtuais = loadState.container ? loadState.container.querySelectorAll(".card").length : 0;
                const faltamCards = loadState.totalRegistros > 0 && cardsAtuais < loadState.totalRegistros;
                const temMaisPaginas = loadState.page < loadState.totalPages;
                
                if (!temMaisPaginas && !faltamCards) {
                    console.log(`[OBSERVER] Ignorando: sem mais páginas e cards completos`);
                    return;
                }
                
                // Debounce para evitar múltiplas chamadas rápidas
                if (debounceTimer) clearTimeout(debounceTimer);
                debounceTimer = setTimeout(() => {
                    carregarProximaPagina();
                }, 100);
            }
        }, { 
            root, 
            rootMargin: "300px", // Reduzido de 400px para melhor performance
            threshold: 0.1 
        });
    }

    function inicializarInfiniteScroll() {
        loadState.container = document.getElementById("cardsContainer");
        loadState.sentinel = document.getElementById("cardsSentinel");
        if (!loadState.container || !loadState.sentinel) return;
        loadState.endNotice = document.getElementById("fimLista");
        loadState.loadingEl = document.getElementById("loadingEtapa");
        loadState.contadorEl = document.getElementById("contadorCards");
        loadState.cardsCarregadosEl = document.getElementById("cardsCarregados");
        loadState.cardsTotalEl = document.getElementById("cardsTotal");

        loadState.page = parseInt(loadState.container.dataset.page || "1", 10);
        loadState.totalPages = parseInt(loadState.container.dataset.totalPages || "1", 10);
        loadState.perPage = parseInt(loadState.container.dataset.perPage || "10", 10);
        loadState.query = loadState.container.dataset.query || "";
        // IMPORTANTE: Não usa data-status-id do container na inicialização
        // O status será definido quando inicializarFiltros() selecionar a aba correta
        loadState.statusId = null; // Será definido em inicializarFiltros()
        
        // CRÍTICO: Verifica se há cards no HTML inicial renderizado pelo servidor
        // Se sim, inicializa total_registros com o número de cards encontrados
        const cardsIniciais = loadState.container ? loadState.container.querySelectorAll(".card").length : 0;
        if (cardsIniciais > 0) {
            loadState.totalRegistros = cardsIniciais;
            console.log(`[INICIALIZACAO] Encontrados ${cardsIniciais} cards no HTML inicial`);
        } else {
            loadState.totalRegistros = 0; // Será atualizado quando carregar dados
        }

        criarObserver();
        loadState.observer.observe(loadState.sentinel);
        
        // Atualiza contador inicial
        atualizarContadorCards();
    }
    
    function atualizarContadorCards() {
        if (!loadState.container || !loadState.contadorEl) return;
        
        // Verifica se o container ainda existe no DOM
        if (!document.contains(loadState.container)) {
            console.warn("[CONTADOR] Container não está mais no DOM");
            return;
        }
        
        const cardsCarregados = loadState.container.querySelectorAll(".card").length;
        const total = loadState.totalRegistros || 0;
        
        if (loadState.cardsCarregadosEl) {
            loadState.cardsCarregadosEl.textContent = cardsCarregados;
        }
        if (loadState.cardsTotalEl) {
            loadState.cardsTotalEl.textContent = total;
        }
        
        // Mostra contador apenas se houver cards
        if (loadState.contadorEl && total > 0) {
            loadState.contadorEl.style.display = "block";
        }
        
        // Alerta visual se faltam cards
        if (loadState.contadorEl && total > 0 && cardsCarregados < total) {
            loadState.contadorEl.style.color = "#e74c3c"; // Vermelho se faltam cards
            loadState.contadorEl.style.fontWeight = "bold";
        } else if (loadState.contadorEl && total > 0 && cardsCarregados >= total) {
            loadState.contadorEl.style.color = "#27ae60"; // Verde se completo
            loadState.contadorEl.style.fontWeight = "normal";
        } else {
            loadState.contadorEl.style.color = "#666";
            loadState.contadorEl.style.fontWeight = "normal";
        }
        
        // Log de debug
        console.log(`[CARDS] Carregados: ${cardsCarregados} / Total: ${total} | Página: ${loadState.page}/${loadState.totalPages}`);
        
        // Retorna informações para uso externo
        return { cardsCarregados, total, faltam: total > 0 && cardsCarregados < total };
    }

    function rebindEventosCards() {
        // Debounce para evitar múltiplas chamadas rápidas
        if (rebindEventosCards.timeout) {
            clearTimeout(rebindEventosCards.timeout);
        }
        rebindEventosCards.timeout = setTimeout(() => {
            try {
                console.log(`[AUTORIZACAO_SUS_ORIENTADOR] rebindEventosCards: vinculando eventos dos botões`);
                
                // Tenta vincular usando bindStatusButtonsOrientacao primeiro (para páginas orientador)
                if (typeof window.bindStatusButtonsOrientacao === "function") {
                    console.log(`[AUTORIZACAO_SUS_ORIENTADOR] Usando bindStatusButtonsOrientacao`);
                    window.bindStatusButtonsOrientacao();
                } else if (typeof window.bindCardEvents === "function") {
                    console.log(`[AUTORIZACAO_SUS_ORIENTADOR] Usando bindCardEvents`);
                    window.bindCardEvents();
                } else {
                    console.warn(`[AUTORIZACAO_SUS_ORIENTADOR] ⚠️ Nenhuma função de vinculação encontrada!`);
                    console.warn(`[AUTORIZACAO_SUS_ORIENTADOR] window.bindStatusButtonsOrientacao: ${typeof window.bindStatusButtonsOrientacao}`);
                    console.warn(`[AUTORIZACAO_SUS_ORIENTADOR] window.bindCardEvents: ${typeof window.bindCardEvents}`);
                }
                
                // Verifica quantos botões foram vinculados
                const botoes = document.querySelectorAll('.btn-status');
                console.log(`[AUTORIZACAO_SUS_ORIENTADOR] Total de botões .btn-status encontrados: ${botoes.length}`);
            } catch (e) {
                console.error("[AUTORIZACAO_SUS_ORIENTADOR] Erro ao reaplicar eventos dos cards:", e);
            }
        }, 100); // Aumentado para 100ms para garantir que o DOM está pronto
    }

    // REMOVIDO: carregarAtePreencherTela não é mais necessário
    // Agora carregamos todos os cards de uma vez ao trocar de aba

    async function carregarProximaPagina() {
        // Previne múltiplas chamadas simultâneas
        if (loadState.isLoading) {
            console.log(`[CARREGAR] Já está carregando, ignorando chamada`);
            return;
        }
        
        // Verifica se ainda há páginas para carregar
        if (loadState.page >= loadState.totalPages) {
            const cardsAtuais = loadState.container ? loadState.container.querySelectorAll(".card").length : 0;
            if (loadState.totalRegistros > 0 && cardsAtuais < loadState.totalRegistros) {
                console.warn(`[CARREGAR] Aviso: page >= totalPages mas ainda faltam cards (${cardsAtuais}/${loadState.totalRegistros})`);
                // Tenta carregar mesmo assim
            } else {
                console.log(`[CARREGAR] Sem mais páginas (${loadState.page}/${loadState.totalPages})`);
                return;
            }
        }
        
        loadState.isLoading = true;
        const token = loadState.requestToken;
        
        // Mostra indicador de loading discreto
        if (loadState.loadingEl && !loadState.loadingEl.classList.contains("is-visible")) {
            loadState.loadingEl.textContent = "Carregando mais...";
            loadState.loadingEl.classList.add("is-visible");
        }
        
        try {
            // Cancela requisição anterior se existir
            if (loadState.abortController) {
                loadState.abortController.abort();
            }
            loadState.abortController = new AbortController();
            
            const nextPage = loadState.page + 1;
            const params = montarParams(nextPage, loadState.statusId);
            params.set("_t", String(Date.now()));
            
            // Timeout de 15 segundos para evitar travamentos
            const timeoutId = setTimeout(() => {
                if (loadState.abortController) {
                    loadState.abortController.abort();
                }
            }, 15000);
            
            const resp = await fetch(
                `${baseUrl}?${params.toString()}`,
                { 
                    cache: "no-store", 
                    signal: loadState.abortController.signal,
                    headers: {
                        "X-Requested-With": "XMLHttpRequest"
                    }
                }
            );
            
            clearTimeout(timeoutId);
            
            if (!resp.ok) {
                throw new Error(`Falha ao carregar mais cards: ${resp.status} ${resp.statusText}`);
            }
            
            const data = await resp.json();
            
            // Verifica se a requisição ainda é válida (não foi substituída)
            if (token !== loadState.requestToken) {
                return;
            }
            
            // Valida dados recebidos
            if (!data) {
                throw new Error("Resposta vazia do servidor");
            }
            
            if (data.html && data.html.trim()) {
                if (!loadState.container) {
                    console.error("[CARREGAR] Container não encontrado");
                    return;
                }
                
                // Conta cards antes de inserir
                const cardsAntes = loadState.container.querySelectorAll(".card").length;
                
                // Usa DocumentFragment para melhor performance na inserção
                const tempDiv = document.createElement("div");
                tempDiv.innerHTML = data.html;
                
                // CRÍTICO: Filtra cards por StatusID antes de adicionar ao DOM
                // Isso garante que apenas cards do status correto sejam adicionados
                const statusIdEsperado = String(loadState.statusId || statusAtivo);
                const cardsNovos = tempDiv.querySelectorAll(".card");
                let cardsRemovidos = 0;
                cardsNovos.forEach(card => {
                    const cardStatusId = card.dataset.status;
                    if (cardStatusId !== statusIdEsperado) {
                        console.warn(`[CARREGAR] ⚠️ Card com StatusID incorreto ignorado: SolicitacaoID=${card.dataset.solicitacao}, StatusID=${cardStatusId} (esperado: ${statusIdEsperado})`);
                        card.remove();
                        cardsRemovidos++;
                    }
                });
                if (cardsRemovidos > 0) {
                    console.log(`[CARREGAR] 🔧 Filtragem aplicada: ${cardsRemovidos} cards com StatusID incorreto foram ignorados`);
                }
                
                // Conta quantos cards novos serão inseridos (após filtragem)
                const cardsNovosFiltrados = tempDiv.querySelectorAll(".card").length;
                
                // Insere todos os cards de uma vez (mais eficiente)
                const fragment = document.createDocumentFragment();
                while (tempDiv.firstChild) {
                    fragment.appendChild(tempDiv.firstChild);
                }
                loadState.container.appendChild(fragment);
                
                // Conta cards após inserir
                const cardsDepois = loadState.container.querySelectorAll(".card").length;
                
                // Reaplica eventos apenas uma vez após inserção
                rebindEventosCards();
                
                // Log detalhado da inserção
                console.log(`[INSERIR] Cards antes: ${cardsAntes} | Novos (antes filtro): ${cardsNovos.length} | Novos (após filtro): ${cardsNovosFiltrados} | Depois: ${cardsDepois} | Esperado incremento: ${data.cards_na_pagina || 0}`);
                
                // Verifica se todos os cards esperados foram inseridos
                if (data.cards_na_pagina && cardsNovosFiltrados !== data.cards_na_pagina) {
                    if (cardsRemovidos > 0) {
                        console.warn(`[AVISO] ${cardsRemovidos} cards foram filtrados por StatusID incorreto. Cards inseridos (${cardsNovosFiltrados}) diferente do esperado (${data.cards_na_pagina})`);
                    } else {
                        console.warn(`[AVISO] Quantidade de cards inseridos (${cardsNovosFiltrados}) diferente do esperado (${data.cards_na_pagina})`);
                    }
                }
            } else {
                console.warn(`[AVISO] Resposta sem HTML ou HTML vazio na página ${nextPage}`);
            }
            
            // Atualiza lembretes de forma assíncrona (não bloqueia)
            if (typeof window.atualizarCardsLembretes === "function") {
                setTimeout(() => {
                    try {
                        window.atualizarCardsLembretes();
                    } catch (e) {
                        console.warn("Erro ao atualizar lembretes:", e);
                    }
                }, 100);
            }
            
            // Atualiza estado de paginação
            loadState.page = data.page || nextPage;
            loadState.totalPages = data.total_pages || loadState.totalPages;
            if (data.total_registros !== undefined && data.total_registros > 0) {
                loadState.totalRegistros = data.total_registros;
            }
            loadState.container.dataset.page = String(loadState.page);
            loadState.container.dataset.totalPages = String(loadState.totalPages);
            
            // Atualiza contador de cards
            atualizarContadorCards();
            
            // Log de debug detalhado
            const cardsAtuais = loadState.container ? loadState.container.querySelectorAll(".card").length : 0;
            console.log(`[CARREGAR] Página ${loadState.page}/${loadState.totalPages} | Cards nesta página: ${data.cards_na_pagina || 0} | Total carregados: ${cardsAtuais} | Total registros: ${loadState.totalRegistros}`);
            
            // Verifica se todos os cards foram carregados
            if (loadState.totalRegistros > 0 && cardsAtuais < loadState.totalRegistros && loadState.page >= loadState.totalPages) {
                console.warn(`[AVISO] Nem todos os cards foram carregados! Esperado: ${loadState.totalRegistros}, Carregado: ${cardsAtuais}`);
            }
            
        } catch (err) {
            // Ignora erros de abort (requisição cancelada intencionalmente)
            if (err.name === "AbortError") {
                return;
            }
            
            // Log detalhado apenas em desenvolvimento
            console.warn("⚠️ Erro ao carregar mais cards:", err.message || err);
            
            // Mostra mensagem amigável ao usuário
            if (loadState.loadingEl) {
                loadState.loadingEl.textContent = "Erro ao carregar. Tente rolar novamente.";
                setTimeout(() => {
                    if (loadState.loadingEl) {
                        loadState.loadingEl.classList.remove("is-visible");
                    }
                }, 3000);
            }
            
        } finally {
            loadState.isLoading = false;
            
            // Remove loading indicator
            if (loadState.loadingEl) {
                loadState.loadingEl.classList.remove("is-visible");
            }
            
            // Verifica se realmente chegou ao fim (todos os cards carregados)
            const cardsAtuais = loadState.container ? loadState.container.querySelectorAll(".card").length : 0;
            const chegouAoFim = loadState.page >= loadState.totalPages && 
                                (loadState.totalRegistros === 0 || cardsAtuais >= loadState.totalRegistros);
            
            // Desconecta observer se chegou ao fim
            if (chegouAoFim && loadState.observer) {
                loadState.observer.disconnect();
                console.log(`[OBSERVER] Desconectado: todos os cards carregados (${cardsAtuais}/${loadState.totalRegistros})`);
            }
            
            // Mostra mensagem de fim da lista apenas se realmente chegou ao fim
            if (loadState.endNotice) {
                loadState.endNotice.style.display = chegouAoFim ? "block" : "none";
            }
        }
    }

    async function carregarEtapa(statusId, page = 1, reset = false) {
        // Inicializa elementos se necessário
        if (!loadState.container) {
            loadState.container = document.getElementById("cardsContainer");
        }
        if (!loadState.sentinel) {
            loadState.sentinel = document.getElementById("cardsSentinel");
        }
        if (!loadState.endNotice) {
            loadState.endNotice = document.getElementById("fimLista");
        }
        if (!loadState.loadingEl) {
            loadState.loadingEl = document.getElementById("loadingEtapa");
        }
        if (!loadState.contadorEl) {
            loadState.contadorEl = document.getElementById("contadorCards");
            loadState.cardsCarregadosEl = document.getElementById("cardsCarregados");
            loadState.cardsTotalEl = document.getElementById("cardsTotal");
        }
        
        // CRÍTICO: Se está resetando e já está carregando, cancela requisição anterior
        if (reset && loadState.isLoading) {
            console.log(`[ETAPA] Cancelando requisição anterior para resetar status ${statusId}`);
            if (loadState.abortController) {
                loadState.abortController.abort();
            }
            // Aguarda um pouco para garantir que a requisição anterior foi cancelada
            await new Promise(resolve => setTimeout(resolve, 100));
        }
        
        // Previne múltiplas chamadas simultâneas (exceto reset)
        if (loadState.isLoading && !reset) {
            console.log(`[ETAPA] Já está carregando, ignorando chamada para status ${statusId}`);
            return;
        }
        
        loadState.isLoading = true;
        
        // Mostra loading indicator
        if (loadState.loadingEl) {
            loadState.loadingEl.textContent = "Carregando etapa...";
            loadState.loadingEl.classList.add("is-visible");
        }
        
        try {
            // Desconecta observer durante reset
            if (reset && loadState.observer) {
                loadState.observer.disconnect();
                loadState.observer = null;
            }
            
            if (reset) {
                // Incrementa token para invalidar requisições antigas
                loadState.requestToken += 1;
                
                // Cancela requisições pendentes
                if (loadState.abortController) {
                    loadState.abortController.abort();
                }
                
                // Limpa container antes do fetch
                if (loadState.container) {
                    loadState.container.innerHTML = "";
                }
                
                // Reseta estado de paginação
                loadState.page = 1;
                loadState.totalPages = 1;
                loadState.totalRegistros = 0;
                
                // Esconde mensagem de fim
                if (loadState.endNotice) {
                    loadState.endNotice.style.display = "none";
                }
                
                // Reseta contador
                if (loadState.contadorEl) {
                    loadState.contadorEl.style.display = "none";
                }
            }
            
            const token = loadState.requestToken;
            loadState.abortController = new AbortController();
            loadState.statusId = String(statusId || "");
            
            const params = montarParams(page, statusId);
            params.set("_t", String(Date.now()));
            
            // Timeout de 30 segundos para carregamento inicial
            const timeoutId = setTimeout(() => {
                if (loadState.abortController) {
                    loadState.abortController.abort();
                }
            }, 30000);
            
            console.log(`[ETAPA] Carregando status ${statusId}, página ${page}, reset=${reset}`);
            
            const resp = await fetch(
                `${baseUrl}?${params.toString()}`,
                { 
                    cache: "no-store", 
                    signal: loadState.abortController.signal,
                    headers: {
                        "X-Requested-With": "XMLHttpRequest"
                    }
                }
            );
            
            clearTimeout(timeoutId);
            
            if (!resp.ok) {
                // Tenta obter mensagem de erro do JSON se disponível
                let errorMsg = `Falha ao carregar cards: ${resp.status} ${resp.statusText}`;
                try {
                    const errorData = await resp.json();
                    if (errorData.error) {
                        errorMsg = errorData.error;
                    }
                } catch (e) {
                    // Se não conseguir parsear JSON, usa mensagem padrão
                }
                throw new Error(errorMsg);
            }
            
            const data = await resp.json();
            
            // Verifica se há erro na resposta JSON
            if (data.error) {
                throw new Error(data.error);
            }
            
            // Verifica se requisição ainda é válida
            if (token !== loadState.requestToken) {
                console.log(`[ETAPA] Requisição inválida (token ${token} != ${loadState.requestToken}), ignorando`);
                return;
            }
            
            // Valida dados recebidos
            if (!data) {
                throw new Error("Resposta vazia do servidor");
            }
            
            if (reset) {
                // Carrega HTML completo para reset
                if (!loadState.container) {
                    console.error(`[ETAPA] Container não encontrado para status ${statusId}`);
                    throw new Error("Container de cards não encontrado");
                }
                
                if (data.html && data.html.trim()) {
                    loadState.container.innerHTML = data.html;
                    
                    // CRÍTICO: Filtra cards por StatusID para garantir que apenas cards do status correto sejam mostrados
                    // Isso é uma validação de segurança caso o backend retorne cards incorretos
                    const statusIdEsperado = String(statusId);
                    const cards = loadState.container.querySelectorAll(".card");
                    let cardsRemovidos = 0;
                    cards.forEach(card => {
                        const cardStatusId = card.dataset.status;
                        if (cardStatusId !== statusIdEsperado) {
                            console.warn(`[ETAPA] ⚠️ Card com StatusID incorreto removido: SolicitacaoID=${card.dataset.solicitacao}, StatusID=${cardStatusId} (esperado: ${statusIdEsperado})`);
                            card.remove();
                            cardsRemovidos++;
                        }
                    });
                    if (cardsRemovidos > 0) {
                        console.log(`[ETAPA] 🔧 Filtragem aplicada: ${cardsRemovidos} cards com StatusID incorreto foram removidos`);
                    }
                    
                    // Só chama rebindEventosCards se o container ainda existir
                    if (loadState.container && document.contains(loadState.container)) {
                        rebindEventosCards();
                        try {
                            const cardsCarregados = loadState.container.querySelectorAll(".card").length;
                            console.log(`[ETAPA] Reset completo: ${cardsCarregados} cards inseridos (após filtragem)`);
                        } catch (e) {
                            console.warn("[ETAPA] Erro ao contar cards:", e);
                        }
                    }
                } else {
                    console.warn(`[ETAPA] Resposta sem HTML para status ${statusId}`);
                    if (loadState.container) {
                        loadState.container.innerHTML = "<p style='text-align:center;padding:20px;color:#666;'>Nenhum card encontrado para este status.</p>";
                    }
                    // CRÍTICO: Atualiza total_registros para 0 quando não há cards
                    if (data.total_registros !== undefined) {
                        loadState.totalRegistros = data.total_registros;
                    } else {
                        loadState.totalRegistros = 0;
                    }
                    console.log(`[ETAPA] Total registros atualizado para 0 (sem cards para status ${statusId})`);
                }
                
                // Atualiza lembretes de forma assíncrona
                if (typeof window.atualizarCardsLembretes === "function") {
                    setTimeout(() => {
                        try {
                            window.atualizarCardsLembretes();
                        } catch (e) {
                            console.warn("Erro ao atualizar lembretes:", e);
                        }
                    }, 100);
                }
                
                // Atualiza filtros se disponíveis
                if (data.filters) {
                    atualizarOpcoesFiltros(data.filters);
                }
                
                // Atualiza estado de paginação
                loadState.page = data.page || page;
                loadState.totalPages = data.total_pages || 1;
                // CRÍTICO: Atualiza total_registros sempre, mesmo se for 0
                // Isso garante que o contador mostre o valor correto para o status atual
                if (data.total_registros !== undefined) {
                    loadState.totalRegistros = data.total_registros;
                    console.log(`[ETAPA] Total registros atualizado para status ${statusId}: ${loadState.totalRegistros}`);
                } else {
                    // Se não veio total_registros, usa o número de cards carregados
                    const cardsCarregados = loadState.container ? loadState.container.querySelectorAll(".card").length : 0;
                    loadState.totalRegistros = cardsCarregados;
                    console.log(`[ETAPA] ⚠️ total_registros não veio na resposta, usando cards carregados: ${loadState.totalRegistros}`);
                }
                loadState.statusId = String(statusId);
                if (loadState.container) {
                    loadState.container.dataset.page = String(loadState.page);
                    loadState.container.dataset.totalPages = String(loadState.totalPages);
                    loadState.container.dataset.statusId = String(statusId);
                }
                
                // CRÍTICO: Atualiza contador de cards após carregar dados
                // Isso garante que o contador mostre o valor correto para o status atual
                try {
                    atualizarContadorCards();
                    console.log(`[ETAPA] Contador atualizado: ${loadState.container ? loadState.container.querySelectorAll(".card").length : 0} / ${loadState.totalRegistros} cards`);
                } catch (e) {
                    console.warn("[ETAPA] Erro ao atualizar contador de cards:", e);
                }
                
                // Log de debug detalhado
                try {
                    const cardsAtuais = loadState.container && document.contains(loadState.container) 
                        ? loadState.container.querySelectorAll(".card").length : 0;
                    console.log(`[ETAPA] Status ${statusId} | Página ${loadState.page}/${loadState.totalPages} | Cards carregados: ${cardsAtuais} | Total registros: ${loadState.totalRegistros}`);
                    
                    // Carrega TODOS os cards restantes se necessário
                    if (loadState.totalRegistros > 0 && cardsAtuais < loadState.totalRegistros && loadState.page < loadState.totalPages) {
                        console.log(`[ETAPA] Carregando cards restantes: ${cardsAtuais}/${loadState.totalRegistros}`);
                        await carregarTodosCards(statusId);
                    }
                } catch (e) {
                    console.warn("[ETAPA] Erro ao verificar cards:", e);
                }
            } else if (data && data.html && data.html.trim()) {
                // Adiciona mais cards (append)
                if (!loadState.container) {
                    console.error(`[ETAPA] Container não encontrado para append`);
                    return;
                }
                const tempDiv = document.createElement("div");
                tempDiv.innerHTML = data.html;
                
                // CRÍTICO: Filtra cards por StatusID antes de adicionar ao DOM
                // Isso garante que apenas cards do status correto sejam adicionados
                const statusIdEsperado = String(statusId);
                const cardsNovos = tempDiv.querySelectorAll(".card");
                let cardsRemovidos = 0;
                cardsNovos.forEach(card => {
                    const cardStatusId = card.dataset.status;
                    if (cardStatusId !== statusIdEsperado) {
                        console.warn(`[ETAPA] ⚠️ Card com StatusID incorreto ignorado: SolicitacaoID=${card.dataset.solicitacao}, StatusID=${cardStatusId} (esperado: ${statusIdEsperado})`);
                        card.remove();
                        cardsRemovidos++;
                    }
                });
                if (cardsRemovidos > 0) {
                    console.log(`[ETAPA] 🔧 Filtragem aplicada: ${cardsRemovidos} cards com StatusID incorreto foram ignorados`);
                }
                
                const fragment = document.createDocumentFragment();
                while (tempDiv.firstChild) {
                    fragment.appendChild(tempDiv.firstChild);
                }
                loadState.container.appendChild(fragment);
                if (loadState.container) {
                    rebindEventosCards();
                }
                
                loadState.page = data.page || page;
                loadState.totalPages = data.total_pages || loadState.totalPages;
                if (data.total_registros !== undefined && data.total_registros > 0) {
                    loadState.totalRegistros = data.total_registros;
                }
                if (loadState.container) {
                    loadState.container.dataset.page = String(loadState.page);
                    loadState.container.dataset.totalPages = String(loadState.totalPages);
                }
                try {
                    atualizarContadorCards();
                } catch (e) {
                    console.warn("[ETAPA] Erro ao atualizar contador de cards:", e);
                }
            }
            
            // Carrega contadores apenas no reset (com tratamento de erro)
            if (reset) {
                try {
                    await carregarContadores();
                } catch (e) {
                    console.warn("[ETAPA] Erro ao carregar contadores:", e);
                }
            }
            
        } catch (err) {
            // Ignora erros de abort
            if (err.name === "AbortError") {
                console.log(`[ETAPA] Requisição cancelada para status ${statusId}`);
                return;
            }
            
            console.error("⚠️ Erro ao carregar etapa:", err.message || err);
            
            // Mostra mensagem de erro amigável
            if (loadState.loadingEl) {
                loadState.loadingEl.textContent = "Erro ao carregar. Tente novamente.";
                setTimeout(() => {
                    if (loadState.loadingEl) {
                        loadState.loadingEl.classList.remove("is-visible");
                    }
                }, 3000);
            }
            
            // Mostra mensagem no container também (só se container existir)
            if (loadState.container && reset) {
                try {
                    loadState.container.innerHTML = "<p style='text-align:center;padding:20px;color:#e74c3c;'>Erro ao carregar cards. Por favor, recarregue a página.</p>";
                } catch (e) {
                    console.error("Erro ao atualizar container:", e);
                }
            }
            
        } finally {
            // Só reseta isLoading se esta requisição ainda for a atual (não foi substituída por outra)
            if (token === loadState.requestToken) {
                loadState.isLoading = false;
            }
            
            // Remove loading indicator
            if (loadState.loadingEl) {
                loadState.loadingEl.classList.remove("is-visible");
            }
            
            // Reconecta observer após reset
            if (reset && loadState.sentinel) {
                // Aguarda um pouco para garantir que o DOM foi atualizado
                setTimeout(() => {
                    if (!loadState.observer) {
                        criarObserver();
                    }
                    if (loadState.sentinel && loadState.observer) {
                        loadState.observer.observe(loadState.sentinel);
                        console.log(`[ETAPA] Observer reconectado para status ${statusId}`);
                    }
                }, 200);
            }
            
            // Mostra mensagem de fim se necessário
            if (loadState.endNotice) {
                try {
                    const cardsAtuais = loadState.container && document.contains(loadState.container) 
                        ? loadState.container.querySelectorAll(".card").length : 0;
                    const chegouAoFim = loadState.page >= loadState.totalPages && 
                                        (loadState.totalRegistros === 0 || cardsAtuais >= loadState.totalRegistros);
                    loadState.endNotice.style.display = chegouAoFim ? "block" : "none";
                } catch (e) {
                    console.warn("[ETAPA] Erro ao verificar fim da lista:", e);
                }
            }
        }
    }
    
    // Nova função para carregar mais cards (limitado para evitar lentidão)
    async function carregarTodosCards(statusId) {
        if (!loadState.container || loadState.isLoading) return;
        
        // Limita a 2 páginas extras no carregamento automático (total ~150 cards)
        // Restante carrega via scroll infinito para melhor performance inicial
        const paginasRestantes = loadState.totalPages - loadState.page;
        const maxTentativas = Math.min(2, Math.max(0, paginasRestantes));
        if (maxTentativas <= 0) return;
        let tentativas = 0;
        
        console.log(`[CARREGAR_TODOS] Iniciando carregamento completo para status ${statusId}`);
        
        while (
            tentativas < maxTentativas &&
            loadState.page < loadState.totalPages &&
            !loadState.isLoading
        ) {
            const cardsAtuais = loadState.container ? loadState.container.querySelectorAll(".card").length : 0;
            
            // Se já carregou todos, para
            if (loadState.totalRegistros > 0 && cardsAtuais >= loadState.totalRegistros) {
                console.log(`[CARREGAR_TODOS] Todos os cards carregados: ${cardsAtuais}/${loadState.totalRegistros}`);
                break;
            }
            
            tentativas += 1;
            const proximaPagina = loadState.page + 1;
            
            console.log(`[CARREGAR_TODOS] Carregando página ${proximaPagina}/${loadState.totalPages} (tentativa ${tentativas})`);
            
            try {
                loadState.isLoading = true;
                const token = loadState.requestToken;
                loadState.abortController = new AbortController();
                
                const params = montarParams(proximaPagina, statusId);
                params.set("_t", String(Date.now()));
                
                const timeoutId = setTimeout(() => {
                    if (loadState.abortController) {
                        loadState.abortController.abort();
                    }
                }, 15000);
                
                const resp = await fetch(
                    `${baseUrl}?${params.toString()}`,
                    { 
                        cache: "no-store", 
                        signal: loadState.abortController.signal,
                        headers: {
                            "X-Requested-With": "XMLHttpRequest"
                        }
                    }
                );
                
                clearTimeout(timeoutId);
                
                if (!resp.ok) {
                    throw new Error(`Falha ao carregar página ${proximaPagina}: ${resp.status}`);
                }
                
                const data = await resp.json();
                
                // Verifica se requisição ainda é válida
                if (token !== loadState.requestToken) {
                    console.log(`[CARREGAR_TODOS] Requisição inválida, parando`);
                    break;
                }
                
                if (data.html && data.html.trim()) {
                    const tempDiv = document.createElement("div");
                    tempDiv.innerHTML = data.html;
                    
                    // CRÍTICO: Filtra cards por StatusID antes de adicionar ao DOM
                    const statusIdEsperado = String(statusId);
                    const cardsNovos = tempDiv.querySelectorAll(".card");
                    let cardsRemovidos = 0;
                    cardsNovos.forEach(card => {
                        const cardStatusId = card.dataset.status;
                        if (cardStatusId !== statusIdEsperado) {
                            console.warn(`[CARREGAR_TODOS] ⚠️ Card com StatusID incorreto ignorado: SolicitacaoID=${card.dataset.solicitacao}, StatusID=${cardStatusId} (esperado: ${statusIdEsperado})`);
                            card.remove();
                            cardsRemovidos++;
                        }
                    });
                    if (cardsRemovidos > 0) {
                        console.log(`[CARREGAR_TODOS] 🔧 Filtragem aplicada: ${cardsRemovidos} cards com StatusID incorreto foram ignorados`);
                    }
                    
                    const fragment = document.createDocumentFragment();
                    while (tempDiv.firstChild) {
                        fragment.appendChild(tempDiv.firstChild);
                    }
                    loadState.container.appendChild(fragment);
                    rebindEventosCards();
                    
                    loadState.page = data.page || proximaPagina;
                    loadState.totalPages = data.total_pages || loadState.totalPages;
                    if (data.total_registros !== undefined && data.total_registros > 0) {
                        loadState.totalRegistros = data.total_registros;
                    }
                    if (loadState.container) {
                        loadState.container.dataset.page = String(loadState.page);
                        loadState.container.dataset.totalPages = String(loadState.totalPages);
                    }
                    atualizarContadorCards();
                    
                    const cardsDepois = loadState.container ? loadState.container.querySelectorAll(".card").length : 0;
                    console.log(`[CARREGAR_TODOS] Página ${proximaPagina} carregada: ${cardsDepois} cards totais`);
                } else {
                    console.warn(`[CARREGAR_TODOS] Página ${proximaPagina} sem HTML`);
                    break;
                }
                
                // Pequeno delay entre requisições
                await new Promise(resolve => setTimeout(resolve, 100));
                
            } catch (err) {
                if (err.name === "AbortError") {
                    console.log(`[CARREGAR_TODOS] Requisição cancelada`);
                    break;
                }
                console.error(`[CARREGAR_TODOS] Erro ao carregar página ${proximaPagina}:`, err.message);
                break;
            } finally {
                loadState.isLoading = false;
            }
        }
        
        const cardsFinais = loadState.container ? loadState.container.querySelectorAll(".card").length : 0;
        console.log(`[CARREGAR_TODOS] Finalizado: ${cardsFinais}/${loadState.totalRegistros} cards carregados`);
        atualizarContadorCards();
    }

    // ======================================================
    // 🔹 FUNÇÃO GLOBAL PARA LIMPAR FILTROS
    // ======================================================
    function limparFiltros() {
        console.log("🧹 Limpando filtros...");

        // Fecha dropdowns
        document.querySelectorAll(".multiselect.active").forEach(ms => ms.classList.remove("active"));

        // Limpa busca
        const busca = document.getElementById("buscaInput");
        if (busca) busca.value = "";

        // Desmarca checkboxes e reseta labels
        ["medico", "convenio", "empresa", "marca"].forEach(tipo => {
            const dropdown = document.getElementById(`${tipo}Dropdown`);
            if (dropdown) dropdown.querySelectorAll("input").forEach(chk => (chk.checked = false));

            const label = document.querySelector(`#${tipo}Filter .selected-text`);
            if (label) {
                label.textContent =
                    tipo === "marca" ? "Todas as Marcas" :
                    tipo === "empresa" ? "Todas as Empresas" :
                    tipo === "convenio" ? "Todos os Convênios" :
                    "Todos os Médicos";
            }
        });

        // Mostra apenas os cards da aba ativa
        if (loadState.container) {
            loadState.container.querySelectorAll(".card").forEach(card => {
                card.style.display =
                    (statusAtivo && card.dataset.status !== statusAtivo) ? "none" : "block";
            });
        }

        carregarEtapa(statusAtivo, 1, true);

        console.log("✅ Filtros limpos com sucesso!");
    }

    // ======================================================
    // 🔹 VINCULAR O BOTÃO FIXO NO HTML
    // ======================================================
    function vincularBotaoLimpar() {
        const btn = document.getElementById("btnLimparFiltros");
        if (!btn) {
            console.warn("⚠️ Botão #btnLimparFiltros não encontrado.");
            return;
        }

        btn.addEventListener("click", e => {
            e.preventDefault();
            limparFiltros(); // 🔹 chama a função de limpeza centralizada
        });

        console.log("✅ Botão de limpar filtros vinculado com sucesso!");
    }

    // ======================================================
    // 🔹 LOADING OVERLAY
    // ======================================================
    document.body.classList.add("loading");

    window.addEventListener("DOMContentLoaded", () => {
        const overlay = document.getElementById("loadingOverlay");
        const container = document.querySelector(".container-principal");
        const cardsContainer = document.querySelector(".cards-container");

        const esconderOverlay = () => {
            if (overlay) {
                overlay.classList.add("hidden");
                overlay.style.pointerEvents = "none";
            }
            document.body.classList.remove("loading");
            if (container) {
                container.style.opacity = 1;
                container.style.pointerEvents = "auto";
            }
        };

        // O servidor informa quantos registros a etapa tem. Quando é 0, a lista está
        // legitimamente vazia e nenhum card vai aparecer — esperar pelo observer só
        // faria a tela ficar presa até o timeout de segurança.
        const totalRegistros = cardsContainer
            ? parseInt(cardsContainer.dataset.totalRegistros, 10)
            : NaN;

        const jaTemCards = cardsContainer && cardsContainer.querySelectorAll(".card").length > 0;
        if (jaTemCards) {
            setTimeout(esconderOverlay, 250);
        } else if (totalRegistros === 0) {
            esconderOverlay();
        } else if (cardsContainer) {
            // Timeout de segurança: esconde overlay após 3 segundos
            const timeoutSeguranca = setTimeout(() => {
                console.warn("[OVERLAY] Timeout de segurança: escondendo overlay após 3s");
                esconderOverlay();
            }, 3000);
            
            // Esconde overlay quando o container receber qualquer conteúdo (cards ou mensagem "nenhum card")
            const observer = new MutationObserver(() => {
                clearTimeout(timeoutSeguranca);
                requestAnimationFrame(() => setTimeout(esconderOverlay, 80));
                observer.disconnect();
            });
            observer.observe(cardsContainer, { childList: true, subtree: true });
            
            // Limpa timeout quando observer é desconectado
            const originalDisconnect = observer.disconnect.bind(observer);
            observer.disconnect = () => {
                clearTimeout(timeoutSeguranca);
                originalDisconnect();
            };
        } else {
            // Se não há cardsContainer, esconde após 2 segundos
            setTimeout(esconderOverlay, 2000);
        }
    });

    // ======================================================
    // 🔹 DROPDOWNS MULTISELECT
    // ======================================================
    window.toggleDropdown = function (tipo) {
        const element = document.getElementById(tipo + "Filter");
        const isActive = element.classList.contains("active");
        document.querySelectorAll(".multiselect").forEach(ms => ms.classList.remove("active"));
        if (!isActive) element.classList.add("active");
    };

    window.updateSelected = function (tipo) {
        const dropdown = document.getElementById(tipo + "Dropdown");
        const selected = Array.from(dropdown.querySelectorAll("input:checked")).map(i => i.value);
        const label = document.querySelector(`#${tipo}Filter .selected-text`);

        if (selected.length === 0) {
            label.textContent =
                tipo === "marca" ? "Todas as Marcas" :
                tipo === "empresa" ? "Todas as Empresas" :
                tipo === "convenio" ? "Todos os Convênios" :
                "Todos os Médicos";
        } else if (selected.length === 1) {
            label.textContent = selected[0];
        } else {
            label.textContent = `${selected.length} selecionados`;
        }
        /* Filtro só aplica ao clicar fora do dropdown (ver handler de clique fora) */
    };

    // ======================================================
    // 🔹 FILTRAR CARDS E CONTADORES
    // ======================================================
    function obterSelecionados(tipo) {
        return Array.from(document.querySelectorAll(`#${tipo}Dropdown input:checked`)).map(i => i.value);
    }

    function filtrosAtivos() {
        const busca = (document.getElementById("buscaInput")?.value || "").trim();
        return (
            !!busca ||
            obterSelecionados("medico").length > 0 ||
            obterSelecionados("convenio").length > 0 ||
            obterSelecionados("empresa").length > 0 ||
            obterSelecionados("marca").length > 0
        );
    }

    async function carregarContadores() {
        try {
            if (!contadoresUrl) {
                console.warn("[CONTADORES] URL de contadores não definida");
                return;
            }
            const params = montarParams(1, statusAtivo);
            params.delete("page");
            params.delete("per_page");
            params.delete("status_id");
            // Adiciona timestamp para evitar cache do navegador
            params.set("_t", String(Date.now()));
            params.set("_nocache", String(Math.random()));
            const resp = await fetch(`${contadoresUrl}?${params.toString()}`, { cache: "no-store" });
            if (!resp.ok) throw new Error("Falha ao carregar contadores");
            const contentType = resp.headers.get("content-type") || "";
            if (!contentType.includes("application/json")) {
                console.warn("[CONTADORES] Resposta não é JSON (provavelmente redirect/erro):", contentType);
                return;
            }
            const data = await resp.json();
            const counts = data.status_counts || {};
            if (!filtrosAtivos()) {
                Object.keys(counts).forEach(s => {
                    contadoresOriginais[s] = counts[s] || 0;
                });
            }
            // Verifica se a função existe antes de chamar
            if (typeof window.atualizarContadores === "function") {
                window.atualizarContadores(true, counts);
            } else {
                console.warn("[CONTADORES] Função atualizarContadores não encontrada");
            }
        } catch (err) {
            console.warn("⚠️ Erro ao carregar contadores:", err);
        }
    }

    function montarParams(page, statusId) {
        const busca = (document.getElementById("buscaInput")?.value || "").trim();
        const medicos = obterSelecionados("medico");
        const convenios = obterSelecionados("convenio");
        const empresas = obterSelecionados("empresa");
        const marcas = obterSelecionados("marca");

        // IMPORTANTE: Quando statusId é passado explicitamente (ex: clique na aba), SEMPRE usa ele
        // NÃO substituir por "primeira aba com cards" - usuário pode querer ver etapa vazia
        let statusIdFinal = statusId || statusAtivo || loadState.statusId;
        
        // Fallback APENAS quando statusIdFinal está vazio/null (ex: filtros, busca inicial)
        if (!statusIdFinal) {
            const todasAbas = document.querySelectorAll(".tab");
            for (const tab of todasAbas) {
                const match = tab.textContent.match(/\((\d+)\)/);
                const count = match ? parseInt(match[1]) : 0;
                if (count > 0) {
                    statusIdFinal = tab.dataset.status;
                    console.log(`[MONTAR_PARAMS] Fallback: usando primeira aba com cards: ${statusIdFinal}`);
                    break;
                }
            }
            if (!statusIdFinal && todasAbas.length > 0) {
                statusIdFinal = todasAbas[0].dataset.status;
            }
        }
        
        console.log(`[MONTAR_PARAMS] page=${page}, statusId=${statusId}, statusIdFinal=${statusIdFinal}`);
        const params = new URLSearchParams({
            partial: "1",
            page: String(page),
            per_page: String(loadState.perPage),
            status_id: String(statusIdFinal || "")
        });
        if (busca) params.set("busca", busca);
        medicos.forEach(m => params.append("medico", m));
        convenios.forEach(c => params.append("convenio", c));
        empresas.forEach(e => params.append("empresa", e));
        marcas.forEach(m => params.append("marca", m));
        return params;
    }

    window.filtrarCards = function () {
        carregarEtapa(statusAtivo, 1, true);
    };

    window.atualizarContadores = function (filtroAtivo = false, contagemFiltrada = null) {
        try {
            const tabs = document.querySelectorAll(".tab");
            if (!tabs || tabs.length === 0) {
                console.warn("[CONTADORES] Nenhuma aba encontrada");
                return;
            }

            // Uma única passagem: monta mapa status -> contagem (independente por etapa)
            const contagemPorStatus = {};
            tabs.forEach(tab => { 
                if (tab && tab.dataset && tab.dataset.status) {
                    contagemPorStatus[tab.dataset.status] = 0;
                }
            });

            if (filtroAtivo) {
                if (contagemFiltrada) {
                    Object.keys(contagemPorStatus).forEach(s => {
                        contagemPorStatus[s] = contagemFiltrada[s] || 0;
                    });
                }
            } else {
                Object.keys(contadoresOriginais).forEach(s => {
                    contagemPorStatus[s] = contadoresOriginais[s] || 0;
                });
            }

            tabs.forEach(tab => {
                if (!tab || !tab.dataset || !tab.dataset.status) {
                    return;
                }
                const status = tab.dataset.status;
                const nome = tab.dataset.statusName || tab.textContent.replace(/\(\d+\)/, "").trim();
                tab.textContent = `${nome} (${contagemPorStatus[status] ?? 0})`;
            });
        } catch (e) {
            console.error("[CONTADORES] Erro ao atualizar contadores:", e);
        }
    };

    let filtrosDisponiveis = null;

    window.atualizarOpcoesFiltros = function (filtros = null) {
        if (filtros) {
            filtrosDisponiveis = filtros;
        }
        if (!filtrosDisponiveis) {
            return;
        }
        preencherOpcoes("medico", new Set(filtrosDisponiveis.medicos || []));
        preencherOpcoes("convenio", new Set(filtrosDisponiveis.convenios || []));
        preencherOpcoes("empresa", new Set(filtrosDisponiveis.empresas || []));
        preencherOpcoes("marca", new Set(filtrosDisponiveis.marcas || []));
    };

    window.preencherOpcoes = function (tipo, conjunto) {
        const dropdown = document.getElementById(`${tipo}Dropdown`);
        if (!dropdown) {
            console.warn(`[FILTROS] Dropdown ${tipo}Dropdown não encontrado`);
            return;
        }
        const selecionadosAtuais = new Set(
            Array.from(dropdown.querySelectorAll("input:checked")).map(i => i.value)
        );
        dropdown.innerHTML = "";
        if (conjunto.size === 0) {
            dropdown.innerHTML = `<label><em>Nenhum disponível</em></label>`;
            return;
        }
        Array.from(conjunto).sort().forEach(valor => {
            const lbl = document.createElement("label");
            const checked = selecionadosAtuais.has(valor) ? "checked" : "";
            lbl.innerHTML = `<input type="checkbox" value="${valor}" onchange="updateSelected('${tipo}')" ${checked}> ${valor}`;
            dropdown.appendChild(lbl);
        });
    };

    // ======================================================
    // 🔹 ABRIR MODAL DE VINCULAR CIRURGIA (SEGURA)
    // ======================================================
    window.abrirModalVincular = function (solicitacaoID) {

        console.log("🔗 Abrindo modal Vincular Cirurgia para:", solicitacaoID);

        // Garantir que o modal foi carregado
        const garantirModal = () => {
            const input = document.getElementById("modalSolicitacaoID");
            const modalEl = document.getElementById("modalVincularCirurgia");

            if (!input || !modalEl) {
                console.warn("⏳ Aguardando modal carregar...");
                return setTimeout(garantirModal, 50); // tenta novamente
            }

            // Preenche o input hidden
            input.value = solicitacaoID;

            // Abre o modal Bootstrap
            const modal = new bootstrap.Modal(modalEl);
            modal.show();
        };

        garantirModal();
    };
   
    // Namespace público para evitar globais soltos
    window.autorizacaoOrientador = window.autorizacaoOrientador || {};
    window.autorizacaoOrientador.getContadoresOriginais = () => contadoresOriginais;
    window.autorizacaoOrientador.atualizarContadores = window.atualizarContadores;
    window.autorizacaoOrientador.filtrarCards = window.filtrarCards;
    window.autorizacaoOrientador.atualizarOpcoesFiltros = window.atualizarOpcoesFiltros;

    // Exposição controlada para uso externo
    window.moverCardParaStatus14 = function (solicitacaoID) {
        const card = document.querySelector(`.card[data-solicitacao="${solicitacaoID}"]`);
        if (!card) return;

        const statusAnterior = card.dataset.status;
        card.dataset.status = "14";

        const orig = window.autorizacaoOrientador.getContadoresOriginais();
        if (orig) {
            if (orig[statusAnterior] !== undefined) orig[statusAnterior] = Math.max(0, (orig[statusAnterior] || 0) - 1);
            if (orig["14"] !== undefined) orig["14"] = (orig["14"] || 0) + 1;
        }

        const destino = document.querySelector(".cards-container");
        card.classList.add("card-move");

        setTimeout(() => {
            if (destino) destino.appendChild(card);
            card.classList.remove("card-move");
            card.classList.add("card-move-ok");
            setTimeout(() => card.classList.remove("card-move-ok"), 800);
            if (typeof window.atualizarContadores === "function") window.atualizarContadores(false);
        }, 300);
    };
})();

