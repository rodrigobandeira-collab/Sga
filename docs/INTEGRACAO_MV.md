# Integração SGC × MV

Levantamento de 18/08/2026, validado executando SQL contra o MV de produção (`PRD4692`,
schema `DBAMV`) e contra o de homologação (`TST14692`).

## Decisões

| Ponto | Decisão |
|---|---|
| Banco do MV | Oracle `DBAMV` |
| Acesso | usuário read-only direto |
| Convivência com o NAJA | corte total no go-live |
| Escrita no MV | fora do passo 1 — só leitura |

## Passo 1 — a solicitação de cirurgia

Nasce no PEP, em **SoulMV → Registro Médico → aba "Solicitação de Procedimentos",
grupo "Proced.Cirúrgico"**:

```
ATENDIME
  └─ PRE_MED      (cabeçalho da solicitação)
      └─ ITPRE_MED    (um item por procedimento)
          └─ TIP_PRESC    (catálogo prescritível)
              └─ CIRURGIA     (catálogo cirúrgico, via TIP_PRESC.CD_CIRURGIA)
```

**O que separa cirurgia de exame é `TIP_PRESC.CD_CIRURGIA` estar preenchido.** É esse campo
que o MV usa para montar o grupo "Proced.Cirúrgico" na tela. Exame diagnóstico segue por
outro caminho (`PED_RX` / `PED_LAB`) e não entra no SGC.

Confirmado por uma solicitação de teste registrada na tela em 18/08/2026 17:27
(atendimento 33524), que gerou `PRE_MED 89763` com os itens `91776` (facectomia) e
`91777` (vitrectomia), ambos com `CD_CIRURGIA` preenchido.

Query pronta e validada: [`queries/mv/03_solicitacao_cirurgia_pep.sql`](../queries/mv/03_solicitacao_cirurgia_pep.sql)

### De-para para a tabela `solicitacoes` do SGC

| Campo no SGC | Origem no MV |
|---|---|
| `SolicitacaoID` | `PRE_MED.CD_PRE_MED` |
| `SolicitacaoProcedID` | `ITPRE_MED.CD_ITPRE_MED` |
| `DataSolicitacao` | `PRE_MED.DT_PRE_MED` + `HR_PRE_MED` |
| `PacienteID` / `PacienteNome` | `ATENDIME.CD_PACIENTE` → `PACIENTE` |
| `PacienteTelefone` | `PACIENTE.NR_DDD_CELULAR` + `NR_CELULAR` / `NR_FONE` |
| `ProcedimentoID` / `ProcedimentoNome` | `TIP_PRESC.CD_CIRURGIA` → `CIRURGIA.DS_CIRURGIA` |
| `MedicoCod` / `MedicoNome` | `PRE_MED.CD_PRESTADOR` → `PRESTADOR` |
| `ConvenioCod` / `ConvenioNome` | `ATENDIME.CD_CONVENIO` → `CONVENIO` |
| `EmpresaCod` / `EmpresaNome` | `ATENDIME.CD_MULTI_EMPRESA` → `MULTI_EMPRESAS` |
| `Atendimento` | `PRE_MED.CD_ATENDIMENTO` |

Campos que o MV não fornece nesta etapa: `Lateralidade` (fica em standby) e `CirurgiaISN`.
`DataCirurgia` recebe a própria data da solicitação. `Marca` não existe como conceito no MV,
mas é o que governa o acesso às solicitações no SGC — então o sincronizador atribui a marca
da unidade, `MAX DAY OFTALMO`, configurável em `MV_MARCA_PADRAO`.

O MV ainda traz dois textos livres que não existiam no SGC e ganharam coluna na migração:
`ITPRE_MED.DS_ITPRE_MED` → `ObservacaoSolicitacao` e `DS_JUSTIFICATIVA` → `IndicacaoClinica`.

### Volume

O fluxo é novo — está sendo implantado agora, junto com o PEP da oftalmologia:

| Ano | Pedidos de cirurgia | Itens |
|---|---:|---:|
| 2026 | 15 | 21 |

Para comparação, os pedidos de exame do PEP (`PED_RX`) foram 24 em 2023, 73 em 2024,
139 em 2025 e 2.277 em 2026.

## Etapas seguintes do fluxo no MV

O ciclo completo, para referência:

| Etapa | Onde fica |
|---|---|
| Solicitação (PEP) | `PRE_MED` / `ITPRE_MED` |
| Aviso de cirurgia | `AVISO_CIRURGIA` / `CIRURGIA_AVISO` / `PRESTADOR_AVISO` |
| Reserva de sala e horário | `AGE_CIR` |
| Realização | `MOV_CENTRO_CIRURGICO` |
| OPME / saída de produto | `SOLSAI_PRO` (candidata a substituir `Requisicao` do NAJA) |

O **aviso já é a etapa de agendamento**, depois que a solicitação sai do MV — não é o
passo 1. O mapeamento do aviso está em
[`queries/mv/01_agendamento_cirurgia.sql`](../queries/mv/01_agendamento_cirurgia.sql) e
serve à sincronização de status, mais adiante.

Dentro do aviso, o ciclo de vida é `TP_SITUACAO`: `P` pré-agendado (261, nenhum com sala),
`G` agendado (1.071, todos com sala), `R` realizado (15.855), `C` cancelado (2.626).

## Só solicitação de verdade

O MV tem pacientes de cadastro e treinamento — `PACIENTE TESTE`, `TESTE`,
`PACIENTE TESTE SUS` e outros, seis no total. As solicitações deles apareciam na fila
como se fossem reais.

As consultas excluem esses registros por nome:

```sql
AND UPPER(COALESCE(pac.NM_PACIENTE, '')) NOT LIKE '%TESTE%'
```

Não existe flag de "paciente de teste" no cadastro do MV — `SN_ATIVO` e `TP_SITUACAO`
servem a outra finalidade. O filtro por nome é o que há; se a operação cadastrar um
paciente de teste com outro nome, ele passa e precisa ser adicionado ao filtro.

## Armadilhas confirmadas nos dados

1. **Colisão de IDs.** Os códigos do MV caem na mesma faixa dos IDs históricos do NAJA já
   gravados no SGC, e a PK de `solicitacoes` é só `SolicitacaoProcedID`. Sem prefixo, a
   primeira carga sobrescreve solicitação antiga em silêncio.
2. **`TP_LIBERADO_CIRURGIA` vale `'A'` nos 19.817 avisos** — a coluna não é usada. Conferir
   `TP_LIBERADO_OPME` e `TP_LIBERADO_INTERNACAO` antes de apoiar regra de autorização nelas.
3. **`DT_PRE_MED` guarda só a data e `HR_PRE_MED` só a hora.** Precisam ser concatenadas.
   `solicitacoes.Marca` era `VARCHAR(10)` enquanto `usuario_marcas.Marca` é `VARCHAR(100)` —
   e o filtro de acesso compara os dois. A migração alarga a coluna.
4. **Tudo roda sob a empresa 1 (MAX DAY HOSPITAL).** As empresas 2 (oftalmologia), 3 e 4
   não têm atendimento nem aviso — oftalmologia é especialidade, não unidade separada.

## O backup do banco do SGC

`estrutura.sql` é do SGC — dump MariaDB do banco `gestaocirurgias` de 18/02/2026.
Limitações para implantar:

- 28 tabelas + 1 view, **zero `INSERT`** — dump só de estrutura.
- Traz 2 triggers; faltam os 6 de `Script/Trigger/`.
- Sem parametrização (`usuarios`, `perfis`, `perfil_modulo`, `statusautorizacao`,
  `checklistcategoria`, `orientadores`) o sistema não abre. Parte é semeável pelos scripts
  de `Script/`; perfis e usuário inicial precisam de dump com dados.

## Como rodar

```bash
# 1. Uma vez, antes de tudo:
mysql -u <user> -p gestaocirurgias < Script/migrar_origem_mv.sql

# 2. Conferir o que viria do MV, sem gravar nada:
python sincronizar_mv.py --dry-run --desde 2026-01-01

# 3. Carga inicial:
python sincronizar_mv.py --desde 2026-01-01

# 4. Em produção, como serviço (Windows/NSSM):
Manager\instalar_sync_mv.bat
```

No Linux, o modo thick do Oracle exige o `LD_LIBRARY_PATH` apontando para o Instant Client
**antes** de o Python subir — definir na variável de ambiente do serviço, não no código.
No Windows isso não se aplica.

## O que já está pronto

| Item | Onde |
|---|---|
| Query da solicitação, validada no MV | `queries/mv/03_solicitacao_cirurgia_pep.sql` |
| Migração do banco do SGC | `Script/migrar_origem_mv.sql` |
| Conexão com o Oracle do MV | `conexao_mv.py` |
| Sincronizador | `sincronizar_mv.py` |
| Serviço Windows | `Manager/instalar_sync_mv.bat` |
| Dependências | `oracledb` e `python-dotenv` no `requirements.txt` |

Decisões aplicadas no sincronizador:

- **IDs com prefixo `M`** (`M89763` / `M91776`), seguindo a convenção que o SGC já usa para
  `E` (externa), `S` (SUS) e `P` (procedimento manual). Resolve a colisão com os IDs
  numéricos do NAJA.
- **`DataCirurgia` recebe a data da solicitação** — na solicitação as duas são a mesma.
- **`Marca` recebe `MAX DAY OFTALMO`** (`MV_MARCA_PADRAO` no `.env`). O MV não tem esse
  conceito, mas o filtro de acesso da tela compara `solicitacoes.Marca` com as marcas do
  usuário — sem valor, a solicitação existe no banco e não aparece para ninguém.
- **`Lateralidade` fica em standby** — o MV não informa nessa etapa.
- **`Lateralidade`, `DataCirurgia` e `Marca` ficam fora do `ON DUPLICATE KEY UPDATE`**, para
  que o sincronismo não sobrescreva o que a equipe ajustar no SGC — a tela permite
  reclassificar a marca. Verificado: alterando a marca à mão e rodando de novo, o valor
  manual permanece.
- Cada solicitação nova abre o histórico de autorização com status 1, igual ao que o
  sincronizador do NAJA fazia.

## Implantação neste servidor (192.168.1.90)

O banco do SGC passou a morar **no mesmo servidor da aplicação**, no MariaDB local — não
mais em `10.81.1.208`, que sequer é alcançável a partir daqui.

| Item | Valor |
|---|---|
| Aplicação | `http://192.168.1.90:5051` (waitress, 16 threads) |
| Banco | MariaDB local, base `gestaocirurgias`, collation `utf8mb4_unicode_ci` |
| Usuário do banco | `sgc@localhost`, com acesso só a `gestaocirurgias` |
| Ambiente Python | `.venv/` na raiz do projeto |
| Serviços | `deploy/sgc.service` e `deploy/sgc-sync-mv.service` |

Instalar os serviços (precisa de sudo):

```bash
./deploy/instalar_servicos.sh
```

### Publicando o acesso

A aplicação escuta em `0.0.0.0:5051`, mas o **ufw está ativo e não libera essa porta** — daí
o `ERR_CONNECTION_TIMED_OUT` no navegador (timeout, não recusa, é a assinatura de firewall
descartando o pacote). Rota existe: os vizinhos ARP do servidor são todos da mesma rede
`192.168.0.0/22` das estações.

Duas saídas, ambas exigindo sudo:

```bash
# imediata — abre a porta
sudo ufw allow 5051/tcp

# recomendada — publica pelo nginx que já atende medicos/rh, sem expor porta nova
sudo cp deploy/nginx-cirurgia.conf /etc/nginx/sites-available/cirurgia.maxdayhospital.com
sudo ln -s /etc/nginx/sites-available/cirurgia.maxdayhospital.com /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d cirurgia.maxdayhospital.com
```

A segunda opção deixa o SGC no mesmo padrão dos outros sistemas (HTTPS, certificado,
cabeçalhos de segurança) e dispensa abrir porta no firewall — 80 e 443 já estão liberadas.
Depende de criar o DNS de `cirurgia.maxdayhospital.com` apontando para este servidor.

### Ajustes que a carga em Linux exigiu

O `estrutura.sql` foi gerado no Windows, com MariaDB 12.0.2. Para subir aqui (Ubuntu,
MariaDB 10.11) foram necessárias duas substituições, aplicadas na cópia de carga:

1. `utf8mb4_uca1400_ai_ci` → `utf8mb4_unicode_ci`. A collation original só existe a partir
   do MariaDB 11.4. A `unicode_ci` é a mais próxima disponível: também acento-insensível,
   o que importa para busca por nome de paciente. (`general_ci` **não** serve — trata
   acento de outro jeito.)
2. `AutorizacaoStatusHistorico` → `autorizacaostatushistorico` no corpo do trigger. Linux
   diferencia maiúsculas em nome de tabela; sem isso a carga para na quinta tabela.

Vale avaliar subir o MariaDB para 11.4+ e voltar à collation original — mas a instância é
compartilhada com `repasse_medico`, `bi_maxday` e `rh_contratacao`, então é decisão de
infraestrutura.

## Checklist de implantação

**Banco SGC**
- [x] Subir `estrutura.sql` no MariaDB local
- [x] Aplicar os triggers de `Script/Trigger/`
- [x] Migração de origem/prefixo — `Script/migrar_origem_mv.sql`
- [x] Migração de login local — `Script/migrar_login_local.sql`
- [x] Parametrização mínima: perfis, módulos e status
- [ ] **Dados históricos**: a base subiu vazia. Se houver dump com dados do ambiente
      antigo, carregar antes de liberar para os usuários.

**Aplicação**
- [x] `oracledb` no `requirements.txt`
- [x] Camada de conexão Oracle — `conexao_mv.py`
- [x] Sincronizador — `sincronizar_mv.py`
- [x] Credenciais fora do `app/config.py` — tudo vem do `.env`
- [x] Login por domínio (LDAP/AD) removido — só login local
- [ ] `git rm --cached .env` — o arquivo está versionado; o `.gitignore` novo só vale daqui pra frente
- [x] **`Marca` das solicitações do MV** — marca padrão `MAX DAY OFTALMO`

**MV / infraestrutura**
- [x] Rede até o MV de produção — alcançável deste servidor
- [x] Instant Client — usa o do projeto `Repasse Médico`
- [ ] Usuário Oracle read-only para o SGC (hoje o `.env` usa o próprio `DBAMV`)
- [ ] Instalar os serviços systemd (`./deploy/instalar_servicos.sh`, precisa de sudo)
- [ ] Definir a data de corte do NAJA
