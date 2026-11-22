# ======================================================
# 📦 Módulo de Anexos — Upload, Edição, Remoção e Auditoria
# ======================================================

from flask import Blueprint, request, jsonify, send_file, abort
from werkzeug.exceptions import HTTPException
from app.utils.database import get_mysql_connection
from werkzeug.utils import secure_filename
from datetime import datetime
from flask_login import current_user
from urllib.parse import unquote
from pathlib import PureWindowsPath
import mimetypes
import os
import shutil
import re
from datetime import datetime

# ======================================================
# 🔐 Importa autenticação e controle de acesso
# ======================================================
from app.utils.decorators import login_required  # ✅ garante acesso autenticado
from flask import session  # ✅ necessário para capturar usuário logado
# (Se você usar perfis, pode importar também:)
# from app.utils.decorators import perfil_required

# ======================================================
# 🧩 Criação do Blueprint
# ======================================================
bp = Blueprint("anexos", __name__)


# ======================================================
# 🔧 CONFIGURAÇÕES — a raiz que vai gravada no banco
# ======================================================
# O caminho guardado em anexossolicitacao.CaminhoAnexo começava com
# \\najaapp-sv01\Naja\anexos_sgc — um servidor que NÃO EXISTE. Em Linux isso
# nunca quebrou, porque caminho_local() joga fora tudo até "anexos_sgc" e lê o
# arquivo em SGC_ANEXOS_ROOT; mas o banco ficava apontando para uma máquina
# imaginária, e quem lesse o caminho iria procurá-la.
#
# Agora a raiz é só "anexos_sgc", e o disco de verdade é quem manda: a pasta do
# projeto, ou SGC_ANEXOS_ROOT quando os arquivos moram noutro lugar (um ponto de
# montagem CIFS, por exemplo).
#
# SGC_ANEXOS_UNC volta a pôr um prefixo de rede, para o dia em que houver um
# compartilhamento de verdade — e aí o valor é o caminho dele, não um palpite.
ANEXOS_UNC_ROOT = PureWindowsPath(
    (os.getenv("SGC_ANEXOS_UNC", "").strip() or "anexos_sgc"))

SMB_USER = os.getenv("SGC_SMB_USER", "").strip()
SMB_PASS = os.getenv("SGC_SMB_PASS", "").strip()
SMB_DOMAIN = os.getenv("SGC_SMB_DOMAIN", "").strip()

_LONGPATH_THRESHOLD = 240

# ======================================================
# 🔧 Função auxiliar para identificar o usuário logado
# ======================================================
def identificar_usuario(cursor=None):
    """Retorna (usuario_id, usuario_nome) com fallback robusto."""
    usuario_id = None
    usuario_nome = "Usuário Desconhecido"

    try:
        # 🔹 Flask-Login
        if hasattr(current_user, "is_authenticated") and current_user.is_authenticated:
            usuario_id = getattr(current_user, "UsuarioID", None) or getattr(current_user, "id", None)
            usuario_nome = (
                getattr(current_user, "Nome", None)
                or getattr(current_user, "nome", None)
                or getattr(current_user, "username", None)
                or "Usuário Desconhecido"
            )

        # 🔹 Sessão direta (session)
        if not usuario_id:
            usuario_id = (
                session.get("UsuarioID")
                or session.get("usuario_id")
                or (session.get("user", {}) or {}).get("UsuarioID")
            )

        if not usuario_nome or usuario_nome == "Usuário Desconhecido":
            usuario_nome = (
                session.get("UsuarioNome")
                or session.get("Nome")
                or session.get("nome_usuario")
                or session.get("nome")
                or (session.get("user", {}) or {}).get("Nome")
                or "Usuário Desconhecido"
            )

        # 🔹 Define variável global MySQL (para triggers)
        if cursor and usuario_id:
            cursor.execute("SET @usuario_id = %s", (usuario_id,))
            print(f"👤 Usuário identificado: {usuario_nome} (ID={usuario_id})")
        else:
            print("[AVISO] Nenhum UsuarioID encontrado — auditoria será registrada como NULL")

    except Exception as e:
        print(f"[AVISO] Falha ao identificar usuário: {e}")

    return usuario_id, usuario_nome



def _needs_longpath(p: PureWindowsPath | str) -> bool:
    return len(str(p)) >= _LONGPATH_THRESHOLD


def longpath_for_file(p: PureWindowsPath | str) -> str:
    s = str(p)
    if not _needs_longpath(s):
        return s
    if s.startswith("\\\\?\\"):
        return s
    if s.startswith("\\\\"):  # UNC
        return "\\\\?\\UNC\\" + s.lstrip("\\").lstrip("\\")
    return "\\\\?\\" + s


# ======================================================
# 🗂️ CAMINHO FÍSICO — a tradução entre o que o banco guarda e o disco
# ======================================================
# O banco guarda sempre o caminho UNC do Windows
# (\\najaapp-sv01\Naja\anexos_sgc\<paciente>\<solicitacao>\<arquivo>),
# que é o formato usado pelo servidor Windows de produção.
#
# Fora do Windows esse texto não é um caminho: é um NOME DE ARQUIVO com barras
# invertidas dentro. Era isso que acontecia aqui — o upload criava, na raiz do
# projeto, um arquivo chamado literalmente
#   \\najaapp-sv01\Naja\anexos_sgc\001520\M88719\foto.png
# e a visualização depois falhava, porque o send_file resolve caminho relativo
# contra app/ e não contra o diretório do serviço.
#
# caminho_local() é o único ponto que toca o disco: no Windows devolve o UNC
# como sempre; fora dele, remonta a parte depois de "anexos_sgc" sob a raiz
# configurada em SGC_ANEXOS_ROOT (ou <projeto>/anexos_sgc, se não houver).
# Aponte SGC_ANEXOS_ROOT para o ponto de montagem CIFS do compartilhamento real
# e as duas plataformas leem exatamente os mesmos arquivos.
IS_WINDOWS = os.name == "nt"

_RAIZ_PROJETO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ANEXOS_ROOT_LOCAL = (os.getenv("SGC_ANEXOS_ROOT", "").strip()
                     or os.path.join(_RAIZ_PROJETO, "anexos_sgc"))

_MARCA_RAIZ = "anexos_sgc"


def caminho_local(p) -> str:
    """Converte um caminho de armazenamento no caminho real deste sistema."""
    s = str(p)
    if IS_WINDOWS:
        return longpath_for_file(s)

    partes = [x for x in s.replace("\\", "/").split("/") if x and x not in (".", "..")]
    minusc = [x.lower() for x in partes]
    if _MARCA_RAIZ in minusc:
        relativo = partes[minusc.index(_MARCA_RAIZ) + 1:]
    else:
        # Sem a marca não dá para saber o que é host/share: fica só o arquivo.
        relativo = partes[-1:]
    if not relativo:
        relativo = [os.path.basename(s)]
    return os.path.abspath(os.path.join(ANEXOS_ROOT_LOCAL, *relativo))


def ensure_unique_path(p: PureWindowsPath) -> PureWindowsPath:
    candidate = p
    idx = 1
    stem, suffix = candidate.stem, candidate.suffix
    while os.path.exists(caminho_local(candidate)):
        candidate = candidate.with_name(f"{stem} ({idx}){suffix}")
        idx += 1
    return candidate


def resolve_storage_path(stored_path: str) -> PureWindowsPath:
    path_str = (stored_path or "").strip().replace("/", "\\").strip()

    if path_str.startswith("\\\\"):
        return PureWindowsPath(path_str)

    if len(path_str) >= 3 and path_str[1:3] == ":\\":  # ex.: C:\
        lower = path_str.lower()
        marca = "\\anexos_sgc\\"
        if marca in lower:
            idx = lower.index(marca) + len(marca)
            relativo = path_str[idx:].lstrip("\\")
            return ANEXOS_UNC_ROOT / PureWindowsPath(relativo)
        else:
            return ANEXOS_UNC_ROOT / PureWindowsPath(os.path.basename(path_str))

    # Caminho relativo que JÁ começa pela raiz ("anexos_sgc\\22044\\E00008\\x.pdf"
    # é como o salvar_anexos grava desde que a raiz virou relativa). Prefixar de
    # novo dava "anexos_sgc\\anexos_sgc\\..." — o arquivo "não existia", e baixar,
    # remover para a lixeira e copiar para a guia seguinte falhavam.
    raiz = str(ANEXOS_UNC_ROOT).rstrip("\\").lower()
    if path_str.lower() == raiz or path_str.lower().startswith(raiz + "\\"):
        return PureWindowsPath(path_str)

    return ANEXOS_UNC_ROOT / PureWindowsPath(path_str.lstrip("\\"))


def build_unc_dest(paciente_id: str, solicitacao_id: str) -> PureWindowsPath:
    return ANEXOS_UNC_ROOT / str(paciente_id) / str(solicitacao_id)


def _connect_unc_if_needed() -> None:
    """Conecta ao compartilhamento UNC se necessário, com timeout"""
    if not SMB_USER or not SMB_PASS:
        return
    share = str(ANEXOS_UNC_ROOT)
    if not share.startswith("\\\\"):
        return          # raiz local: não há compartilhamento a montar
    import subprocess, shlex
    user = SMB_USER if not SMB_DOMAIN else f"{SMB_DOMAIN}\\{SMB_USER}"
    cmd = f'net use "{share}" /user:"{user}" "{SMB_PASS}"'
    try:
        # Timeout de 5 segundos para evitar travamentos
        result = subprocess.run(
            shlex.split(cmd), 
            check=False, 
            capture_output=True,
            timeout=5,
            text=True
        )
        if result.returncode == 0:
            print(f"[OK] Conectado ao UNC: {share}")
        else:
            print(f"[AVISO] Falha ao conectar no UNC (código {result.returncode}): {result.stderr}")
    except subprocess.TimeoutExpired:
        print(f"[AVISO] Timeout ao conectar no UNC: {share}")
    except Exception as e:
        print(f"[AVISO] Falha ao conectar no UNC via 'net use': {e}")


def makedirs_safe(p: PureWindowsPath) -> None:
    try:
        # Tenta conectar ao UNC primeiro
        _connect_unc_if_needed()
        os.makedirs(caminho_local(p), exist_ok=True)
    except PermissionError as pe:
        print(f"[AVISO] Erro de permissão ao criar diretório: {p} - {pe}")
        # Tenta novamente após conectar
        _connect_unc_if_needed()
        try:
            os.makedirs(caminho_local(p), exist_ok=True)
        except Exception as e:
            print(f"[ERRO] Erro ao criar diretório após reconexão: {p} - {e}")
            raise
    except Exception as e:
        print(f"[ERRO] Erro ao criar diretório: {p} - {e}")
        raise


import os
from pathlib import PureWindowsPath

def extrair_ids_do_caminho(caminho: str):
    """
    Tenta extrair (paciente_id, solicitacao_id) a partir do caminho físico do anexo.
    Ex.: \\\\server\\share\\anexos_sgc\\00000019\\16276\\arquivo.pdf  -> ('00000019', '16276')
    """
    try:
        if not caminho:
            return None, None
        p = PureWindowsPath(caminho)
        partes = [str(x) for x in p.parts if str(x).strip()]
        # procura os dois últimos diretórios antes do arquivo
        # ... anexos_sgc / <paciente> / <solicitacao> / <arquivo>
        if len(partes) >= 3:
            paciente_id = partes[-3]
            solicitacao_id = partes[-2]
            # saneia possíveis espaços
            return paciente_id.strip(), solicitacao_id.strip()
    except Exception:
        pass
    return None, None



# ======================================================
# 📤 1️⃣ SALVAR ANEXOS (com auditoria padronizada)
# ======================================================
@bp.route("/salvar_anexos", methods=["POST"])
@login_required
def salvar_anexos():
    conn = None
    try:
        solicitacao_id = request.form.get("solicitacao_id")
        paciente_id = request.form.get("paciente_id")

        if not solicitacao_id or not paciente_id:
            return jsonify({
                "status": "erro",
                "mensagem": "SolicitacaoID e PacienteID são obrigatórios."
            }), 400

        # ======================================================
        # 🔌 Conexão com o banco e identificação do usuário
        # ======================================================
        conn = get_mysql_connection()
        cur = conn.cursor()
        usuario_id, usuario_nome = identificar_usuario(cur)

        # ======================================================
        # 🧩 Define variável MySQL para triggers
        # ======================================================
        cur.execute("SET @usuario_id = %s", (usuario_id or 0,))
        print(f"👤 Variável @usuario_id definida como {usuario_id or 0} (salvar_anexos)")

        # ======================================================
        # 📂 Prepara o diretório de destino (UNC)
        # ======================================================
        pasta_destino = build_unc_dest(paciente_id, solicitacao_id)
        makedirs_safe(pasta_destino)

        i = 0
        total = 0
        anexos_descricao = []

        # ======================================================
        # 💾 Processa todos os anexos enviados
        # ======================================================
        while True:
            nome_campo = f"arquivo_{i}"
            if nome_campo not in request.files:
                break

            arquivo = request.files[nome_campo]
            if not arquivo or not arquivo.filename:
                i += 1
                continue

            nome_anexo_exibicao = request.form.get(f"anexo_nome_{i}", arquivo.filename).strip()
            tipo_anexo_raw = request.form.get(f"anexo_tipo_{i}")
            tipo_anexo_id = int(tipo_anexo_raw) if (tipo_anexo_raw or "").isdigit() else None
            nome_seguro = secure_filename(arquivo.filename)
            anexo_id = f"{solicitacao_id}-{int(datetime.now().timestamp())}-{i}"

            caminho_arquivo_unc = ensure_unique_path(pasta_destino / nome_seguro)
            arquivo.save(caminho_local(caminho_arquivo_unc))

            # 🔹 Insere o anexo
            cur.execute("""
                INSERT INTO anexossolicitacao
                    (AnexoSolicitacaoID, AnexoNome, TipoAnexoID, CaminhoAnexo, DataAnexo)
                VALUES (%s, %s, %s, %s, NOW())
            """, (anexo_id, nome_anexo_exibicao, tipo_anexo_id, str(caminho_arquivo_unc)))

            anexos_descricao.append(nome_anexo_exibicao)
            total += 1
            i += 1

        # ======================================================
        # 🧾 Auditoria padronizada (executada uma única vez)
        # ======================================================
        if total > 0:
            descricao = (
                f"Foram adicionados {total} anexo(s): {', '.join(anexos_descricao)} "
                f"(registrado por {usuario_nome} em {datetime.now().strftime('%d/%m/%Y %H:%M:%S')})."
            )
            cur.execute("""
                INSERT INTO auditoria 
                    (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                VALUES (%s, %s, 'Anexo', 'INSERIR', %s, 'SGC')
            """, (solicitacao_id, usuario_id, descricao))

        # ======================================================
        # 💾 Commit e retorno
        # ======================================================
        conn.commit()
        print(f"[OK] {total} anexo(s) salvos e auditados com sucesso.")
        return jsonify({"status": "ok", "mensagem": f"Anexos salvos com sucesso ({total})."})

    except Exception as e:
        if conn:
            conn.rollback()
        print("[ERRO] Erro ao salvar anexos:", e)
        return jsonify({"status": "erro", "mensagem": str(e)}), 500

    finally:
        if conn:
            conn.close()



# ======================================================
# 📋 2️⃣ LISTAR ANEXOS POR SOLICITAÇÃO
# ======================================================
@bp.route("/listar_anexos/<solicitacao_id>")
@login_required
def listar_anexos(solicitacao_id):
    conn = None
    cur = None
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True, buffered=True)
        # Define timeout para evitar travamentos

        # 🔍 Busca SOMENTE anexos da solicitação correta.
        #
        # O autor não está em anexossolicitacao — a tabela só tem id, nome,
        # caminho e data. Ele vem da auditoria: o trigger trg_anexo_insert
        # grava @usuario_id junto com o CaminhoAnexo em CamposAlterados, e é
        # por esse caminho que o LEFT JOIN reencontra quem enviou. Anexos
        # anteriores ao trigger (ou inseridos direto no banco) ficam sem autor,
        # e a tela mostra "—" em vez de inventar um nome.
        cur.execute("""
            SELECT
                a.AnexoSolicitacaoID,
                a.AnexoNome,
                a.CaminhoAnexo,
                a.DataAnexo,
                a.TipoAnexoID,
                ta.Nome AS TipoAnexoNome,
                u.Nome AS AutorNome
            FROM anexossolicitacao a
            LEFT JOIN tipos_anexo ta ON ta.TipoAnexoID = a.TipoAnexoID
            LEFT JOIN (
                SELECT
                    JSON_UNQUOTE(JSON_EXTRACT(CamposAlterados, '$.CaminhoAnexo')) AS Caminho,
                    MIN(UsuarioID) AS UsuarioID
                FROM auditoria
                WHERE Modulo = 'Anexo' AND Acao = 'INSERT' AND UsuarioID IS NOT NULL
                GROUP BY Caminho
            ) aud ON aud.Caminho = a.CaminhoAnexo
            LEFT JOIN usuarios u ON u.UsuarioID = aud.UsuarioID
            WHERE a.AnexoSolicitacaoID LIKE %s
            ORDER BY a.DataAnexo DESC
        """, (f"{solicitacao_id}-%",))

        resultados = cur.fetchall()

        # Tamanho e existência vêm do disco: não há coluna para eles, e mostrar
        # um anexo que sumiu do compartilhamento como se estivesse lá é pior do
        # que marcá-lo como indisponível.
        for r in resultados:
            r["Arquivo"] = PureWindowsPath(r["CaminhoAnexo"] or "").name
            r["Extensao"] = (r["Arquivo"].rsplit(".", 1)[-1] if "." in r["Arquivo"] else "").upper()
            try:
                caminho = caminho_local(r["CaminhoAnexo"])
                r["TamanhoBytes"] = os.path.getsize(caminho)
                r["Existe"] = True
            except OSError:
                r["TamanhoBytes"] = None
                r["Existe"] = False
            data = r.get("DataAnexo")
            r["DataFmt"] = data.strftime("%d/%m/%Y") if hasattr(data, "strftime") else ""

        return jsonify(resultados)

    except Exception as e:
        print(f"[ERRO] Erro ao listar anexos: {e}")
        import traceback
        traceback.print_exc()
        return jsonify([])

    finally:
        if cur:
            try:
                cur.close()
            except:
                pass
        if conn:
            try:
                conn.close()
            except:
                pass


# ======================================================
# ✏️ 3️⃣ EDITAR NOME DO ANEXO (com auditoria padronizada)
# ======================================================
@bp.route("/editar_anexo/<anexo_id>", methods=["PUT"])
@login_required
def editar_anexo(anexo_id):
    data = request.get_json(force=True, silent=True) or {}
    novo_nome = (data.get("AnexoNome") or "").strip()

    if not novo_nome:
        return jsonify({
            "status": "erro",
            "mensagem": "Nome do anexo é obrigatório."
        }), 400

    conn = None
    try:
        # ======================================================
        # 🔌 Conexão e identificação do usuário
        # ======================================================
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        usuario_id, usuario_nome = identificar_usuario(cur)

        # ======================================================
        # 🔍 Busca informações do anexo
        # ======================================================
        cur.execute("""
            SELECT AnexoNome, CaminhoAnexo
            FROM anexossolicitacao
            WHERE AnexoSolicitacaoID = %s
        """, (anexo_id,))
        row = cur.fetchone()

        if not row:
            return jsonify({"status": "erro", "mensagem": "Anexo não encontrado."}), 404

        nome_antigo = row["AnexoNome"]
        caminho_anexo = row["CaminhoAnexo"]

        # 🔎 Extrai IDs do caminho UNC (ex: \\srv\anexos_sgc\00000019\16276\arquivo.pdf)
        paciente_id, solicitacao_id = extrair_ids_do_caminho(caminho_anexo)
        if not solicitacao_id:
            solicitacao_id = 0  # fallback seguro

        # ======================================================
        # ✏️ Atualiza o nome do anexo
        # ======================================================
        cur.execute("""
            UPDATE anexossolicitacao
               SET AnexoNome = %s
             WHERE AnexoSolicitacaoID = %s
        """, (novo_nome, anexo_id))

        # ======================================================
        # 🧾 Auditoria padronizada (montada em Python)
        # ======================================================
        descricao = (
            f'Anexo renomeado de "{nome_antigo}" para "{novo_nome}" '
            f'(registrado por {usuario_nome} em {datetime.now().strftime("%d/%m/%Y %H:%M:%S")}).'
        )

        cur.execute("""
            INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
            VALUES (%s, %s, 'Anexo', 'ALTERAR_NOME', %s, 'SGC')
        """, (solicitacao_id, usuario_id, descricao))

        # ======================================================
        # 💾 Commit final
        # ======================================================
        conn.commit()
        print(f"[EDITAR] Anexo {anexo_id} renomeado de '{nome_antigo}' para '{novo_nome}' por {usuario_nome}")
        return jsonify({"status": "ok"})

    except Exception as e:
        if conn:
            conn.rollback()
        print("[ERRO] Erro ao editar anexo:", e)
        return jsonify({
            "status": "erro",
            "mensagem": str(e)
        }), 500

    finally:
        if conn:
            conn.close()


# ======================================================
# 🗑️ 4️⃣ REMOVER ANEXO (move para lixeira interna)
# ======================================================
@bp.route("/remover_anexo/<anexo_id>", methods=["DELETE"])
@login_required
def remover_anexo(anexo_id):
    conn = None
    try:
        # ======================================================
        # 🔌 Conexão e identificação do usuário
        # ======================================================
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        usuario_id, usuario_nome = identificar_usuario(cur)

        # ======================================================
        # 🔍 Busca informações do anexo
        # ======================================================
        cur.execute("""
            SELECT AnexoNome, CaminhoAnexo
            FROM anexossolicitacao
            WHERE AnexoSolicitacaoID = %s
        """, (anexo_id,))
        row = cur.fetchone()

        if not row:
            return jsonify({
                "status": "erro",
                "mensagem": "Anexo não encontrado."
            }), 404

        nome_anexo_db     = row["AnexoNome"]
        caminho_armazenado = row["CaminhoAnexo"]

        # ======================================================
        # 🔎 Extrai prontuário e solicitação
        # ======================================================
        paciente_id, solicitacao_id = extrair_ids_do_caminho(caminho_armazenado)

        if not paciente_id or not solicitacao_id:
            raise Exception(
                "Não foi possível identificar paciente ou solicitação no caminho do anexo."
            )

        # ======================================================
        # 📁 Caminhos físicos
        # ======================================================
        caminho_origem = resolve_storage_path(caminho_armazenado)

        # 🔹 NOME REAL DO ARQUIVO (preserva extensão)
        # .name, e não os.path.basename(): fora do Windows o basename() não
        # reconhece a barra invertida como separador e devolvia o caminho UNC
        # INTEIRO como se fosse o nome do arquivo — a lixeira virava
        # .../_lixeira/001520/M88719/najaapp-sv01/Naja/anexos_sgc/... e o
        # shutil.move falhava com "Erro ao remover o anexo".
        nome_arquivo_real = caminho_origem.name

        # 🧺 Lixeira dentro do anexos_sgc. Montada com PureWindowsPath pelo
        # mesmo motivo: os.path.join usa "/" no Linux e misturava os dois
        # separadores no caminho que vai para o caminho_local().
        pasta_destino = ANEXOS_UNC_ROOT / "_lixeira" / str(paciente_id) / str(solicitacao_id)
        caminho_destino = pasta_destino / nome_arquivo_real

        # ======================================================
        # 📂 Cria estrutura da lixeira
        # ======================================================
        os.makedirs(caminho_local(pasta_destino), exist_ok=True)

        # ======================================================
        # 🚚 Move arquivo para lixeira (SEM perder extensão)
        # ======================================================
        if os.path.exists(caminho_local(caminho_origem)):
            shutil.move(caminho_local(caminho_origem), caminho_local(caminho_destino))
            print(f"[RECICLAR] Arquivo movido para lixeira: {caminho_destino}")
        else:
            print(f"[AVISO] Arquivo não encontrado fisicamente: {caminho_origem}")

        # ======================================================
        # ❌ Remove registro do banco
        # ======================================================
        cur.execute("""
            DELETE FROM anexossolicitacao
            WHERE AnexoSolicitacaoID = %s
        """, (anexo_id,))

        # ======================================================
        # 🧾 Auditoria
        # ======================================================
        descricao = (
            f'Anexo "{nome_arquivo_real}" movido para lixeira '
            f'(por {usuario_nome} em {datetime.now().strftime("%d/%m/%Y %H:%M:%S")}).'
        )

        cur.execute("""
            INSERT INTO auditoria
            (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
            VALUES (%s, %s, 'Anexo', 'REMOVER', %s, 'SGC')
        """, (solicitacao_id, usuario_id, descricao))

        conn.commit()

        print(f"[OK] Anexo {anexo_id} movido para lixeira por {usuario_nome}")

        return jsonify({"status": "ok"})

    except Exception as e:
        if conn:
            conn.rollback()
        print("[ERRO] Erro ao remover anexo:", e)
        return jsonify({
            "status": "erro",
            "mensagem": str(e)
        }), 500

    finally:
        if conn:
            conn.close()


# ======================================================
# 👁️ 5️⃣ VISUALIZAR ANEXO (exibir no iframe)
#     → aceita ?p=... (URL-encoded) OU <path:subpath>
# ======================================================
# A raiz é definida UMA vez, lá em cima (SGC_ANEXOS_UNC, ou "anexos_sgc"). Havia
# uma segunda atribuição aqui, com \\najaapp-sv01 fixo — e como ela vinha depois,
# era ela que valia: a correção do topo não tinha efeito nenhum em tempo de
# execução. Um módulo com a mesma constante definida duas vezes é uma armadilha
# silenciosa; quem lê o topo acredita no que está lá.

def _abs_unc(paciente_id: str, solicitacao_id: str, nome: str) -> PureWindowsPath:
    return ANEXOS_UNC_ROOT / str(paciente_id).strip() / str(solicitacao_id).strip() / str(nome).strip()

def _sanitize_p_legacy(raw: str) -> PureWindowsPath:
    """Fallback p=... -> tenta normalizar para UNC absoluto."""
    if not raw:
        raise ValueError("Parâmetro 'p' vazio.")
    s = unquote(raw).strip()

    # \\?\UNC\host\share\... -> \\host\share\...
    if s.startswith(r"\\?\UNC\\"):
        s = "\\\\" + s.replace(r"\\?\UNC\\", "")

    # Aceita \\host\share\... ou //host/share/...
    if s.startswith("\\\\"):
        pass
    elif s.startswith("//"):
        s = "\\\\" + s[2:].replace("/", "\\")
    else:
        # Se for relativo ou bagunçado, recusa (não temos IDs para montar)
        raise ValueError("Caminho legado inválido.")

    # Correções comuns: faltar barra após host/anexos_sgc, etc.
    # \\najaapp-sv01anexos_sgc -> \\najaapp-sv01\anexos_sgc
    s = re.sub(r'^(\\\\[^\\]+)anexos_sgc', r'\1\\anexos_sgc', s, flags=re.IGNORECASE)
    # \\host\anexos_sgc60305 -> \\host\anexos_sgc\60305
    s = re.sub(r'(\\anexos_sgc)(?!\\)', r'\1\\', s, flags=re.IGNORECASE)
    return PureWindowsPath(s)

@bp.route("/anexos/ver_anexo")
@login_required
def ver_anexo():
    try:
        # Modo novo (recomendado)
        paciente_id = request.args.get("paciente_id", "").strip()
        solicitacao_id = request.args.get("solicitacao_id", "").strip()
        nome = request.args.get("nome", "").strip()

        print("🧭 ver_anexo()")
        if paciente_id and solicitacao_id and nome:
            destino = _abs_unc(paciente_id, solicitacao_id, nome)
            print(f"  modo   : IDs+nome")
            print(f"  destino: {destino}")
        else:
            # Fallback legado
            p = request.args.get("p", "").strip()
            print(f"  modo   : legado p")
            print(f"  bruto  : {p}")
            try:
                destino = _sanitize_p_legacy(p)
            except Exception as e:
                abort(400, description=f"Parâmetros inválidos: {e}")
            print(f"  destino: {destino}")

        path_str = caminho_local(destino)

        # 🔒 Verifica existência com timeout e tratamento de permissão
        try:
            # Tenta conectar ao UNC se necessário
            _connect_unc_if_needed()
            
            # Verifica se o arquivo existe (pode travar se não tiver permissão)
            if not os.path.exists(path_str):
                print(f"[AVISO] Arquivo não encontrado: {path_str}")
                abort(404, description=f"Arquivo não encontrado: {destino}")
        except PermissionError as pe:
            print(f"[ERRO] Erro de permissão ao acessar arquivo: {path_str} - {pe}")
            abort(403, description="Sem permissão para acessar o arquivo. Verifique as permissões da pasta.")
        except HTTPException:
            raise          # o abort(404) logo acima — não é falha de acesso
        except Exception as e:
            print(f"[ERRO] Erro ao verificar arquivo: {path_str} - {e}")
            abort(500, description=f"Erro ao acessar arquivo: {str(e)}")

        mime_type, _ = mimetypes.guess_type(path_str)
        if not mime_type:
            mime_type = "application/octet-stream"

        return send_file(path_str, mimetype=mime_type)
    except HTTPException:
        # 404 de arquivo ausente, 403 de permissão, 400 de parâmetro inválido:
        # todos precisam chegar ao navegador como são. Antes viravam 500 aqui e,
        # no decorator, um redirect para o login.
        raise
    except Exception as e:
        print(f"[ERRO] Erro crítico em ver_anexo: {e}")
        import traceback
        traceback.print_exc()
        abort(500, description=f"Erro interno ao visualizar anexo: {str(e)}")
# ======================================================
# ⬇️ 6️⃣ BAIXAR ANEXO
# ======================================================
@bp.route("/baixar_anexo/<anexo_id>")
@login_required
def baixar_anexo(anexo_id):
    conn = None
    cur = None
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True, buffered=True)
        # Define timeout para evitar travamentos

        cur.execute("""
            SELECT CaminhoAnexo, AnexoNome
            FROM anexossolicitacao
            WHERE AnexoSolicitacaoID = %s
        """, (anexo_id,))
        anexo = cur.fetchone()

        if not anexo:
            abort(404, description="Anexo não encontrado no banco de dados")

        destino = resolve_storage_path(anexo["CaminhoAnexo"])

        # 🔒 Verifica existência com tratamento de permissão
        try:
            _connect_unc_if_needed()
            if not os.path.exists(caminho_local(destino)):
                abort(404, description=f"Arquivo não encontrado no servidor: {destino}")
        except PermissionError as pe:
            print(f"[ERRO] Erro de permissão ao acessar arquivo: {destino} - {pe}")
            abort(403, description="Sem permissão para acessar o arquivo. Verifique as permissões da pasta.")
        except HTTPException:
            raise
        except Exception as e:
            print(f"[ERRO] Erro ao verificar arquivo: {destino} - {e}")
            abort(500, description=f"Erro ao acessar arquivo: {str(e)}")

        nome_original = (anexo["AnexoNome"] or "").strip() or destino.stem
        extensao_real = destino.suffix
        if extensao_real and not nome_original.lower().endswith(extensao_real.lower()):
            nome_download = f"{nome_original}{extensao_real}"
        else:
            nome_download = nome_original

        print(f"[DOWNLOAD] Baixando: {destino} → {nome_download}")

        return send_file(
            caminho_local(destino),
            as_attachment=True,
            download_name=nome_download,
            mimetype="application/octet-stream"
        )

    except HTTPException:
        raise
    except Exception as e:
        print(f"[ERRO] Erro ao baixar anexo: {e}")
        import traceback
        traceback.print_exc()
        abort(500, description=f"Erro interno ao baixar anexo: {e}")

    finally:
        if cur:
            try:
                cur.close()
            except:
                pass
        if conn:
            try:
                conn.close()
            except:
                pass


@bp.route("/tipos_anexo_ativos")
@login_required
def tipos_anexo_ativos():
    """Tipos de anexo ativos, para o seletor no modal de anexos."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""SELECT TipoAnexoID, Nome, Obrigatorio
                         FROM tipos_anexo WHERE Ativo = 1 ORDER BY Ordem, Nome""")
        return jsonify([{"id": r["TipoAnexoID"], "nome": r["Nome"],
                         "obrigatorio": bool(r["Obrigatorio"])} for r in cur.fetchall()])
    finally:
        cur.close()
        conn.close()


# ======================================================
# 📄 Dividir um PDF em vários anexos, um por tipo
# ======================================================
@bp.route("/pdf_info", methods=["POST"])
@login_required
def pdf_info():
    """Número de páginas de um PDF enviado, para montar a tela de divisão."""
    arquivo = request.files.get("arquivo")
    if not arquivo or not arquivo.filename:
        return jsonify({"ok": False, "mensagem": "Arquivo não enviado."}), 400
    if not arquivo.filename.lower().endswith(".pdf"):
        return jsonify({"ok": False, "mensagem": "O arquivo não é PDF."}), 400
    # Contar páginas tem teto de tempo: PDF com tabela de referências quebrada
    # faz o pypdf varrer o arquivo inteiro para reconstruí-la, e a tela ficava
    # parada em "Verificando páginas…". Passou do teto, a tela segue sem a
    # opção de separar (o arquivo ainda pode ser anexado inteiro).
    from concurrent.futures import ThreadPoolExecutor, TimeoutError as _Timeout
    from io import BytesIO
    dados = arquivo.read()

    def _contar():
        from pypdf import PdfReader
        return len(PdfReader(BytesIO(dados)).pages)

    exe = ThreadPoolExecutor(max_workers=1)
    try:
        paginas = exe.submit(_contar).result(timeout=10)
        return jsonify({"ok": True, "paginas": paginas, "nome": arquivo.filename})
    except _Timeout:
        print(f"[PDF_INFO] Tempo esgotado contando páginas de {arquivo.filename!r} ({len(dados)} bytes)")
        return jsonify({"ok": False, "mensagem": "PDF demorou demais para ser lido."}), 200
    except Exception as e:
        print(f"[PDF_INFO] Falha ao ler PDF: {e}")
        return jsonify({"ok": False, "mensagem": "Não foi possível ler o PDF."}), 400
    finally:
        exe.shutdown(wait=False)


@bp.route("/dividir_anexo_pdf", methods=["POST"])
@login_required
def dividir_anexo_pdf():
    """Divide um PDF em vários anexos: cada página recebe um tipo, e as páginas
    de um mesmo tipo viram um anexo só (na ordem original).

    Espera:
      solicitacao_id, paciente_id
      arquivo               (o PDF)
      paginas               JSON: por página (índice 0 = página 1), o TipoAnexoID
                            ou {"nome": "..."} quando a pessoa digitou o nome
                            ("Outro"). Toda página precisa de um dos dois.
    """
    import json as _json
    from io import BytesIO

    solicitacao_id = request.form.get("solicitacao_id")
    paciente_id = request.form.get("paciente_id")
    arquivo = request.files.get("arquivo")

    if not solicitacao_id or not paciente_id:
        return jsonify({"status": "erro", "mensagem": "SolicitacaoID e PacienteID são obrigatórios."}), 400
    if not arquivo or not arquivo.filename.lower().endswith(".pdf"):
        return jsonify({"status": "erro", "mensagem": "Envie um PDF."}), 400

    try:
        por_pagina = _json.loads(request.form.get("paginas") or "[]")
    except Exception:
        return jsonify({"status": "erro", "mensagem": "Divisão inválida."}), 400

    try:
        from pypdf import PdfReader, PdfWriter
        reader = PdfReader(arquivo.stream)
    except Exception:
        return jsonify({"status": "erro", "mensagem": "Não foi possível ler o PDF."}), 400

    total_paginas = len(reader.pages)
    if len(por_pagina) != total_paginas:
        return jsonify({"status": "erro",
                        "mensagem": f"O PDF tem {total_paginas} página(s), mas foram informadas "
                                    f"{len(por_pagina)}."}), 400

    # Cada página tem um tipo (TipoAnexoID) ou um nome digitado ("Outro"),
    # que chega como {"nome": "..."} e vira anexo sem tipo com esse nome.
    def _chave(t):
        if isinstance(t, dict):
            nome = str(t.get("nome") or "").strip()[:150]
            return ("nome", nome) if nome else None
        return ("tipo", int(t)) if str(t or "").isdigit() else None

    chaves = [_chave(t) for t in por_pagina]
    faltando = [i + 1 for i, c in enumerate(chaves) if c is None]
    if faltando:
        return jsonify({"status": "erro",
                        "mensagem": "Informe o tipo de cada página. Sem tipo: "
                                    + ", ".join(f"pág. {n}" for n in faltando)}), 400

    # Agrupa as páginas por tipo (ou nome digitado), preservando a ordem.
    grupos = {}
    for idx, chave in enumerate(chaves):
        grupos.setdefault(chave, []).append(idx)

    conn = None
    try:
        conn = get_mysql_connection()
        cur = conn.cursor()
        usuario_id, usuario_nome = identificar_usuario(cur)
        cur.execute("SET @usuario_id = %s", (usuario_id or 0,))

        # Nomes dos tipos, para nomear os arquivos gerados.
        cur.execute("SELECT TipoAnexoID, Nome FROM tipos_anexo")
        nomes_tipo = {r[0]: r[1] for r in cur.fetchall()}

        pasta_destino = build_unc_dest(paciente_id, solicitacao_id)
        makedirs_safe(pasta_destino)

        base = secure_filename(arquivo.filename.rsplit(".", 1)[0]) or "documento"
        salvos = []
        j = 0
        for (especie, valor), paginas in grupos.items():
            tipo_id = valor if especie == "tipo" else None
            nome_tipo = nomes_tipo.get(tipo_id, f"tipo{tipo_id}") if tipo_id else valor
            writer = PdfWriter()
            for idx in paginas:
                writer.add_page(reader.pages[idx])

            rotulo_tipo = secure_filename(nome_tipo)[:40] or "anexo"
            faixa = "-".join(str(p + 1) for p in paginas) if len(paginas) <= 4 \
                else f"{paginas[0]+1}a{paginas[-1]+1}"
            nome_seguro = f"{base}_{rotulo_tipo}_p{faixa}.pdf"
            destino = ensure_unique_path(pasta_destino / nome_seguro)

            buf = BytesIO()
            writer.write(buf)
            buf.seek(0)
            with open(caminho_local(destino), "wb") as fh:
                fh.write(buf.read())

            anexo_id = f"{solicitacao_id}-{int(datetime.now().timestamp())}-{j}"
            nome_exib = f"{nome_tipo or 'Anexo'} (pág. {', '.join(str(p+1) for p in paginas)})"
            cur.execute("""
                INSERT INTO anexossolicitacao
                    (AnexoSolicitacaoID, AnexoNome, TipoAnexoID, CaminhoAnexo, DataAnexo)
                VALUES (%s, %s, %s, %s, NOW())
            """, (anexo_id, nome_exib, tipo_id, str(destino)))
            salvos.append(nome_exib)
            j += 1

        if salvos:
            descricao = (f"PDF dividido em {len(salvos)} anexo(s): {', '.join(salvos)} "
                         f"(por {usuario_nome} em {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}).")
            cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                           VALUES (%s, %s, 'Anexo', 'DIVIDIR', %s, 'SGC')""",
                        (solicitacao_id, usuario_id, descricao))
        conn.commit()
        return jsonify({"status": "ok",
                        "mensagem": f"PDF dividido em {len(salvos)} anexo(s)."})
    except Exception as e:
        if conn:
            conn.rollback()
        print(f"[DIVIDIR_PDF] Erro: {e}")
        return jsonify({"status": "erro", "mensagem": str(e)}), 500
    finally:
        if conn:
            conn.close()


@bp.route("/anexos_obrigatorios/<solicitacao_id>")
@login_required
def anexos_obrigatorios(solicitacao_id):
    """Tipos obrigatórios da solicitação (pelo convênio) e quais faltam — o
    modal usa para já mostrar os campos a preencher."""
    from app.utils.anexos_regras import tipos_obrigatorios, tipos_faltando
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        obrig = tipos_obrigatorios(cur, solicitacao_id)
        faltam = {t["TipoAnexoID"] for t in tipos_faltando(cur, solicitacao_id)}
        return jsonify([{"id": t["TipoAnexoID"], "nome": t["Nome"],
                         "falta": t["TipoAnexoID"] in faltam} for t in obrig])
    finally:
        cur.close()
        conn.close()
