"""Menus de etapa (Configurações › Menus e telas) valendo para quem está usando.

Cada menu liga uma tela de autorização a perfis. Desativar o menu, tirar o
perfil dele ou desativar a tela tira a tela de quem tem aquele perfil — no
menu lateral e no acesso direto pela URL — já na próxima página que a pessoa
abrir, sem precisar sair e entrar de novo.

Tela sem nenhum menu cadastrado segue só a regra do módulo, como antes: assim
uma tela nova não some para todo mundo só porque ninguém criou menu para ela.
"""
from functools import wraps

from flask import flash, jsonify, redirect, request, session, url_for

from app.utils.database import get_mysql_connection

# Telas que os menus controlam (TelaSlug) — as quatro de autorização.
TELAS_CONTROLADAS = ("autorizacao", "autorizacao_orientador", "autorizacao_sus", "autorizacao_sus_orientador")


def telas_bloqueadas(perfil_id, cursor=None):
    """Telas controladas que este perfil NÃO pode abrir agora."""
    if not perfil_id:
        return set()
    proprio = cursor is None
    conn = None
    if proprio:
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True)
    try:
        marcas = ", ".join(["%s"] * len(TELAS_CONTROLADAS))
        cursor.execute(f"""
            SELECT m.Tela,
                   MAX(CASE WHEN m.Ativo = 1 AND mep.PerfilID IS NOT NULL THEN 1 ELSE 0 END) AS Liberado
              FROM menu_etapa m
              LEFT JOIN menu_etapa_perfil mep ON mep.MenuID = m.MenuID AND mep.PerfilID = %s
             WHERE m.Tela IN ({marcas})
             GROUP BY m.Tela
        """, (perfil_id, *TELAS_CONTROLADAS))
        bloq = {r["Tela"] for r in cursor.fetchall() if not r["Liberado"]}
        cursor.execute(f"SELECT TelaSlug FROM tela WHERE Ativo = 0 AND TelaSlug IN ({marcas})", TELAS_CONTROLADAS)
        bloq |= {r["TelaSlug"] for r in cursor.fetchall()}
        return bloq
    except Exception as e:
        # Sem as tabelas (instalação antiga) ou erro de banco: não bloqueia —
        # o módulo continua valendo.
        print(f"[MENUS] Falha ao ler menus de etapa: {e}")
        return set()
    finally:
        if proprio:
            cursor.close()
            conn.close()


# Módulo do perfil que abre cada tela controlada (o mesmo do @perfil_required).
MODULO_DA_TELA = {"autorizacao": "Autorizacao", "autorizacao_sus": "Autorizacao",
                  "autorizacao_orientador": "AutorizacaoOrientador",
                  "autorizacao_sus_orientador": "AutorizacaoOrientador"}


def ligar_menus_ganhos(cursor, perfil_id, modulos_ganhos):
    """Ao GANHAR o módulo de uma tela de autorização, põe o perfil no menu dela.

    São duas travas: o módulo (aba Perfis) e o menu (Menus e telas). Marcar só
    o módulo deixava a tela bloqueada — foi o que aconteceu com o perfil
    Autorizador Cirurgias. Só age quando o perfil não está em NENHUM menu da
    tela, e só para módulo recém-ganho: quem tirou o perfil do menu de
    propósito não o vê voltar ao salvar outra coisa no perfil."""
    ganhos = set(modulos_ganhos or ())
    for tela, modulo in MODULO_DA_TELA.items():
        if modulo not in ganhos:
            continue
        cursor.execute("""SELECT 1 FROM menu_etapa m
                            JOIN menu_etapa_perfil mep ON mep.MenuID = m.MenuID
                           WHERE m.Tela = %s AND mep.PerfilID = %s LIMIT 1""", (tela, perfil_id))
        if cursor.fetchone():
            continue
        cursor.execute("""SELECT MenuID FROM menu_etapa WHERE Tela = %s AND Ativo = 1
                           ORDER BY Ordem, MenuID LIMIT 1""", (tela,))
        menu = cursor.fetchone()
        if menu:
            menu_id = menu["MenuID"] if isinstance(menu, dict) else menu[0]
            cursor.execute("INSERT IGNORE INTO menu_etapa_perfil (MenuID, PerfilID) VALUES (%s, %s)",
                           (menu_id, perfil_id))


def menu_required(tela):
    """Bloqueia a rota quando o menu da tela está desativado para o perfil."""
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if tela in telas_bloqueadas(session.get("perfil_id")):
                if request.path.endswith("/contadores") or request.accept_mimetypes.best == "application/json":
                    return jsonify(success=False, error="Menu desativado para o seu perfil."), 403
                flash("Esta tela foi desativada para o seu perfil em Configurações › Menus e telas.", "error")
                return redirect(url_for("core.index"))
            return f(*args, **kwargs)
        return decorated
    return decorator
