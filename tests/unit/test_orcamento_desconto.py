from decimal import Decimal

from app.routes.orcamento import a_vista, aplicar_desconto, ler_desconto, pct_fmt


def test_desconto_so_a_vista():
    assert ler_desconto("5", "PIX") == (Decimal("5.00"), None)
    assert ler_desconto("10", "Dinheiro")[0] == Decimal("10.00")
    assert ler_desconto("3", "Cartão de débito")[0] == Decimal("3.00")
    assert ler_desconto("5", "Cartão de crédito")[1]
    assert ler_desconto("5", "CARTÃO DE CRÉDITO")[1]
    assert ler_desconto("5", "Boleto")[1]
    assert ler_desconto("5", "")[1]
    assert a_vista("pix") and not a_vista(None)


def test_desconto_faixa():
    assert ler_desconto("", "Boleto") == (None, None)
    assert ler_desconto("0", "Boleto") == (None, None)
    assert ler_desconto("11", "PIX")[1]
    assert ler_desconto("0.5", "PIX")[1]
    assert ler_desconto("abc", "PIX")[1]
    assert ler_desconto("2,5", "PIX")[1]
    assert ler_desconto("100", "PIX")[1]
    assert ler_desconto("7%", "PIX")[0] == Decimal("7.00")


def test_valor_liquido():
    assert aplicar_desconto(Decimal("5600"), Decimal("10")) == (Decimal("560.00"), Decimal("5040.00"))
    assert aplicar_desconto(Decimal("1718.35"), Decimal("3")) == (Decimal("51.55"), Decimal("1666.80"))
    assert aplicar_desconto(5600, None) == (Decimal("0.00"), Decimal("5600"))
    assert pct_fmt(Decimal("5.00")) == "5%" and pct_fmt(Decimal("2.50")) == "2,5%"


def test_linha_do_desconto_na_observacao():
    from app.routes.orcamento import obs_com_desconto, obs_sem_desconto
    o = obs_com_desconto("PACIENTE PREFERE MANHA", Decimal("5"), Decimal("5600"))
    assert o == ("PACIENTE PREFERE MANHA\n[SGI] Desconto à vista 5% (vale só se aprovado no SGI): valor sem desconto R$ 5.600,00, "
                 "desconto - R$ 280,00, total com desconto R$ 5.320,00")
    # refazer não duplica; tirar o desconto apaga a linha
    o2 = obs_com_desconto(o, Decimal("10"), Decimal("5600"))
    assert o2.count("[SGI]") == 1 and "R$ 5.040,00" in o2
    assert obs_com_desconto(o2, None, Decimal("5600")) == "PACIENTE PREFERE MANHA"
    assert obs_sem_desconto(o2) == "PACIENTE PREFERE MANHA"
    assert obs_com_desconto("", None, 0) is None
    assert obs_com_desconto("", Decimal("3"), Decimal("100")).startswith("[SGI]")
    assert len(obs_com_desconto("X" * 1000, Decimal("5"), Decimal("5600"))) <= 1000
