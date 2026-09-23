# Painel de agenda — Call Center

Tela única para o call center operar a agenda do **MV (Oracle)**: ver as escalas
abertas, descer até o dia e até o horário, e executar as ações do dia a dia.
Não usa o Metabase — é uma aplicação Flask própria, com escrita no MV.

## Como a navegação funciona

```
/mapa                Mapa do dia: recursos × horários → clique no bloco
/                    Escalas abertas          → clique na linha
/escala/<cd>         Dias gerados da escala   → clique no dia
/agenda/<cd>         Grade de horários do dia → clique no horário
```

* **Mapa do dia** — a visão geral: uma linha por recurso (consultório, sala) e,
  nela, os blocos de cada médico na sua faixa de horário, com a ocupação dentro
  do bloco. O que não tem bloco em cima é **recurso livre, sem agenda gerada**
  (área hachurada). Em azul, agenda **com paciente**; em verde, agenda
  **gerada e ainda sem paciente**; tracejado de amarelo, **escala prevista para
  o dia cuja agenda não foi gerada**. Clicando no bloco abre a lista de
  horários daquele médico sem sair do mapa. Embaixo, à parte, os **médicos fora
  de recurso** (agenda sem consultório amarrado no MV) e a tabela das escalas
  sem agenda gerada. A régua do topo mostra 14 dias com a ocupação de cada um —
  é por ela (ou pelas setas ← →) que se anda dia a dia.

* **Escalas** — lista o molde (dia da semana, faixa de horário, médico, setor),
  com quantos dias já foram gerados, até quando a agenda está gerada e a
  ocupação futura (marcados / bloqueados / livres).
* **Escala** — os dias gerados no período, cada um com sua ocupação. É aqui que
  se gera agenda para um novo período.
* **Agenda do dia** — a tela de agendamento: cada horário com paciente,
  convênio, procedimento, contato e situação, e as ações por horário e do dia.

Fora do drill-down: **/pacientes** (busca o paciente e mostra tudo que ele tem
agendado, clicando para abrir a agenda) e **/auditoria** (o que o painel fez).

## O que dá para fazer

| Nível | Ação | Perfil |
|---|---|---|
| Horário | Agendar paciente (busca no cadastro do MV ou avulso) | operador |
| Horário | Cancelar agendamento (com motivo do MV) | operador |
| Horário | Bloquear / desbloquear | operador |
| Horário | Transferir para outro horário (mesmo dia ou outro) | operador |
| Dia | Bloquear / desbloquear o dia inteiro | operador |
| Dia | Substituir o médico do dia | operador |
| Dia | Cancelar (inativar) / reativar a agenda do dia | operador |
| Dia | Excluir a agenda | admin |
| Escala | Criar escala, ativar/inativar | admin |
| Escala | Gerar agenda para um período (com prévia) | admin |

## Modo somente-leitura

`CC_ESCRITA=0` no `.env` (padrão) deixa o painel em **simulação**: as ações
rodam o SQL de verdade contra o Oracle, validam todas as regras, e a transação
sofre *rollback* no final. Nada é gravado, e a resposta diz que foi simulada.

Para liberar a escrita de verdade: `CC_ESCRITA=1` e reiniciar o serviço.

> **Antes de ligar a escrita:** este painel grava direto nas tabelas do MV
> (`IT_AGENDA_CENTRAL`, `AGENDA_CENTRAL`, `ESCALA_CENTRAL`), como as telas do MV
> fazem, e registra a operação em `LOG_OPERA_AGENDA_CENTRAL` com
> `DS_TELA='PAINEL_CALL_CENTER'`. Ele **não** passa pelos pacotes `P_FACHADA` do
> MV, que usam um protocolo proprietário de parâmetros. As *triggers* das
> tabelas continuam valendo (situação, log, fila de espera), mas validações que
> existam só dentro desses pacotes — cota por convênio, perfil de agendamento,
> envio de SMS — não são executadas. Homologue com `CC_ESCRITA=0` primeiro e
> confira o resultado pela tela do MV.
>
> O contador `AGENDA_CENTRAL.QT_MARCADOS` **não** é alterado pelo painel: na
> base ele já diverge da ocupação real, então mexer nele traria mais risco que
> benefício. A ocupação exibida é sempre contada a partir dos horários.

## Instalação

```bash
cd /home/administrador/www/bi-maxday/callcenter
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env            # ajuste CC_ESCRITA e gere o CC_SECRET_KEY
.venv/bin/python usuarios.py add joana MV000300 "Joana Silva" operador
sudo cp deploy/callcenter-agenda.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now callcenter-agenda
```

As credenciais do Oracle vêm do `../.env` (o mesmo do BI), chaves `ORACLE_*`.
O `oracledb` roda em modo *thick*, então o serviço precisa do `LD_LIBRARY_PATH`
apontando para o Instant Client — já está na unit.

Publicação no nginx: `deploy/nginx-callcenter.conf`.

## Usuários e perfis

Ficam em `data/usuarios.json` (fora do MV), gerenciados por `usuarios.py`.
Cada usuário carrega o **código de usuário do MV** (`CD_USUARIO`, ex.:
`MV000300`) — é ele que vai gravado nas operações, para o histórico do MV
apontar para uma pessoa real.

* `leitura` — só consulta
* `operador` — agendar, cancelar, bloquear, transferir, substituir médico
* `admin` — tudo, incluindo criar escala, gerar e excluir agenda

## Auditoria

Toda operação — executada, simulada ou recusada — vai para `data/auditoria.db`
(SQLite), com usuário, alvo, payload e resultado. É um registro do painel,
independente do log do MV, e fica visível em `/auditoria`.

## Arquivos

| Arquivo | O que faz |
|---|---|
| `app.py` | rotas das telas e API |
| `consultas.py` | leitura: mapa do dia, escalas, dias, horários, pacientes, histórico |
| `operacoes.py` | escrita nos horários e nos dias |
| `escalas_ops.py` | criar escala e gerar os dias de agenda |
| `mv.py` | conexão Oracle, domínios do MV, transação com modo simulação |
| `auditoria.py` | registro local das operações |
| `usuarios.py` | login, perfis e CLI de usuários |

## Modelo do MV usado

```
ESCALA_CENTRAL              molde: dia da semana + faixa + médico/setor
  ├ ESCALA_CENTRAL_HORARIO     horários do molde
  ├ ESCALA_CENTRAL_CONVENIO    convênios aceitos
  └ ESCALA_CENTRAL_ITEM_AGENDA itens agendáveis
        │ (GERACAO_AGENDA / IT_GERACAO_AGENDA registram o lote)
        ▼
AGENDA_CENTRAL              um dia gerado (DT_AGENDA, SN_ATIVO)
  └ IT_AGENDA_CENTRAL          cada horário: livre, marcado ou bloqueado

LOG_OPERA_AGENDA_CENTRAL    log de operações do MV (A, CP, B, D, T, E…)
TIPO_BLOQUEIO_HORARIO       motivos de bloqueio     MOT_CANC  motivos de cancelamento
```

`TP_DIA_SEMANA`: 1=domingo … 7=sábado.
`TP_ESCALA`/`TP_AGENDA`: `A` consulta, `I` exame/item, `L` livre.
`RECURSO_CENTRAL` é o consultório/sala. A agenda do dia carrega o seu próprio
`CD_RECURSO_CENTRAL` (que pode divergir do da escala, e pode ser nulo — daí a
seção "fora de recurso" do mapa).

Um horário está **ocupado** quando tem `NM_PACIENTE` — `CD_PACIENTE` pode ser
nulo (paciente ainda sem cadastro no MV), então contar por ele erraria a conta.
