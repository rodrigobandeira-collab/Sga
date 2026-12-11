# Desempenho do SGI — fase 1 (testes e instrumentação)

Aplicação do "Plano de implementação — desempenho, escalabilidade e monitoramento"
ao SGI. Nada aqui muda infraestrutura: só código, testes e documentação.

## O que existe

| Item | Onde |
|---|---|
| `/health/live` (processo responde, sem banco) | `app/routes/saude.py` |
| `/health/ready` (MariaDB `SELECT 1`; MV com `SGC_HEALTH_MV=1`, cache 60 s) | `app/routes/saude.py` |
| `[LENTO]` — requisição de 1 s ou mais (`SGC_LOG_LENTO_SEG`), **sem valores da query string** | `app/__init__.py` |
| `[VIGIA]` — requisição presa há mais de 20 s (`SGC_VIGIA_SEG`) põe no log a pilha das threads (arquivo:linha, sem variáveis); no máximo 1 a cada 120 s; `SGC_VIGIA=0` desliga | `app/utils/vigia.py` |
| Resumo do log por rota (vezes, soma, média, p95, máximo, pool esgotado, vigia) | `scripts/performance/resumo_lentidao.py` |
| Baseline atual | `docs/performance/baseline.md` |
| Testes (pytest) | `tests/` |

As respostas de saúde não trazem host, versão nem mensagem de erro: só
`{"status": "ok"}` ou `{"status": "indisponivel", "falhou": ["mariadb"]}` (HTTP 503).

## Rodar os testes

```bash
.venv/bin/pip install -r requirements-dev.txt     # uma vez
.venv/bin/python -m pytest                        # unitários + integração
.venv/bin/python -m pytest tests/unit             # só unitários (sem Demo)
```

Os de integração falam HTTP com o **SGI Demo** (`sgi-demo.service`, porta 5071,
banco fictício na 3317) e param antes de enviar qualquer coisa se a URL for a da
produção (5051) ou se o ambiente carregado não for o do Demo. Variáveis:
`SGI_TESTE_URL` (padrão `http://127.0.0.1:5071`) e `SGI_TESTE_ENV`
(padrão `~/sgi-demo/demo.env`). O Demo precisa ser reiniciado para ver mudanças
em `.py` (`systemctl --user restart sgi-demo`).

Cobrem hoje: saúde; login exigido; secretária entra no Fluxo Geral e não vê
auditoria; portal de treinamento só do admin; médico não grava; lembretes
(tempo de resposta, um usuário não desliga o lembrete do outro).

## Atualizar o baseline

```bash
.venv/bin/python scripts/performance/resumo_lentidao.py --dias 7 --saida docs/performance/baseline.md
```

Limite: o log só registra o que passou de 1 s, então o "p95" da tabela é dos
lentos, não de todo o tráfego.

## Achados que orientam as próximas fases

- **Lembretes são vítima, não causa.** As duas consultas levam ~10 ms (tabela
  com 22 linhas). Os 100+ s aparecem quando o processo inteiro para: em 04/12
  dezenas de requisições terminaram no mesmo segundo, com "Pool indisponível"
  no log. O `[VIGIA]` existe para mostrar, da próxima vez, onde as threads
  estavam paradas.
- **Pool do MariaDB esgotado** 42 vezes em 7 dias (16 conexões, 1 processo com
  16 threads). Algumas rotas seguram conexão durante trabalho lento (PDF, MV).
- **Memória do servidor**: ~30% livre, 1,7 GB de swap em uso e um OOM-kill em
  09/12 16:05 (um processo Python de 5 GB numa sessão interativa).
- **`DEBUG` ligado em produção** (o log imprime `[REQUISIÇÃO] Rota chamada` a
  cada requisição). É o que faz os templates recarregarem sozinhos; desligar
  exige `TEMPLATES_AUTO_RELOAD` explícito para não mudar o jeito de publicar.
- A 5051 é acessada direto (sem nginx/HTTPS) e não há backup agendado visível do
  banco `gestaocirurgias` (último dump em `backups/`: 28/09).

## Fase 2 — rotas lentas (10/12/2026)

Medido no banco de produção, só leitura, separando a lentidão da própria rota
dos momentos em que o processo inteiro travou (vários pedidos de mais de 10 s
terminando no mesmo minuto):

| Rota | Medido | Causa | Mudança | Depois |
|---|---|---|---|---|
| `/central/cirurgia/dia` | 83 vezes > 5 s, nenhuma em travamento | 10 consultas ao MV em fila (~80 ms de rede cada) + lista de documentos refeita a cada 10 min (~7 s) | consultas em duas levas paralelas (`_paralelo`, com o contexto da requisição para o modo treinamento); lista de documentos servida da memória e renovada por trás, aquecida no boot | `dia()` 1,07 s → 0,54 s (mesmos dados nos 5 dias comparados); a espera de 7 s some |
| `/relatorios/mapa-procedimentos` | rajadas: 37 pedidos iguais em minutos (09/12 16:38), MV no limite de 90 s às 14:07 | o mesmo mapa lido do MV a cada pedido, enchendo o pool de 8 conexões | `cache_curto.memo` 20 s + uma execução por pedido igual | rajada vira 1 consulta |
| `/painel/` | 27 s de média | blocos medidos somam 0,2 s: é vítima dos travamentos | — | — |
| `/fluxo_autorizacao` | mediana dos lentos 2,4 s; cauda nos travamentos | no Demo: 26–33 consultas, 0,02–0,3 s (na produção não medido por dentro) | — | — |

**Causa dos travamentos:** falta de memória. Com ~280 MB livres e 2,1 GB em
swap, páginas do MariaDB e dos serviços vão para o disco (iowait de 25% medido),
e qualquer consulta pode levar segundos. Em 09/12 houve OOM-kill às 16:05, no
meio do pior período de lentidão (15:55–16:13).

**Achado extra:** o `mysql-connector-python` está rodando na versão Python pura:
a extensão C não carrega (`libssl.so.3: OPENSSL_3.2.0 not found`). A versão pura
é mais lenta e segura o GIL mais tempo ao ler resultados.
