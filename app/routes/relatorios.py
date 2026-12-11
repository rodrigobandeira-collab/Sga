# relatorios.py — Menu de relatórios: seleção, filtros, execução e exportação Excel/PDF

from datetime import date, datetime, timedelta
from urllib.parse import urlencode
from io import BytesIO

import pandas as pd
from flask import Blueprint, request, jsonify, render_template, send_file, session, url_for
from fpdf import FPDF

from app.utils.database import get_mysql_connection
from app.utils.decorators import login_required, perfil_required

bp = Blueprint("relatorios", __name__, url_prefix="/relatorios")

# -----------------------------------------------------------------------------
# Catálogo de relatórios: id, nome, slug, filtros
# -----------------------------------------------------------------------------
REPORTS = [
    {
        "id": "solicitacoes-liberadas-periodo",
        "name": "Solicitações liberadas por periodo",
        "slug": "solicitacoes-liberadas-periodo",
        "filters": [
            {"name": "data_inicio", "type": "date", "label": "Data início", "required": True},
            {"name": "data_fim", "type": "date", "label": "Data fim", "required": True},
            {"name": "medico", "type": "select", "label": "Médico", "required": False, "optionsKey": "medicos"},
            {"name": "marca", "type": "select", "label": "Marca", "required": False, "optionsKey": "marcas"},
            {"name": "convenio", "type": "select", "label": "Convênio", "required": False, "optionsKey": "convenios"},
        ],
    },
    {
        "id": "solicitacoes-revalidadas-periodo",
        "name": "Solicitações revalidadas por periodo",
        "slug": "solicitacoes-revalidadas-periodo",
        "filters": [
            {"name": "data_inicio", "type": "date", "label": "Data início", "required": True},
            {"name": "data_fim", "type": "date", "label": "Data fim", "required": True},
            {"name": "medico", "type": "select", "label": "Médico", "required": False, "optionsKey": "medicos"},
            {"name": "marca", "type": "select", "label": "Marca", "required": False, "optionsKey": "marcas"},
            {"name": "convenio", "type": "select", "label": "Convênio", "required": False, "optionsKey": "convenios"},
        ],
    },
    {
        "id": "solicitacoes-negadas-periodo",
        "name": "Solicitações negadas por periodo",
        "slug": "solicitacoes-negadas-periodo",
        "filters": [
            {"name": "data_inicio", "type": "date", "label": "Data início", "required": True},
            {"name": "data_fim", "type": "date", "label": "Data fim", "required": True},
            {"name": "medico", "type": "select", "label": "Médico", "required": False, "optionsKey": "medicos"},
            {"name": "marca", "type": "select", "label": "Marca", "required": False, "optionsKey": "marcas"},
            {"name": "convenio", "type": "select", "label": "Convênio", "required": False, "optionsKey": "convenios"},
        ],
    },
    {
        "id": "tempo-medio-autorizacao-realizacao-convenio",
        "name": "Tempo entre Solicitação e Cirurgia por Convênio",
        "slug": "tempo-medio-autorizacao-realizacao-convenio",
        "filters": [],
    },
    {
        "id": "tempo-medio-analise-liberacao-convenio",
        "name": "Tempo médio de autorização por convenio",
        "slug": "tempo-medio-analise-liberacao-convenio",
        "filters": [],
    },
    {
        "id": "tempo-resposta-etapa",
        "name": "Tempo de resposta por etapa",
        "slug": "tempo-resposta-etapa",
        "filters": [
            {"name": "data_inicio", "type": "date", "label": "Data início", "required": False},
            {"name": "data_fim", "type": "date", "label": "Data fim", "required": False},
            {"name": "medico", "type": "select", "label": "Médico", "required": False, "optionsKey": "medicos"},
            {"name": "marca", "type": "select", "label": "Marca", "required": False, "optionsKey": "marcas"},
            {"name": "convenio", "type": "select", "label": "Convênio", "required": False, "optionsKey": "convenios"},
        ],
    },
    {
        "id": "itens-por-etapa",
        "name": "Itens por etapa",
        "slug": "itens-por-etapa",
        "filters": [
            {"name": "tipo", "type": "select", "label": "Tipo", "required": False, "optionsKey": "tipos"},
            {"name": "etapa", "type": "select", "label": "Etapa", "required": False, "optionsKey": "etapas"},
            {"name": "medico", "type": "select", "label": "Médico", "required": False, "optionsKey": "medicos"},
            {"name": "convenio", "type": "select", "label": "Convênio", "required": False, "optionsKey": "convenios"},
            {"name": "orientador", "type": "select", "label": "Orientador", "required": False, "optionsKey": "orientadores"},
        ],
    },
    {
        "id": "solicitacoes-esquecidas-agendamento",
        "name": "Solicitações Esquecidas no Agendamento",
        "slug": "solicitacoes-esquecidas-agendamento",
        "filters": [
            {"name": "medico", "type": "select", "label": "Médico", "required": False, "optionsKey": "medicos"},
            {"name": "marca", "type": "select", "label": "Marca", "required": False, "optionsKey": "marcas"},
            {"name": "convenio", "type": "select", "label": "Convênio", "required": False, "optionsKey": "convenios"},
            {"name": "orientador", "type": "select", "label": "Orientador Responsável", "required": False, "optionsKey": "orientadores"},
        ],
    },
    {
        "id": "liberados-fora-cirurgia",
        "name": "Liberados fora de Cirurgia Agendada/Confirmada/Realizada",
        "slug": "liberados-fora-cirurgia",
        "filters": [
            {"name": "medico", "type": "select", "label": "Médico", "required": False, "optionsKey": "medicos"},
            {"name": "marca", "type": "select", "label": "Marca", "required": False, "optionsKey": "marcas"},
            {"name": "convenio", "type": "select", "label": "Convênio", "required": False, "optionsKey": "convenios"},
        ],
    },
    {
        "id": "cirurgias-realizadas",
        "name": "Requisições de Cirurgias Realizadas",
        "slug": "cirurgias-realizadas",
        "filters": [
            {"name": "data_inicio", "type": "date", "label": "Data início (cirurgia)", "required": False},
            {"name": "data_fim", "type": "date", "label": "Data fim (cirurgia)", "required": False},
            {"name": "medico", "type": "select", "label": "Médico", "required": False, "optionsKey": "medicos"},
            {"name": "marca", "type": "select", "label": "Marca", "required": False, "optionsKey": "marcas"},
            {"name": "convenio", "type": "select", "label": "Convênio", "required": False, "optionsKey": "convenios"},
        ],
    },
]


def _run_solicitacoes_liberadas(cursor, marcas_permitidas, data_inicio: str, data_fim: str, medico: str = "", marca: str = "", convenio: str = ""):
    """Executa o relatório 'Solicitações liberadas por periodo'."""
    ph = ",".join(["%s"] * len(marcas_permitidas))
    q = f"""
        SELECT DISTINCT
            DATE_FORMAT(s.DataSolicitacao, '%d/%m/%Y') AS `Data Solicitação`,
            DATE_FORMAT(ash.DataRegistro, '%d/%m/%Y') AS `Data Liberação`,
            s.SolicitacaoID AS `Nº Solicitação`,
            s.PacienteID AS `Prontuario`,
            s.PacienteNome AS `Paciente`,
            s.ProcedimentoID AS `Codigo Procedimento`,
            s.ProcedimentoNome AS `Procedimento`,
            s.MedicoNome AS `Médico`,
            s.ConvenioNome AS `Convênio`,
            s.Marca AS `Marca`
        FROM autorizacaostatushistorico ash
        JOIN solicitacoes s ON s.SolicitacaoID = ash.SolicitacaoID
        WHERE ash.DataRegistro BETWEEN %s AND %s
          AND ash.StatusID = 12
          AND ash.Comentario LIKE %s
          AND ash.Comentario NOT LIKE %s
          AND s.Marca IN ({ph})
    """
    params = [data_inicio, data_fim, "%Autorizada%", "%Revalidação%", *marcas_permitidas]
    if medico:
        # Lista = secretária com vários médicos (ver _medico_do_filtro).
        _nomes = list(medico) if isinstance(medico, (list, tuple)) else [medico]
        q += " AND s.MedicoNome IN (" + ",".join(["%s"] * len(_nomes)) + ")"
        params.extend(_nomes)
    if marca:
        q += " AND s.Marca = %s"
        params.append(marca)
    if convenio:
        q += " AND s.ConvenioNome = %s"
        params.append(convenio)
    q += " ORDER BY s.SolicitacaoID"
    cursor.execute(q, params)
    rows = cursor.fetchall()
    headers = list((rows[0] or {}).keys()) if rows else []
    return headers, rows


def _run_solicitacoes_revalidadas(cursor, marcas_permitidas, data_inicio: str, data_fim: str, medico: str = "", marca: str = "", convenio: str = ""):
    """Executa o relatório 'Solicitações revalidadas por periodo'."""
    ph = ",".join(["%s"] * len(marcas_permitidas))
    q = f"""
        SELECT DISTINCT
            DATE_FORMAT(s.DataSolicitacao, '%d/%m/%Y') AS `Data Solicitação`,
            DATE_FORMAT(ash.DataRegistro, '%d/%m/%Y') AS `Data Liberação`,
            s.SolicitacaoID AS `Nº Solicitação`,
            s.PacienteID AS `Prontuario`,
            s.PacienteNome AS `Paciente`,
            s.ProcedimentoID AS `Codigo Procedimento`,
            s.ProcedimentoNome AS `Procedimento`,
            s.MedicoNome AS `Médico`,
            s.ConvenioNome AS `Convênio`,
            s.Marca AS `Marca`
        FROM autorizacaostatushistorico ash
        JOIN solicitacoes s ON s.SolicitacaoID = ash.SolicitacaoID
        WHERE ash.DataRegistro BETWEEN %s AND %s
          AND ash.StatusID = 19
          AND s.Marca IN ({ph})
    """
    params = [data_inicio, data_fim, *marcas_permitidas]
    if medico:
        # Lista = secretária com vários médicos (ver _medico_do_filtro).
        _nomes = list(medico) if isinstance(medico, (list, tuple)) else [medico]
        q += " AND s.MedicoNome IN (" + ",".join(["%s"] * len(_nomes)) + ")"
        params.extend(_nomes)
    if marca:
        q += " AND s.Marca = %s"
        params.append(marca)
    if convenio:
        q += " AND s.ConvenioNome = %s"
        params.append(convenio)
    q += " ORDER BY s.SolicitacaoID"
    cursor.execute(q, params)
    rows = cursor.fetchall()
    headers = list((rows[0] or {}).keys()) if rows else []
    return headers, rows


def _run_solicitacoes_negadas(cursor, marcas_permitidas, data_inicio: str, data_fim: str, medico: str = "", marca: str = "", convenio: str = ""):
    """Executa o relatório 'Solicitações negadas por periodo'."""
    ph = ",".join(["%s"] * len(marcas_permitidas))
    q = f"""
        SELECT DISTINCT
            DATE_FORMAT(s.DataSolicitacao, '%d/%m/%Y') AS `Data Solicitação`,
            DATE_FORMAT(ash.DataRegistro, '%d/%m/%Y') AS `Data Liberação`,
            s.SolicitacaoID AS `Nº Solicitação`,
            s.PacienteID AS `Prontuario`,
            s.PacienteNome AS `Paciente`,
            s.ProcedimentoID AS `Codigo Procedimento`,
            s.ProcedimentoNome AS `Procedimento`,
            s.MedicoNome AS `Médico`,
            s.ConvenioNome AS `Convênio`,
            s.Marca AS `Marca`
        FROM autorizacaostatushistorico ash
        JOIN solicitacoes s ON s.SolicitacaoID = ash.SolicitacaoID
        WHERE ash.DataRegistro BETWEEN %s AND %s
          AND ash.StatusID = 11
          AND s.Marca IN ({ph})
    """
    params = [data_inicio, data_fim, *marcas_permitidas]
    if medico:
        # Lista = secretária com vários médicos (ver _medico_do_filtro).
        _nomes = list(medico) if isinstance(medico, (list, tuple)) else [medico]
        q += " AND s.MedicoNome IN (" + ",".join(["%s"] * len(_nomes)) + ")"
        params.extend(_nomes)
    if marca:
        q += " AND s.Marca = %s"
        params.append(marca)
    if convenio:
        q += " AND s.ConvenioNome = %s"
        params.append(convenio)
    q += " ORDER BY s.SolicitacaoID"
    cursor.execute(q, params)
    rows = cursor.fetchall()
    headers = list((rows[0] or {}).keys()) if rows else []
    return headers, rows


def _run_tempo_medio_autorizacao_realizacao_convenio(cursor, marcas_permitidas):
    """Executa o relatório 'Tempo Médio de Autorização à Realização da Cirurgia por Convênio'."""
    ph = ",".join(["%s"] * len(marcas_permitidas))
    q = f"""
        SELECT
            t.ConvenioNome AS `Convênio`,
            CONCAT(
                FLOOR(AVG(t.tempo_total_segundos) / 86400), 'dias ',
                LPAD(FLOOR((AVG(t.tempo_total_segundos) % 86400) / 3600), 2, '0'), 'horas ',
                LPAD(FLOOR((AVG(t.tempo_total_segundos) % 3600) / 60), 2, '0'), 'minutos ',
                LPAD(FLOOR(AVG(t.tempo_total_segundos) % 60), 2, '0'), 'segundos'
            ) AS `Tempo Medio`
        FROM (
            SELECT
                s.SolicitacaoID,
                s.ConvenioNome,
                TIMESTAMPDIFF(
                    SECOND,
                    MIN(ash.DataRegistro),
                    MAX(ash.DataRegistro)
                ) AS tempo_total_segundos
            FROM solicitacoes s
            JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
            JOIN autorizacaostatushistorico ash ON ash.SolicitacaoID = s.SolicitacaoID
            WHERE a.StatusID IN (15)
              AND s.Marca IN ({ph})
            GROUP BY s.SolicitacaoID, s.ConvenioNome
        ) t
        GROUP BY t.ConvenioNome
        ORDER BY AVG(t.tempo_total_segundos) DESC
    """
    cursor.execute(q, marcas_permitidas)
    rows = cursor.fetchall()
    headers = list((rows[0] or {}).keys()) if rows else []
    return headers, rows


def _run_liberados_fora_cirurgia(cursor, marcas_permitidas, medico: str = "", marca: str = "", convenio: str = ""):
    """
    Guias que estão AGORA na etapa Liberada (12): autorizadas e ainda sem
    cirurgia marcada. Uma linha por guia, com os procedimentos juntos.

    Antes a regra era "passou por Liberada e não está em Agendada/Realizada",
    uma linha por procedimento: o cartão mostrava 50 quando a aba Liberada
    tinha 34 guias — entravam as duplicadas por procedimento e as que já
    tinham saído da etapa por outro caminho (Desistência, Negada, de volta a
    Em Análise/Pendente para revalidar), que não esperam cirurgia.
    A etapa é a da tabela `autorizacao`, a mesma que as abas usam.
    """
    ph = ",".join(["%s"] * len(marcas_permitidas))
    q = f"""
        SELECT
            s.SolicitacaoID AS `Nº Solicitação`,
            MAX(s.PacienteID) AS `Prontuário`,
            MAX(s.PacienteNome) AS `Paciente`,
            GROUP_CONCAT(DISTINCT s.ProcedimentoNome ORDER BY s.SolicitacaoProcedID SEPARATOR ' + ') AS `Procedimento`,
            MAX(s.MedicoNome) AS `Médico`,
            MAX(s.ConvenioNome) AS `Convênio`,
            MAX(s.Marca) AS `Marca`,
            MAX(sa.StatusNome) AS `Status Atual`,
            DATE_FORMAT(MAX(a.DataRegistro), '%d/%m/%Y %H:%i') AS `Liberada dia`,
            CONCAT(
                FLOOR(TIMESTAMPDIFF(SECOND, MAX(a.DataRegistro), NOW()) / 86400), ' dias ',
                LPAD(FLOOR(MOD(TIMESTAMPDIFF(SECOND, MAX(a.DataRegistro), NOW()), 86400) / 3600), 2, '0'), 'h ',
                LPAD(FLOOR(MOD(TIMESTAMPDIFF(SECOND, MAX(a.DataRegistro), NOW()), 3600) / 60), 2, '0'), 'min'
            ) AS `Tempo no Status`
        FROM autorizacao a
        JOIN solicitacoes s ON s.SolicitacaoID = a.SolicitacaoID
        JOIN statusautorizacao sa ON sa.StatusID = a.StatusID
        WHERE a.StatusID = 12
          AND s.Marca IN ({ph})
    """
    params = list(marcas_permitidas)
    if medico:
        # Lista = secretária com vários médicos (ver _medico_do_filtro).
        _nomes = list(medico) if isinstance(medico, (list, tuple)) else [medico]
        q += " AND s.MedicoNome IN (" + ",".join(["%s"] * len(_nomes)) + ")"
        params.extend(_nomes)
    if marca:
        q += " AND s.Marca = %s"
        params.append(marca)
    if convenio:
        q += " AND s.ConvenioNome = %s"
        params.append(convenio)
    q += " GROUP BY s.SolicitacaoID ORDER BY MAX(a.DataRegistro) ASC, s.SolicitacaoID"
    cursor.execute(q, params)
    rows = cursor.fetchall()
    headers = list((rows[0] or {}).keys()) if rows else []
    return headers, rows


def _run_cirurgias_realizadas(cursor, marcas_permitidas, data_inicio: str = "", data_fim: str = "", medico: str = "", marca: str = "", convenio: str = ""):
    """
    Guias em Cirurgia Realizada (15), uma linha por guia.

    Antes exigia requisição vinculada (JOIN em solicitacao_requisicao), e essa
    tabela está vazia: o relatório vinha sem nada. Agora a requisição e a lente
    entram quando existem. A data é a da cirurgia na guia; sem ela (103 das 125),
    a data em que a guia foi para Cirurgia Realizada.
    """
    ph = ",".join(["%s"] * len(marcas_permitidas))
    data_cir = "COALESCE(MAX(s.DataCirurgia), MAX(h_atual.DataRegistro))"
    q = f"""
        SELECT
            s.SolicitacaoID AS `Nº Solicitação`,
            MAX(s.PacienteID) AS `Prontuário`,
            MAX(s.PacienteNome) AS `Paciente`,
            GROUP_CONCAT(DISTINCT s.ProcedimentoNome ORDER BY s.SolicitacaoProcedID SEPARATOR ' + ') AS `Procedimento`,
            GROUP_CONCAT(DISTINCT s.Lateralidade SEPARATOR ' / ') AS `Lateralidade`,
            MAX(s.MedicoNome) AS `Médico`,
            MAX(s.ConvenioNome) AS `Convênio`,
            MAX(s.EmpresaNome) AS `Empresa`,
            MAX(s.Marca) AS `Marca`,
            DATE_FORMAT({data_cir}, '%d/%m/%Y') AS `Data Cirurgia`,
            MAX(s.CirurgiaISN) AS `Aviso MV`,
            COALESCE(
                (SELECT GROUP_CONCAT(CONCAT(srp.CD_Produto, ' - ', srp.DS_Produto) ORDER BY srp.Ordem SEPARATOR ' | ')
                 FROM solicitacao_requisicao_produto srp
                 WHERE srp.SolicitacaoID = s.SolicitacaoID),
                '-'
            ) AS `Lente`,
            COALESCE(NULLIF(TRIM(MAX(sr.UsuarioReq)), ''), MAX(u.Nome), '-') AS `Usuário`
        FROM solicitacoes s
        JOIN (
            SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
            FROM autorizacaostatushistorico
            GROUP BY SolicitacaoID
        ) Ultimo ON Ultimo.SolicitacaoID = s.SolicitacaoID
        JOIN autorizacaostatushistorico h_atual ON h_atual.StatusHistoricoID = Ultimo.MaxStatusHistoricoID
        LEFT JOIN solicitacao_requisicao sr ON sr.SolicitacaoID = s.SolicitacaoID
        LEFT JOIN usuarios u ON u.UsuarioID = sr.UsuarioID
        WHERE h_atual.StatusID = 15
          AND s.Marca IN ({ph})
    """
    params = list(marcas_permitidas)
    filtro_data = []
    if medico:
        # Lista = secretária com vários médicos (ver _medico_do_filtro).
        _nomes = list(medico) if isinstance(medico, (list, tuple)) else [medico]
        q += " AND s.MedicoNome IN (" + ",".join(["%s"] * len(_nomes)) + ")"
        params.extend(_nomes)
    if marca:
        q += " AND s.Marca = %s"
        params.append(marca)
    if convenio:
        q += " AND s.ConvenioNome = %s"
        params.append(convenio)
    q += " GROUP BY s.SolicitacaoID"
    # Período pela data da cirurgia (ou da entrada em Realizada), depois de agrupar.
    having = []
    if data_inicio:
        having.append(f"DATE({data_cir}) >= %s")
        params.append(data_inicio)
    if data_fim:
        having.append(f"DATE({data_cir}) <= %s")
        params.append(data_fim)
    if having:
        q += " HAVING " + " AND ".join(having)
    q += f" ORDER BY {data_cir} DESC, s.SolicitacaoID DESC"
    cursor.execute(q, params)
    rows = cursor.fetchall()
    headers = list((rows[0] or {}).keys()) if rows else []
    return headers, rows


def _run_solicitacoes_esquecidas_agendamento(cursor, marcas_permitidas, medico: str = "", marca: str = "", convenio: str = "", orientador: str = ""):
    """Executa o relatório 'Solicitações Esquecidas no Agendamento'."""
    ph = ",".join(["%s"] * len(marcas_permitidas))
    q = f"""
        SELECT DISTINCT
            DATE_FORMAT(a.DataAgendamento, '%d/%m/%Y') AS `Data Agendamento`,
            DATE_FORMAT(s.DataSolicitacao, '%d/%m/%Y') AS `Data Solicitação`,
            a.StatusAgendamento AS `Status`,
            o.OrientadorNome AS `Orientador Responsável`,
            s.SolicitacaoID AS `Nº Solicitação`,
            s.PacienteID AS `Prontuario`,
            s.PacienteNome AS `Paciente`,
            s.MedicoNome AS `Médico`,
            s.ConvenioNome AS `Convênio`,
            s.Marca AS `Marca`
        FROM agendamentos a
        JOIN solicitacoes s ON s.SolicitacaoID = a.SolicitacaoID
        LEFT JOIN autorizacao aut ON aut.SolicitacaoID = s.SolicitacaoID
        LEFT JOIN orientadores o ON o.OrientadorID = a.OrientadorID
        WHERE a.StatusAgendamento IN ('Agendado', 'Reagendado')
          AND a.DataAgendamento < CURDATE()
          AND aut.SolicitacaoID IS NULL
          AND s.Marca IN ({ph})
    """
    params = list(marcas_permitidas)
    if medico:
        # Lista = secretária com vários médicos (ver _medico_do_filtro).
        _nomes = list(medico) if isinstance(medico, (list, tuple)) else [medico]
        q += " AND s.MedicoNome IN (" + ",".join(["%s"] * len(_nomes)) + ")"
        params.extend(_nomes)
    if marca:
        q += " AND s.Marca = %s"
        params.append(marca)
    if convenio:
        q += " AND s.ConvenioNome = %s"
        params.append(convenio)
    if orientador:
        q += " AND o.OrientadorNome = %s"
        params.append(orientador)
    q += " ORDER BY s.SolicitacaoID, a.DataAgendamento"
    cursor.execute(q, params)
    rows = cursor.fetchall()
    headers = list((rows[0] or {}).keys()) if rows else []
    return headers, rows

def _dur_txt(segundos):
    s = int(segundos or 0)
    d, h, m = s // 86400, (s % 86400) // 3600, (s % 3600) // 60
    return f"{d}d {h:02d}h" if d else f"{h}h {m:02d}min"


def _run_tempo_resposta_etapa(cursor, marcas_permitidas, data_inicio="", data_fim="", medico="", marca="", convenio=""):
    """Quanto a equipe leva para agir em cada etapa: de quando a guia ENTROU na
    etapa até a próxima mudança (histórico de etapas). Conta as passagens que
    começaram no período e já saíram; as que continuam na etapa entram à parte
    ("Paradas agora"), com o tempo até agora."""
    if not marcas_permitidas:
        return [], []
    ph = ",".join(["%s"] * len(marcas_permitidas))
    q = f"""
        SELECT h.StatusID, st.StatusNome, h.DataRegistro AS Entrou,
               (SELECT MIN(x.DataRegistro) FROM autorizacaostatushistorico x
                 WHERE x.SolicitacaoID = h.SolicitacaoID AND x.StatusHistoricoID > h.StatusHistoricoID) AS Saiu
          FROM autorizacaostatushistorico h
          JOIN statusautorizacao st ON st.StatusID = h.StatusID
          JOIN (SELECT SolicitacaoID, MAX(Marca) Marca, MAX(MedicoNome) MedicoNome,
                       MAX(ConvenioNome) ConvenioNome, MAX(ConvenioCod) ConvenioCod
                  FROM solicitacoes GROUP BY SolicitacaoID) s ON s.SolicitacaoID = h.SolicitacaoID
         WHERE s.Marca IN ({ph}) AND s.ConvenioCod NOT IN (129, 130, 131, 132)
    """
    params = list(marcas_permitidas)
    if data_inicio:
        q += " AND DATE(h.DataRegistro) >= %s"; params.append(data_inicio)
    if data_fim:
        q += " AND DATE(h.DataRegistro) <= %s"; params.append(data_fim)
    if medico:
        _nomes = list(medico) if isinstance(medico, (list, tuple)) else [medico]
        q += " AND s.MedicoNome IN (" + ",".join(["%s"] * len(_nomes)) + ")"; params.extend(_nomes)
    if marca:
        q += " AND s.Marca = %s"; params.append(marca)
    if convenio:
        q += " AND s.ConvenioNome = %s"; params.append(convenio)
    cursor.execute(q, params)
    from datetime import datetime as _dt
    agora = _dt.now()
    etapas = {}
    for r in cursor.fetchall():
        e = etapas.setdefault(r["StatusID"], {"nome": r["StatusNome"], "feitas": [], "paradas": []})
        if r["Saiu"]:
            e["feitas"].append((r["Saiu"] - r["Entrou"]).total_seconds())
        else:
            e["paradas"].append((agora - r["Entrou"]).total_seconds())
    linhas = []
    for sid, e in sorted(etapas.items(), key=lambda kv: -len(kv[1]["feitas"])):
        f = sorted(x for x in e["feitas"] if x >= 0)
        if not f and not e["paradas"]:
            continue
        mediana = f[len(f) // 2] if f else None
        linhas.append({
            "Etapa": e["nome"],
            "Passagens concluídas": len(f),
            "Tempo médio": _dur_txt(sum(f) / len(f)) if f else "—",
            "Mediana": _dur_txt(mediana) if mediana is not None else "—",
            "Mais rápida": _dur_txt(f[0]) if f else "—",
            "Mais lenta": _dur_txt(f[-1]) if f else "—",
            "Paradas agora": len(e["paradas"]),
            "Parada há mais tempo": _dur_txt(max(e["paradas"])) if e["paradas"] else "—",
        })
    headers = list(linhas[0].keys()) if linhas else []
    return headers, linhas


# ---------------------------------------------------------------- itens por etapa
# "Todas as quimio em Em análise", "todas as cirurgias em Pendente": a foto de
# AGORA, para imprimir e trabalhar a lista. Sem etapa escolhida, todas as etapas
# em aberto (as encerradas só entram quando escolhidas).
TIPOS_ITENS = ["Cirurgias", "Quimio", "Exames"]
ENCERRADAS_CIRURGIA = (15, 16, 17, 11, 24, 37)
ENCERRADAS_EXAME = (27, 36, 11)
ORDEM_ETAPAS = (1, 2, 3, 4, 38, 5, 25, 28, 29, 30, 6, 7, 8, 21, 22, 31, 13, 19, 39, 9, 10, 32, 23, 33, 34,
                12, 35, 14, 20, 18, 26, 15, 16, 17, 11, 24, 37, 27, 36)


def _dias_txt(desde, agora):
    if not desde:
        return "", None
    seg = max(0, (agora - desde).total_seconds())
    dias = int(seg // 86400)
    return (f"{dias} dia{'s' if dias != 1 else ''}" if dias else f"{int(seg // 3600)} h"), seg


def _run_itens_por_etapa(cursor, marcas_permitidas, tipo="", etapa="", medico="", convenio="", orientador=""):
    from datetime import datetime as _dt
    agora = _dt.now()
    tipo = tipo if tipo in TIPOS_ITENS else ""
    cursor.execute("SELECT StatusID, StatusNome FROM statusautorizacao")
    nomes = {r["StatusID"]: r["StatusNome"] for r in cursor.fetchall()}
    etapa_id = next((i for i, n in nomes.items() if n == etapa), None) if etapa else None
    ordem = {sid: i for i, sid in enumerate(ORDEM_ETAPAS)}
    linhas = []

    if tipo in ("", "Cirurgias", "Quimio") and marcas_permitidas:
        from app.utils import quimio
        try:
            cod_quimio = set(quimio.codigos_catalogo(cursor))
        except Exception:
            cod_quimio = set()
        ph = ",".join(["%s"] * len(marcas_permitidas))
        q = f"""
            SELECT s.SolicitacaoID, MAX(s.PacienteID) PacienteID, MAX(s.PacienteNome) PacienteNome,
                   MAX(s.PacienteTelefone) Telefone, MAX(s.MedicoNome) MedicoNome, MAX(s.ConvenioNome) ConvenioNome,
                   GROUP_CONCAT(DISTINCT s.ProcedimentoID) Procs,
                   GROUP_CONCAT(DISTINCT CONCAT(s.ProcedimentoNome,
                        IF(s.Lateralidade IS NULL OR s.Lateralidade = '', '', CONCAT(' (', s.Lateralidade, ')')))
                        SEPARATOR ' + ') Procedimentos,
                   h.StatusID, h.DataRegistro Desde, o.OrientadorNome
              FROM solicitacoes s
              JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) Ult FROM autorizacaostatushistorico
                     GROUP BY SolicitacaoID) u ON u.SolicitacaoID = s.SolicitacaoID
              JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.Ult
              LEFT JOIN solicitacao_vinculos v ON v.SolicitacaoID = s.SolicitacaoID
                                              AND v.Tipo = 'orientador' AND v.Ativo = 1
              LEFT JOIN orientadores o ON o.OrientadorID = v.OrientadorID
             WHERE s.Marca IN ({ph})"""
        params = list(marcas_permitidas)
        if etapa_id:
            q += " AND h.StatusID = %s"; params.append(etapa_id)
        else:
            q += f" AND h.StatusID NOT IN ({','.join(['%s'] * len(ENCERRADAS_CIRURGIA))})"
            params.extend(ENCERRADAS_CIRURGIA)
        if medico:
            _n = list(medico) if isinstance(medico, (list, tuple)) else [medico]
            q += " AND s.MedicoNome IN (" + ",".join(["%s"] * len(_n)) + ")"; params.extend(_n)
        if convenio:
            q += " AND s.ConvenioNome = %s"; params.append(convenio)
        if orientador:
            q += " AND o.OrientadorNome = %s"; params.append(orientador)
        q += " GROUP BY s.SolicitacaoID, h.StatusID, h.DataRegistro, o.OrientadorNome"
        cursor.execute(q, params)
        resultado = cursor.fetchall()
        # Ligadas a um tratamento de quimio ativo também aparecem na tela da
        # Quimio, mesmo sendo cirurgia (ex.: cirurgia com infusão intravítrea).
        cursor.execute("""SELECT DISTINCT ap.SolicitacaoID FROM aplicacao_ocular ap
                            JOIN tratamento_ocular t ON t.TratamentoID = ap.TratamentoID
                                                    AND t.Situacao = 'ativo'
                           WHERE ap.Cancelada = 0""")
        com_tratamento = {x["SolicitacaoID"] for x in cursor.fetchall()}
        for r in resultado:
            codigo_quimio = bool(cod_quimio) and any(p.strip() in cod_quimio
                                                     for p in (r["Procs"] or "").split(","))
            na_quimio = codigo_quimio or r["SolicitacaoID"] in com_tratamento
            na_cirurgia = not codigo_quimio
            if tipo == "Quimio" and not na_quimio:
                continue
            if tipo == "Cirurgias" and not na_cirurgia:
                continue
            eh_quimio = na_quimio and (tipo == "Quimio" or not na_cirurgia)
            rotulo = ("Cirurgia + Quimio" if na_quimio and na_cirurgia and not tipo
                      else "Quimio" if eh_quimio else "Cirurgia")
            txt, seg = _dias_txt(r["Desde"], agora)
            procs = [r["Procedimentos"] or ""]
            if eh_quimio:
                # Como a tela da Quimio: guia com os dois olhos vira um item por olho.
                partes = (r["Procedimentos"] or "").split(" + ")
                od = [x for x in partes if x.endswith("(OD)")]
                oe = [x for x in partes if x.endswith("(OE)")]
                if od and oe:
                    procs = [" + ".join(od), " + ".join(oe)]
            for proc in procs:
                linhas.append((ordem.get(r["StatusID"], 99), -(seg or 0), {
                    "Etapa": nomes.get(r["StatusID"], str(r["StatusID"])),
                    "Tipo": rotulo,
                    "Nº Solicitação": r["SolicitacaoID"],
                    "Prontuário": r["PacienteID"] or "",
                    "Paciente": r["PacienteNome"] or "",
                    "Telefone": r["Telefone"] or "",
                    "Procedimento": proc,
                    "Médico": r["MedicoNome"] or "",
                    "Convênio": r["ConvenioNome"] or "",
                    "Orientador": r["OrientadorNome"] or "",
                    "Na etapa desde": r["Desde"].strftime("%d/%m/%Y") if r["Desde"] else "",
                    "Na etapa há": txt,
                }))

    # Exames: o card é o pedido; não têm orientador nem marca.
    if tipo in ("", "Exames") and not orientador:
        q = """SELECT se.TipoExame, se.PedidoID, se.StatusID, MAX(se.PacienteID) PacienteID,
                      MAX(se.PacienteNome) PacienteNome, MAX(se.PacienteTelefone) Telefone,
                      MAX(se.MedicoNome) MedicoNome, MAX(se.ConvenioNome) ConvenioNome,
                      MAX(se.DataSolicitacao) DataSolicitacao,
                      GROUP_CONCAT(DISTINCT CONCAT(se.NomeExame,
                           IF(se.Lateralidade IS NULL OR se.Lateralidade = '', '', CONCAT(' (', se.Lateralidade, ')')))
                           SEPARATOR ' + ') Exames
                 FROM solicitacoes_exames se WHERE 1 = 1"""
        params = []
        if etapa_id:
            q += " AND se.StatusID = %s"; params.append(etapa_id)
        else:
            q += f" AND se.StatusID NOT IN ({','.join(['%s'] * len(ENCERRADAS_EXAME))})"
            params.extend(ENCERRADAS_EXAME)
        if medico:
            _n = list(medico) if isinstance(medico, (list, tuple)) else [medico]
            q += " AND se.MedicoNome IN (" + ",".join(["%s"] * len(_n)) + ")"; params.extend(_n)
        if convenio:
            q += " AND se.ConvenioNome = %s"; params.append(convenio)
        q += " GROUP BY se.TipoExame, se.PedidoID, se.StatusID"
        cursor.execute(q, params)
        pedidos = cursor.fetchall()
        if pedidos:
            try:
                from app.routes.exames import _tempo_na_etapa
                _tempo_na_etapa(cursor, pedidos)
            except Exception as e:
                print(f"[RELATORIOS] tempo dos exames: {e}")
        for r in pedidos:
            desde = r.get("EtapaDesde") or r.get("DataSolicitacao")
            txt, seg = _dias_txt(desde, agora)
            linhas.append((ordem.get(r["StatusID"], 99), -(seg or 0), {
                "Etapa": nomes.get(r["StatusID"], str(r["StatusID"])),
                "Tipo": "Exame " + (r["TipoExame"] or "").capitalize(),
                "Nº Solicitação": r["PedidoID"],
                "Prontuário": r["PacienteID"] or "",
                "Paciente": r["PacienteNome"] or "",
                "Telefone": r["Telefone"] or "",
                "Procedimento": r["Exames"] or "",
                "Médico": r["MedicoNome"] or "",
                "Convênio": r["ConvenioNome"] or "",
                "Orientador": "",
                "Na etapa desde": desde.strftime("%d/%m/%Y") if desde else "",
                "Na etapa há": txt,
            }))

    linhas.sort(key=lambda x: (x[0], x[2]["Etapa"], x[1]))
    rows = [x[2] for x in linhas]
    headers = list(rows[0].keys()) if rows else []
    return headers, rows


def _run_tempo_medio_analise_liberacao_convenio(cursor, marcas_permitidas):
    """
    Relatório: Tempo médio entre 'Em Análise' (StatusID = 6)
    e 'Liberada' (StatusID = 12), apenas convênios.
    """

    # Proteção contra lista vazia (evita SQL inválido)
    if not marcas_permitidas:
        return ["Convênio", "Tempo Médio"], []

    ph = ",".join(["%s"] * len(marcas_permitidas))

    query = f"""
        SELECT
            t.ConvenioNome AS `Convênio`,
            CONCAT(
                FLOOR(AVG(t.tempo_total_segundos) / 86400), ' dias ',
                LPAD(FLOOR((AVG(t.tempo_total_segundos) % 86400) / 3600), 2, '0'), ' horas ',
                LPAD(FLOOR((AVG(t.tempo_total_segundos) % 3600) / 60), 2, '0'), ' minutos ',
                LPAD(FLOOR(AVG(t.tempo_total_segundos) % 60), 2, '0'), ' segundos'
            ) AS `Tempo Médio`
        FROM (
            SELECT
                s.SolicitacaoID,
                s.ConvenioNome,
                TIMESTAMPDIFF(
                    SECOND,
                    MIN(CASE WHEN ash.StatusID = 6  THEN ash.DataRegistro END),
                    MIN(CASE WHEN ash.StatusID = 12 THEN ash.DataRegistro END)
                ) AS tempo_total_segundos
            FROM solicitacoes s
            INNER JOIN autorizacao a
                ON a.SolicitacaoID = s.SolicitacaoID
            INNER JOIN autorizacaostatushistorico ash
                ON ash.SolicitacaoID = s.SolicitacaoID
            WHERE
                s.Marca IN ({ph})
                AND s.ConvenioNome IS NOT NULL
            GROUP BY
                s.SolicitacaoID,
                s.ConvenioNome
            HAVING
                MIN(CASE WHEN ash.StatusID = 6  THEN ash.DataRegistro END) IS NOT NULL
                AND
                MIN(CASE WHEN ash.StatusID = 12 THEN ash.DataRegistro END) IS NOT NULL
        ) t
        GROUP BY t.ConvenioNome
        ORDER BY AVG(t.tempo_total_segundos) DESC
    """

    cursor.execute(query, marcas_permitidas)
    rows = cursor.fetchall()

    headers = list(rows[0].keys()) if rows else ["Convênio", "Tempo Médio"]
    return headers, rows


# Relatórios do hospital inteiro (tempo médio por convênio): não têm recorte por
# médico, então o prestador não os vê.
SO_EQUIPE = {"tempo-medio-autorizacao-realizacao-convenio", "tempo-medio-analise-liberacao-convenio"}


def _medico_logado():
    """None para a equipe; a lista de nomes dos médicos quando o usuário é
    prestador ou secretária (modo médico). Sem vínculo resolvido devolve [] — e
    o relatório sai vazio."""
    from app.utils import modo_medico
    ctx = modo_medico.contexto_medico()
    if ctx is None:
        return None
    return modo_medico.nomes_do_ctx(ctx)


def _medico_do_filtro(filters):
    """O ?medico= do relatório. Em modo médico ele só escolhe entre os médicos
    do vínculo: vazio ou de fora vira a lista inteira deles."""
    pedido = (filters.get("medico") or "").strip() if isinstance(filters.get("medico"), str) else ""
    permitidos = filters.get("_medicos_permitidos")
    if permitidos is None:
        return pedido
    if not permitidos:
        return "\u0000sem vínculo"
    if pedido and pedido.lower() in [m.lower() for m in permitidos]:
        return pedido
    return list(permitidos)


def _run_report(slug: str, filters: dict):
    """Executa o relatório pelo slug e retorna (headers, rows).

    Todo relatório passa por aqui (tela, alertas, Excel e PDF): é aqui que o
    prestador fica preso aos próprios pacientes, qualquer que seja o ?medico=
    da URL."""
    marcas_permitidas = session.get("marcas_permitidas") or []
    if not marcas_permitidas:
        return None, None, "Nenhuma marca de acesso permitida. Verifique seu perfil."
    medico_logado = _medico_logado()
    if medico_logado is not None:
        if slug in SO_EQUIPE:
            return None, None, "Relatório não disponível para o seu acesso."
        # A lista do vínculo prende o relatório; _medico_do_filtro decide.
        filters = {**filters, "_medicos_permitidos": medico_logado}
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        if slug == "cirurgias-realizadas":
            from app.routes.autorizacao import _ensure_solicitacao_requisicao_table
            _ensure_solicitacao_requisicao_table(cursor)
        if slug == "solicitacoes-liberadas-periodo":
            data_inicio = (filters.get("data_inicio") or "").strip()
            data_fim = (filters.get("data_fim") or "").strip()
            if not data_inicio or not data_fim:
                return None, None, "Informe Data início e Data fim."
            medico = _medico_do_filtro(filters)
            marca = (filters.get("marca") or "").strip()
            convenio = (filters.get("convenio") or "").strip()
            h, r = _run_solicitacoes_liberadas(cursor, marcas_permitidas, data_inicio, data_fim, medico, marca, convenio)
            return h, r, None
        if slug == "solicitacoes-revalidadas-periodo":
            data_inicio = (filters.get("data_inicio") or "").strip()
            data_fim = (filters.get("data_fim") or "").strip()
            if not data_inicio or not data_fim:
                return None, None, "Informe Data início e Data fim."
            medico = _medico_do_filtro(filters)
            marca = (filters.get("marca") or "").strip()
            convenio = (filters.get("convenio") or "").strip()
            h, r = _run_solicitacoes_revalidadas(cursor, marcas_permitidas, data_inicio, data_fim, medico, marca, convenio)
            return h, r, None
        if slug == "solicitacoes-negadas-periodo":
            data_inicio = (filters.get("data_inicio") or "").strip()
            data_fim = (filters.get("data_fim") or "").strip()
            if not data_inicio or not data_fim:
                return None, None, "Informe Data início e Data fim."
            medico = _medico_do_filtro(filters)
            marca = (filters.get("marca") or "").strip()
            convenio = (filters.get("convenio") or "").strip()
            h, r = _run_solicitacoes_negadas(cursor, marcas_permitidas, data_inicio, data_fim, medico, marca, convenio)
            return h, r, None
        if slug == "tempo-medio-autorizacao-realizacao-convenio":
            h, r = _run_tempo_medio_autorizacao_realizacao_convenio(cursor, marcas_permitidas)
            return h, r, None
        if slug == "tempo-resposta-etapa":
            h, r = _run_tempo_resposta_etapa(
                cursor, marcas_permitidas, (filters.get("data_inicio") or "").strip(),
                (filters.get("data_fim") or "").strip(), _medico_do_filtro(filters),
                (filters.get("marca") or "").strip(), (filters.get("convenio") or "").strip())
            return h, r, None
        if slug == "itens-por-etapa":
            h, r = _run_itens_por_etapa(
                cursor, marcas_permitidas, (filters.get("tipo") or "").strip(),
                (filters.get("etapa") or "").strip(), _medico_do_filtro(filters),
                (filters.get("convenio") or "").strip(), (filters.get("orientador") or "").strip())
            return h, r, None
        if slug == "tempo-medio-analise-liberacao-convenio":
            h, r = _run_tempo_medio_analise_liberacao_convenio(cursor, marcas_permitidas)
            return h, r, None
        if slug == "solicitacoes-esquecidas-agendamento":
            medico = _medico_do_filtro(filters)
            marca = (filters.get("marca") or "").strip()
            convenio = (filters.get("convenio") or "").strip()
            orientador = (filters.get("orientador") or "").strip()
            h, r = _run_solicitacoes_esquecidas_agendamento(cursor, marcas_permitidas, medico, marca, convenio, orientador)
            return h, r, None
        if slug == "liberados-fora-cirurgia":
            medico = _medico_do_filtro(filters)
            marca = (filters.get("marca") or "").strip()
            convenio = (filters.get("convenio") or "").strip()
            h, r = _run_liberados_fora_cirurgia(cursor, marcas_permitidas, medico, marca, convenio)
            return h, r, None
        if slug == "cirurgias-realizadas":
            data_inicio = (filters.get("data_inicio") or "").strip()
            data_fim = (filters.get("data_fim") or "").strip()
            medico = _medico_do_filtro(filters)
            marca = (filters.get("marca") or "").strip()
            convenio = (filters.get("convenio") or "").strip()
            h, r = _run_cirurgias_realizadas(cursor, marcas_permitidas, data_inicio, data_fim, medico, marca, convenio)
            return h, r, None
        return None, None, "Relatório não encontrado."
    finally:
        cursor.close()
        conn.close()


def _rows_to_list_of_lists(headers, rows):
    """Converte [dict, ...] em [[v1,v2,...], ...] e formata datas."""
    out = []
    for r in rows:
        row = []
        for h in headers:
            v = r.get(h)
            if isinstance(v, (datetime, date)):
                v = v.strftime("%d/%m/%Y %H:%M") if isinstance(v, datetime) else v.strftime("%d/%m/%Y")
            row.append("" if v is None else str(v))
        out.append(row)
    return out


# -----------------------------------------------------------------------------
# Rotas
# -----------------------------------------------------------------------------


def _opcoes_filtros_relatorios():
    """Retorna { medicos, marcas, convenios, orientadores } para os filtros do relatório."""
    marcas_permitidas = session.get("marcas_permitidas") or []
    if not marcas_permitidas:
        return {"medicos": [], "marcas": [], "convenios": [], "orientadores": [], "tipos": TIPOS_ITENS, "etapas": []}
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        ph = ",".join(["%s"] * len(marcas_permitidas))
        base = f"FROM solicitacoes WHERE Marca IN ({ph})"
        params = list(marcas_permitidas)
        cur.execute(f"SELECT DISTINCT MedicoNome {base} AND MedicoNome IS NOT NULL ORDER BY MedicoNome", params)
        medicos = [r["MedicoNome"] for r in cur.fetchall() if r.get("MedicoNome")]
        cur.execute(f"SELECT DISTINCT Marca {base} AND Marca IS NOT NULL ORDER BY Marca", params)
        marcas_data = [r["Marca"] for r in cur.fetchall() if r.get("Marca")]
        marcas = sorted(set(marcas_permitidas) | set(marcas_data))
        cur.execute(f"SELECT DISTINCT ConvenioNome {base} AND ConvenioNome IS NOT NULL ORDER BY ConvenioNome", params)
        convenios = [r["ConvenioNome"] for r in cur.fetchall() if r.get("ConvenioNome")]
        cur.execute("""
            SELECT DISTINCT o.OrientadorNome
            FROM orientadores o
            JOIN orientador_marcas om ON om.OrientadorID = o.OrientadorID
            WHERE om.Marca IN ({})
              AND o.Ativo = 1
            ORDER BY o.OrientadorNome
        """.format(ph), params)
        orientadores = [r["OrientadorNome"] for r in cur.fetchall() if r.get("OrientadorNome")]
        medico_logado = _medico_logado()
        if medico_logado is not None:
            medicos = list(medico_logado)
        cur.execute("SELECT StatusID, StatusNome FROM statusautorizacao")
        _ord = {sid: i for i, sid in enumerate(ORDEM_ETAPAS)}
        etapas = [r["StatusNome"] for r in sorted(cur.fetchall(), key=lambda r: _ord.get(r["StatusID"], 99))]
        return {"medicos": medicos, "marcas": marcas, "convenios": convenios, "orientadores": orientadores,
                "tipos": TIPOS_ITENS, "etapas": etapas}
    finally:
        cur.close()
        conn.close()


# -----------------------------------------------------------------------------
# Catálogo (tela nova): área, descrição e tipo de cada relatório, e os que ainda
# vão ser montados. Os planejados aparecem como "Em breve" com a origem do dado.
# -----------------------------------------------------------------------------
META = {
    "solicitacoes-liberadas-periodo": ("Autorização", "Solicitações liberadas",
        "Solicitações que chegaram à etapa Liberada no período.", "lista"),
    "solicitacoes-revalidadas-periodo": ("Autorização", "Solicitações revalidadas",
        "Liberações que precisaram de revalidação na operadora.", "lista"),
    "solicitacoes-negadas-periodo": ("Autorização", "Solicitações negadas",
        "Negativas no período, com convênio e procedimento.", "lista"),
    "tempo-medio-analise-liberacao-convenio": ("Autorização", "Tempo médio de autorização",
        "Tempo entre Em análise e Liberada, por convênio.", "tempo"),
    "cirurgias-realizadas": ("Cirurgias", "Cirurgias realizadas",
        "Guias com cirurgia feita no período, com o aviso do MV e, quando há requisição, a lente e quem requisitou.", "lista"),
    "tempo-medio-autorizacao-realizacao-convenio": ("Cirurgias", "Da solicitação à cirurgia",
        "Tempo entre a primeira e a última etapa das cirurgias realizadas, por convênio.", "tempo"),
    "liberados-fora-cirurgia": ("Cirurgias", "Liberadas sem cirurgia marcada",
        "Liberadas que ainda não viraram cirurgia agendada, confirmada ou realizada.", "acao"),
    "tempo-resposta-etapa": ("Gestão e equipe", "Tempo de resposta por etapa",
        "Quanto a equipe leva para agir em cada etapa: tempo médio, mediana e quem está parado agora.", "tempo"),
    "itens-por-etapa": ("Autorização", "Itens por etapa",
        "Lista para imprimir do que está em cada etapa agora: cirurgias, quimio e exames, com há quanto tempo estão parados.", "lista"),
    "solicitacoes-esquecidas-agendamento": ("Agendamento", "Esquecidas no agendamento",
        "Solicitações agendadas que não andaram depois do agendamento.", "acao"),
}
GRUPOS = ["Autorização", "Cirurgias", "Agendamento", "Exames", "Financeiro", "Gestão e equipe"]
PLANEJADOS = [
    ("Autorização", "Funil por etapa", "Quantas solicitações estão em cada etapa agora, e há quanto tempo.", "grafico", "Histórico de etapas do SGI"),
    ("Autorização", "Taxa de aprovação por convênio", "Liberadas × negadas × em exigência, por operadora.", "grafico", "Histórico de etapas do SGI"),
    ("Autorização", "Exigências em aberto", "Solicitações em exigência e há quanto tempo.", "acao", "Etapas + comentários"),
    ("Autorização", "Paradas há mais de X dias", "Solicitações sem mudar de etapa além do prazo escolhido.", "acao", "Histórico de etapas do SGI"),
    ("Cirurgias", "Produção por médico", "Cirurgias por cirurgião, procedimento e convênio no período.", "grafico", "Aviso de cirurgia do MV"),
    ("Cirurgias", "Ocupação das salas", "Horas de sala usadas por dia e por sala.", "grafico", "Mapa cirúrgico (MV)"),
    ("Cirurgias", "Cancelamentos e suspensões", "Cirurgias canceladas ou suspensas, com o motivo.", "lista", "Aviso de cirurgia do MV"),
    ("Cirurgias", "Lentes e OPME utilizadas", "Quantidade e tipo de lente/OPME por período.", "lista", "Requisições + MV"),
    ("Agendamento", "Faltas por período", "Pacientes que faltaram, por médico, convênio e dia da semana.", "grafico", "Etapa Faltou + agenda"),
    ("Agendamento", "Agenda por orientador", "Atendimentos marcados por orientador e o que virou orçamento.", "lista", "Agenda do SGI"),
    ("Agendamento", "Tempo até o primeiro agendamento", "Dias entre a solicitação e a primeira data marcada.", "tempo", "Agenda + solicitações"),
    ("Exames", "Fila de exames por etapa", "Pedidos de exame em cada etapa e há quanto tempo.", "grafico", "Fila de exames do SGI"),
    ("Exames", "Exames realizados por recurso", "Produção por aparelho no período.", "grafico", "Central de agendamento (MV)"),
    ("Exames", "Ocupação da agenda de exames", "Posições livres × ocupadas por recurso e por dia.", "tempo", "Central de agendamento (MV)"),
    ("Exames", "Exames não realizados", "Pedidos que não foram feitos, com o motivo.", "lista", "Fila de exames do SGI"),
    ("Financeiro", "Orçamentos emitidos × convertidos", "Quantos orçamentos viraram crédito e quanto em R$.", "grafico", "Orçamentos + créditos do SGI"),
    ("Financeiro", "Créditos a receber e recebidos", "Posição da tesouraria no período, com forma de pagamento.", "lista", "Créditos do SGI + MV"),
    ("Financeiro", "Créditos parados", "Créditos aguardando pagamento há mais de 7 dias.", "acao", "Créditos do SGI"),
    ("Financeiro", "Particulares aguardando pagamento", "Solicitações na etapa de pagamento particular.", "acao", "Etapas + orçamentos"),
    ("Gestão e equipe", "Produtividade por usuário", "Etapas movidas, comentários e anexos por pessoa.", "grafico", "Auditoria do SGI"),
    ("Gestão e equipe", "Alterações por usuário", "Tudo que cada pessoa mudou, com antes e depois.", "lista", "Auditoria do SGI"),
    ("Gestão e equipe", "Solicitações SUS por etapa", "A fila SUS separada, por etapa.", "grafico", "Solicitações SUS"),
]
PERIODOS = {"7": "7 dias", "30": "30 dias", "mes": "Este mês", "ano": "Ano", "custom": "Personalizado"}


def _datas(periodo, de="", ate=""):
    hoje = date.today()
    if periodo == "7":
        return (hoje - timedelta(days=6)).isoformat(), hoje.isoformat()
    if periodo == "30":
        return (hoje - timedelta(days=29)).isoformat(), hoje.isoformat()
    if periodo == "ano":
        return hoje.replace(month=1, day=1).isoformat(), hoje.isoformat()
    if periodo == "custom":
        return de, ate
    return hoje.replace(day=1).isoformat(), hoje.isoformat()


def _tem_datas(rep):
    return any(f["name"] == "data_inicio" for f in rep["filters"])


def _dias_do_texto(txt):
    """'12 dias 03 horas 10 minutos …' (ou '12dias 03horas…') → 12.1 dias."""
    import re as _re
    n = [int(x) for x in _re.findall(r"\d+", str(txt or ""))]
    while len(n) < 4:
        n.append(0)
    return round(n[0] + n[1] / 24 + n[2] / 1440, 1)


def _resumo_e_grafico(rep, headers, rows):
    """Números do topo e o gráfico, a partir das próprias linhas do relatório."""
    from collections import Counter
    tipo = META.get(rep["slug"], ("", "", "", "lista"))[3]
    if tipo == "tempo":
        col = next((h for h in headers if h.lower().startswith("tempo")), None)
        pares = [(r.get("Convênio") or "—", _dias_do_texto(r.get(col))) for r in rows] if col else []
        pares.sort(key=lambda p: -p[1])
        if not pares:
            return [], None
        media = round(sum(p[1] for p in pares) / len(pares), 1)
        kpis = [("Média entre convênios", f"{media:g} dias".replace(".", ","), ""),
                ("Mais lento", pares[0][0], f"{pares[0][1]:g} dias".replace(".", ",")),
                ("Mais rápido", pares[-1][0], f"{pares[-1][1]:g} dias".replace(".", ",")),
                ("Convênios", str(len(pares)), "com tempo medido")]
        maior = pares[0][1] or 1
        barras = [{"rotulo": n, "valor": f"{d:g} d".replace(".", ","), "pct": round(100 * d / maior),
                   "acima": d > media} for n, d in pares[:12]]
        return kpis, {"titulo": "Dias por convênio", "sub": f"média {media:g} dias".replace(".", ","), "barras": barras}

    if rep["slug"] == "itens-por-etapa":
        por_etapa = Counter(r.get("Etapa") or "-" for r in rows)
        por_tipo = Counter(r.get("Tipo") or "-" for r in rows)
        def _desde(r):
            try:
                return datetime.strptime(r.get("Na etapa desde") or "", "%d/%m/%Y")
            except ValueError:
                return datetime.max
        mais_antigo = min(rows, key=_desde, default=None)
        kpis = [("Itens", str(len(rows)), "no recorte"),
                ("Etapas", str(len(por_etapa)), "com itens")]
        kpis += [(t, str(q), "itens") for t, q in por_tipo.most_common(2)]
        if mais_antigo:
            kpis.append(("Parado há mais tempo", mais_antigo.get("Na etapa há") or "-",
                         f"{mais_antigo.get('Paciente', '')[:28]} · {mais_antigo.get('Etapa', '')}"))
        if not por_etapa:
            return kpis, None
        ordem = list(dict.fromkeys(r.get("Etapa") or "-" for r in rows))
        maior = max(por_etapa.values()) or 1
        return kpis, {"titulo": "Por etapa", "sub": f"{len(por_etapa)} etapa{'s' if len(por_etapa) != 1 else ''}",
                      "barras": [{"rotulo": e, "valor": str(por_etapa[e]), "pct": round(100 * por_etapa[e] / maior),
                                  "acima": False} for e in ordem[:15]]}

    col_sol = next((h for h in headers if h.startswith("Nº Solicita")), None)
    distintas = len({r.get(col_sol) for r in rows}) if col_sol else len(rows)
    conv = Counter((r.get("Convênio") or "—") for r in rows) if "Convênio" in headers else Counter()
    med = Counter((r.get("Médico") or "—") for r in rows) if "Médico" in headers else Counter()
    kpis = [("Linhas", str(len(rows)), "no recorte"),
            ("Solicitações", str(distintas), "distintas")]
    if conv:
        n, q = conv.most_common(1)[0]
        kpis.append(("Convênio com mais", n, f"{q} linha{'s' if q != 1 else ''}"))
    if med:
        n, q = med.most_common(1)[0]
        kpis.append(("Médico com mais", n, f"{q} linha{'s' if q != 1 else ''}"))
    grafico = None
    if conv:
        top = conv.most_common(10)
        maior = top[0][1] or 1
        grafico = {"titulo": "Por convênio", "sub": f"{len(conv)} convênio{'s' if len(conv) != 1 else ''}",
                   "barras": [{"rotulo": n, "valor": str(q), "pct": round(100 * q / maior), "acima": False} for n, q in top]}
    return kpis, grafico


def _catalogo():
    # Prestador: só os relatórios prontos e com recorte por médico.
    prestador = _medico_logado() is not None
    grupos = {g: [] for g in GRUPOS}
    for r in REPORTS:
        if prestador and r["slug"] in SO_EQUIPE:
            continue
        g, nome, desc, tipo = META.get(r["slug"], ("Autorização", r["name"], "", "lista"))
        grupos[g].append({"slug": r["slug"], "nome": nome, "desc": desc, "tipo": tipo,
                          "pronto": True, "datas": _tem_datas(r)})
    from app.routes.central import _tem_modulo
    if _tem_modulo("MapaCirurgico") or prestador:
        # Lido do MV e com tela própria (mapa_procedimentos), fora do REPORTS. O médico vê só os pacientes dele.
        grupos["Cirurgias"].insert(0, {
            "slug": "mapa-procedimentos", "url": url_for("relatorios.mapa_procedimentos"),
            "nome": "Mapa de procedimentos", "tipo": "lista", "pronto": True, "datas": False,
            "desc": "Programação do centro cirúrgico do MV para imprimir, por sala, cirurgião, convênio ou anestesista."})
    if not prestador:
        # Painéis prontos da Genesys (página própria, fora do REPORTS).
        grupos["Gestão e equipe"][:0] = [
            {"slug": "genesys-operacao", "url": url_for("relatorios.painel_genesys", nome="operacao"),
             "nome": "Central de atendimento (Genesys)", "tipo": "grafico", "pronto": True, "datas": False,
             "desc": "Telefone e WhatsApp mês a mês: volume, abandono, espera, satisfação e equipe."},
            {"slug": "genesys-cognitiva", "url": url_for("relatorios.painel_genesys", nome="cognitiva"),
             "nome": "Robô de voz (cognitiva)", "tipo": "grafico", "pronto": True, "datas": False,
             "desc": "Do pedido ao agendamento: onde o robô entende, onde falha e o que ajustar."},
        ]
    for g, nome, desc, tipo, fonte in ([] if prestador else PLANEJADOS):
        grupos[g].append({"nome": nome, "desc": desc, "tipo": tipo, "pronto": False, "fonte": fonte})
    return [{"nome": g, "itens": grupos[g],
             "prontos": sum(1 for i in grupos[g] if i["pronto"])} for g in GRUPOS if grupos[g]]


def _alertas():
    """Os cartões "Pedem atenção agora": listas que pedem ação e o tempo médio."""
    saida = []
    for slug, titulo in (("liberados-fora-cirurgia", "Liberadas sem cirurgia marcada"),
                         ("solicitacoes-esquecidas-agendamento", "Esquecidas no agendamento")):
        try:
            _, rows, err = _run_report(slug, {})
            if not err:
                saida.append({"slug": slug, "num": str(len(rows or [])), "titulo": titulo,
                              "sub": "abrir a lista" if rows else "nenhuma no momento", "tom": "espera" if rows else "ok"})
        except Exception as e:
            print(f"[RELATORIOS] alerta {slug}: {e}")
    try:
        h, rows, err = _run_report("tempo-medio-analise-liberacao-convenio", {})
        if not err and rows:
            col = next((x for x in h if x.lower().startswith("tempo")), None)
            pares = sorted(((r.get("Convênio"), _dias_do_texto(r.get(col))) for r in rows), key=lambda p: -p[1])
            media = round(sum(p[1] for p in pares) / len(pares), 1)
            saida.append({"slug": "tempo-medio-analise-liberacao-convenio",
                          "num": f"{media:g} dias".replace(".", ","), "titulo": "Tempo médio de autorização",
                          "sub": f"{pares[0][0]} é o mais lento" if len(pares) > 1 else "", "tom": "andamento"})
    except Exception as e:
        print(f"[RELATORIOS] alerta tempo: {e}")
    return saida


@bp.route("/")
@login_required
@perfil_required("Relatorios")
def index():
    """Catálogo: relatórios por área, os disponíveis e os planejados."""
    grupos = _catalogo()
    total = sum(len(g["itens"]) for g in grupos)
    prontos = sum(g["prontos"] for g in grupos)
    ini, fim = _datas("mes")
    return render_template("relatorios_catalogo.html", grupos=grupos, alertas=_alertas(),
                           total=total, prontos=prontos, mes_ini=ini, mes_fim=fim)


@bp.route("/r/<slug>")
@login_required
@perfil_required("Relatorios")
def abrir(slug):
    """Um relatório: filtros, números, gráfico e a lista — tudo por GET, para o
    link com filtros poder ser copiado e aberto por outra pessoa."""
    rep = next((r for r in REPORTS if r["slug"] == slug), None)
    if not rep:
        return render_template("relatorios_catalogo.html", grupos=_catalogo(), alertas=[],
                               total=0, prontos=0, mes_ini="", mes_fim="", erro="Relatório não encontrado."), 404
    periodo = request.args.get("periodo") or "mes"
    if periodo not in PERIODOS:
        periodo = "mes"
    filtros = {k: (request.args.get(k) or "").strip() for k in ("medico", "marca", "convenio", "orientador", "tipo", "etapa")}
    if _tem_datas(rep):
        filtros["data_inicio"], filtros["data_fim"] = _datas(
            periodo, request.args.get("data_inicio") or "", request.args.get("data_fim") or "")
    headers, rows, err = _run_report(slug, filtros)
    headers, rows = headers or [], rows or []
    kpis, grafico = _resumo_e_grafico(rep, headers, rows) if not err else ([], None)
    grupo, nome, desc, tipo = META.get(slug, ("", rep["name"], "", "lista"))
    export_qs = urlencode({"slug": slug, **{k: v for k, v in filtros.items() if v}})
    return render_template(
        "relatorio_aberto.html", rep=rep, slug=slug, grupo=grupo, nome=nome, desc=desc, tipo=tipo,
        grupos=_catalogo(), filtros=filtros, periodo=periodo, periodos=PERIODOS,
        tem_datas=_tem_datas(rep), opcoes=_opcoes_filtros_relatorios(), erro=err,
        headers=headers, linhas=_rows_to_list_of_lists(headers, rows)[:LIMITE_TELA],
        total_linhas=len(rows), limite=LIMITE_TELA, kpis=kpis, grafico=grafico, export_qs=export_qs,
        gerado=datetime.now().strftime("%H:%M"))


LIMITE_TELA = 500   # a tela mostra até isto; Excel e PDF levam tudo


@bp.route("/antigo")
@login_required
@perfil_required("Relatorios")
def index_antigo():
    """Tela anterior (select + tabela), mantida enquanto a nova se firma."""
    opcoes_filtros = _opcoes_filtros_relatorios()
    return render_template("relatorios.html", reports=REPORTS, opcoes_filtros=opcoes_filtros)


@bp.route("/executar", methods=["POST"])
@login_required
@perfil_required("Relatorios")
def executar():
    data = request.get_json() or {}
    slug = (data.get("slug") or "").strip()
    filters = data.get("filters") or {}
    if not slug:
        return jsonify({"ok": False, "msg": "Relatório não informado."}), 400
    headers, rows, err = _run_report(slug, filters)
    if err:
        return jsonify({"ok": False, "msg": err}), 400
    # Serializar datas e demais valores para JSON
    data_rows = _rows_to_list_of_lists(headers, rows)
    return jsonify({"ok": True, "headers": headers, "rows": data_rows})


def _export_args():
    slug = (request.args.get("slug") or "").strip()
    filters = {
        "data_inicio": (request.args.get("data_inicio") or "").strip(),
        "data_fim": (request.args.get("data_fim") or "").strip(),
        "medico": (request.args.get("medico") or "").strip(),
        "marca": (request.args.get("marca") or "").strip(),
        "convenio": (request.args.get("convenio") or "").strip(),
        "orientador": (request.args.get("orientador") or "").strip(),
        "tipo": (request.args.get("tipo") or "").strip(),
        "etapa": (request.args.get("etapa") or "").strip(),
    }
    return slug, filters


@bp.route("/exportar/excel")
@login_required
@perfil_required("Relatorios")
def exportar_excel():
    slug, filters = _export_args()
    if not slug:
        return jsonify({"ok": False, "msg": "Relatório não informado."}), 400
    headers, rows, err = _run_report(slug, filters)
    if err:
        return jsonify({"ok": False, "msg": err}), 400
    df = pd.DataFrame(rows, columns=headers)
    buf = BytesIO()
    df.to_excel(buf, index=False, engine="openpyxl")
    buf.seek(0)
    fn = f"relatorio_{slug}_{date.today().isoformat()}.xlsx"
    return send_file(buf, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", as_attachment=True, download_name=fn)


def _report_name_by_slug(slug):
    for r in REPORTS:
        if r.get("slug") == slug:
            return r.get("name") or slug
    return slug


def _fmt_data_br(s):
    """Converte YYYY-MM-DD em DD/MM/YYYY."""
    if not s or not isinstance(s, str):
        return s or ""
    s = s.strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        try:
            d = datetime.strptime(s[:10], "%Y-%m-%d")
            return d.strftime("%d/%m/%Y")
        except ValueError:
            pass
    return s


# Largura (mm) e max chars por coluna para o PDF (relatório liberadas).
# Usa o nome do header para identificar; default (24, 12) se não achar.
_PDF_COL_SPEC = {
    "Etapa": (26, 16),
    "Tipo": (16, 10),
    "Telefone": (24, 15),
    "Orientador": (24, 14),
    "Na etapa desde": (18, 10),
    "Na etapa há": (16, 9),
    "Data Solicitação": (22, 10),
    "Data Liberação": (22, 10),
    "Data do Status Atual": (22, 12),
    "Liberada dia": (22, 12),
    "Data Cirurgia": (22, 10),
    "Lente": (80, 45),
    "Usuário do vínculo": (32, 18),
    "Empresa": (24, 14),
    "Tempo no Status": (24, 14),
    "Status Atual": (22, 12),
    "Prontuário": (18, 10),
    "Nº Solicitação": (16, 8),
    "Prontuario": (18, 10),
    "Paciente": (38, 22),
    "Codigo Procedimento": (20, 10),
    "Procedimento": (52, 28),
    "Médico": (32, 18),
    "Convênio": (28, 16),
    "Marca": (16, 10),
    "Tempo Medio": (120, 50),
    "Tempo Médio": (120, 50),
    "Data Agendamento": (22, 10),
    "Status": (18, 10),
    "Orientador Responsável": (32, 18),
}


def _trunc(s, max_len):
    if not s:
        return ""
    s = str(s).strip()
    if len(s) <= max_len:
        return s
    return s[: max(0, max_len - 3)] + "..."


@bp.route("/exportar/pdf")
@login_required
@perfil_required("Relatorios")
def exportar_pdf():
    slug, filters = _export_args()
    if not slug:
        return jsonify({"ok": False, "msg": "Relatório não informado."}), 400
    headers, rows, err = _run_report(slug, filters)
    if err:
        return jsonify({"ok": False, "msg": err}), 400
    data_rows = _rows_to_list_of_lists(headers, rows)
    report_name = _report_name_by_slug(slug)
    data_inicio = (filters.get("data_inicio") or "").strip()
    data_fim = (filters.get("data_fim") or "").strip()
    periodo_txt = ""
    if data_inicio and data_fim:
        periodo_txt = f"Período: {_fmt_data_br(data_inicio)} a {_fmt_data_br(data_fim)}"
    emitido_txt = f"Emitido em {datetime.now().strftime('%d/%m/%Y %H:%M')}"
    recorte = [f"{rot}: {filters[k]}" for k, rot in (("tipo", "Tipo"), ("etapa", "Etapa"), ("medico", "Médico"),
                                                    ("convenio", "Convênio"), ("orientador", "Orientador"))
               if filters.get(k)]
    if slug == "itens-por-etapa":
        recorte = recorte or ["Todas as etapas em aberto"]
        recorte.append(f"{len(data_rows)} item(ns)")
        periodo_txt = " - ".join(recorte)

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(True, margin=12)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, report_name, ln=1, align="L")
    pdf.set_font("Helvetica", "", 9)
    if periodo_txt:
        pdf.cell(0, 6, periodo_txt, ln=1, align="L")
    pdf.cell(0, 6, emitido_txt, ln=1, align="L")
    pdf.ln(3)

    col_specs = [_PDF_COL_SPEC.get(h, (24, 12)) for h in headers]
    col_widths = [c[0] for c in col_specs]
    col_maxchars = [c[1] for c in col_specs]
    total_w = sum(col_widths)
    page_w = 287
    if total_w > 0:
        r = min(1.0, page_w / total_w)
        col_widths = [max(12, round(w * r)) for w in col_widths]
        total_w = sum(col_widths)
        while total_w > page_w and col_widths:
            last = len(col_widths) - 1
            excess = total_w - page_w
            col_widths[last] = max(12, col_widths[last] - excess)
            total_w = sum(col_widths)

    pdf.set_font("Helvetica", "B", 8)
    for i, h in enumerate(headers):
        w = col_widths[i] if i < len(col_widths) else 24
        m = col_maxchars[i] if i < len(col_maxchars) else 12
        pdf.cell(w, 6, _trunc(str(h), m), border=1, align="C")
    pdf.ln()
    pdf.set_font("Helvetica", "", 7)
    for row in data_rows:
        for i, v in enumerate(row):
            w = col_widths[i] if i < len(col_widths) else 24
            m = col_maxchars[i] if i < len(col_maxchars) else 12
            pdf.cell(w, 5, _trunc(v, m), border=1, align="L")
        pdf.ln()
    buf = BytesIO(pdf.output(dest="S").encode("latin-1"))
    buf.seek(0)
    fn = f"relatorio_{slug}_{date.today().isoformat()}.pdf"
    return send_file(buf, mimetype="application/pdf", as_attachment=True, download_name=fn)


# -----------------------------------------------------------------------------
# Mapa de procedimentos (MV): o mapa do dia para imprimir, com filtros por sala,
# cirurgião, convênio etc. Os dados e as regras ficam em
# app/utils/mv_mapa_procedimentos.py; aqui só os filtros e as três saídas
# (tela, Excel e PDF), todas pela mesma URL.
# -----------------------------------------------------------------------------
MAPA_PERIODOS = {"hoje": "Hoje", "amanha": "Amanhã", "semana": "Esta semana", "custom": "Escolher datas"}


def _mapa_datas(periodo, de_txt, ate_txt):
    hoje = date.today()
    if periodo == "amanha":
        return hoje + timedelta(days=1), hoje + timedelta(days=1)
    if periodo == "semana":
        seg = hoje - timedelta(days=hoje.weekday())
        return seg, seg + timedelta(days=6)
    if periodo == "custom":
        def _d(v, padrao):
            try:
                return datetime.strptime((v or "").strip(), "%Y-%m-%d").date()
            except ValueError:
                return padrao
        de = _d(de_txt, hoje)
        ate = max(_d(ate_txt, de), de)
        return de, min(ate, de + timedelta(days=_mapa().MAX_DIAS - 1))
    return hoje, hoje


def _mapa():
    from app.utils import mv_mapa_procedimentos
    return mv_mapa_procedimentos


def _mapa_filtros():
    a = request.args
    num = lambda k: (a.get(k) or "").strip() if (a.get(k) or "").strip().isdigit() else ""
    # Sala, cirurgião, especialidade, convênio e anestesista aceitam vários (?sala=1&sala=4).
    nums = lambda k: list(dict.fromkeys(v.strip() for v in a.getlist(k) if v.strip().isdigit()))
    periodo = a.get("periodo") if a.get("periodo") in MAPA_PERIODOS else "hoje"
    de, ate = _mapa_datas(periodo, a.get("de"), a.get("ate"))
    sits = [s for s in a.getlist("sit") if s in ("G", "P", "S", "R", "C")]
    return {
        "periodo": periodo, "de": de, "ate": ate,
        "centro": num("centro"), "sala": nums("sala"), "cirurgiao": nums("cirurgiao"),
        "esp": nums("esp"), "convenio": nums("convenio"),
        "anest": list(dict.fromkeys(v.strip() for v in a.getlist("anest") if v.strip())),
        "regime": a.get("regime") if a.get("regime") in ("amb", "hd") else "",
        "sit": sits or ["G", "P", "R"],
        "agrupar": a.get("agrupar") if a.get("agrupar") in _mapa().AGRUPAMENTOS else "sala",
        "q": (a.get("q") or "").strip(),
        "tel": a.get("tel", "1") != "0",
        "pagina": a.get("pagina") if a.get("pagina") in _mapa().PAGINAS else "",
    }


@bp.route("/mapa-procedimentos")
@login_required
@perfil_required("MapaCirurgico", "Relatorios")
def mapa_procedimentos():
    """Mapa de procedimentos do MV: tela com filtros, ?formato=xlsx ou pdf.

    A equipe entra pelo módulo MapaCirurgico. Médico e secretária (modo médico) entram pelo módulo Relatorios e
    veem só os pacientes dos cirurgiões do próprio vínculo (so_medico) — na tela, no Excel e no PDF."""
    from flask import abort
    from app.routes.central import _ocultas, _tem_modulo
    from app.utils import mv_cirurgia_mapa as cm
    from app.utils import modo_medico
    mp = _mapa()
    f = _mapa_filtros()
    ctx = modo_medico.contexto_medico()
    if ctx is None and not _tem_modulo("MapaCirurgico"):
        abort(403)  # Relatorios sozinho (sem ser médico) não abre o mapa inteiro
    so_medico = None if ctx is None else [{"cod": v.get("MedicoCod"), "nome": v.get("MedicoNome")}
                                          for v in modo_medico.medicos_do_ctx(ctx)]
    if so_medico is not None:
        f["cirurgiao"] = []
    ocultas = _ocultas()
    # Pedido igual repetido em rajada (atualizar, abrir PDF e Excel) usa a mesma
    # leitura do MV por 20 s, e pedidos simultâneos iguais esperam um só.
    from app.utils import cache_curto, mv_modo
    chave = ("mapa-procedimentos", mv_modo.ativo(), f["de"], f["ate"], f["centro"],
             tuple(f["sala"]), tuple(f["cirurgiao"]), tuple(f["convenio"]), tuple(f["esp"]),
             tuple(f["anest"]), f["regime"], tuple(f["sit"]), f["agrupar"], f["q"],
             tuple(sorted(ocultas)), f["pagina"],
             tuple(sorted(str(m["cod"]) for m in so_medico)) if so_medico is not None else None)
    dados = cache_curto.memo(chave, 20, lambda: mp.gerar(
        f["de"], f["ate"], centro=f["centro"] or None, sala=f["sala"],
        prestador=f["cirurgiao"], convenio=f["convenio"],
        especialidade=f["esp"], anestesista=f["anest"],
        regime=f["regime"] or None, situacoes=tuple(f["sit"]), agrupar=f["agrupar"],
        busca=f["q"], ocultas=ocultas, so_medico=so_medico, pagina=f["pagina"] or None))
    salas = [s for s in cm.salas(f["centro"] or None) if int(s["COD"]) not in ocultas]
    def _nomes(opcoes, escolhidos):
        return ", ".join(n for c, n in opcoes if str(c) in escolhidos)
    # As listas de médicos e especialidades encolhem com a sala/especialidade
    # só quando há UMA escolhida (é o que o SQL do mapa sabe recortar).
    um = lambda xs: xs[0] if len(xs) == 1 else None
    cirurgioes = [] if so_medico is not None else cm.cirurgioes(
        f["de"], f["ate"], f["centro"] or None, um(f["sala"]), um(f["esp"]))
    especialidades = cm.especialidades(f["de"], f["ate"], f["centro"] or None, um(f["sala"]))
    nomes = {
        "centro": next((c["NOME"] for c in cm.centros() if str(c["COD"]) == f["centro"]), ""),
        "sala": _nomes([(s["COD"], s["NOME"]) for s in salas], f["sala"]),
        "convenio": _nomes(dados["convenios"], f["convenio"]),
        "cirurgiao": _nomes([(c["COD"], c["NOME"]) for c in cirurgioes], f["cirurgiao"]),
        "esp": _nomes([(e["COD"], e["NOME"]) for e in especialidades], f["esp"]),
        "anest": ", ".join("Sem anestesista" if x == "-" else x for x in f["anest"]),
    }
    periodo_txt = (f"{f['de']:%d/%m/%Y}" if f["de"] == f["ate"]
                   else f"{f['de']:%d/%m/%Y} a {f['ate']:%d/%m/%Y}")
    recorte = [x for x in (
        nomes["centro"], nomes["sala"] and f"Sala: {nomes['sala']}",
        nomes["cirurgiao"] and f"Cirurgião: {nomes['cirurgiao']}",
        nomes["esp"] and f"Especialidade: {nomes['esp']}",
        nomes["convenio"] and f"Convênio: {nomes['convenio']}",
        nomes["anest"] and f"Anestesista: {nomes['anest']}",
        f["regime"] and mp.REGIMES[f["regime"]], f["q"] and f"Busca: {f['q']}") if x]

    formato = request.args.get("formato")
    if formato == "xlsx":
        return _mapa_excel(dados, f, periodo_txt, recorte)
    if formato == "pdf":
        return _mapa_pdf(dados, f, periodo_txt, recorte)

    qs = request.query_string.decode()
    return render_template(
        "relatorio_mapa_procedimentos.html", pode_relatorios=_tem_modulo("Relatorios"), d=dados, f=f, periodo_txt=periodo_txt, recorte=recorte,
        periodos=MAPA_PERIODOS, agrupamentos=mp.AGRUPAMENTOS, regimes=mp.REGIMES, paginas=mp.PAGINAS,
        imprimir=request.args.get("imprimir") == "1",
        qs_sem_pagina=urlencode([(k, v) for k, v in request.args.items(multi=True)
                                 if k not in ("pagina", "imprimir", "formato")]),
        situacoes=cm.SITUACOES, recursos=mp.RECURSOS, modo_medico=so_medico is not None,
        op={"centros": [(c["COD"], c["NOME"]) for c in cm.centros()],
            "salas": [(s["COD"], s["NOME"]) for s in salas],
            "cirurgioes": [(c["COD"], c["NOME"]) for c in cirurgioes],
            "especialidades": [(e["COD"], e["NOME"]) for e in especialidades],
            "anestesistas": [("-", "Sem anestesista")] + [(n, n) for n in dados["anestesistas"]]},
        qs_xlsx=urlencode([*request.args.items(multi=True), ("formato", "xlsx")]) if qs else "formato=xlsx",
        qs_pdf=urlencode([*request.args.items(multi=True), ("formato", "pdf")]) if qs else "formato=pdf",
        gerado=datetime.now().strftime("%d/%m/%Y %H:%M"), usuario=((session.get("user") or {}).get("Nome") or ""),
        DIAS_SEMANA=("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"))


def _mapa_colunas(f):
    cols = ["Data", "Hora", "Fim", "Sala", "Aviso", "Paciente", "Prontuário", "Idade", "Nascimento"]
    if f["tel"]:
        cols.append("Telefone")
    return cols + ["Procedimentos", "Cirurgião", "Especialidade", "Anestesista", "Anestesia", "Convênio", "Regime",
                   "Acomodação", "Tempo", "Recursos", "Equipamentos", "Situação", "Etapa SGI",
                   "Observações"]


def _mapa_linha(r, f, mp):
    v = [r["DIA"].strftime("%d/%m/%Y"), "" if r["SEM_HORA"] else r["HORA"], "" if r["SEM_HORA"] else r["FIM"],
         r.get("SALA_NOME") or "", int(r["COD"]), r["PACIENTE"] or "", r.get("CD_PACIENTE") or "",
         r["IDADE"] if r.get("IDADE") is not None else "", r.get("NASCIMENTO_TXT") or ""]
    if f["tel"]:
        v.append(r["TELEFONE"])
    return v + [mp.procedimentos_txt(r), r.get("CIRURGIAO") or "", r["ESPECIALIDADE"], r["ANESTESISTA_TXT"], r["ANESTESIA"],
                r.get("CONVENIO") or "", r["REGIME"], r["ACOMODACAO"], r["DURACAO"], mp.recursos_txt(r),
                ", ".join(r["EQUIPAMENTOS"]), r["SITUACAO_NOME"] + (" · sobreposta" if r["SOBREPOE"] else ""),
                r["FASE"], r["OBS_TXT"]]


def _mapa_excel(dados, f, periodo_txt, recorte):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    mp = _mapa()
    wb = Workbook()
    ws = wb.active
    ws.title = "Mapa de procedimentos"
    cols = _mapa_colunas(f)
    ws.append([f"Mapa de procedimentos · {periodo_txt}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([" · ".join(recorte) if recorte else "Sem filtros"])
    ws.append([])
    ws.append(cols)
    cab = ws.max_row
    for c in ws[cab]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E79")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for bloco in dados["dias"]:
        for g in bloco["grupos"]:
            for r in g["linhas"]:
                ws.append(_mapa_linha(r, f, mp))
                for c in ws[ws.max_row]:
                    c.alignment = Alignment(vertical="top", wrap_text=True)
    larguras = {"Paciente": 32, "Procedimentos": 55, "Cirurgião": 28, "Anestesista": 24, "Anestesia": 22,
                "Convênio": 18, "Observações": 45, "Equipamentos": 30, "Acomodação": 22, "Regime": 20,
                "Sala": 16, "Etapa SGI": 20, "Recursos": 18, "Telefone": 18}
    for i, h in enumerate(cols, 1):
        ws.column_dimensions[get_column_letter(i)].width = larguras.get(h, 12)
    ws.freeze_panes = ws.cell(row=cab + 1, column=1)
    ws.auto_filter.ref = f"A{cab}:{get_column_letter(len(cols))}{ws.max_row}"
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    fn = f"mapa-procedimentos-{f['de']:%Y%m%d}" + ("" if f["de"] == f["ate"] else f"-{f['ate']:%Y%m%d}") + ".xlsx"
    return send_file(buf, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     as_attachment=True, download_name=fn)


def _latin1(txt):
    """O FPDF 1.7 com fonte padrão só escreve latin-1: troca o que não cabe."""
    txt = str(txt or "")
    for a, b in (("–", "-"), ("—", "-"), ("…", "..."), ("·", "|"), ("“", '"'), ("”", '"'), ("’", "'")):
        txt = txt.replace(a, b)
    return txt.encode("latin-1", "replace").decode("latin-1")


_LOGO_PDF = None


def _logo_pdf():
    """O logo é PNG com transparência, que o FPDF 1.7 não lê: achata no branco uma vez."""
    global _LOGO_PDF
    if _LOGO_PDF is None:
        try:
            import os
            import tempfile
            from PIL import Image
            from flask import current_app
            orig = os.path.join(current_app.static_folder, "img", "maxday-logo-horizontal.png")
            im = Image.open(orig).convert("RGBA")
            fundo = Image.new("RGB", im.size, (255, 255, 255))
            fundo.paste(im, mask=im.split()[3])
            destino = os.path.join(tempfile.gettempdir(), "sga-logo-mapa.png")
            fundo.save(destino)
            _LOGO_PDF = destino
        except Exception as e:
            print(f"[RELATORIOS] logo do PDF: {e}")
            _LOGO_PDF = ""
    return _LOGO_PDF


def _mapa_pdf(dados, f, periodo_txt, recorte):
    mp = _mapa()
    gerado = datetime.now().strftime("%d/%m/%Y %H:%M")
    usuario = ((session.get("user") or {}).get("Nome") or "")
    logo = _logo_pdf()

    # (título, largura mm, alinhamento). O telefone, quando pedido, vai na célula do paciente.
    cols = [("Hora", 14, "C"), ("Aviso", 12, "C"), ("Paciente", 46, "L"), ("Procedimento(s)", 60, "L"),
            ("Cirurgião / Anestesista", 38, "L"), ("Convênio", 21, "L"), ("Regime", 19, "L"),
            ("Recursos", 15, "L"), ("Observações", 52, "L")]
    largura_util = 277
    # Página por médico/especialidade: o nome dele vai no cabeçalho de cada folha.
    estado = {"pagina": ""}

    class PDF(FPDF):
        def header(self):
            if logo:
                self.image(logo, 10, 7, 34)
            self.set_font("Helvetica", "B", 13)
            self.set_xy(50, 8)
            self.cell(177, 7, _latin1("MAPA DE PROCEDIMENTOS"), align="C")
            self.set_font("Helvetica", "", 9)
            self.set_xy(227, 8)
            self.cell(60, 7, _latin1(periodo_txt), align="R")
            self.set_xy(50, 15)
            self.set_font("Helvetica", "", 8)
            self.cell(177, 5, _latin1(" | ".join(recorte) if recorte else "Todas as salas e cirurgiões"), align="C")
            self.ln(9)
            if estado["pagina"]:
                self.set_font("Helvetica", "B", 12)
                self.cell(0, 8, _latin1(f"{mp.PAGINAS[f['pagina']]}: {estado['pagina']}"), border="B")
                self.ln(10)

        def footer(self):
            self.set_y(-10)
            self.set_font("Helvetica", "", 7)
            self.set_text_color(110)
            self.cell(0, 5, _latin1(f"Emitido em {gerado}" + (f" por {usuario}" if usuario else "")
                                    + " | Fonte: aviso de cirurgia do MV"), align="L")
            self.set_x(10)
            self.cell(0, 5, _latin1(f"Página {self.page_no()} de {{nb}}"), align="R")
            self.set_text_color(0)

    pdf = PDF(orientation="L", unit="mm", format="A4")
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(False)
    pdf.set_margins(10, 10, 10)

    def linhas_txt(texto, largura, fonte=7):
        """Quebra o texto nas linhas que cabem na largura (multi_cell sem desenhar)."""
        pdf.set_font("Helvetica", "", fonte)
        out = []
        for par in _latin1(texto).split("\n"):
            atual = ""
            for palavra in par.split(" "):
                tent = (atual + " " + palavra).strip()
                if pdf.get_string_width(tent) <= largura - 2:
                    atual = tent
                else:
                    if atual:
                        out.append(atual)
                    while pdf.get_string_width(palavra) > largura - 2 and len(palavra) > 1:
                        corte = len(palavra)
                        while corte > 1 and pdf.get_string_width(palavra[:corte]) > largura - 2:
                            corte -= 1
                        out.append(palavra[:corte])
                        palavra = palavra[corte:]
                    atual = palavra
            out.append(atual)
        return out or [""]

    def cabecalho_tabela():
        pdf.set_font("Helvetica", "B", 7.5)
        pdf.set_fill_color(31, 78, 121)
        pdf.set_text_color(255)
        for t, w, _a in cols:
            pdf.cell(w, 6, _latin1(t), border=1, align="C", fill=True)
        pdf.ln()
        pdf.set_text_color(0)

    def cabe(altura):
        if pdf.get_y() + altura > 200:
            pdf.add_page()
            return False
        return True

    def desenhar(dias):
        for bloco in dias:
            for g in bloco["grupos"]:
                cabe(24)
                pdf.set_font("Helvetica", "B", 9)
                pdf.set_fill_color(225, 234, 244)
                titulo = f"{bloco['dia']:%d/%m/%Y}" + (f"  |  {g['titulo']}" if g["titulo"] else "")
                resumo_g = f"{g['qt']} cirurgia{'s' if g['qt'] != 1 else ''} | {g['duracao']} de sala"
                if g["ini"]:
                    resumo_g += f" | {g['ini']} - {g['fim']}"
                pdf.cell(largura_util - 90, 7, _latin1(titulo), border=1, fill=True)
                pdf.set_font("Helvetica", "", 8)
                pdf.cell(90, 7, _latin1(resumo_g), border=1, fill=True, align="R")
                pdf.ln()
                cabecalho_tabela()
                for r in g["linhas"]:
                    pac = (f"{r['PACIENTE'] or ''}\nPront. {r.get('CD_PACIENTE') or '-'}"
                           + (f" | {r['IDADE']} anos" if r.get("IDADE") is not None else "")
                           + (f" | {r['NASCIMENTO_TXT']}" if r.get("NASCIMENTO_TXT") else "")
                           + (f"\nTel: {r['TELEFONE']}" if f["tel"] and r["TELEFONE"] else ""))
                    equipe = (r.get("CIRURGIAO") or "-") + "\nAnest.: " + (r["ANESTESISTA_TXT"] or "Não informado") + (
                        f"\n{r['ANESTESIA']}" if r["ANESTESIA"] else "")
                    regime = r["REGIME"] + (f"\n{r['ACOMODACAO']}" if r["ACOMODACAO"] else "")
                    hora = ("Sem hora" if r["SEM_HORA"] else f"{r['HORA']}\n{r['DURACAO']}")
                    sit = "" if r["SITUACAO"] == "G" else r["SITUACAO_NOME"].upper()
                    # Observação do MV primeiro, linha a linha, como no mapa antigo.
                    obs = "\n".join(x for x in (r["OBS_TXT"], " | ".join(y for y in (
                        sit, "SOBREPOSTA" if r["SOBREPOE"] else "", r["FASE"] and f"SGI: {r['FASE']}") if y)) if x)
                    valores = [hora, str(int(r["COD"])), pac, mp.procedimentos_txt(r), equipe,
                               r.get("CONVENIO") or "", regime, mp.recursos_txt(r) or "-", obs]
                    quebras = [linhas_txt(v, w) for v, (_t, w, _a) in zip(valores, cols)]
                    alt = max(len(q) for q in quebras) * 3.4 + 1.6
                    if not cabe(alt):
                        cabecalho_tabela()
                    x0, y0 = pdf.get_x(), pdf.get_y()
                    if r["SITUACAO"] in ("C", "S"):
                        pdf.set_text_color(150)
                    for i, ((_t, w, a), q) in enumerate(zip(cols, quebras)):
                        pdf.rect(x0, y0, w, alt)
                        pdf.set_font("Helvetica", "B" if i == 0 else "", 7)
                        for j, ln in enumerate(q):
                            pdf.set_xy(x0 + 1, y0 + 0.8 + j * 3.4)
                            pdf.cell(w - 2, 3.4, ln, align=a)
                        x0 += w
                    pdf.set_text_color(0)
                    pdf.set_xy(10, y0 + alt)
                pdf.ln(4)

    def total(res):
        cabe(14)
        pdf.set_font("Helvetica", "B", 8)
        pdf.cell(0, 6, _latin1(
            f"Total: {res['total']} cirurgia(s) | {res['salas']} sala(s) | {res['cirurgioes']} cirurgião(ões) | "
            f"{res['horas']} de sala | Ambulatorial {res['amb']} | Hospital-dia/internação {res['hd']}"
            + (f" | Canceladas/suspensas listadas: {res['fora']}" if res["fora"] else "")))

    if not dados["linhas"]:
        pdf.add_page()
        pdf.set_font("Helvetica", "", 11)
        pdf.cell(0, 20, _latin1("Nenhuma cirurgia neste recorte."), align="C")
    elif dados["paginas"]:
        # Cada médico (ou especialidade) começa em folha nova, com o nome no topo.
        for pg in dados["paginas"]:
            estado["pagina"] = pg["titulo"]
            pdf.add_page()
            desenhar(pg["dias"])
            total(pg["resumo"])
    else:
        pdf.add_page()
        desenhar(dados["dias"])
        total(dados["resumo"])
    buf = BytesIO(pdf.output(dest="S").encode("latin-1"))
    buf.seek(0)
    fn = (f"mapa-procedimentos-{f['de']:%Y%m%d}" + ("" if f["de"] == f["ate"] else f"-{f['ate']:%Y%m%d}")
          + (f"-por-{f['pagina']}" if f["pagina"] else "") + ".pdf")
    return send_file(buf, mimetype="application/pdf", as_attachment=False, download_name=fn)


# -----------------------------------------------------------------------------
# Painéis da Genesys (central de atendimento e robô de voz): páginas HTML prontas,
# com os dados embutidos, geradas fora do SGA (/home/administrador/genesys) e
# copiadas para instance/paineis_genesys. Aqui só se serve o arquivo, atrás do
# login: os números são internos e o SGA está na internet.
# -----------------------------------------------------------------------------
PAINEIS_GENESYS = {"operacao": "operacao.html", "cognitiva": "cognitiva.html"}


@bp.route("/genesys/<nome>")
@login_required
@perfil_required("Relatorios")
def painel_genesys(nome):
    import os
    from flask import abort, current_app
    arq = PAINEIS_GENESYS.get(nome)
    caminho = os.path.join(current_app.instance_path, "paineis_genesys", arq or "")
    if not arq or not os.path.isfile(caminho):
        abort(404)
    resp = send_file(caminho, mimetype="text/html")
    resp.headers["Cache-Control"] = "no-store"
    return resp
