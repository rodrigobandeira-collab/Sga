# relatorios.py — Menu de relatórios: seleção, filtros, execução e exportação Excel/PDF

from datetime import date, datetime
from io import BytesIO

import pandas as pd
from flask import Blueprint, request, jsonify, render_template, send_file, session
from fpdf import FPDF

from app.utils.database import get_mysql_connection
from app.utils.decorators import login_required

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
        q += " AND s.MedicoNome = %s"
        params.append(medico)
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
        q += " AND s.MedicoNome = %s"
        params.append(medico)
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
        q += " AND s.MedicoNome = %s"
        params.append(medico)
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
    Pacientes que passaram pelo status Liberada (12) e NÃO estão em:
    Cirurgia Agendada (14), Cirurgia Confirmada (20) ou Cirurgia Realizada (15).
    Exibe status atual e tempo nesse status.
    """
    ph = ",".join(["%s"] * len(marcas_permitidas))
    q = f"""
        SELECT
            s.SolicitacaoID AS `Nº Solicitação`,
            s.PacienteID AS `Prontuário`,
            s.PacienteNome AS `Paciente`,
            s.ProcedimentoNome AS `Procedimento`,
            s.MedicoNome AS `Médico`,
            s.ConvenioNome AS `Convênio`,
            s.Marca AS `Marca`,
            sa.StatusNome AS `Status Atual`,
            DATE_FORMAT(
                (SELECT MAX(ash_libera.DataRegistro)
                 FROM autorizacaostatushistorico ash_libera
                 WHERE ash_libera.SolicitacaoID = s.SolicitacaoID AND ash_libera.StatusID = 12),
                '%d/%m/%Y %H:%i'
            ) AS `Liberada dia`,
            CONCAT(
                FLOOR(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()) / 86400), ' dias ',
                LPAD(FLOOR(MOD(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()), 86400) / 3600), 2, '0'), 'h ',
                LPAD(FLOOR(MOD(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()), 3600) / 60), 2, '0'), 'min'
            ) AS `Tempo no Status`
        FROM solicitacoes s
        JOIN (
            SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
            FROM autorizacaostatushistorico
            GROUP BY SolicitacaoID
        ) Ultimo ON Ultimo.SolicitacaoID = s.SolicitacaoID
        JOIN autorizacaostatushistorico h_atual ON h_atual.StatusHistoricoID = Ultimo.MaxStatusHistoricoID
        JOIN statusautorizacao sa ON sa.StatusID = h_atual.StatusID
        WHERE h_atual.StatusID NOT IN (14, 20, 15)
          AND s.Marca IN ({ph})
          AND EXISTS (
            SELECT 1 FROM autorizacaostatushistorico ash2
            WHERE ash2.SolicitacaoID = s.SolicitacaoID AND ash2.StatusID = 12
          )
    """
    params = list(marcas_permitidas)
    if medico:
        q += " AND s.MedicoNome = %s"
        params.append(medico)
    if marca:
        q += " AND s.Marca = %s"
        params.append(marca)
    if convenio:
        q += " AND s.ConvenioNome = %s"
        params.append(convenio)
    q += " ORDER BY h_atual.DataRegistro ASC, s.SolicitacaoID"
    cursor.execute(q, params)
    rows = cursor.fetchall()
    headers = list((rows[0] or {}).keys()) if rows else []
    return headers, rows


def _run_cirurgias_realizadas(cursor, marcas_permitidas, data_inicio: str = "", data_fim: str = "", medico: str = "", marca: str = "", convenio: str = ""):
    """
    Solicitações com status Cirurgia Realizada (15) que possuem requisição vinculada.
    Inclui lente (produtos da requisição) e usuário do vínculo.
    """
    ph = ",".join(["%s"] * len(marcas_permitidas))
    q = f"""
        SELECT
            s.SolicitacaoID AS `Nº Solicitação`,
            s.PacienteID AS `Prontuário`,
            s.PacienteNome AS `Paciente`,
            s.ProcedimentoNome AS `Procedimento`,
            s.Lateralidade AS `Lateralidade`,
            s.MedicoNome AS `Médico`,
            s.ConvenioNome AS `Convênio`,
            s.EmpresaNome AS `Empresa`,
            s.Marca AS `Marca`,
            DATE_FORMAT(s.DataCirurgia, '%d/%m/%Y') AS `Data Cirurgia`,
            COALESCE(
                (SELECT GROUP_CONCAT(CONCAT(srp.CD_Produto, ' - ', srp.DS_Produto) ORDER BY srp.Ordem SEPARATOR ' | ')
                 FROM solicitacao_requisicao_produto srp
                 WHERE srp.SolicitacaoID = s.SolicitacaoID),
                '-'
            ) AS `Lente`,
            COALESCE(NULLIF(TRIM(sr.UsuarioReq), ''), u.Nome, '-') AS `Usuário`
        FROM solicitacoes s
        JOIN (
            SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
            FROM autorizacaostatushistorico
            GROUP BY SolicitacaoID
        ) Ultimo ON Ultimo.SolicitacaoID = s.SolicitacaoID
        JOIN autorizacaostatushistorico h_atual ON h_atual.StatusHistoricoID = Ultimo.MaxStatusHistoricoID
        JOIN solicitacao_requisicao sr ON sr.SolicitacaoID = s.SolicitacaoID
        LEFT JOIN usuarios u ON u.UsuarioID = sr.UsuarioID
        WHERE h_atual.StatusID = 15
          AND s.Marca IN ({ph})
    """
    params = list(marcas_permitidas)
    if data_inicio:
        q += " AND DATE(s.DataCirurgia) >= %s"
        params.append(data_inicio)
    if data_fim:
        q += " AND DATE(s.DataCirurgia) <= %s"
        params.append(data_fim)
    if medico:
        q += " AND s.MedicoNome = %s"
        params.append(medico)
    if marca:
        q += " AND s.Marca = %s"
        params.append(marca)
    if convenio:
        q += " AND s.ConvenioNome = %s"
        params.append(convenio)
    q += " ORDER BY s.DataCirurgia DESC, s.SolicitacaoID DESC"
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
        q += " AND s.MedicoNome = %s"
        params.append(medico)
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


def _run_report(slug: str, filters: dict):
    """Executa o relatório pelo slug e retorna (headers, rows)."""
    marcas_permitidas = session.get("marcas_permitidas") or []
    if not marcas_permitidas:
        return None, None, "Nenhuma marca de acesso permitida. Verifique seu perfil."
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
            medico = (filters.get("medico") or "").strip()
            marca = (filters.get("marca") or "").strip()
            convenio = (filters.get("convenio") or "").strip()
            h, r = _run_solicitacoes_liberadas(cursor, marcas_permitidas, data_inicio, data_fim, medico, marca, convenio)
            return h, r, None
        if slug == "solicitacoes-revalidadas-periodo":
            data_inicio = (filters.get("data_inicio") or "").strip()
            data_fim = (filters.get("data_fim") or "").strip()
            if not data_inicio or not data_fim:
                return None, None, "Informe Data início e Data fim."
            medico = (filters.get("medico") or "").strip()
            marca = (filters.get("marca") or "").strip()
            convenio = (filters.get("convenio") or "").strip()
            h, r = _run_solicitacoes_revalidadas(cursor, marcas_permitidas, data_inicio, data_fim, medico, marca, convenio)
            return h, r, None
        if slug == "solicitacoes-negadas-periodo":
            data_inicio = (filters.get("data_inicio") or "").strip()
            data_fim = (filters.get("data_fim") or "").strip()
            if not data_inicio or not data_fim:
                return None, None, "Informe Data início e Data fim."
            medico = (filters.get("medico") or "").strip()
            marca = (filters.get("marca") or "").strip()
            convenio = (filters.get("convenio") or "").strip()
            h, r = _run_solicitacoes_negadas(cursor, marcas_permitidas, data_inicio, data_fim, medico, marca, convenio)
            return h, r, None
        if slug == "tempo-medio-autorizacao-realizacao-convenio":
            h, r = _run_tempo_medio_autorizacao_realizacao_convenio(cursor, marcas_permitidas)
            return h, r, None
        if slug == "tempo-medio-analise-liberacao-convenio":
            h, r = _run_tempo_medio_analise_liberacao_convenio(cursor, marcas_permitidas)
            return h, r, None
        if slug == "solicitacoes-esquecidas-agendamento":
            medico = (filters.get("medico") or "").strip()
            marca = (filters.get("marca") or "").strip()
            convenio = (filters.get("convenio") or "").strip()
            orientador = (filters.get("orientador") or "").strip()
            h, r = _run_solicitacoes_esquecidas_agendamento(cursor, marcas_permitidas, medico, marca, convenio, orientador)
            return h, r, None
        if slug == "liberados-fora-cirurgia":
            medico = (filters.get("medico") or "").strip()
            marca = (filters.get("marca") or "").strip()
            convenio = (filters.get("convenio") or "").strip()
            h, r = _run_liberados_fora_cirurgia(cursor, marcas_permitidas, medico, marca, convenio)
            return h, r, None
        if slug == "cirurgias-realizadas":
            data_inicio = (filters.get("data_inicio") or "").strip()
            data_fim = (filters.get("data_fim") or "").strip()
            medico = (filters.get("medico") or "").strip()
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
        return {"medicos": [], "marcas": [], "convenios": [], "orientadores": []}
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
        return {"medicos": medicos, "marcas": marcas, "convenios": convenios, "orientadores": orientadores}
    finally:
        cur.close()
        conn.close()


@bp.route("/")
@login_required
def index():
    opcoes_filtros = _opcoes_filtros_relatorios()
    return render_template("relatorios.html", reports=REPORTS, opcoes_filtros=opcoes_filtros)


@bp.route("/executar", methods=["POST"])
@login_required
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
    }
    return slug, filters


@bp.route("/exportar/excel")
@login_required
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
    emitido_txt = f"Emitido em {date.today().strftime('%d/%m/%Y')}"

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
