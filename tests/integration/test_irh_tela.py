"""Tela OPME e Medicamentos (IRH): abre vazia e com uma família gravada (dados fictícios do Demo)."""
import pytest

pytestmark = pytest.mark.integracao

ADMIN, MEDICO = 1, 7


def test_tela_abre_e_mostra_familia(cliente_do_perfil, banco):
    from app.utils import irh_guias
    cur = banco.cursor()
    irh_guias.garantir(cur)
    cur.execute("""SELECT s.SolicitacaoID FROM solicitacoes s JOIN autorizacao a USING(SolicitacaoID)
                    WHERE a.StatusID NOT IN (15, 16, 37) LIMIT 1""")
    sid = cur.fetchone()[0]
    cur.execute("DELETE FROM irh_guias WHERE SolicitacaoID = %s", (sid,))
    for guia, tipo, alerta in (("9000001", "internacao", None), ("9000002", "opme", None),
                               ("9000003", "medicamento", "Medicamento pedido sem o nº da guia de internação 9000001")):
        cur.execute("""INSERT INTO irh_guias (SolicitacaoID, Guia, Tipo, Situacao, DataPedido, GuiaPrincipal, Itens,
                                              Alerta, AtualizadoEm)
                       VALUES (%s, %s, %s, 'EM_ANALISE', NOW(), NULL, 'item de teste', %s, NOW())""",
                    (sid, guia, tipo, alerta))
    banco.commit()
    try:
        r = cliente_do_perfil(ADMIN).get("/irh/opme-medicamentos?aba=alerta")
        assert r.status == 200
        assert "9000003" in r.texto and "sem o nº da guia de internação" in r.texto
        assert cliente_do_perfil(MEDICO).get("/irh/opme-medicamentos").status in (302, 403)
    finally:
        cur.execute("DELETE FROM irh_guias WHERE SolicitacaoID = %s AND Guia LIKE '900000%%'", (sid,))
        banco.commit()
        cur.close()
