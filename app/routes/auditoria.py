"""
Blueprint de auditoria
"""
import csv
import io
import re
from itertools import groupby

from flask import Blueprint, jsonify, session, render_template, request, Response, abort
from app.utils.database import get_mysql_connection
from app.utils.decorators import login_required
from app.utils import modo_medico
from datetime import datetime
import json

bp = Blueprint("auditoria", __name__)


# ======================================================
# 🔹 Função genérica para registrar auditoria
# ======================================================
def registrar_auditoria(
    usuario_id,
    modulo,
    acao,
    descricao,
    solicitacao_id=None,
    autorizacao_id=None,
    cirurgia_id=None,
    campos=None,
    origem="SGC"
):
    """
    Insere um registro na tabela de auditoria.
    Pode ser chamada em qualquer módulo (Solicitação, Agenda, Autorização...).
    """
    try:
        conn = get_mysql_connection()
        cur = conn.cursor()

        campos_json = json.dumps(campos, ensure_ascii=False) if campos else None

        cur.execute("""
            INSERT INTO auditoria (
                UsuarioID, Modulo, Acao, Descricao,
                SolicitacaoID, AutorizacaoID, CirurgiaID,
                CamposAlterados, Origem, DataHora
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,NOW())
        """, (
            usuario_id,
            modulo,
            acao,
            descricao,
            solicitacao_id,
            autorizacao_id,
            cirurgia_id,
            campos_json,
            origem
        ))

        conn.commit()
        print(f"🧾 Auditoria registrada: {modulo} — {acao}")
    except Exception as e:
        print(f"[ERRO] Erro ao registrar auditoria: {e}")
    finally:
        try:
            cur.close()
            conn.close()
        except Exception:
            pass


# ======================================================
# 🔹 Função auxiliar — decodificar JSON de forma segura
# ======================================================
def _safe_decode_json(raw_value):
    """Converte texto JSON armazenado no banco em dict seguro."""
    if not raw_value or str(raw_value).strip() in ("\\N", "null", "None", "NULL", "{}"):
        return {}
    try:
        decoded = json.loads(raw_value)
        if isinstance(decoded, dict):
            return decoded
        if isinstance(decoded, str):
            return json.loads(decoded)
        return {}
    except Exception:
        print(f"[AVISO] JSON inválido detectado em CamposAlterados: {raw_value}")
        return {}


# ======================================================
# 🔹 Rota — Auditoria por Solicitação
# ======================================================
@bp.route("/auditoria/<string:solicitacao_id>")
@login_required     # dados de paciente: sem isto a rota respondia sem login
def listar_auditoria(solicitacao_id):
    """Retorna registros de auditoria de uma solicitação."""
    from app.routes.auth import pode_ver_auditoria
    if not pode_ver_auditoria():
        return jsonify({"erro": "Seu perfil não tem acesso à auditoria."}), 403
    # Modo médico: auditoria só das solicitações do próprio médico.
    if modo_medico.referencia_alheia(solicitacao_id):
        return jsonify({"erro": "Solicitação não encontrada"}), 404
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)

        cur.execute("""
            SELECT 
                a.AuditoriaID,
                a.Modulo,
                a.Acao,
                a.Descricao,
                a.CamposAlterados,
                a.DataHora,
                u.Nome AS UsuarioNome,
                a.Origem
            FROM auditoria a
            LEFT JOIN usuarios u ON u.UsuarioID = a.UsuarioID
            WHERE a.SolicitacaoID = %s
              AND a.UsuarioID IS NOT NULL
            ORDER BY a.DataHora DESC
        """, (solicitacao_id,))
        registros = cur.fetchall()

        for r in registros:
            if isinstance(r.get("DataHora"), datetime):
                r["DataHora"] = r["DataHora"].strftime("%Y-%m-%d %H:%M:%S")
            r["CamposAlterados"] = _safe_decode_json(r.get("CamposAlterados"))

        return jsonify(registros or [])
    except Exception as e:
        print(f"[ERRO] Erro ao listar auditoria: {e}")
        return jsonify({"erro": str(e)}), 500
    finally:
        try:
            cur.close()
            conn.close()
        except Exception:
            pass


# ======================================================
# 🔹 Rota — Todas as Auditorias (Admin/Gestor)
# ======================================================
@bp.route("/auditoria")
def listar_todas_auditorias():
    """Lista todas as auditorias do sistema (somente administradores e gestores)."""
    perfil_id = session.get("perfil_id")
    if perfil_id not in (1, 2):
        return jsonify({"erro": "Acesso negado"}), 403

    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)

        cur.execute("""
            SELECT 
                a.AuditoriaID,
                a.Modulo,
                a.Acao,
                a.Descricao,
                a.CamposAlterados,
                a.DataHora,
                a.SolicitacaoID,
                u.Nome AS UsuarioNome,
                a.Origem
            FROM auditoria a
            LEFT JOIN usuarios u ON u.UsuarioID = a.UsuarioID
            ORDER BY a.DataHora DESC
            LIMIT 200
        """)

        dados = cur.fetchall()

        for r in dados:
            if isinstance(r.get("DataHora"), datetime):
                r["DataHora"] = r["DataHora"].strftime("%Y-%m-%d %H:%M:%S")
            r["CamposAlterados"] = _safe_decode_json(r.get("CamposAlterados"))

        return jsonify(dados or [])
    except Exception as e:
        print(f"[ERRO] Erro ao listar todas auditorias: {e}")
        return jsonify({"erro": str(e)}), 500
    finally:
        try:
            cur.close()
            conn.close()
        except Exception:
            pass


# ======================================================
# 🔹 Função Wrapper — usar automaticamente o usuário logado
# ======================================================
def auditar_acao(
    modulo,
    acao,
    descricao,
    solicitacao_id=None,
    autorizacao_id=None,
    cirurgia_id=None,
    campos=None,
    origem="SGC"
):
    """Wrapper automático que identifica o usuário logado."""
    usuario_id = (
        session.get("usuario_id")
        or session.get("UsuarioID")
        or (session.get("user") or {}).get("UsuarioID")
    )

    usuario_nome = (
        session.get("UsuarioNome")
        or (session.get("user") or {}).get("Nome")
        or "Usuário Desconhecido"
    )

    if not usuario_id:
        print(f"[AVISO] Auditoria automática (sem usuário) → {modulo} / {acao}")
    else:
        print(f"👤 Registrando auditoria de {usuario_nome} (ID={usuario_id}) → {modulo}/{acao}")

    registrar_auditoria(
        usuario_id,
        modulo,
        acao,
        descricao,
        solicitacao_id,
        autorizacao_id,
        cirurgia_id,
        campos,
        origem
    )
    # Orientador automático: quem representa um orientador e mexe numa guia sem
    # orientador vira o responsável por ela (app/utils/orientador.py).
    if usuario_id and solicitacao_id:
        from app.utils import orientador
        orientador.ao_agir(usuario_id, solicitacao_id)


# ======================================================
# 🔹 Histórico de auditoria — linha do tempo (handoff_autorizacao_alditoa)
# ======================================================
# O handoff descreve um log com colunas próprias (tipo, valor_anterior,
# valor_novo). A tabela `auditoria` daqui é mais crua: Modulo, Acao, Descricao e
# um JSON em CamposAlterados. A tradução vive neste bloco — a tela nunca vê
# "INSERT"/"UPDATE", que é a regra que o handoff pede.

TIPOS_AUDITORIA = [
    ("todos", "Tudo"),
    ("status", "Status"),
    ("comentario", "Comentários"),
    ("anexo", "Anexos"),
    ("edicao", "Edições"),
]

_TIPO_LABEL = {
    "status": "Status", "comentario": "Comentário", "anexo": "Anexo",
    "edicao": "Edição", "criacao": "Criação",
}


def _tipo_do_registro(modulo, acao):
    """Classifica o evento nos cinco tipos da linha do tempo."""
    modulo = (modulo or "").lower()
    acao = (acao or "").upper()

    if "statushistorico" in modulo or "status" in modulo:
        return "status"
    if "comentario" in modulo:
        return "comentario"
    if "anexo" in modulo:
        # Renomear um anexo é edição de cadastro, não envio de arquivo.
        return "edicao" if acao in ("ALTERAR_NOME", "ALTERAR_TIPO") else "anexo"
    if "solicitac" in modulo and acao == "INSERT":
        return "criacao"
    return "edicao"


def _titulo_do_registro(tipo, acao):
    acao = (acao or "").upper()
    if tipo == "status":
        return "Status alterado"
    if tipo == "comentario":
        return "Comentário excluído" if acao == "DELETE" else "Comentário adicionado"
    if tipo == "anexo":
        return "Anexo removido" if acao == "REMOVER" else "Anexo enviado"
    if tipo == "criacao":
        return "Guia criada"
    # Renomear anexo é classificado como edição, mas "Cadastro editado" esconde
    # do que se trata — e o texto embaixo fala de um arquivo.
    if acao == "ALTERAR_NOME":
        return "Anexo renomeado"
    if acao == "ALTERAR_TIPO":
        return "Tipo do anexo indicado"
    return "Cadastro editado"


def _iniciais(nome):
    partes = [p for p in (nome or "").split() if p]
    if not partes:
        return "?"
    return (partes[0][0] + (partes[-1][0] if len(partes) > 1 else "")).upper()


def _dia_label(dt, hoje):
    delta = (hoje.date() - dt.date()).days
    prefixo = "Hoje · " if delta == 0 else ("Ontem · " if delta == 1 else "")
    return prefixo + dt.strftime("%d/%m/%Y")


# Quem e quando já aparecem na própria linha do evento: repetir no texto é ruído.
_RODAPE = re.compile(r"\s*\((?:por|registrado por)\b[^)]*\)\s*\.?\s*$", re.I)

# "Foram adicionados 2 anexo(s): a.pdf, b.png"  ·  "Anexo adicionado: a.pdf"
_PREFIXO_ANEXO = re.compile(r"^(?:Foram adicionados\s+\d+\s+anexo\(s\)|Anexo\s+\w+)\s*:\s*", re.I)

# "Anexo "guia.pdf" movido para lixeira"
_ANEXO_REMOVIDO = re.compile(r'^Anexo\s+"([^"]+)"', re.I)

# "Comentário adicionado: xyz"  ·  "Comentário manual adicionado: xyz em 2026-09-10 13:35:37"
_PREFIXO_COMENTARIO = re.compile(r"^Coment[áa]rio\b[^:]{0,40}:\s*", re.I)
_DATA_NO_FIM = re.compile(r"\s+em \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\s*$")


def _texto_do_registro(tipo, descricao):
    """Tira o prefixo automático da Descricao e devolve só o que interessa.

    As descrições são geradas em texto corrido ("Anexo \"guia.pdf\" movido para
    lixeira (por Fulano em 10/09/2026 13:39:31)."). Repetir o prefixo embaixo do
    título e o autor que já está na linha seria dizer três vezes a mesma coisa.

    O corte antigo era `^Anexo [^:]*:` — e `[^:]*` atravessava a frase até o
    primeiro ":" que encontrasse, que é o do HORÁRIO. De "Anexo "guia.pdf"
    movido para lixeira (por R em 10/09/2026 13:39:31)." sobrava "39:31).", e o
    nome do anexo removido desaparecia da auditoria. Agora o rodapé sai
    primeiro, e o prefixo é reconhecido por forma, não por "tudo até dois
    pontos".
    """
    descricao = (descricao or "").strip()
    if not descricao:
        return ""

    descricao = _RODAPE.sub("", descricao).strip()

    if tipo == "comentario":
        descricao = _PREFIXO_COMENTARIO.sub("", descricao)
        return _DATA_NO_FIM.sub("", descricao).strip()

    if tipo == "anexo":
        removido = _ANEXO_REMOVIDO.match(descricao)
        if removido:
            return removido.group(1)          # o nome do arquivo removido
        return _PREFIXO_ANEXO.sub("", descricao).strip()

    if tipo == "status":
        return ""      # o "de → para" já conta a história

    # Renomear anexo cai aqui (tipo "edicao"): a frase inteira é a informação.
    return descricao


def _carregar_eventos(solicitacao_id, cursor):
    """Lê a auditoria da guia e traduz para o formato da linha do tempo."""
    cursor.execute("""
        SELECT a.AuditoriaID, a.Modulo, a.Acao, a.Descricao, a.CamposAlterados,
               a.DataHora, u.Nome AS UsuarioNome
        FROM auditoria a
        LEFT JOIN usuarios u ON u.UsuarioID = a.UsuarioID
        WHERE a.SolicitacaoID = %s
        ORDER BY a.DataHora DESC, a.AuditoriaID DESC
    """, (solicitacao_id,))
    registros = cursor.fetchall()

    # Nomes das etapas, para trocar "Status alterado para ID 4" por "Documentação".
    cursor.execute("SELECT StatusID, StatusNome FROM statusautorizacao")
    nomes_status = {r["StatusID"]: r["StatusNome"] for r in cursor.fetchall()}

    hoje = datetime.now()
    eventos = []
    for r in registros:
        tipo = _tipo_do_registro(r.get("Modulo"), r.get("Acao"))
        campos = _safe_decode_json(r.get("CamposAlterados")) or {}
        if not isinstance(campos, dict):
            campos = {}

        para = ""
        if tipo == "status":
            sid = campos.get("StatusID")
            para = nomes_status.get(sid) or (f"Etapa {sid}" if sid is not None else "")

        dt = r.get("DataHora") or hoje
        eventos.append({
            "tipo": tipo,
            "tipo_label": _TIPO_LABEL.get(tipo, tipo.title()),
            "titulo": _titulo_do_registro(tipo, r.get("Acao")),
            "texto": _texto_do_registro(tipo, r.get("Descricao")),
            "de": "",                       # preenchido no passo seguinte
            "para": para,
            "autor": r.get("UsuarioNome") or "Sistema",
            "autor_iniciais": _iniciais(r.get("UsuarioNome") or "Sistema"),
            "hora": dt.strftime("%H:%M"),
            "dia": _dia_label(dt, hoje),
            "_busca": " ".join(str(x or "") for x in (
                r.get("Descricao"), para, r.get("UsuarioNome"))).lower(),
        })

    # De onde a guia saiu: a tabela não guarda o status anterior, mas a lista
    # está em ordem decrescente — o próximo evento de status é o anterior no
    # tempo. Sem isto a linha do tempo só diria para onde foi.
    anterior = None
    for ev in reversed(eventos):
        if ev["tipo"] != "status":
            continue
        if anterior:
            ev["de"] = anterior
        anterior = ev["para"] or anterior

    return eventos


@bp.route("/auditoria/<string:solicitacao_id>/modal")
@login_required
def auditoria_modal(solicitacao_id):
    """Devolve o HTML do modal já montado, para o JS inserir na página."""
    from app.routes.auth import pode_ver_auditoria
    if not pode_ver_auditoria():
        return jsonify({"erro": "Seu perfil não tem acesso à auditoria."}), 403
    # A aba Auditoria da gaveta do Histórico chama esta rota: no modo médico,
    # só para as solicitações do próprio médico.
    if modo_medico.referencia_alheia(solicitacao_id):
        abort(404)
    conn = cur = None
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True, buffered=True)

        cur.execute("""
            SELECT PacienteNome FROM solicitacoes
            WHERE SolicitacaoID = %s LIMIT 1
        """, (solicitacao_id,))
        linha = cur.fetchone()
        paciente = (linha or {}).get("PacienteNome") or ""

        eventos = _carregar_eventos(solicitacao_id, cur)
        total = len(eventos)

        tipo = request.args.get("tipo") or "todos"
        q = (request.args.get("q") or "").strip()
        if tipo != "todos":
            eventos = [e for e in eventos if e["tipo"] == tipo]
        if q:
            alvo = q.lower()
            eventos = [e for e in eventos if alvo in e["_busca"]]

        grupos = [{"dia": dia, "eventos": list(g)}
                  for dia, g in groupby(eventos, key=lambda e: e["dia"])]

        return render_template(
            "autorizacao/_modal_auditoria.html",
            solicitacao_id=solicitacao_id, paciente=paciente,
            grupos=grupos, tipos=TIPOS_AUDITORIA, tipo=tipo, q=q,
            total=total, filtrado=(len(eventos) if len(eventos) != total else None),
        )
    except Exception as e:
        print(f"[ERRO] Erro ao montar modal de auditoria: {e}")
        import traceback
        traceback.print_exc()
        return "<div class='aud__empty'><div class='aud__empty-titulo'>Erro ao carregar o histórico</div></div>", 500
    finally:
        for obj in (cur, conn):
            try:
                if obj:
                    obj.close()
            except Exception:
                pass


@bp.route("/auditoria/<string:solicitacao_id>/csv")
@login_required
def auditoria_csv(solicitacao_id):
    """Exporta a linha do tempo completa — sem os filtros da tela."""
    from app.routes.auth import pode_ver_auditoria
    if not pode_ver_auditoria():
        return jsonify({"erro": "Seu perfil não tem acesso à auditoria."}), 403
    if modo_medico.referencia_alheia(solicitacao_id):
        abort(404)
    conn = cur = None
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True, buffered=True)
        eventos = _carregar_eventos(solicitacao_id, cur)

        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["Dia", "Hora", "Evento", "Tipo", "Detalhe", "De", "Para", "Autor"])
        for e in eventos:
            w.writerow([e["dia"].replace("Hoje · ", "").replace("Ontem · ", ""),
                        e["hora"], e["titulo"], e["tipo_label"],
                        e["texto"], e["de"], e["para"], e["autor"]])

        # utf-8-sig para o Excel abrir os acentos sem perguntar nada.
        return Response(
            buf.getvalue().encode("utf-8-sig"),
            mimetype="text/csv",
            headers={"Content-Disposition":
                     f'attachment; filename="auditoria-{solicitacao_id}.csv"'},
        )
    finally:
        for obj in (cur, conn):
            try:
                if obj:
                    obj.close()
            except Exception:
                pass
