# Baseline de lentidão do SGI — 10/12/2026

- Commit: `92790b2`
- Fonte: log do serviço, últimos 7 dias (9 arquivos)
- Só entram requisições de 1 s ou mais (linhas `[LENTO]`); não é o p95 de todo o tráfego.
- Requisições lentas: **2590**
- Requisições presas, com pilha no log (`[VIGIA]`): **0**
- Pool do MariaDB esgotado: **42** vez(es)

## Rotas por tempo somado (top 25)

| Rota | Vezes | Tempo somado | Média | p95 | Máximo |
|---|---:|---:|---:|---:|---:|
| `GET /lembretes/pendentes` | 112 | 3195 s | 28.5 s | 107.4 s | 130.9 s |
| `GET /relatorios/mapa-procedimentos` | 151 | 1437 s | 9.5 s | 35.8 s | 125.8 s |
| `GET /fluxo_autorizacao` | 122 | 1349 s | 11.1 s | 48.0 s | 132.5 s |
| `GET /central/cirurgia/dia` | 254 | 1279 s | 5.0 s | 9.6 s | 95.9 s |
| `GET /painel/` | 42 | 1212 s | 28.9 s | 186.6 s | 277.8 s |
| `GET /central/cirurgia/dia/atendimento/<id>/documento/<id>` | 36 | 1075 s | 29.9 s | 2.5 s | 1025.8 s |
| `GET /central/cirurgia` | 508 | 950 s | 1.9 s | 2.8 s | 51.1 s |
| `GET /lembretes/ativos` | 27 | 866 s | 32.1 s | 118.5 s | 130.9 s |
| `GET /exames` | 81 | 470 s | 5.8 s | 13.1 s | 123.6 s |
| `GET /autorizacao` | 82 | 452 s | 5.5 s | 10.6 s | 89.5 s |
| `GET /agenda` | 42 | 412 s | 9.8 s | 29.9 s | 44.5 s |
| `GET /equipe/anexo-mv/pep/<id>` | 73 | 383 s | 5.2 s | 16.8 s | 180.2 s |
| `GET /historico` | 104 | 381 s | 3.7 s | 13.2 s | 27.4 s |
| `GET /anexos/ver_anexo` | 3 | 322 s | 107.2 s | 116.8 s | 116.8 s |
| `GET /solicitacao` | 26 | 262 s | 10.1 s | 37.9 s | 80.7 s |
| `GET /quimio` | 52 | 246 s | 4.7 s | 23.8 s | 27.5 s |
| `GET /listar_anexos/<id>` | 51 | 245 s | 4.8 s | 21.8 s | 28.1 s |
| `POST /central/cirurgia/dia/<id>/admitir` | 85 | 228 s | 2.7 s | 4.0 s | 7.3 s |
| `POST /salvar_anexos` | 36 | 213 s | 5.9 s | 27.7 s | 43.5 s |
| `POST /pdf_info` | 37 | 201 s | 5.4 s | 10.5 s | 32.3 s |
| `POST /fluxo_autorizacao` | 30 | 195 s | 6.5 s | 41.5 s | 45.1 s |
| `POST /agendar/<id>` | 6 | 162 s | 27.0 s | 56.8 s | 56.8 s |
| `POST /exames/status` | 18 | 159 s | 8.8 s | 90.1 s | 90.1 s |
| `POST /comentarios/salvar` | 30 | 154 s | 5.1 s | 20.4 s | 33.3 s |
| `POST /login` | 9 | 154 s | 17.1 s | 59.1 s | 59.1 s |

## Requisições lentas por dia

| Dia (mm/dd) | Lentas |
|---|---:|
| 12/03 | 287 |
| 12/04 | 296 |
| 12/07 | 330 |
| 12/08 | 15 |
| 12/09 | 760 |
| 12/10 | 264 |
