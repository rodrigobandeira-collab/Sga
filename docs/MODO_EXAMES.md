# Modo Exames

Traz para o SGC as solicitações de exame feitas no PEP do MV — mas só as dos exames que
a equipe marcar como exigindo autorização.

## Por que a marcação existe

O volume torna o filtro obrigatório:

| | Itens em 2026 |
|---|---:|
| Exames de imagem (`PED_RX`) | 5.744 |
| Exames de laboratório (`PED_LAB`) | 6.216 |
| Cirurgias (`PRE_MED`) | 21 |

Sem marcação seriam ~12 mil solicitações por ano numa fila de autorização, contra 21 de
cirurgia. A tela de catálogo é o que decide o que entra.

## Onde os dados nascem no MV

Duas cadeias de mesmo desenho, partindo do atendimento:

```
imagem       ATENDIME -> PED_RX  -> ITPED_RX  -> EXA_RX   (nome em DS_EXA_RX)
laboratório  ATENDIME -> PED_LAB -> ITPED_LAB -> EXA_LAB  (nome em NM_EXA_LAB)
```

Cirurgia **não** passa por aqui — sai por `PRE_MED`/`ITPRE_MED`, documentado em
[`INTEGRACAO_MV.md`](INTEGRACAO_MV.md).

Consultas validadas:
[`04_catalogo_exames.sql`](../queries/mv/04_catalogo_exames.sql) e
[`05_solicitacao_exames_pep.sql`](../queries/mv/05_solicitacao_exames_pep.sql).

## Um modo, não uma aba

Exames é um **modo** que troca o contexto da interface inteira, como o modo médico já
fazia — e não mais um item ao lado de Solicitações e Agenda.

- Fora do modo, a sidebar mostra **Modo Exames** como porta de entrada (`/exames/entrar`).
- Dentro do modo, a sidebar passa a mostrar só **Fila de Exames**, **Catálogo** e
  **Sair do Modo Exames**. O contexto de cirurgia some da tela.

O estado vive em `session["modo_exames"]` e chega aos templates pelo context processor
de `auth.py`.

| Tela | O que faz |
|---|---|
| **Fila de Exames** (`/exames`) | Cards de paciente com os exames que exigem autorização |
| **Catálogo** (`/exames/catalogo`) | Lista os exames e marca quais exigem autorização |

### Etapas e ações

A fila é organizada em **abas por etapa**, com contador em cada uma — a mesma navegação
das telas de autorização de cirurgia. E reaproveita as mesmas tabelas de configuração:

| Tabela | Papel |
|---|---|
| `status_etapas_tela` (`Tela='exames'`) | Quais status viram aba, e em que ordem |
| `status_transicao` | Para onde cada etapa pode enviar |

O fluxo configurado:

```
Solicitada ──→ Em Análise ──→ Autorizada ──→ Realizada
     │              │   │           │
     │              │   └→ Pendência ┘
     └──────────────┴──────→ Negada ──→ (reabre em Solicitada)
```

Cada card mostra como botão **só os destinos permitidos a partir da etapa em que está** —
em Solicitada aparecem "Em Análise" e "Negada"; em Em Análise, "Autorizada", "Pendência"
e "Negada". Mudar as etapas ou as setas é configuração no banco, não código.

O servidor **revalida a transição** antes de gravar: um destino não configurado é recusado
com 400, mesmo que a requisição venha fora da tela.

Como o card é o pedido inteiro, enviar move todos os exames dele de uma vez.

Nota: `status_transicao` é compartilhada com o fluxo de cirurgia. Ao configurar as etapas
da cirurgia, conferir se alguma origem coincide com as do exame.

### Cards de paciente

**Um card por pedido**, com os exames listados dentro, como a cirurgia lista os
procedimentos. A hierarquia do card separa três blocos: o paciente no topo, os exames
em destaque no meio (é a informação que a equipe lê primeiro) e os dados do pedido
abaixo, em duas colunas compactas. As ações da etapa ficam no rodapé.

O catálogo traz **só os exames que já foram efetivamente solicitados** — 366 (90 de
imagem, 276 de laboratório) — e não os 917+880 do cadastro completo do MV, com a
contagem de pedidos para a lista sair ordenada por relevância.

## Só solicitação de verdade

A consulta exclui os pacientes de cadastro e treinamento do MV (`PACIENTE TESTE`, `TESTE`
e variações — seis no total), que de outra forma entrariam na fila como solicitação real.

## Tabelas no SGC

`exames_catalogo` é espelho do MV, com **uma única coluna escrita pelo SGC**:
`RequerAutorizacao`. A atualização do catálogo nunca sobrescreve essa marcação.

`solicitacoes_exames` recebe as solicitações. Chave natural `(TipoExame, PedidoItemID)`,
que impede duplicar a cada rodada. `StatusID`, `Marca` e `Observacao` ficam fora do
`ON DUPLICATE KEY UPDATE`: são o trabalho da equipe, o sincronismo não pode desfazer.

Ficam separadas de `solicitacoes` (cirurgias) por causa da diferença de volume —
misturar afogaria as telas cirúrgicas.

## Como rodar

```bash
# uma vez, cria as tabelas
mysql -u sgc -p gestaocirurgias < Script/criar_modo_exames.sql

# atualiza o catálogo a partir do MV (diário, via timer)
python sincronizar_exames_mv.py --catalogo

# importa as solicitações dos exames marcados
python sincronizar_exames_mv.py
python sincronizar_exames_mv.py --daemon      # contínuo
python sincronizar_exames_mv.py --dry-run     # confere sem gravar
```

Sem nenhum exame marcado o sincronizador não importa nada e avisa — não é falha.

## Serviços

| Unit | Função |
|---|---|
| `sgc-sync-exames.service` | Importa as solicitações a cada `MV_SYNC_INTERVAL` |
| `sgc-catalogo-exames.timer` | Atualiza o catálogo uma vez por dia |

Instalados por `./deploy/instalar_servicos.sh`.

## Pendente

- O fluxo de autorização é simplificado: a solicitação tem um `StatusID` que a equipe
  muda na tela, sem histórico, pendência, anexo ou tratamento como nas cirurgias. Se a
  operação precisar do fluxo completo, é a próxima etapa.
- Filtro por marca não é aplicado nesta tela — todas as solicitações de exame aparecem
  para quem tem o módulo `Exames`.
