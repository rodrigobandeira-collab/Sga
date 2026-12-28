"""Módulos de acesso do sistema — a lista única.

Cada perfil liga módulos em perfil_modulo, e as rotas checam com
@perfil_required("<chave>"). Antes a tela de Configurações tinha a própria
lista, fixa no HTML, que não trazia "Exames": salvar um perfil por ela apagava
o acesso a Exames (o PUT regrava todos os módulos). Agora a tela, o menu e as
rotas leem daqui.
"""

# (chave em perfil_modulo, rótulo, o que libera)
MODULOS = [
    ("Painel", "Painel", "Painel e Painel por etapa"),
    ("PainelAtrasos", "Atrasos", "Guias com prazo vencido e a régua de escalonamento"),
    ("Solicitacao", "Solicitações", "Solicitações e as ações de mover etapa"),
    # Sem HERDA_DE: é o menu da secretária de médico (perfil Secretária): o Fluxo
    # Geral só com as guias dos médicos vinculados, sem mover etapa; abre
    # solicitação e anexa (remove só o anexo que ela enviou).
    ("SolicitacoesMedico", "Fluxo da secretária",
     "Fluxo Geral (Geral) ou Fluxo de Autorização (Oftalmo) só com as guias dos médicos vinculados: consulta, nova solicitação e anexos, sem mover etapa"),
    ("Autorizacao", "Autorização", "Autorização (convênio e SUS)"),
    ("AutorizacaoOrientador", "Autorização Orientador", "Autorização do orientador"),
    ("Agenda", "Agenda", "Agenda do orientador"),
    ("MapaCirurgico", "Mapa cirúrgico", "Mapa cirúrgico do centro cirúrgico (MV)"),
    # Sem HERDA_DE: é o menu da equipe assistencial (perfis Enfermeiro e
    # Anestesista) — lista do dia com alergias, observações e anexos, só consulta.
    ("EquipeAssistencial", "Cirurgias do dia (equipe)",
     "Pacientes do dia para enfermagem e anestesia: alergias, observações, comentários e anexos (só consulta)"),
    ("CentroCirurgico", "Centro cirúrgico do dia",
     "Cirurgias do dia: admitir, vincular aviso, confirmar e realizar no MV (só recepcionistas cadastrados gravam)"),
    ("Orcamentos", "Orçamentos", "Criar, consultar e imprimir orçamentos"),
    # Sem HERDA_DE: quem tem Autorização já vê o Fluxo Particular; este é para
    # dar só o Fluxo Particular (ex.: recepção que cuida do particular do Geral).
    ("FluxoParticular", "Fluxo Particular",
     "Fluxo Particular do Geral: nova solicitação, dados do paciente, link de cadastro e agendamento, sem o Fluxo de Autorização"),
    # Sem HERDA_DE: pedido de OPME (abrem os orientadores) e o atendimento
    # pelo setor de OPME (mudar etapa, situação dos itens, enviar ao MV).
    ("Opme", "Pedidos de OPME", "Abrir e acompanhar pedidos de OPME da cirurgia"),
    ("OpmeSetor", "Setor de OPME", "Atender os pedidos de OPME: etapas, disponibilidade, compra e envio ao aviso do MV"),
    ("Creditos", "Créditos", "Créditos e tesouraria"),
    # Sem HERDA_DE: aprovar/recusar o desconto do orçamento (até a aprovação o
    # caixa cobra o valor sem desconto). Nasce só no Administrador.
    ("AprovarDesconto", "Aprovação de descontos",
     "Aprovar ou recusar o desconto dos orçamentos (até aprovar, vale o valor sem desconto)"),
    ("Exames", "Exames", "Fila, agendamento e catálogo de exames"),
    ("QuimioOcular", "Quimio Ocular", "Tratamento quimio ocular e suas aplicações"),
    ("Central", "Central de Agendamento", "Escalas e mapa de agendamento (MV)"),
    ("Historico", "Histórico", "Histórico das solicitações"),
    ("Relatorios", "Relatórios", "Relatórios e exportação Excel/PDF"),
    ("Configuracoes", "Configurações", "Usuários, perfis e fluxo das solicitações"),
    # Sem HERDA_DE de propósito: nasce só no perfil Administrador; outro perfil
    # só ganha pela grade de Perfis.
    ("ManutencaoGuias", "Exclusão de guias", "Excluir guias e itens de guia, e incluir de volta os excluídos"),
    # Também sem HERDA_DE: grava no MV (trocar horário/sala, duração, suspender,
    # cancelar). Ninguém nasce com ele: é dado pela grade de Perfis.
    # Sem HERDA_DE: desfaz no MV uma admissão feita por engano (exclui o
    # atendimento gerado pelo SGA). Nasce só no Administrador.
    ("DesfazerAdmissao", "Desfazer admissão",
     "Centro cirúrgico do dia: desfazer a admissão (excluir o atendimento gerado por engano e voltar o aviso para antes)"),
    ("MapaCirurgicoAcoes", "Ações no mapa cirúrgico",
     "Trocar horário/sala, alterar duração, suspender e cancelar cirurgia no MV pelo mapa"),
    # Também sem HERDA_DE: os documentos do MV saem só para imprimir; editar o
    # texto antes de imprimir é liberado pela grade de Perfis.
    ("EditarDocumentosMV", "Editar documentos do MV",
     "Alterar o texto da ficha, dos termos e da descrição cirúrgica antes de imprimir (nada é gravado no MV)"),
]
CHAVES = [m[0] for m in MODULOS]
ROTULO = {m[0]: m[1] for m in MODULOS}

# Módulos criados em 2026-09 para telas que antes eram liberadas por outro
# módulo (ou só pelo login). A migração dá cada um a quem já acessava a tela,
# para ninguém perder acesso quando as rotas passaram a checá-los.
#   novo módulo -> perfis que já tinham QUALQUER um destes
HERDA_DE = {
    "MapaCirurgico": ("Solicitacao",),
    "Creditos": ("Solicitacao", "Exames"),
    "Central": ("Exames",),
    "Relatorios": None,        # era só login: vai para todo perfil com algum módulo
    # 2ª leva: um módulo por item do menu.
    "Autorizacao": ("Solicitacao",),
    "AutorizacaoOrientador": ("Solicitacao",),
    "Orcamentos": ("Solicitacao", "Exames"),
    "Painel": ("Solicitacao", "Exames"),
    # O tratamento é acompanhado por quem cuida das solicitações de cirurgia —
    # cada aplicação é uma delas.
    "QuimioOcular": ("Solicitacao",),
    # Régua de escalonamento: vê os atrasos quem já cuida das autorizações.
    "PainelAtrasos": ("Autorizacao", "AutorizacaoOrientador"),
    # Tela que saiu de dentro do mapa cirúrgico: vê quem já via o mapa.
    "CentroCirurgico": ("MapaCirurgico",),
}


def migrar_modulos_novos(cursor, somente=None):
    """Insere os módulos novos nos perfis que já acessavam as telas deles.

    Só acrescenta (INSERT de linhas que faltam); não tira nada de ninguém.
    Rodar mais de uma vez não duplica. Devolve [(perfil, módulo), ...] inseridos.
    """
    cursor.execute("SELECT PerfilID, Modulo FROM perfil_modulo")
    tem = {}
    for r in cursor.fetchall():
        pid, mod = (r["PerfilID"], r["Modulo"]) if isinstance(r, dict) else r
        tem.setdefault(pid, set()).add(mod)
    novos = []
    for pid, mods in tem.items():
        for novo, origem in HERDA_DE.items():
            # Cada leva roda uma vez só: rodar de novo devolveria um módulo
            # que alguém tirou de propósito pela tela de Perfis.
            if somente is not None and novo not in somente:
                continue
            if novo in mods:
                continue
            if origem is None or any(o in mods for o in origem):
                novos.append((pid, novo))
    if novos:
        cursor.executemany("INSERT INTO perfil_modulo (PerfilID, Modulo) VALUES (%s, %s)", novos)
    return novos
