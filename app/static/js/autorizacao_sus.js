(() => {
    'use strict';
    
    const BASE_URL = "/autorizacao_sus";
    const CONTADORES_URL = "/autorizacao_sus/contadores";
    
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
        perPage: 20,
        totalRegistros: 0,
        statusId: null,
        isLoading: false,
        abortController: null,
        requestToken: 0,
        observer: null
    };

    // ======================================================
    // INICIALIZAÇÃO
    // ======================================================
    document.addEventListener("DOMContentLoaded", () => {
        console.log("[AUTORIZACAO_SUS] Inicializando...");
        
        // Verifica se há cards no HTML ANTES de inicializar
        const container = document.getElementById("cardsContainer");
        if (container) {
            const cardsAntes = container.querySelectorAll(".card").length;
            console.log(`[AUTORIZACAO_SUS] Cards no HTML antes da inicialização: ${cardsAntes}`);
            if (cardsAntes > 0) {
                const statusIds = Array.from(container.querySelectorAll(".card")).map(c => c.dataset.status).filter(s => s);
                console.log(`[AUTORIZACAO_SUS] StatusIDs dos cards no HTML: ${[...new Set(statusIds)]}`);
            }
        }
        
        inicializarInfiniteScroll();
        inicializarFiltros();
        vincularBotaoLimpar();
        
        // Verifica novamente após inicialização
        setTimeout(() => {
            if (container) {
                const cardsDepois = container.querySelectorAll(".card").length;
                console.log(`[AUTORIZACAO_SUS] Cards no HTML após inicialização: ${cardsDepois}`);
                if (cardsDepois === 0 && cardsAntes > 0) {
                    console.error(`[AUTORIZACAO_SUS] ❌ ERRO: Cards foram removidos durante inicialização! Tinha ${cardsAntes}, agora tem ${cardsDepois}`);
                }
            }
        }, 500);
    });

    // ======================================================
    // INFINITE SCROLL
    // ======================================================
    function inicializarInfiniteScroll() {
        loadState.container = document.getElementById("cardsContainer");
        loadState.sentinel = document.getElementById("cardsSentinel");
        if (!loadState.container || !loadState.sentinel) {
            console.error("[AUTORIZACAO_SUS] Container ou sentinel não encontrado");
            return;
        }
        
        loadState.endNotice = document.getElementById("fimLista");
        loadState.loadingEl = document.getElementById("loadingEtapa");
        loadState.contadorEl = document.getElementById("contadorCards");
        loadState.cardsCarregadosEl = document.getElementById("cardsCarregados");
        loadState.cardsTotalEl = document.getElementById("cardsTotal");

        loadState.page = parseInt(loadState.container.dataset.page || "1", 10);
        loadState.totalPages = parseInt(loadState.container.dataset.totalPages || "1", 10);
        loadState.perPage = parseInt(loadState.container.dataset.perPage || "20", 10);
        loadState.query = loadState.container.dataset.query || "";
        
        // Verifica se há cards no HTML inicial
        const cardsIniciais = loadState.container ? Array.from(loadState.container.querySelectorAll(".card")) : [];
        const cardsIniciaisCount = cardsIniciais.length;
        
        console.log(`[AUTORIZACAO_SUS] 🔍 inicializarInfiniteScroll: encontrados ${cardsIniciaisCount} cards no HTML inicial`);
        
        if (cardsIniciaisCount > 0) {
            // Determina o StatusID dos cards iniciais para inicializar corretamente
            const statusIdsCards = cardsIniciais.map(c => c.dataset.status).filter(s => s);
            const statusIdMaisComum = statusIdsCards.length > 0 
                ? statusIdsCards.reduce((a, b, _, arr) => arr.filter(v => v === a).length >= arr.filter(v => v === b).length ? a : b)
                : null;
            
            // IMPORTANTE: Inicializa totalRegistros com o número de cards encontrados
            // Isso será usado pelo contador até que seja atualizado pela resposta do servidor
            loadState.totalRegistros = cardsIniciaisCount;
            if (statusIdMaisComum) {
                loadState.statusId = statusIdMaisComum;
            }
            
            console.log(`[AUTORIZACAO_SUS] ✅ Cards iniciais detectados:`);
            console.log(`[AUTORIZACAO_SUS]   - Quantidade: ${cardsIniciaisCount}`);
            console.log(`[AUTORIZACAO_SUS]   - StatusIDs: ${[...new Set(statusIdsCards)]}`);
            console.log(`[AUTORIZACAO_SUS]   - StatusID mais comum: ${statusIdMaisComum}`);
            console.log(`[AUTORIZACAO_SUS]   - totalRegistros inicializado: ${loadState.totalRegistros}`);
            console.log(`[AUTORIZACAO_SUS]   - statusId inicializado: ${loadState.statusId}`);
        } else {
            console.log(`[AUTORIZACAO_SUS] ⚠️ Nenhum card encontrado no HTML inicial`);
            loadState.totalRegistros = 0;
        }

        criarObserver();
        if (loadState.sentinel) {
            loadState.observer.observe(loadState.sentinel);
        }
        
        atualizarContadorCards();
    }

    function criarObserver() {
        loadState.observer = new IntersectionObserver(entries => {
            if (entries.some(e => e.isIntersecting) && !loadState.isLoading) {
                if (loadState.page < loadState.totalPages) {
                    carregarProximaPagina();
                }
            }
        }, { 
            rootMargin: "300px",
            threshold: 0.1 
        });
    }

    // ======================================================
    // FILTROS E ABAS
    // ======================================================
    function inicializarFiltros() {
        // Busca
        const buscaInput = document.getElementById("buscaInput");
        if (buscaInput) {
            let debounceBusca = null;
            const aplicarBusca = () => {
                clearTimeout(debounceBusca);
                debounceBusca = setTimeout(() => {
                    if (typeof window.filtrarCards === "function") {
                        window.filtrarCards();
                    }
                }, 250);
            };
            buscaInput.addEventListener("input", aplicarBusca);
            buscaInput.addEventListener("change", aplicarBusca);
        }

        // Encontra aba ativa ou primeira com cards
        let abaAtiva = document.querySelector(".tab.active");
        const todasAbas = document.querySelectorAll(".tab");
        
        // CRÍTICO: Se há cards no HTML inicial, PRIORIZA a aba correspondente aos cards
        const cardsIniciaisCheck = loadState.container ? Array.from(loadState.container.querySelectorAll(".card")) : [];
        let statusIdCardsIniciais = null;
        if (cardsIniciaisCheck.length > 0) {
            const statusIdsCards = cardsIniciaisCheck.map(c => c.dataset.status).filter(s => s);
            statusIdCardsIniciais = statusIdsCards.length > 0 
                ? statusIdsCards.reduce((a, b, _, arr) => arr.filter(v => v === a).length >= arr.filter(v => v === b).length ? a : b)
                : null;
            console.log(`[AUTORIZACAO_SUS] StatusID dos cards iniciais: ${statusIdCardsIniciais}`);
            
            // Se há cards iniciais, PRIORIZA a aba correspondente mesmo se já houver uma aba ativa
            if (statusIdCardsIniciais) {
                for (const tab of todasAbas) {
                    if (tab.dataset.status === String(statusIdCardsIniciais)) {
                        abaAtiva = tab;
                        console.log(`[AUTORIZACAO_SUS] ✅ PRIORIZANDO aba dos cards iniciais: status=${statusIdCardsIniciais} (em vez da aba ativa do template)`);
                        break;
                    }
                }
            }
        }
        
        if (abaAtiva) {
            const match = abaAtiva.textContent.match(/\((\d+)\)/);
            const count = match ? parseInt(match[1]) : 0;
            if (count === 0 && cardsIniciais.length === 0) {
                abaAtiva = null; // Aba ativa não tem cards E não há cards iniciais, procura outra
            }
        }
        
        if (!abaAtiva) {
            // Procura primeira aba com cards
            for (const tab of todasAbas) {
                const match = tab.textContent.match(/\((\d+)\)/);
                const count = match ? parseInt(match[1]) : 0;
                if (count > 0) {
                    abaAtiva = tab;
                    console.log(`[AUTORIZACAO_SUS] Primeira aba com cards encontrada: status=${tab.dataset.status}, count=${count}`);
                    break;
                }
            }
        }
        
        if (!abaAtiva && todasAbas.length > 0) {
            abaAtiva = todasAbas[0];
            console.log(`[AUTORIZACAO_SUS] Usando primeira aba como fallback: status=${abaAtiva.dataset.status}`);
        }

        // Armazena contadores originais
        todasAbas.forEach(tab => {
            const status = tab.dataset.status;
            const match = tab.textContent.match(/\((\d+)\)/);
            contadoresOriginais[status] = match ? parseInt(match[1]) : 0;
        });

        // Seleciona aba inicial
        if (abaAtiva) {
            const statusSelecionado = abaAtiva.dataset.status;
            statusAtivo = statusSelecionado;
            loadState.statusId = statusSelecionado;
            
            document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
            abaAtiva.classList.add("active");
            
            console.log(`[AUTORIZACAO_SUS] Aba inicial: status=${statusSelecionado}, texto="${abaAtiva.textContent.trim()}"`);
            
            // Verifica se já existem cards no HTML inicial
            const cardsIniciais = loadState.container ? Array.from(loadState.container.querySelectorAll(".card")) : [];
            const statusIdContainer = loadState.container ? loadState.container.dataset.statusId : null;
            
            console.log(`[AUTORIZACAO_SUS] 🔍 Verificando cards iniciais: ${cardsIniciais.length} cards, statusIdContainer=${statusIdContainer}, statusSelecionado=${statusSelecionado}`);
            
            // Determina o StatusID dos cards iniciais
            const statusIdsCards = cardsIniciais.map(c => c.dataset.status).filter(s => s);
            const statusIdMaisComum = statusIdsCards.length > 0 
                ? statusIdsCards.reduce((a, b, _, arr) => arr.filter(v => v === a).length >= arr.filter(v => v === b).length ? a : b)
                : null;
            
            console.log(`[AUTORIZACAO_SUS] StatusID mais comum dos cards: ${statusIdMaisComum}`);
            console.log(`[AUTORIZACAO_SUS] Todos os StatusIDs dos cards: ${[...new Set(statusIdsCards)]}`);
            
            // Se já existem cards no HTML inicial
            if (cardsIniciais.length > 0) {
                const statusIdEsperado = String(statusSelecionado);
                const statusIdCardsCorresponde = statusIdMaisComum === statusIdEsperado;
                const statusIdContainerCorresponde = statusIdContainer === statusIdEsperado;
                
                console.log(`[AUTORIZACAO_SUS] Comparação: statusIdMaisComum=${statusIdMaisComum}, statusIdEsperado=${statusIdEsperado}, corresponde=${statusIdCardsCorresponde}`);
                
                if (statusIdCardsCorresponde || statusIdContainerCorresponde) {
                    console.log(`[AUTORIZACAO_SUS] ✅ Cards já existem no HTML (${cardsIniciais.length} cards) para status ${statusSelecionado} - mantendo cards`);
                    
                    // Apenas filtra os cards para garantir que estão corretos (sem remover todos)
                    let cardsRemovidos = 0;
                    cardsIniciais.forEach(card => {
                        const cardStatus = String(card.dataset.status || "");
                        if (cardStatus !== statusIdEsperado) {
                            console.warn(`[AUTORIZACAO_SUS] Card removido: StatusID=${cardStatus} (esperado: ${statusIdEsperado})`);
                            card.remove();
                            cardsRemovidos++;
                        }
                    });
                    if (cardsRemovidos > 0) {
                        console.log(`[AUTORIZACAO_SUS] ⚠️ ${cardsRemovidos} cards removidos por StatusID incorreto`);
                    }
                    
                    // Atualiza estado do loadState com base nos cards existentes
                    const cardsValidos = cardsIniciais.length - cardsRemovidos;
                    loadState.totalRegistros = cardsValidos;
                    loadState.statusId = statusSelecionado;
                    
                    console.log(`[AUTORIZACAO_SUS] ✅ ${cardsValidos} cards válidos mantidos no HTML inicial`);
                    console.log(`[AUTORIZACAO_SUS] ✅ loadState.totalRegistros=${loadState.totalRegistros}, loadState.statusId=${loadState.statusId}`);
                    
                    atualizarContadorCards();
                    rebindEventosCards();
                    
                // IMPORTANTE: Na inicialização, se os cards já estão corretos, não precisa buscar do servidor
                // Quando o usuário clicar em outra aba (event listener nas linhas 300+), SEMPRE buscará do backend
                console.log(`[AUTORIZACAO_SUS] ✅ Inicialização completa - cards mantidos do HTML inicial. Próximos cliques em abas buscarão do backend.`);
                return; // Sai da função sem fazer requisição AJAX na inicialização
                } else {
                    // Cards existem mas são de outro status - precisa recarregar para o status correto
                    console.log(`[AUTORIZACAO_SUS] ⚠️ Cards existem mas StatusID não corresponde (cards: ${statusIdMaisComum}, esperado: ${statusSelecionado}) - recarregando`);
                    atualizarOpcoesFiltros();
                    carregarEtapa(statusSelecionado, 1, true).then(() => {
                        console.log(`[AUTORIZACAO_SUS] ✅ Carregamento da aba status=${statusSelecionado} concluído`);
                    }).catch(err => {
                        console.error(`[AUTORIZACAO_SUS] ❌ Erro ao carregar aba status=${statusSelecionado}:`, err);
                    });
                }
            } else {
                // Não há cards - carrega do servidor
                console.log(`[AUTORIZACAO_SUS] ⚠️ Nenhum card no HTML inicial - carregando do servidor para status ${statusSelecionado}`);
                atualizarOpcoesFiltros();
                carregarEtapa(statusSelecionado, 1, true).then(() => {
                    console.log(`[AUTORIZACAO_SUS] ✅ Carregamento da aba status=${statusSelecionado} concluído`);
                }).catch(err => {
                    console.error(`[AUTORIZACAO_SUS] ❌ Erro ao carregar aba status=${statusSelecionado}:`, err);
                });
            }
        }

        // Clique nas abas
        console.log(`[AUTORIZACAO_SUS] Configurando eventos de clique para ${todasAbas.length} abas`);
        todasAbas.forEach((tab, index) => {
            const statusTab = tab.dataset.status;
            console.log(`[AUTORIZACAO_SUS] Configurando aba ${index + 1}: status=${statusTab}, texto="${tab.textContent.trim()}"`);
            
            // Remove listeners anteriores para evitar duplicação
            const novoListener = async (e) => {
                e.preventDefault();
                e.stopPropagation();
                
                console.log(`[AUTORIZACAO_SUS] 🖱️ Clique detectado na aba: status=${statusTab}`);
                
                const novoStatus = tab.dataset.status;
                if (!novoStatus) {
                    console.warn(`[AUTORIZACAO_SUS] ⚠️ Aba sem data-status`);
                    return;
                }
                
                console.log(`[AUTORIZACAO_SUS] Status atual: ${statusAtivo}, Novo status: ${novoStatus}`);
                
                if (novoStatus === statusAtivo) {
                    console.log(`[AUTORIZACAO_SUS] ℹ️ Já está na aba ${novoStatus}, ignorando`);
                    return;
                }
                
                if (loadState.isLoading) {
                    console.log(`[AUTORIZACAO_SUS] ⏳ Já está carregando, ignorando clique na aba ${novoStatus}`);
                    return;
                }
                
                console.log(`[AUTORIZACAO_SUS] 🔄 Troca de aba: ${statusAtivo} → ${novoStatus}`);
                
                // Atualiza UI imediatamente
                document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
                tab.classList.add("active");
                statusAtivo = novoStatus;
                loadState.statusId = novoStatus;
                
                console.log(`[AUTORIZACAO_SUS] ✅ UI atualizada: statusAtivo=${statusAtivo}, loadState.statusId=${loadState.statusId}`);
                
                // Limpa contador temporariamente enquanto carrega
                if (loadState.contadorEl) {
                    loadState.contadorEl.style.display = "none";
                }
                
                // Mostra loading enquanto carrega
                if (loadState.loadingEl) {
                    loadState.loadingEl.style.display = "block";
                    loadState.loadingEl.textContent = "Carregando cards...";
                }
                
                if (loadState.container) {
                    loadState.container.scrollTop = 0;
                    // Limpa conteúdo anterior enquanto carrega
                    loadState.container.innerHTML = "";
                }
                
                try {
                    // SEMPRE busca cards do backend quando o usuário clica em uma aba
                    console.log(`[AUTORIZACAO_SUS] 🔄 Buscando cards do backend para status ${novoStatus}`);
                    await carregarEtapa(novoStatus, 1, true);
                    console.log(`[AUTORIZACAO_SUS] ✅ Carregamento da aba ${novoStatus} concluído`);
                } catch (err) {
                    console.error(`[AUTORIZACAO_SUS] ❌ Erro ao carregar aba ${novoStatus}:`, err);
                    // Restaura aba anterior em caso de erro
                    const statusAnterior = statusAtivo; // statusAtivo já foi atualizado acima
                    document.querySelectorAll(".tab").forEach(t => {
                        if (t.dataset.status === statusAnterior) {
                            t.classList.add("active");
                        }
                    });
                    statusAtivo = statusAnterior;
                    loadState.statusId = statusAnterior;
                }
            };
            
            // Remove listener anterior se existir (usando cloneNode para remover todos)
            tab.removeEventListener("click", novoListener);
            tab.addEventListener("click", novoListener);
        });
        
        console.log(`[AUTORIZACAO_SUS] ✅ Eventos de clique configurados para ${todasAbas.length} abas`);
    }

    // ======================================================
    // CARREGAR ETAPA
    // ======================================================
    async function carregarEtapa(statusId, page = 1, reset = false) {
        if (!loadState.container) {
            loadState.container = document.getElementById("cardsContainer");
        }
        
        if (loadState.isLoading && !reset) {
            console.log("[AUTORIZACAO_SUS] Já está carregando, ignorando");
            return;
        }
        
        loadState.isLoading = true;
        
        if (loadState.loadingEl) {
            loadState.loadingEl.textContent = "Carregando etapa...";
            loadState.loadingEl.style.display = "block";
        }
        
        try {
            if (reset && loadState.abortController) {
                loadState.abortController.abort();
            }
            
            if (reset) {
                loadState.requestToken += 1;
                loadState.abortController = new AbortController();
                
                if (loadState.container) {
                    loadState.container.innerHTML = "";
                }
                
                loadState.page = 1;
                loadState.totalPages = 1;
                loadState.totalRegistros = 0;
                
                if (loadState.endNotice) {
                    loadState.endNotice.style.display = "none";
                }
                
                if (loadState.observer) {
                    loadState.observer.disconnect();
                }
            }
            
            const token = loadState.requestToken;
            loadState.abortController = new AbortController();
            
            // CRÍTICO: Atualiza statusId ANTES de montar params para garantir que seja usado
            loadState.statusId = String(statusId);
            statusAtivo = String(statusId); // Sincroniza também statusAtivo
            
            console.log(`[AUTORIZACAO_SUS] carregarEtapa: statusId=${statusId}, loadState.statusId=${loadState.statusId}, statusAtivo=${statusAtivo}`);
            
            const params = montarParams(page, statusId);
            params.set("_t", String(Date.now()));
            
            const timeoutId = setTimeout(() => {
                if (loadState.abortController) {
                    loadState.abortController.abort();
                }
            }, 30000);
            
            console.log(`[AUTORIZACAO_SUS] Carregando status ${statusId}, página ${page}, reset=${reset}`);
            
            const resp = await fetch(`${BASE_URL}?${params.toString()}`, {
                cache: "no-store",
                signal: loadState.abortController.signal,
                headers: {
                    "X-Requested-With": "XMLHttpRequest"
                }
            });
            
            clearTimeout(timeoutId);
            
            if (!resp.ok) {
                throw new Error(`Falha ao carregar: ${resp.status}`);
            }
            
            const data = await resp.json();
            
            if (token !== loadState.requestToken) {
                console.log("[AUTORIZACAO_SUS] Requisição inválida, ignorando");
                return;
            }
            
            if (!data) {
                throw new Error("Resposta vazia");
            }
            
            console.log(`[AUTORIZACAO_SUS] Resposta recebida: page=${data.page}, total_pages=${data.total_pages}, total_registros=${data.total_registros}, cards_na_pagina=${data.cards_na_pagina || 0}`);
            
            if (reset) {
                if (data.html && data.html.trim()) {
                    // CRÍTICO: Filtra cards ANTES de inserir no DOM
                    const tempDiv = document.createElement("div");
                    tempDiv.innerHTML = data.html;
                    
                    const statusIdEsperado = String(statusId);
                    const cardsNovos = tempDiv.querySelectorAll(".card");
                    let cardsRemovidos = 0;
                    let cardsValidos = 0;
                    
                    cardsNovos.forEach(card => {
                        const cardStatus = String(card.dataset.status || "");
                        if (cardStatus !== statusIdEsperado) {
                            console.warn(`[AUTORIZACAO_SUS] Card removido ANTES de inserir: StatusID=${cardStatus} (esperado: ${statusIdEsperado})`);
                            card.remove();
                            cardsRemovidos++;
                        } else {
                            cardsValidos++;
                        }
                    });
                    
                    if (cardsRemovidos > 0) {
                        console.log(`[AUTORIZACAO_SUS] ⚠️ ${cardsRemovidos} cards removidos por StatusID incorreto antes de inserir no DOM`);
                    }
                    
                    if (cardsValidos === 0 && cardsRemovidos > 0) {
                        console.error(`[AUTORIZACAO_SUS] ❌ ERRO CRÍTICO: Todos os cards foram removidos! Nenhum card válido para status ${statusIdEsperado}`);
                        console.log(`[AUTORIZACAO_SUS] HTML recebido tinha ${cardsNovos.length} cards, mas nenhum tinha StatusID=${statusIdEsperado}`);
                    }
                    
                    // Insere apenas os cards válidos no container
                    if (cardsValidos > 0) {
                        loadState.container.innerHTML = tempDiv.innerHTML;
                        console.log(`[AUTORIZACAO_SUS] ✅ ${cardsValidos} cards válidos inseridos no DOM para status ${statusIdEsperado}`);
                        
                        // Remove marcação data-bound dos botões antigos antes de rebind
                        document.querySelectorAll('.btn-status[data-bound]').forEach(btn => {
                            btn.removeAttribute('data-bound');
                        });
                        
                        rebindEventosCards();
                    } else {
                        // Não há cards válidos - mostra mensagem
                        const statusNome = document.querySelector(`.tab[data-status="${statusIdEsperado}"]`)?.dataset.statusName || "este status";
                        loadState.container.innerHTML = `<div style='text-align:center;padding:40px;color:#666;font-size:16px;'>
                            <p style='margin-bottom:10px;'>📋 Nenhum card encontrado para <strong>${statusNome}</strong></p>
                            <p style='font-size:14px;color:#999;'>Selecione outra aba para visualizar os cards disponíveis.</p>
                        </div>`;
                        console.log(`[AUTORIZACAO_SUS] ℹ️ Nenhum card para status ${statusIdEsperado} - exibindo mensagem`);
                    }
                } else {
                    // HTML vazio ou sem conteúdo
                    const statusNome = document.querySelector(`.tab[data-status="${String(statusId)}"]`)?.dataset.statusName || "este status";
                    if (loadState.container) {
                        loadState.container.innerHTML = `<div style='text-align:center;padding:40px;color:#666;font-size:16px;'>
                            <p style='margin-bottom:10px;'>📋 Nenhum card encontrado para <strong>${statusNome}</strong></p>
                            <p style='font-size:14px;color:#999;'>Selecione outra aba para visualizar os cards disponíveis.</p>
                        </div>`;
                    }
                    console.log(`[AUTORIZACAO_SUS] ℹ️ Resposta vazia do servidor para status ${statusId}`);
                }
                
                if (data.filters) {
                    atualizarOpcoesFiltros(data.filters);
                }
                
                loadState.page = data.page || page;
                loadState.totalPages = data.total_pages || 1;
                // CRÍTICO: Atualiza totalRegistros com o valor da resposta, não mantém o valor anterior
                const novoTotalRegistros = data.total_registros !== undefined ? parseInt(data.total_registros) : 0;
                loadState.totalRegistros = novoTotalRegistros;
                loadState.statusId = String(statusId);
                
                console.log(`[AUTORIZACAO_SUS] ✅ Estado atualizado: statusId=${loadState.statusId}, totalRegistros=${loadState.totalRegistros}, page=${loadState.page}, totalPages=${loadState.totalPages}`);
                
                if (loadState.container) {
                    loadState.container.dataset.page = String(loadState.page);
                    loadState.container.dataset.totalPages = String(loadState.totalPages);
                    loadState.container.dataset.statusId = String(statusId);
                }
                
                atualizarContadorCards();
                
                // Reconecta observer
                if (loadState.sentinel && !loadState.observer) {
                    criarObserver();
                }
                if (loadState.sentinel && loadState.observer) {
                    loadState.observer.observe(loadState.sentinel);
                }
                
                await carregarContadores();
            }
            
        } catch (err) {
            if (err.name === "AbortError") {
                return;
            }
            
            console.error("[AUTORIZACAO_SUS] Erro ao carregar etapa:", err);
            
            if (loadState.loadingEl) {
                loadState.loadingEl.textContent = "Erro ao carregar. Tente novamente.";
            }
            
            if (loadState.container && reset) {
                loadState.container.innerHTML = "<p style='text-align:center;padding:20px;color:#e74c3c;'>Erro ao carregar cards. Por favor, recarregue a página.</p>";
            }
        } finally {
            loadState.isLoading = false;
            
            // Sempre esconde o loading ao finalizar
            if (loadState.loadingEl) {
                loadState.loadingEl.style.display = "none";
            }
            
            // Garante que o contador seja atualizado mesmo se houver erro
            atualizarContadorCards();
        }
    }

    // ======================================================
    // CARREGAR PRÓXIMA PÁGINA
    // ======================================================
    async function carregarProximaPagina() {
        if (loadState.isLoading || loadState.page >= loadState.totalPages) {
            return;
        }
        
        loadState.isLoading = true;
        const token = loadState.requestToken;
        
        if (loadState.loadingEl) {
            loadState.loadingEl.textContent = "Carregando mais...";
            loadState.loadingEl.style.display = "block";
        }
        
        try {
            if (loadState.abortController) {
                loadState.abortController.abort();
            }
            loadState.abortController = new AbortController();
            
            const nextPage = loadState.page + 1;
            const params = montarParams(nextPage, loadState.statusId);
            params.set("_t", String(Date.now()));
            
            const resp = await fetch(`${BASE_URL}?${params.toString()}`, {
                cache: "no-store",
                signal: loadState.abortController.signal,
                headers: {
                    "X-Requested-With": "XMLHttpRequest"
                }
            });
            
            if (!resp.ok) {
                throw new Error(`Falha: ${resp.status}`);
            }
            
            const data = await resp.json();
            
            if (token !== loadState.requestToken) {
                return;
            }
            
            if (data.html && data.html.trim()) {
                const tempDiv = document.createElement("div");
                tempDiv.innerHTML = data.html;
                
                // CRÍTICO: Filtra cards por StatusID ANTES de inserir
                const statusIdEsperado = String(loadState.statusId);
                const cardsNovos = tempDiv.querySelectorAll(".card");
                let cardsRemovidos = 0;
                let cardsValidos = 0;
                
                cardsNovos.forEach(card => {
                    const cardStatus = String(card.dataset.status || "");
                    if (cardStatus !== statusIdEsperado) {
                        console.warn(`[AUTORIZACAO_SUS] Card removido (próxima página): StatusID=${cardStatus} (esperado: ${statusIdEsperado})`);
                        card.remove();
                        cardsRemovidos++;
                    } else {
                        cardsValidos++;
                    }
                });
                
                if (cardsRemovidos > 0) {
                    console.log(`[AUTORIZACAO_SUS] ⚠️ ${cardsRemovidos} cards removidos da próxima página por StatusID incorreto`);
                }
                
                if (cardsValidos > 0) {
                    const fragment = document.createDocumentFragment();
                    while (tempDiv.firstChild) {
                        fragment.appendChild(tempDiv.firstChild);
                    }
                    loadState.container.appendChild(fragment);
                    console.log(`[AUTORIZACAO_SUS] ✅ ${cardsValidos} cards válidos adicionados da próxima página`);
                    
                    // Remove marcação data-bound dos botões antigos antes de rebind
                    document.querySelectorAll('.btn-status[data-bound]').forEach(btn => {
                        btn.removeAttribute('data-bound');
                    });
                    
                    rebindEventosCards();
                } else {
                    console.warn(`[AUTORIZACAO_SUS] ⚠️ Nenhum card válido na próxima página para status ${statusIdEsperado}`);
                }
            }
            
            loadState.page = data.page || nextPage;
            loadState.totalPages = data.total_pages || loadState.totalPages;
            if (data.total_registros !== undefined) {
                loadState.totalRegistros = data.total_registros;
            }
            
            if (loadState.container) {
                loadState.container.dataset.page = String(loadState.page);
                loadState.container.dataset.totalPages = String(loadState.totalPages);
            }
            
            atualizarContadorCards();
            
            if (loadState.page >= loadState.totalPages && loadState.observer) {
                loadState.observer.disconnect();
            }
            
        } catch (err) {
            if (err.name === "AbortError") {
                return;
            }
            console.warn("[AUTORIZACAO_SUS] Erro ao carregar próxima página:", err);
        } finally {
            loadState.isLoading = false;
            if (loadState.loadingEl) {
                loadState.loadingEl.style.display = "none";
            }
        }
    }

    // ======================================================
    // UTILITÁRIOS
    // ======================================================
    function montarParams(page, statusId) {
        const busca = (document.getElementById("buscaInput")?.value || "").trim();
        const medicos = obterSelecionados("medico");
        const convenios = obterSelecionados("convenio");
        const empresas = obterSelecionados("empresa");
        
        // IMPORTANTE: Usa sempre o statusId passado como parâmetro primeiro
        // Isso garante que o status correto seja enviado na requisição
        const statusIdFinal = statusId || statusAtivo || loadState.statusId || "";
        
        console.log(`[AUTORIZACAO_SUS] montarParams: page=${page}, statusId passado=${statusId}, statusAtivo=${statusAtivo}, loadState.statusId=${loadState.statusId}, statusIdFinal=${statusIdFinal}`);
        
        const params = new URLSearchParams({
            partial: "1",
            page: String(page),
            per_page: String(loadState.perPage),
            status_id: String(statusIdFinal)
        });
        
        if (busca) params.set("busca", busca);
        medicos.forEach(m => params.append("medico", m));
        convenios.forEach(c => params.append("convenio", c));
        empresas.forEach(e => params.append("empresa", e));
        
        console.log(`[AUTORIZACAO_SUS] Params montados: ${params.toString()}`);
        
        return params;
    }

    function obterSelecionados(tipo) {
        return Array.from(document.querySelectorAll(`#${tipo}Dropdown input:checked`)).map(i => i.value);
    }

    function atualizarContadorCards() {
        if (!loadState.container || !loadState.contadorEl) {
            console.warn(`[AUTORIZACAO_SUS] ⚠️ Não é possível atualizar contador: container=${!!loadState.container}, contadorEl=${!!loadState.contadorEl}`);
            return;
        }
        
        // Conta apenas cards reais, não mensagens de "sem cards"
        const cardsCarregados = loadState.container.querySelectorAll(".card:not([style*='display: none'])").length;
        const total = loadState.totalRegistros || 0;
        
        console.log(`[AUTORIZACAO_SUS] 📊 Atualizando contador: cardsCarregados=${cardsCarregados}, totalRegistros=${total}, statusId=${loadState.statusId}`);
        
        // Se há cards no DOM mas totalRegistros é 0, atualiza totalRegistros com o número de cards
        if (cardsCarregados > 0 && total === 0) {
            console.warn(`[AUTORIZACAO_SUS] ⚠️ Inconsistência: há ${cardsCarregados} cards no DOM mas totalRegistros=0. Atualizando totalRegistros.`);
            loadState.totalRegistros = cardsCarregados;
        }
        
        const totalFinal = loadState.totalRegistros || 0;
        
        if (loadState.cardsCarregadosEl) {
            loadState.cardsCarregadosEl.textContent = cardsCarregados;
        }
        if (loadState.cardsTotalEl) {
            loadState.cardsTotalEl.textContent = totalFinal;
        }
        
        if (loadState.contadorEl) {
            // Sempre mostra o contador, mesmo quando é 0/0
            loadState.contadorEl.style.display = "block";
            if (totalFinal > 0 || cardsCarregados > 0) {
                loadState.contadorEl.style.color = cardsCarregados < totalFinal ? "#e74c3c" : "#27ae60";
            } else {
                // Quando não há cards, mostra em cinza
                loadState.contadorEl.style.color = "#999";
            }
        }
        
        console.log(`[AUTORIZACAO_SUS] ✅ Contador atualizado: ${cardsCarregados}/${totalFinal}`);
    }

    async function carregarContadores() {
        try {
            const params = montarParams(1, statusAtivo);
            params.delete("page");
            params.delete("per_page");
            params.delete("status_id");
            params.set("_t", String(Date.now()));
            
            const resp = await fetch(`${CONTADORES_URL}?${params.toString()}`, { cache: "no-store" });
            if (!resp.ok) return;
            
            const data = await resp.json();
            const counts = data.status_counts || {};
            
            Object.keys(counts).forEach(s => {
                contadoresOriginais[s] = counts[s] || 0;
            });
            
            if (typeof window.atualizarContadores === "function") {
                window.atualizarContadores(false, counts);
            }
        } catch (err) {
            console.warn("[AUTORIZACAO_SUS] Erro ao carregar contadores:", err);
        }
    }

    function rebindEventosCards() {
        if (typeof window.bindCardEvents === "function") {
            // Usa timeout maior para garantir que o DOM está pronto
            setTimeout(() => {
                try {
                    const botoesAntes = document.querySelectorAll('.btn-status').length;
                    console.log(`[AUTORIZACAO_SUS] Reaplicando eventos - ${botoesAntes} botões encontrados antes`);
                    window.bindCardEvents();
                    const botoesDepois = document.querySelectorAll('.btn-status').length;
                    console.log(`[AUTORIZACAO_SUS] ✅ Eventos reaplicados - ${botoesDepois} botões após bind`);
                } catch (e) {
                    console.error("[AUTORIZACAO_SUS] ❌ Erro ao reaplicar eventos:", e);
                    console.error("[AUTORIZACAO_SUS] Stack trace:", e.stack);
                }
            }, 100);
        } else {
            console.warn("[AUTORIZACAO_SUS] ⚠️ window.bindCardEvents não está disponível");
        }
    }

    window.preencherOpcoes = function (tipo, conjunto) {
        const dropdown = document.getElementById(`${tipo}Dropdown`);
        if (!dropdown) {
            console.warn(`[AUTORIZACAO_SUS] Dropdown ${tipo}Dropdown não encontrado`);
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

    function atualizarOpcoesFiltros(filtros = null) {
        if (filtros) {
            window.preencherOpcoes("medico", new Set(filtros.medicos || []));
            window.preencherOpcoes("convenio", new Set(filtros.convenios || []));
            window.preencherOpcoes("empresa", new Set(filtros.empresas || []));
        }
    }

    function limparFiltros() {
        document.querySelectorAll(".multiselect.active").forEach(ms => ms.classList.remove("active"));
        
        const busca = document.getElementById("buscaInput");
        if (busca) busca.value = "";
        
        ["medico", "convenio", "empresa"].forEach(tipo => {
            const dropdown = document.getElementById(`${tipo}Dropdown`);
            if (dropdown) {
                dropdown.querySelectorAll("input").forEach(chk => (chk.checked = false));
            }
            
            const label = document.querySelector(`#${tipo}Filter .selected-text`);
            if (label) {
                label.textContent = tipo === "empresa" ? "Todas as Empresas" :
                                   tipo === "convenio" ? "Todos os Convênios" :
                                   "Todos os Médicos";
            }
        });
        
        carregarEtapa(statusAtivo, 1, true);
    }

    function vincularBotaoLimpar() {
        const btn = document.getElementById("btnLimparFiltros");
        if (btn) {
            btn.addEventListener("click", e => {
                e.preventDefault();
                limparFiltros();
            });
        }
    }

    // ======================================================
    // DROPDOWNS MULTISELECT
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
                tipo === "empresa" ? "Todas as Empresas" :
                tipo === "convenio" ? "Todos os Convênios" :
                "Todos os Médicos";
        } else if (selected.length === 1) {
            label.textContent = selected[0];
        } else {
            label.textContent = `${selected.length} selecionados`;
        }
    };

    // Clique fora → fecha dropdowns
    document.addEventListener("click", e => {
        if (e.target.closest(".btn-limpar-filtros")) return;

        let clickedInside = false;
        document.querySelectorAll(".multiselect").forEach(ms => {
            if (ms.contains(e.target)) clickedInside = true;
            else ms.classList.remove("active");
        });
        if (!clickedInside && typeof window.filtrarCards === "function") {
            window.filtrarCards();
        }
    });

    // ======================================================
    // FUNÇÕES GLOBAIS
    // ======================================================
    window.filtrarCards = function () {
        carregarEtapa(statusAtivo, 1, true);
    };

    window.atualizarContadores = function (filtroAtivo = false, contagemFiltrada = null) {
        try {
            const tabs = document.querySelectorAll(".tab");
            const contagemPorStatus = {};
            
            tabs.forEach(tab => {
                if (tab && tab.dataset && tab.dataset.status) {
                    contagemPorStatus[tab.dataset.status] = 0;
                }
            });
            
            if (filtroAtivo && contagemFiltrada) {
                Object.keys(contagemPorStatus).forEach(s => {
                    contagemPorStatus[s] = contagemFiltrada[s] || 0;
                });
            } else {
                Object.keys(contadoresOriginais).forEach(s => {
                    contagemPorStatus[s] = contadoresOriginais[s] || 0;
                });
            }
            
            tabs.forEach(tab => {
                if (!tab || !tab.dataset || !tab.dataset.status) return;
                const status = tab.dataset.status;
                const nome = tab.dataset.statusName || tab.textContent.replace(/\(\d+\)/, "").trim();
                tab.textContent = `${nome} (${contagemPorStatus[status] ?? 0})`;
            });
        } catch (e) {
            console.error("[AUTORIZACAO_SUS] Erro ao atualizar contadores:", e);
        }
    };

    // ======================================================
    // LOADING OVERLAY
    // ======================================================
    window.addEventListener("DOMContentLoaded", () => {
        const overlay = document.getElementById("loadingOverlay");
        const cardsContainer = document.querySelector(".cards-container");
        
        const esconderOverlay = () => {
            if (overlay) {
                overlay.classList.add("hidden");
                overlay.style.pointerEvents = "none";
            }
            document.body.classList.remove("loading");
        };
        
        // O servidor informa quantos registros a etapa tem. Quando é 0, a lista está
        // legitimamente vazia e nenhum card vai aparecer — esperar pelo observer só
        // faria a tela ficar presa até o timeout de segurança.
        const totalRegistros = cardsContainer
            ? parseInt(cardsContainer.dataset.totalRegistros, 10)
            : NaN;

        if (cardsContainer && cardsContainer.querySelectorAll(".card").length > 0) {
            setTimeout(esconderOverlay, 250);
        } else if (totalRegistros === 0) {
            esconderOverlay();
        } else {
            const timeoutSeguranca = setTimeout(esconderOverlay, 5000);
            const observer = new MutationObserver(() => {
                if (cardsContainer && cardsContainer.querySelectorAll(".card").length > 0) {
                    clearTimeout(timeoutSeguranca);
                    setTimeout(esconderOverlay, 120);
                    observer.disconnect();
                }
            });
            if (cardsContainer) {
                observer.observe(cardsContainer, { childList: true, subtree: true });
            }
        }
    });

    console.log("[AUTORIZACAO_SUS] Script carregado");
})();
