"""Portal de treinamento: vídeos do SGI por categoria.

Todo usuário logado assiste (item "Portal de treinamento" do menu, sem módulo).
Quem tem o módulo Configuracoes gerencia: cria/edita/apaga categorias e envia,
edita e apaga vídeos.

Os vídeos ficam em disco (instance/treinamento, ou TREINAMENTO_DIR; a demo usa
instance/treinamento_demo) e as informações no MariaDB:
    treinamento_categoria, treinamento_video, treinamento_visto (quem já assistiu).

Envio em partes: o nginx aceita no máximo 32 MB por requisição, e vídeo passa
disso fácil. O navegador manda o arquivo em pedaços de 8 MB (/upload/iniciar,
/upload/<token>/parte, /upload/<token>/concluir) e o servidor junta no fim.
A duração e a capa (um quadro do vídeo) vêm do navegador, que já abre o vídeo
para isso — o servidor não tem ffmpeg.
"""
import base64
import os
import re
import secrets
import shutil
import unicodedata

from flask import Blueprint, abort, jsonify, render_template, request, send_file, session

from app.utils.database import get_mysql_connection
from app.utils.decorators import login_required

bp = Blueprint("treinamento", __name__, url_prefix="/treinamento")

EXTENSOES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
             ".ogv": "video/ogg"}
# Por enquanto o portal fica escondido: só quem gerencia (módulo Configuracoes) abre e assiste.
# Para liberar a todos: False aqui e tirar o 'modulo' do item no partials/sidebar.html.
SO_GESTOR = True
TAMANHO_MAX = 4 * 1024 ** 3          # 4 GB por vídeo
PARTE_MAX = 9 * 1024 ** 2            # o navegador manda 8 MB por parte

DDL = [
    """CREATE TABLE IF NOT EXISTS treinamento_categoria (
        CategoriaID INT AUTO_INCREMENT PRIMARY KEY,
        Nome        VARCHAR(120) NOT NULL,
        Descricao   VARCHAR(500) NULL,
        Ordem       INT NOT NULL DEFAULT 0,
        CriadoEm    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS treinamento_video (
        VideoID       INT AUTO_INCREMENT PRIMARY KEY,
        CategoriaID   INT NOT NULL,
        Titulo        VARCHAR(200) NOT NULL,
        Descricao     TEXT NULL,
        Arquivo       VARCHAR(255) NOT NULL,
        Capa          VARCHAR(255) NULL,
        NomeOriginal  VARCHAR(255) NULL,
        Tamanho       BIGINT NULL,
        DuracaoSeg    INT NULL,
        Ordem         INT NOT NULL DEFAULT 0,
        CriadoPor     INT NULL,
        CriadoPorNome VARCHAR(150) NULL,
        CriadoEm      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        KEY ix_categoria (CategoriaID)
    ) DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS treinamento_visto (
        UsuarioID INT NOT NULL,
        VideoID   INT NOT NULL,
        VistoEm   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (UsuarioID, VideoID)
    ) DEFAULT CHARSET=utf8mb4""",
]
_tabelas_ok = False


def _pasta():
    base = os.environ.get("TREINAMENTO_DIR")
    if not base:
        raiz = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "instance")
        try:
            from app.utils import demo
            demo_ativa = demo.ativo()
        except Exception:
            demo_ativa = False
        base = os.path.join(raiz, "treinamento_demo" if demo_ativa else "treinamento")
    os.makedirs(os.path.join(base, "partes"), exist_ok=True)
    return base


def _conexao():
    global _tabelas_ok
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    if not _tabelas_ok:
        for sql in DDL:
            cur.execute(sql)
        conn.commit()
        _tabelas_ok = True
    return conn, cur


def _usuario():
    return session.get("usuario_id"), (session.get("user") or {}).get("Nome") or session.get("usuario_nome")


def pode_gerenciar():
    from app.utils.modo import modulos_do_usuario
    try:
        return "Configuracoes" in (modulos_do_usuario() or [])
    except Exception:
        return False


def _so_gestor():
    if not pode_gerenciar():
        abort(403)


def _auditar(acao, descricao):
    try:
        from app.routes.auditoria import auditar_acao
        auditar_acao("Treinamento", acao, descricao[:1000])
    except Exception as e:
        print(f"[TREINAMENTO] auditoria: {e}")


def _slug(texto):
    s = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")[:60] or "video"


# ---------------------------------------------------------------- telas
@bp.route("/")
@login_required
def index():
    if SO_GESTOR:
        _so_gestor()
    conn, cur = _conexao()
    try:
        cur.execute("SELECT * FROM treinamento_categoria ORDER BY Ordem, Nome")
        categorias = cur.fetchall()
        cur.execute("""SELECT v.VideoID, v.CategoriaID, v.Titulo, v.Descricao, v.Capa, v.DuracaoSeg, v.Tamanho,
                              v.Ordem, v.CriadoEm, v.CriadoPorNome, (t.VideoID IS NOT NULL) Visto
                         FROM treinamento_video v
                         LEFT JOIN treinamento_visto t ON t.VideoID = v.VideoID AND t.UsuarioID = %s
                        ORDER BY v.Ordem, v.Titulo""", (session.get("usuario_id") or 0,))
        videos = cur.fetchall()
    finally:
        cur.close()
        conn.close()
    por_cat = {}
    for v in videos:
        v["Visto"] = bool(v["Visto"])
        por_cat.setdefault(v["CategoriaID"], []).append(v)
    for c in categorias:
        c["videos"] = por_cat.get(c["CategoriaID"], [])
    return render_template("treinamento/index.html", categorias=categorias, total=len(videos),
                           vistos=sum(1 for v in videos if v["Visto"]), gestor=pode_gerenciar(),
                           extensoes=", ".join(sorted(EXTENSOES)))


@bp.route("/video/<int:video_id>")
@login_required
def video(video_id):
    if SO_GESTOR:
        _so_gestor()
    conn, cur = _conexao()
    try:
        cur.execute("SELECT Arquivo FROM treinamento_video WHERE VideoID = %s", (video_id,))
        r = cur.fetchone()
    finally:
        cur.close()
        conn.close()
    if not r:
        abort(404)
    caminho = os.path.join(_pasta(), os.path.basename(r["Arquivo"]))
    if not os.path.isfile(caminho):
        abort(404)
    ext = os.path.splitext(caminho)[1].lower()
    # conditional=True responde Range: o player pula para qualquer ponto sem baixar tudo.
    return send_file(caminho, mimetype=EXTENSOES.get(ext, "video/mp4"), conditional=True, max_age=3600)


@bp.route("/capa/<int:video_id>")
@login_required
def capa(video_id):
    if SO_GESTOR:
        _so_gestor()
    conn, cur = _conexao()
    try:
        cur.execute("SELECT Capa FROM treinamento_video WHERE VideoID = %s", (video_id,))
        r = cur.fetchone()
    finally:
        cur.close()
        conn.close()
    if not r or not r["Capa"]:
        abort(404)
    caminho = os.path.join(_pasta(), os.path.basename(r["Capa"]))
    if not os.path.isfile(caminho):
        abort(404)
    return send_file(caminho, mimetype="image/jpeg", max_age=86400)


@bp.route("/assistido/<int:video_id>", methods=["POST"])
@login_required
def assistido(video_id):
    if SO_GESTOR:
        _so_gestor()
    uid = session.get("usuario_id")
    if not uid:
        return jsonify(ok=False), 400
    conn, cur = _conexao()
    try:
        cur.execute("INSERT IGNORE INTO treinamento_visto (UsuarioID, VideoID) VALUES (%s, %s)", (uid, video_id))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return jsonify(ok=True)


# ---------------------------------------------------------------- categorias (gestor)
@bp.route("/categoria", methods=["POST"])
@bp.route("/categoria/<int:cat_id>", methods=["POST"])
@login_required
def salvar_categoria(cat_id=None):
    _so_gestor()
    d = request.get_json(silent=True) or {}
    nome = " ".join(str(d.get("nome") or "").split())[:120]
    descricao = (str(d.get("descricao") or "").strip()[:500]) or None
    try:
        ordem = int(d.get("ordem") or 0)
    except (TypeError, ValueError):
        ordem = 0
    if not nome:
        return jsonify(ok=False, erro="Informe o nome da categoria."), 400
    conn, cur = _conexao()
    try:
        cur.execute("SELECT CategoriaID FROM treinamento_categoria WHERE Nome = %s AND CategoriaID <> %s",
                    (nome, cat_id or 0))
        if cur.fetchone():
            return jsonify(ok=False, erro="Já existe uma categoria com esse nome."), 400
        if cat_id:
            cur.execute("UPDATE treinamento_categoria SET Nome=%s, Descricao=%s, Ordem=%s WHERE CategoriaID=%s",
                        (nome, descricao, ordem, cat_id))
        else:
            cur.execute("INSERT INTO treinamento_categoria (Nome, Descricao, Ordem) VALUES (%s,%s,%s)",
                        (nome, descricao, ordem))
            cat_id = cur.lastrowid
        conn.commit()
    finally:
        cur.close()
        conn.close()
    _auditar("CATEGORIA_SALVA", f"Portal de treinamento: categoria '{nome}' salva (ordem {ordem}).")
    return jsonify(ok=True, id=cat_id)


@bp.route("/categoria/<int:cat_id>/excluir", methods=["POST"])
@login_required
def excluir_categoria(cat_id):
    _so_gestor()
    conn, cur = _conexao()
    try:
        cur.execute("SELECT COUNT(*) n FROM treinamento_video WHERE CategoriaID = %s", (cat_id,))
        if cur.fetchone()["n"]:
            return jsonify(ok=False, erro="A categoria tem vídeos: mova ou apague os vídeos antes."), 400
        cur.execute("SELECT Nome FROM treinamento_categoria WHERE CategoriaID = %s", (cat_id,))
        r = cur.fetchone()
        cur.execute("DELETE FROM treinamento_categoria WHERE CategoriaID = %s", (cat_id,))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    _auditar("CATEGORIA_EXCLUIDA", f"Portal de treinamento: categoria '{(r or {}).get('Nome')}' excluída.")
    return jsonify(ok=True)


# ---------------------------------------------------------------- envio de vídeo em partes (gestor)
def _arquivo_parte(token):
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,60}", token or ""):
        abort(400)
    return os.path.join(_pasta(), "partes", token + ".part")


@bp.route("/upload/iniciar", methods=["POST"])
@login_required
def upload_iniciar():
    _so_gestor()
    d = request.get_json(silent=True) or {}
    nome = str(d.get("nome") or "")
    ext = os.path.splitext(nome)[1].lower()
    if ext not in EXTENSOES:
        return jsonify(ok=False, erro=f"Formato não aceito. Use: {', '.join(sorted(EXTENSOES))}."), 400
    try:
        tamanho = int(d.get("tamanho") or 0)
    except (TypeError, ValueError):
        tamanho = 0
    if tamanho <= 0 or tamanho > TAMANHO_MAX:
        return jsonify(ok=False, erro="Vídeo vazio ou maior que 4 GB."), 400
    livre = shutil.disk_usage(_pasta()).free
    if tamanho * 1.1 + 2 * 1024 ** 3 > livre:
        return jsonify(ok=False, erro="Sem espaço no servidor para este vídeo."), 400
    token = secrets.token_urlsafe(24)
    open(_arquivo_parte(token), "wb").close()
    session.setdefault("treinamento_uploads", {})
    ups = dict(session.get("treinamento_uploads") or {})
    ups[token] = {"nome": nome[:255], "tamanho": tamanho}
    session["treinamento_uploads"] = ups
    return jsonify(ok=True, token=token)


@bp.route("/upload/<token>/parte", methods=["POST"])
@login_required
def upload_parte(token):
    _so_gestor()
    info = (session.get("treinamento_uploads") or {}).get(token)
    if not info:
        return jsonify(ok=False, erro="Envio não encontrado: comece de novo."), 400
    caminho = _arquivo_parte(token)
    try:
        inicio = int(request.args.get("inicio") or 0)
    except ValueError:
        return jsonify(ok=False, erro="Parte inválida."), 400
    dados = request.get_data(cache=False)
    if not dados or len(dados) > PARTE_MAX:
        return jsonify(ok=False, erro="Parte inválida."), 400
    atual = os.path.getsize(caminho)
    if inicio != atual:            # parte repetida (nova tentativa) ou fora de ordem
        if inicio + len(dados) <= atual:
            return jsonify(ok=True, recebido=atual)
        return jsonify(ok=False, erro="Parte fora de ordem.", recebido=atual), 409
    if atual + len(dados) > info["tamanho"]:
        return jsonify(ok=False, erro="Arquivo maior que o informado."), 400
    with open(caminho, "ab") as f:
        f.write(dados)
    return jsonify(ok=True, recebido=atual + len(dados))


@bp.route("/upload/<token>/concluir", methods=["POST"])
@login_required
def upload_concluir(token):
    _so_gestor()
    ups = dict(session.get("treinamento_uploads") or {})
    info = ups.get(token)
    if not info:
        return jsonify(ok=False, erro="Envio não encontrado: comece de novo."), 400
    caminho = _arquivo_parte(token)
    if not os.path.isfile(caminho) or os.path.getsize(caminho) != info["tamanho"]:
        return jsonify(ok=False, erro="O vídeo não chegou inteiro: envie de novo."), 400
    d = request.get_json(silent=True) or {}
    titulo = " ".join(str(d.get("titulo") or "").split())[:200]
    if not titulo:
        return jsonify(ok=False, erro="Informe o título."), 400
    try:
        cat_id = int(d.get("categoria") or 0)
    except (TypeError, ValueError):
        cat_id = 0
    uid, unome = _usuario()
    conn, cur = _conexao()
    try:
        cur.execute("SELECT Nome FROM treinamento_categoria WHERE CategoriaID = %s", (cat_id,))
        cat = cur.fetchone()
        if not cat:
            return jsonify(ok=False, erro="Escolha a categoria."), 400
        ext = os.path.splitext(info["nome"])[1].lower()
        base = f"{_slug(titulo)}_{secrets.token_hex(4)}"
        final = base + ext
        os.replace(caminho, os.path.join(_pasta(), final))
        capa_nome = _gravar_capa(d.get("capa"), base)
        cur.execute("""INSERT INTO treinamento_video (CategoriaID, Titulo, Descricao, Arquivo, Capa, NomeOriginal,
                              Tamanho, DuracaoSeg, Ordem, CriadoPor, CriadoPorNome)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (cat_id, titulo, (str(d.get("descricao") or "").strip() or None), final, capa_nome,
                     info["nome"], info["tamanho"], _int(d.get("duracao")), _int(d.get("ordem")) or 0, uid, unome))
        vid = cur.lastrowid
        conn.commit()
    finally:
        cur.close()
        conn.close()
    ups.pop(token, None)
    session["treinamento_uploads"] = ups
    _auditar("VIDEO_ENVIADO", f"Portal de treinamento: vídeo '{titulo}' ({info['nome']}, "
                              f"{info['tamanho'] // (1024 * 1024)} MB) em '{cat['Nome']}'.")
    return jsonify(ok=True, id=vid)


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _gravar_capa(data_url, base):
    """Capa = um quadro do vídeo que o navegador tirou (data:image/jpeg;base64,...)."""
    m = re.match(r"data:image/jpeg;base64,([A-Za-z0-9+/=]+)$", str(data_url or ""))
    if not m:
        return None
    try:
        dados = base64.b64decode(m.group(1))
    except Exception:
        return None
    if not dados.startswith(b"\xff\xd8") or len(dados) > 2 * 1024 * 1024:
        return None
    nome = base + "_capa.jpg"
    with open(os.path.join(_pasta(), nome), "wb") as f:
        f.write(dados)
    return nome


@bp.route("/video/<int:video_id>/editar", methods=["POST"])
@login_required
def editar_video(video_id):
    _so_gestor()
    d = request.get_json(silent=True) or {}
    titulo = " ".join(str(d.get("titulo") or "").split())[:200]
    if not titulo:
        return jsonify(ok=False, erro="Informe o título."), 400
    conn, cur = _conexao()
    try:
        cur.execute("SELECT CategoriaID FROM treinamento_categoria WHERE CategoriaID = %s", (_int(d.get("categoria")),))
        if not cur.fetchone():
            return jsonify(ok=False, erro="Escolha a categoria."), 400
        sets, vals = ["Titulo=%s", "Descricao=%s", "CategoriaID=%s", "Ordem=%s"], \
            [titulo, (str(d.get("descricao") or "").strip() or None), _int(d.get("categoria")), _int(d.get("ordem")) or 0]
        capa_nome = _gravar_capa(d.get("capa"), f"{_slug(titulo)}_{secrets.token_hex(4)}") if d.get("capa") else None
        if capa_nome:
            sets.append("Capa=%s")
            vals.append(capa_nome)
        cur.execute(f"UPDATE treinamento_video SET {', '.join(sets)} WHERE VideoID=%s", (*vals, video_id))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    _auditar("VIDEO_EDITADO", f"Portal de treinamento: vídeo {video_id} '{titulo}' editado.")
    return jsonify(ok=True)


@bp.route("/video/<int:video_id>/excluir", methods=["POST"])
@login_required
def excluir_video(video_id):
    _so_gestor()
    conn, cur = _conexao()
    try:
        cur.execute("SELECT Titulo, Arquivo, Capa FROM treinamento_video WHERE VideoID = %s", (video_id,))
        r = cur.fetchone()
        if not r:
            return jsonify(ok=False, erro="Vídeo não encontrado."), 404
        cur.execute("DELETE FROM treinamento_video WHERE VideoID = %s", (video_id,))
        cur.execute("DELETE FROM treinamento_visto WHERE VideoID = %s", (video_id,))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    for nome in (r["Arquivo"], r["Capa"]):
        if nome:
            try:
                os.remove(os.path.join(_pasta(), os.path.basename(nome)))
            except OSError:
                pass
    _auditar("VIDEO_EXCLUIDO", f"Portal de treinamento: vídeo '{r['Titulo']}' excluído.")
    return jsonify(ok=True)
