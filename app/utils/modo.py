"""Modo de trabalho: Cirurgias ou Exames.

Não são duas telas, são dois contextos. O menu, o painel e o painel por etapa
respondem ao modo ativo; quem tem acesso aos dois módulos troca de um para o
outro, quem tem só um nunca vê o alternador.

O modo mora na sessão (`modo_exames`), como já estava em exames.entrar_modo.
O que faltava era o resto do sistema enxergar essa chave: o painel tinha um
alternador de escopo próprio, guardado noutro cookie, que podia ficar em
Exames enquanto o menu mostrava Cirurgias.

Módulo do banco por modo:
    cirurgia -> "Solicitacao"
    exames   -> "Exames"
"""
from flask import session

from app.utils.database import get_mysql_connection

MODOS = {
    "cirurgia": {"slug": "cirurgia", "label": "Cirurgias", "modulo": "Solicitacao"},
    "exames": {"slug": "exames", "label": "Exames", "modulo": "Exames"},
}

CHAVE_SESSAO = "modo_exames"


def modulos_do_usuario():
    """Módulos do perfil, reaproveitando o cache que perfil_required monta.

    Mesma chave de cache do decorator (`perfil_<id>_modulos`), de propósito:
    duas listas do mesmo dado poderiam divergir depois de uma troca de perfil.
    """
    perfil_id = session.get("perfil_id")
    if not perfil_id:
        return []

    cache = session.get("modulos_permitidos_cache", {})
    chave = f"perfil_{perfil_id}_modulos"
    if chave in cache:
        return cache[chave]

    conn = cur = None
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True, buffered=True)
        cur.execute("SELECT Modulo FROM perfil_modulo WHERE PerfilID = %s", (perfil_id,))
        modulos = sorted({r["Modulo"] for r in cur.fetchall()})
    except Exception as e:
        print(f"[MODO] Falha ao ler módulos do perfil {perfil_id}: {e}")
        return []
    finally:
        for obj in (cur, conn):
            try:
                if obj:
                    obj.close()
            except Exception:
                pass

    cache[chave] = modulos
    session["modulos_permitidos_cache"] = cache
    session.modified = True
    return modulos


def modos_disponiveis():
    """Modos que este usuário pode usar, na ordem cirurgia → exames."""
    modulos = modulos_do_usuario()
    return [m for m in MODOS.values() if m["modulo"] in modulos]


def pode_trocar_modo():
    return len(modos_disponiveis()) > 1


def modo_atual():
    """Modo ativo, sempre um que o usuário realmente possa usar.

    Sem isto, um usuário só de Exames que tivesse `modo_exames` ausente veria o
    menu de cirurgias inteiro e tomaria 'sem permissão' em cada clique.
    """
    disponiveis = modos_disponiveis()
    if not disponiveis:
        return "cirurgia"          # sem módulo nenhum: o padrão histórico

    escolhido = "exames" if session.get(CHAVE_SESSAO) else "cirurgia"
    slugs = [m["slug"] for m in disponiveis]
    return escolhido if escolhido in slugs else slugs[0]


def definir_modo(slug):
    """Troca o modo, se o usuário tiver acesso a ele. Devolve o modo final."""
    if slug in [m["slug"] for m in modos_disponiveis()]:
        if slug == "exames":
            session[CHAVE_SESSAO] = True
        else:
            session.pop(CHAVE_SESSAO, None)
        session.modified = True
    return modo_atual()


def em_exames():
    return modo_atual() == "exames"
