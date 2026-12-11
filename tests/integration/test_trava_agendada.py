"""Cirurgia Agendada só sai à mão depois que o aviso foi cancelado no MV (pedido de 11/12/2026)."""
import pytest

pytestmark = pytest.mark.integracao

ADMIN = 1


def _guia_agendada(banco, situacao):
    """Uma guia em Cirurgia Agendada cujo aviso (avisos_sga) está na situação dada na demo."""
    cur = banco.cursor()
    cur.execute("""SELECT a.SolicitacaoID, a.AutorizacaoID, x.CdAviso
                     FROM autorizacao a JOIN avisos_sga x ON x.SolicitacaoID = a.SolicitacaoID
                     JOIN demo_aviso d ON d.CdAviso = x.CdAviso
                    WHERE a.StatusID = 14 AND d.Situacao = %s
                      AND NOT EXISTS (SELECT 1 FROM avisos_sga y JOIN demo_aviso e ON e.CdAviso = y.CdAviso
                                       WHERE y.SolicitacaoID = a.SolicitacaoID AND e.Situacao <> %s)
                    LIMIT 1""", (situacao, situacao))
    linha = cur.fetchone()
    cur.close()
    if not linha:
        pytest.skip(f"Demo sem guia em Cirurgia Agendada com aviso '{situacao}'")
    return linha


def _status(banco, sid):
    banco.commit()
    cur = banco.cursor()
    cur.execute("SELECT StatusID FROM autorizacao WHERE SolicitacaoID = %s", (sid,))
    s = cur.fetchone()[0]
    cur.close()
    return s


def test_aviso_agendado_trava_mover_status(cliente_do_perfil, banco):
    sid, _aid, cd = _guia_agendada(banco, "G")
    r = cliente_do_perfil(ADMIN).post("/mover_status", {"SolicitacaoID": sid, "StatusID": "9"})
    assert r.status == 400
    assert "não está cancelado no MV" in r.texto and str(cd) in r.texto
    assert _status(banco, sid) == 14


def test_aviso_agendado_trava_alterar_status(cliente_do_perfil, banco):
    """O modal antigo posta em /alterar_status com AutorizacaoID: também passa pela trava."""
    sid, aid, _cd = _guia_agendada(banco, "G")
    r = cliente_do_perfil(ADMIN).post("/alterar_status", {"AutorizacaoID": str(aid), "StatusID": "9"})
    assert r.status in (302, 303)
    assert _status(banco, sid) == 14


def test_aviso_cancelado_libera(app_demo, banco):
    """Com todos os avisos cancelados no MV a trava não recusa (só a conferência; não move)."""
    sid, _aid, _cd = _guia_agendada(banco, "C")
    from app.utils import fluxo
    cur = banco.cursor(dictionary=True, buffered=True)
    try:
        assert fluxo.trava_manual(cur, sid) is None
    finally:
        cur.close()
