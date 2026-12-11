"""Tela inicial escolhida pelo usuário (Minha conta).

Depois do login o sistema vai para core.index, que abria a primeira tela que o
perfil libera. Quem escolhe uma tela em Minha conta passa a cair nela — se o
perfil ainda a liberar; senão, vale a regra antiga.

A escolha mora em usuarios.TelaInicial (a chave abaixo), criada na primeira vez.
A lista segue os itens do menu lateral (partials/sidebar.html), com o mesmo
rótulo e o mesmo módulo; 'modo' é o módulo do menu (Cirurgias/Exames) que a
tela acende, para o menu abrir no grupo certo.
"""
from app.utils.database import get_mysql_connection

# (chave, rótulo, grupo no seletor, módulos que liberam, url, modo)
TELAS = [
    ("painel", "Painel", "Geral", ("Painel",), "/painel/", None),
    ("agendar_paciente", "Agendar paciente", "Geral", ("Agenda", "Central"), "/agendar-paciente/", None),
    ("solicitacoes", "Solicitações", "Cirurgias", ("Solicitacao",), "/solicitacao", "cirurgia"),
    ("solicitacoes_medico", "Solicitações (médicos vinculados)", "Cirurgias", ("SolicitacoesMedico",), "/secretaria/solicitacoes", "cirurgia"),
    ("fluxo_geral", "Fluxo Geral", "Cirurgias", ("Autorizacao", "AutorizacaoOrientador", "SolicitacoesMedico"), "/fluxo_geral", "cirurgia"),
    ("fluxo_autorizacao", "Fluxo de Autorização", "Cirurgias", ("Autorizacao", "AutorizacaoOrientador"), "/fluxo_autorizacao", "cirurgia"),
    ("agenda", "Agenda", "Cirurgias", ("Agenda",), "/agenda", "cirurgia"),
    ("equipe_cirurgias", "Cirurgias do dia", "Cirurgias", ("EquipeAssistencial",), "/equipe/cirurgias", "cirurgia"),
    ("mapa_cirurgico", "Mapa cirúrgico", "Cirurgias", ("MapaCirurgico",), "/central/cirurgia", "cirurgia"),
    ("centro_cirurgico", "Centro cirúrgico do dia", "Cirurgias", ("CentroCirurgico",), "/central/cirurgia/dia", "cirurgia"),
    ("opme_setor", "Setor de OPME", "Cirurgias", ("OpmeSetor",), "/opme/quadro", "cirurgia"),
    ("opme", "Pedidos de OPME", "Cirurgias", ("Opme",), "/opme/?etapa=abertos", "cirurgia"),
    ("opme_autorizacao", "Autorização de OPME", "Cirurgias", ("Opme", "OpmeSetor"), "/opme/autorizacao", "cirurgia"),
    ("quimio", "Tratamento Quimio Ocular", "Cirurgias", ("QuimioOcular",), "/quimio", "cirurgia"),
    ("exames", "Fila de Exames", "Exames", ("Exames",), "/exames/fila", "exames"),
    ("agendar_exames", "Agendar exames", "Exames", ("Exames",), None, "exames"),
    ("catalogo", "Catálogo de Exames", "Exames", ("Exames",), None, "exames"),
    ("demanda", "Todas as solicitações (exames)", "Exames", ("Exames",), "/exames/demanda", "exames"),
    ("central", "Central de Agendamento", "Exames", ("Central",), "/central/mapa", "exames"),
    ("orcamentos", "Orçamentos", "Outros", ("Orcamentos",), "/orcamento/consulta", None),
    ("creditos", "Créditos (tesouraria)", "Outros", ("Creditos",), "/orcamento/creditos", None),
    ("historico", "Histórico", "Outros", ("Historico",), None, None),
    ("relatorios", "Relatórios", "Outros", ("Relatorios",), None, None),
]
# Telas cujo endereço vem do url_for (não há caminho fixo no menu).
_ENDPOINT = {"painel": "painel.index", "solicitacoes": "solicitacao.solicitacao", "agenda": "agenda.agenda",
             "exames": "exames.fila", "agendar_exames": "exames.fila_agendamento", "catalogo": "exames.catalogo",
             "historico": "historico.historico_geral", "relatorios": "relatorios.index"}

_coluna_ok = False


def _garantir_coluna(cur):
    global _coluna_ok
    if _coluna_ok:
        return
    cur.execute("SHOW COLUMNS FROM usuarios LIKE 'TelaInicial'")
    if not cur.fetchone():
        # Espera curta pelo bloqueio da tabela: uma transação aberta em usuarios
        # não pode deixar o ALTER (e quem vier atrás dele) parado.
        cur.execute("SET SESSION lock_wait_timeout = 5")
        cur.execute("ALTER TABLE usuarios ADD COLUMN TelaInicial VARCHAR(40) NULL")
    _coluna_ok = True


def _url(chave, url):
    if chave in _ENDPOINT:
        from flask import url_for
        try:
            return url_for(_ENDPOINT[chave])
        except Exception:
            pass
    return url


def _modulos_do_perfil(cur, perfil_id):
    if not perfil_id:
        return set()
    cur.execute("SELECT Modulo FROM perfil_modulo WHERE PerfilID = %s", (perfil_id,))
    return {r[0] if not isinstance(r, dict) else r["Modulo"] for r in cur.fetchall()}


def opcoes(perfil_id):
    """Telas que o perfil libera, para o seletor: [{chave, rotulo, grupo}]."""
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        tem = _modulos_do_perfil(cur, perfil_id)
    finally:
        cur.close()
        conn.close()
    return [{"chave": k, "rotulo": r, "grupo": g} for k, r, g, mods, _u, _m in TELAS if tem & set(mods)]


def escolhida(usuario_id):
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        _garantir_coluna(cur)
        cur.execute("SELECT TelaInicial FROM usuarios WHERE UsuarioID = %s", (usuario_id,))
        r = cur.fetchone()
        return (r[0] if r else None) or None
    finally:
        cur.close()
        conn.close()


def salvar(usuario_id, perfil_id, chave):
    """Grava a escolha (vazio = padrão do perfil). Devolve o rótulo, ou None se a tela não vale."""
    chave = (chave or "").strip()
    if chave and chave not in {o["chave"] for o in opcoes(perfil_id)}:
        return None
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        _garantir_coluna(cur)
        cur.execute("UPDATE usuarios SET TelaInicial = %s WHERE UsuarioID = %s", (chave or None, usuario_id))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return next((r for k, r, *_ in TELAS if k == chave), "Padrão do perfil")


def destino(usuario_id, perfil_id):
    """(url, modo) da tela escolhida, se o perfil ainda a libera; senão None."""
    try:
        chave = escolhida(usuario_id)
        if not chave:
            return None
        conn = get_mysql_connection()
        cur = conn.cursor()
        try:
            tem = _modulos_do_perfil(cur, perfil_id)
        finally:
            cur.close()
            conn.close()
        for k, _r, _g, mods, url, modo in TELAS:
            if k == chave and tem & set(mods):
                return _url(k, url), modo
    except Exception as e:
        print(f"[TELA_INICIAL] {e}")
    return None
