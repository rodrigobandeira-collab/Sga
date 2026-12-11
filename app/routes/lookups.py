"""
Blueprint de lookups (buscas e autocompletes)
"""
from flask import Blueprint, request, jsonify, session
from app.utils.decorators import login_required
from app.utils.database import get_mysql_connection
from app.utils import mv_lookups

bp = Blueprint('lookups', __name__)


@bp.route("/buscar_convenio")
@login_required
def buscar_convenio():
    """Convênios (tabela local, espelho do MV), por nome ou código.

    Antes lia direto do NAJA (SQL Server), que saiu de operação. Agora usa a
    mesma fonte de convênios do resto do sistema (mv_lookups.buscar_convenio)."""
    termo = request.args.get("q", "").strip()
    return jsonify(mv_lookups.buscar_convenio(termo))


@bp.route("/listar_marcas_usuario", methods=["GET"])
@login_required
def listar_marcas_usuario():
    """Retorna as marcas que o usuário logado tem acesso"""
    usuario_id = session.get("usuario_id")

    if not usuario_id:
        return jsonify({"marcas": [], "erro": "Usuário não autenticado"}), 401

    # 🔹 Se já tiver as marcas na sessão, usa direto
    marcas_cache = session.get("marcas_permitidas")
    if marcas_cache:
        return jsonify({"marcas": marcas_cache})

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)

    try:
        cur.execute("""
            SELECT DISTINCT Marca
            FROM usuario_marcas
            WHERE UsuarioID = %s
            ORDER BY Marca
        """, (usuario_id,))
        marcas = [row["Marca"] for row in cur.fetchall()]

        # 🔹 Atualiza cache de sessão
        session["marcas_permitidas"] = marcas
        return jsonify({"marcas": marcas})

    except Exception as e:
        print("[ERRO] Erro ao buscar marcas:", e)
        return jsonify({"marcas": [], "erro": str(e)}), 500

    finally:
        cur.close()
        conn.close()


# ---------- AUTOCOMPLETES (SQL Server) ----------
@bp.route("/buscar_paciente")
@login_required
def buscar_paciente():
    """Pacientes do MV, por nome OU CPF (11 dígitos aciona a busca por CPF).

    Serve o modal externo e o SUS. Ganhou CPF e nascimento no retorno — o CPF é
    o campo que evita cadastro duplicado.
    """
    q = (request.args.get("q") or "").strip()
    return jsonify(mv_lookups.buscar_paciente(q))


@bp.route("/paciente_mv/<int:cd_paciente>")
@login_required
def paciente_mv(cd_paciente):
    """Cadastro completo de um paciente do MV (só leitura), para conferência."""
    det = mv_lookups.paciente_detalhe(cd_paciente)
    if not det:
        return jsonify({"encontrado": False}), 404
    return jsonify({"encontrado": True, "paciente": det})


@bp.route("/paciente_por_cpf")
@login_required
def paciente_por_cpf():
    """Todos os pacientes do MV com aquele CPF — base da checagem de duplicidade
    antes de oferecer o cadastro. Lista vazia = não existe, pode cadastrar."""
    cpf = (request.args.get("cpf") or "").strip()
    return jsonify(mv_lookups.paciente_por_cpf(cpf))


@bp.route("/buscar_convenio_externo")
@login_required
def buscar_convenio_externo():
    """Convênios (tabela local, espelho do MV), por nome ou código."""
    q = (request.args.get("q") or "").strip()
    return jsonify(mv_lookups.buscar_convenio(q))


@bp.route("/buscar_procedimento")
@login_required
def buscar_procedimento():
    """Procedimentos cirúrgicos do MV (PRO_FAT), por código ou nome.
    ?area=geral traz cirurgia geral; sem ela, oftalmologia (como sempre foi)."""
    q = (request.args.get("q") or "").strip()
    area = "geral" if (request.args.get("area") or "").strip().lower() == "geral" else None
    return jsonify(mv_lookups.buscar_procedimento(q, area=area))


# O autocomplete de empresa lia a tabela Empresa do NAJA (SQL Server), que saiu
# de operação, e filtrava por siglas antigas (OFTA/VC/IRIS/...). Não há fonte
# equivalente no MV/local hoje, então retornam vazio — pendente de definir a
# origem no MV se a busca de empresa voltar a ser necessária.
@bp.route("/buscar_empresa")
@login_required
def buscar_empresa():
    return jsonify([])


@bp.route("/buscar_empresa_sus")
@login_required
def buscar_empresa_sus():
    return jsonify([])


@bp.route("/buscar_medico")
@login_required     # dados do cadastro de prestadores do MV: só para quem está logado
def buscar_medico():
    """Médicos ativos do MV (PRESTADOR), por nome ou código."""
    q = (request.args.get("q") or "").strip()
    return jsonify(mv_lookups.buscar_medico(q))


@bp.route("/buscar_cirurgia")
@login_required
def buscar_cirurgia():
    """Procedimentos do catálogo cirúrgico do MV (CIRURGIA) — devolve CD_CIRURGIA.

    É o que o aviso de cirurgia precisa (ver app/utils/mv_aviso_cirurgia.py); o
    /buscar_procedimento devolve CD_PRO_FAT (faturamento), usado na solicitação."""
    from app.utils import mv_aviso_cirurgia
    q = (request.args.get("q") or "").strip()
    return jsonify(mv_aviso_cirurgia.buscar_cirurgia(q))


@bp.route("/buscar_cid")
@login_required
def buscar_cid():
    """CIDs do MV (CID), por código ou descrição — campo CID‑01 do aviso."""
    from app.utils import mv_aviso_cirurgia
    q = (request.args.get("q") or "").strip()
    return jsonify(mv_aviso_cirurgia.buscar_cid(q))




# ======================================================
# 🔹 CADASTRO DE PACIENTE NO MV (escrita — desligado por padrão)
# ======================================================
@bp.route("/cadastrar_paciente_mv", methods=["POST"])
@login_required
def cadastrar_paciente_mv():
    """Cadastra um paciente no MV quando o CPF não existe lá.

    Checa duplicidade de CPF antes: se já houver paciente com aquele CPF,
    devolve os existentes em vez de criar outro — é o ponto do "CPF primeiro".

    A gravação real depende de SGC_CADASTRO_PACIENTE_MV=1; desligada, valida e
    responde sem tocar na produção. Ver app/utils/mv_cadastro.py.
    """
    from app.utils import mv_lookups, mv_cadastro

    dados = request.get_json(silent=True) or {}
    cpf = mv_lookups.so_digitos(dados.get("cpf"))

    if cpf:
        existentes = mv_lookups.paciente_por_cpf(cpf)
        if existentes:
            return jsonify({
                "sucesso": False, "duplicado": True, "pacientes": existentes,
                "mensagem": "Já existe paciente com esse CPF no MV.",
            }), 409

    paciente, erro = mv_cadastro.registrar(dados)
    if erro:
        return jsonify({"sucesso": False, "mensagem": erro}), 400

    return jsonify({
        "sucesso": True,
        "gravado": paciente["gravado"],
        "PacienteID": paciente["cd_paciente"],
        "mensagem": paciente["aviso"],
    })
