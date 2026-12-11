# Neo (Intelectah) — tela de agendamento cirúrgico: todos os campos

Levantado em 25/11/2026 da tela `MedAgendamento/Create` do Neo da Max Day
(maxday.intelectah.com.br), aberta com a sessão já logada no Chrome, **sem
salvar nada**. Scripts da tela: `Scripts/Tela/Medico/MedAgendamento/MedAgendamentoCreate.js`
(versão 20270305).

A tela abre com parâmetros na URL: `nomeDoSolicitante`, `idMedico`,
`idHospital` (CNPJ 2434658000137 = MAX DAY HOSPITAL) e `tipoDispositivo`
(TELEFONE). Tem 5 abas: **Paciente → Solicitação → Itens → Anexos → Resumo**.

## Passo a passo: aba por aba até fechar a solicitação

A tela é um assistente (`#rootwizard`, `Scripts/.../wizard.js`). **Não dá
para clicar direto numa aba** (`onTabClick` devolve false): só se anda com
**Próximo** / **Anterior**, e cada "Próximo" roda as checagens da aba que se
está deixando. Se alguma falha, aparece um aviso e a tela não avança.

### Passo 1 — Paciente → Próximo
1. Hospital (já vem MAX DAY HOSPITAL).
2. "Selecionar paciente" busca um cadastro existente; senão, digita.
3. Preencher: **nome, sexo, telefone, convênio, plano, alérgico a látex,
   necessidades especiais, restrição a transfusão** (os combos Sim/Não começam
   vazios de propósito: tem que escolher).
4. Ao clicar Próximo, o Neo confere:
   - CPF válido (se digitado); telefone/celular quando marcados obrigatórios.
   - Validade da guia posterior a hoje.
   - Peso até 9999,99.
   - Data de nascimento até hoje (e limite de idade do hospital, se houver).
   - **Validade da carteira** e **número da carteira** — só quando o
     convênio exige (`POSSUI_VALIDADE`/`POSSUI_CARTEIRA`); a validade precisa
     ter **7 dias ou mais** a partir de hoje.
   - Medicação contínua = Sim → informar o medicamento; necessidade especial
     = Sim → informar qual.
   - Alérgico a látex = Sim → aviso de que a cirurgia vai para o 1º horário.
   - Procura outras cirurgias do mesmo paciente (nome + nascimento).

### Passo 2 — Solicitação → Próximo
1. Escolher **bloco** e, se for agendar já, **data/hora/duração** ou o botão
   "Selecione o horário na agenda" (escolhe sala e horário na agenda do bloco).
2. **Reserva de leito, regime, CID 01, caráter** (Eletiva, Urgência…).
3. **Lateralidade + Região** (se informada a lateralidade, Região é obrigatória).
4. Congelação = Sim → escolher laboratório ou sugerir um.
5. Equipe anestésica: origem EQUIPE → anestesista obrigatório; anestesista
   fora do cadastro é avisado ("será cadastrado manualmente").
6. Honorários médicos CONSULTÓRIO ou MÉDICO CREDENCIADO → **código
   referenciado** obrigatório (até 70 caracteres); idem para o anestesista.
7. Ao clicar Próximo, o Neo confere:
   - Data da cirurgia posterior a hoje (no perfil hospital a data retroativa
     é aceita: `habilitar_tranferencia_e_pedido_retroativo` = true).
   - Técnica da cirurgia, quando exigida.
   - Faixa de dias por caráter (mín./máx. para Eletiva e Urgência/Emergência,
     conforme o convênio).
   - Data de internação não anterior a hoje.
   - Sala, quando o pedido é do tipo que exige sala.
   - Feriado na data escolhida.
   - (Regra dos 21 dias úteis para eletiva existe, mas está **desligada** na Max Day.)

### Passo 3 — Itens → Próximo
1. **Procedimentos**: incluir ao menos um, e um deles **principal**, cada um
   com quantidade, médico e **lateralidade**.
2. Possui OPME = Sim (no passo 2) → incluir OPME; "OPME de retirada" = Sim →
   ao menos uma OPME marcada como retirada.
3. Equipamentos → cada um precisa do seu **processo**.
4. Possui caixa = Sim → ao menos uma caixa.
5. Reserva de sangue marcada → cadastrar o hemocomponente.
6. Ao clicar Próximo, o Neo monta o Resumo e confere a disponibilidade dos
   equipamentos na data.

### Passo 4 — Anexos → Próximo
1. Anexar os arquivos. O Neo lista os **documentos obrigatórios do convênio**
   (dependem do convênio, do caráter e dos procedimentos).
2. Ao clicar Próximo: "Favor anexar todos os documentos obrigatórios para
   prosseguir com a finalização do pedido" se faltar algum; confere a
   extensão dos arquivos.

### Passo 5 — Resumo → Salvar
1. Revisão de tudo (paciente, cirurgia, internação, equipe, cobrança e as
   grades de itens).
2. **Salvar** → "Deseja salvar o pedido?" (Sim/Não) → envia os anexos →
   modal de confirmação → **Confirmar**.
3. O Neo faz POST em `/MedAgendamento/Create` com o formulário inteiro.
   - Sucesso: devolve o **número do agendamento (protocolo)** e, no perfil
     hospital, vai para `/MedNovoAgendamento/AgendamentoConcluido`.
   - Erro: mostra a mensagem do servidor e fica na tela.
   - Na Max Day **não integra com o MV no ato** (`telaIntegracaoPedido` = 2):
     o aviso de cirurgia no MV não nasce deste salvar.

## O que é obrigatório para agendar

A obrigatoriedade vem do servidor ("formulário dinâmico": atributo
`obrigatoriedadeformulariodinamico` em cada campo). Hoje estão marcados:

| Aba | Campo (name) | Rótulo |
|---|---|---|
| Paciente | `ID_HOSPITAL` | Hospital |
| Paciente | `NM_PACIENTE` | Paciente |
| Paciente | `SEXO` | Sexo |
| Paciente | `TELEFONE_PACIENTE` | Telefone |
| Paciente | `CUSTOM_ID_CONVENIO` | Convênio |
| Paciente | `ID_PLANO` | Plano (carrega depois do convênio) |
| Paciente | `ALERGICO_LATEX` | Alérgico (Látex)? |
| Paciente | `FLAG_DIALITICO`, `PORTADOR_NECESSIDADE` | Dialítico?, Necessidades especiais? (vêm com `required` no HTML) |
| Paciente | `DT_VALIDADE` | Validade da carteira (asterisco na tela; depende do convênio: `POSSUI_VALIDADE`/`POSSUI_CARTEIRA`) |
| Solicitação | `ID_BLOCO` | Bloco |
| Solicitação | `ReservaLeito` | Reserva de leito |
| Solicitação | `Codigo_CID_01` | CID 01 |
| Solicitação | `REGIME_INTERNACAO` | Regime |
| Solicitação | `REGIAO_LATERALIDADE` | Região (quando a lateralidade pede) |
| Itens | ao menos 1 procedimento (`CD_TUSS_PROCEDIMENTO`) | com `QUANTIDADE` e médico |
| Itens | `LATERALIDADE_PROCEDIMENTO` | Lateralidade de cada procedimento |

Validações que o script faz no salvar (mensagens do próprio Neo):
- "Favor, selecionar o hospital" / "Favor, selecionar o bloco"
- "Favor, selecionar a sala e horário da cirurgia" e "Favor escolher uma sala!" (quando a sala é obrigatória para o tipo do agendamento)
- "Data de Cirurgia precisa ser posterior ao dia de hoje!" e "A data/hora da cirurgia precisa ser posterior a data/hora atual"
- "Data de validade da guia precisa ser posterior ao dia de hoje!"
- "Campo Região lateralidade obrigatório"
- Quantidade de equipamento, caixas e sangue acima do permitido
- **Anexos obrigatórios do convênio**: a aba Anexos carrega a lista de documentos obrigatórios do convênio escolhido (`#tblDocsObrigatorios`, `FLAG_OBRIGATORIO`).
- CPF obrigatório, a não ser que RNE ou passaporte esteja preenchido.

## Aba 1 — Paciente

**Dados do hospital**: Hospital* (`ID_HOSPITAL`: MAX DAY HOSPITAL).

**Dados do paciente** (botão "Selecionar paciente" busca cadastro existente):
CPF, RNE, Passaporte, Paciente*, Nome social, Sexo* (Masculino; Feminino;
Ignorado; Indefinido; Não-binário), Dt. de nascimento, Mãe, Pai, Tipo idade
(Ano; Mês; Dia), Idade, Nome do responsável, Grau de parentesco, E-mail,
Telefone*, Celular (+ "é WhatsApp"), Paciente VIP, Município, Recém-nascido
(Não; Sim).

**Dados do convênio**: Convênio* (50 opções — abaixo), Plano* (depende do
convênio), Número da carteira, Cartão SUS, Validade da carteira, Número da
guia, Senha de autorização, Data de validade da guia, CERI, CMCE,
Observação do paciente.

Convênios: AMIL; BRADESCO SAÚDE OPERADORA DE PLANOS; BRADESCO SAÚDE S/A;
CAMED; CAMPE; CAPESESP; CASSI; CEAM; CEMER; CEMER CAMED; CEMER FACHESF; CEMER
GAMA; CEMER GEAP; CEMER POSTAL SAUDE; CEMER UNIMED; COMPESAPREV; CORTESIA;
CURSOS; DIAGNOSTICO ENDOSCOPIO - ENDOSCOPIA; DONARE; EXMED; EXMED EMPRESARIAL;
FISCO SAUDE; FUSEX; GEAP; GRUPO MOURA; INATIVO-CASSI; IRH SASSEPE; LUMINAR;
MARINHA DO BRASIL; MEDISERVICE; MEDSENIOR; ONCOLOGIA PARA TODOS; OPTY; PARECER;
PARTICULAR; PLAN-ASSISTE; REAL HOSPITAL PORTUGUES; REMARCACAO/DESISTENCIA;
SAUDE CAIXA; SAUDE PETROBRAS; SAUDE RECIFE; STELLANTIS SAÚDE; SUL AMERICA; SUS
- AMBULATORIO; SUS - CONSULTA AMBULATORIO; SUS - INTERNAÇÃO; TRT 6; UNIMED PF;
UNIMED RECIFE.

**Ficha clínica** (Não; Sim; e "Não informado" onde indicado com ³):
Alérgico (Látex)*³, Outras alergias (texto), Restrição a transfusão
sanguínea³, Dialítico³, Hipertermia maligna, Obeso³, Necessidades especiais³
(+ qual), Faz uso de medicação contínua (+ informe o medicamento),
Classificação de risco (Baixo risco cirúrgico (simples); Média complexidade;
Alta complexidade; Máxima complexidade), Peso (kg), Paciente oncológico,
Aceita jejum abreviado, Possui marca-passo, Paciente autista, Preparo com
manitol³, Marcação pré-operatória³, Sistema Verion³.

## Aba 2 — Solicitação

**Cirurgia**
- Guia autorizada (Não; Sim) · Possui OPME (Não; Sim) · Origem OPME (CASA; FORNECEDOR) · Possui caixa (Não; Sim)
- Data inclusão HIS · Prazo de autorização (só leitura)
- Preferência de agendamento (rádio `AgendarSemAutorizacao`: agendar já / só após autorização) + botão "Selecione o horário na agenda"
- Data prevista · Hora prevista (00:00 a 23:30, de 30 em 30 min) · Duração prevista (00:30 a 20:00, de 30 em 30 min)
- Bloco* (CENTRO CIRURGICO; ENDOSCOPIA) · Sala prevista (carrega pelo bloco)
- Técnica (Convencional; Vídeo; Robótica; Holep)
- Reserva de leito* (APARTAMENTO; ENFERMARIA; ENFERMARIA COM UTI; ENFERMARIA SEM UTI; NÃO NECESSÁRIO; SIM, NECESSÁRIO; UCO; UTI; UTI NEO; UTI PEDIÁTRICA)
- Clínica (CLINICO; GINECOLOGICA_OBSTETRICA; PEDIATRICA; ORTOPEDICA; EXAMES; GERAL; ENDOVASCULAR)
- **Lateralidade** (Esquerdo; Direito; Bilateral; Não se aplica; Superior; Inferior) + **Região*** (texto)
- Congelação (Não; Sim) → Lab. de congelação / Sugestão de laboratório
- Paciente de acordo · Classificação · Intubação difícil · Pedido conjunto³ (+ médico da cirurgia conjunta) · Arco cirúrgico
- Exames pré-operatório (Pendente p/ agendamento; Agendado; Realizado; Suspenso; Cancelado)
- Fast tracking · Solicitação esportiva · Prioridade (Alta; Média; Baixa) · Liminar judicial³ · Biópsia de anátomo
- Contém demarcação (+ Local: Interno; Externo)
- CID 01* · CID 02 · CID 03 (busca)
- Tipagem sanguínea (A; B; O; AB) · Fator RH (Positivo; Negativo) · Sorologia materna
- Biópsia³ · Característica (Benigno; Maligno)
- Uso de imagem (Não será necessário; Sim, fins acadêmicos; Sim, fins de divulgação) · Cirurgia com isolamento
- Indicação clínica (texto)

**Datas sugeridas**: até 3 datas, cada uma com horário (00:00–23:30).

**Internação**
- Tipo de atendimento (INTERNADO; EXTERNO; SADT) · Código do atendimento
- Caráter (17): Eletiva; Eletiva sem autorização; Urgência; Emergência; Guia incorreta; Guia negada; Guia vencida; Guia de urgência; Guia cancelada; Guia autorizada; Sem guia; Guia em auditoria; Encaixe CC; Encaixe urgência; Encaixe eletivo; Exame; Internação clínica
- Regime* (Hospitalar; Hospital dia; Ambulatorial)
- Data e hora de internação
- Acomodação (APARTAMENTO SIMPLES; APARTAMENTO SUITE; ENFERMARIA 2 LEITOS COM WC; ENFERMARIA 4 LEITOS; APARTAMENTO STANDARD; APARTAMENTO MAIS; APARTAMENTO EXCLUSIVO; HOSPITAL DIA APARTAMENTO; UTI ADULTO; UTI CARDIOVASCULAR; Apartamento; Enfermaria; UTI)
- Diárias solicitadas · Reserva de UTI (+ tipo, qtd. de diárias de UTI)
- Unidade de internação · Unidade de origem · Leito · Tipo de leito (Quarto; Box)
- Necessita antibiótico · Necessita tricotomia · Necessita instrumentador (+ nome)
- Tipo de vaga (UTI; Clínica; Cirúrgica; Oncologia; Iodoterapia e Gama Knife; Paciente de PS; Vaga cedida; Obstetrícia; Pediatria; Unidade cardio neuro vascular; Day clinic; UCNV/SEMI INT; UCNV/UTI)
- Tipo de internação · Classificação gestacional (Gestante; Lactente; Gemelar; Trigemelar; Quadrigemelar; Única) · Idade gestacional · Internação de véspera

**Autorização**: Analista (4 analistas cadastradas).

**Equipe anestésica**: Origem (EQUIPE; PLANTÃO DA CASA; PRÓPRIO MÉDICO; NÃO
INFORMAR), Grupo, Anestesista (708 cadastrados), APOA (LIBERADO; À LIBERAR;
NÃO LIBERADO; NÃO SE APLICA), Tipo de anestesia (48 — bloqueios, geral,
peridural, raqui, sedação, local…), Observação da consulta pré-anestésica.

**Autorização e cobrança**: Honorários médicos (PARTICULAR; CONSULTÓRIO/CLÍNICA;
HOSPITAL; MÉDICO CREDENCIADO), Anestesista (PARTICULAR; CONSULTÓRIO;
HOSPITAL), Procedimentos concomitantes (Via hospital; Via paciente; Via
operadora), Código referenciado médico/anestesista, OPME (OPERADORA;
PACIENTE; HOSPITAL), Observações do médico, Observações extras.

## Aba 3 — Itens

- **Pacote**: código do pacote, justificativa.
- **Procedimentos** (tabela, 1+ linhas): TUSS, descrição, particular, quantidade, médico, **Lateralidade*** (mesmas 6 opções), topografia, região, via de acesso. Possíveis complicações (texto).
- **Equipe médica**: procedimento, médico, tipo de atividade (1º/2º/3º auxiliar; outros auxiliares; clínico; perfusionista; instrumentador; consultor; anestesista auxiliar; pediatra na sala de parto; auxiliar SADT; intensivista; enfermagem).
- **OPME**: selecionar OPME (TUSS, código, descrição, quantidade, fornecedor), OPME de retirada; fabricante/fornecedor.
- **Equipamentos** (101 no catálogo, ex.: BIS, USG, bisturis, capnógrafo, cistoscópio…) com quantidade e observação; processos por equipamento.
- **Sangue e hemoderivados**: tipagem sanguínea, conforme protocolo institucional, 16 hemocomponentes com quantidade.
- **Caixas** (instrumental) com quantidade e observação.
- **Exames e serviços** com quantidade.
- **Materiais e medicamentos** (1.750 no catálogo) com quantidade.
- **Lentes**: busca por dioptria, produto, dioptria, quantidade (oftalmo).
- **Material avulso**: material do HIS, observação, quantidade.

## Aba 4 — Anexos

Upload de arquivos + lista de **documentos obrigatórios do convênio**
(carregada ao escolher o convênio).

## Aba 5 — Resumo

Revisão do pedido (nº do pedido gerado ao salvar) e botão de envio.

## Comparação com a Nova solicitação do SGA

O SGA hoje pede: paciente, telefone, médico, convênio, lado e procedimentos.
Para um pedido entrar no Neo também faltariam, no mínimo: **sexo, plano,
alérgico a látex, dialítico, necessidades especiais, validade da carteira,
bloco, reserva de leito, CID 01, regime** e a **região** quando houver
lateralidade. Os lados do Neo são Esquerdo, Direito, Bilateral, Não se
aplica, **Superior e Inferior**: os dois últimos ainda não existem no SGA.
