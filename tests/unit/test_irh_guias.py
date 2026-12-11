"""IRH: classificação OPME × medicamento, família da internação e candidatas para ligar guia sem nº."""
from datetime import datetime

from app.utils import irh_guias as ig


class PortalFalso:
    def __init__(self, opmes):
        self.opmes = opmes

    def _get(self, url):
        return self.opmes.get(url.rsplit("/", 1)[-1])


def _h(num, tipo, sit="EM_ANALISE", data="2026-12-01T10:00:00", benef="B1", cpf="111"):
    return {"numeroGuia": num, "idGuia": f"id{num}", "tipoGuia": tipo, "situacaoAtual": sit, "data": data,
            "codBeneficiario": benef, "cpfBeneficiario": cpf}


def test_classifica_medicamento_e_misto():
    med = {"opmeSolicitadas": [{"descricaoProcedimento": "SUPRAHYAL DUO 10MG/ML SOL.INJ.SER.2,5ML", "codigoTabela": "19"}]}
    mat = {"opmeSolicitadas": [{"descricaoProcedimento": "KIT CANULA HERNIATOME", "codigoTabela": "19"}]}
    misto = {"opmeSolicitadas": mat["opmeSolicitadas"] + med["opmeSolicitadas"]}
    assert ig.classificar_opme(med) == (ig.MEDICAMENTO, False)
    assert ig.classificar_opme(mat) == (ig.OPME, False)
    assert ig.classificar_opme(misto) == (ig.OPME, True)


def test_familia_liga_e_alerta():
    inter = _h("100", "SOLICITACAO_INTERNACAO")
    opme_ok = _h("101", "SOLICITACAO_DE_OPME", data="2026-12-01T10:05:00")
    med_sem_num = _h("102", "SOLICITACAO_DE_OPME", data="2026-12-01T10:07:00")
    de_outra = _h("103", "SOLICITACAO_DE_OPME", data="2026-12-01T10:09:00")
    p = PortalFalso({
        "id101": {"numeroGuiaPrincipal": "100", "opmeSolicitadas": [{"descricaoProcedimento": "CATETER X"}]},
        "id102": {"numeroGuiaPrincipal": None, "opmeSolicitadas": [{"descricaoProcedimento": "SUPRAHYAL DUO 10MG/ML"}]},
        "id103": {"numeroGuiaPrincipal": "999", "opmeSolicitadas": [{"descricaoProcedimento": "PARAFUSO"}]},
    })
    lista = [inter, opme_ok, med_sem_num, de_outra]
    por_num = {x["numeroGuia"]: x for x in lista}
    fam = ig.familia(p, inter, por_num, {"B1": lista}, {"guiasReferenciadas": []})
    tipos = {g["guia"]: g["tipo"] for g in fam}
    assert tipos == {"100": ig.INTERNACAO, "101": ig.OPME, "102": ig.MEDICAMENTO}
    alerta = {g["guia"]: g["alerta"] for g in fam}
    assert alerta["101"] is None
    assert "sem o nº da guia de internação 100" in alerta["102"]
    assert [g["guia"] for g in ig.pendentes_da_familia(fam)] == ["101", "102"]


def test_candidatas_cpf_tuss_e_dona():
    lista = [_h("200", "SOLICITACAO_INTERNACAO", cpf="123.456.789-00"),
             _h("201", "SOLICITACAO_INTERNACAO", cpf="123.456.789-00", sit="CANCELADA"),
             _h("202", "SOLICITACAO_INTERNACAO", cpf="999"),
             _h("203", "SOLICITACAO_INTERNACAO", cpf="123.456.789-00")]
    codigos = {"id200": {"30101010"}, "id201": {"30101010"}, "id202": {"30101010"}, "id203": {"40000000"}}
    sol = {"SolicitacaoID": "N1", "Data": datetime(2026, 11, 28), "TUSS": {"30101010"},
           "CPF": {"12345678900"}, "Carteira": set()}
    achou = ig.candidatas(None, sol, lista, lambda x: codigos[x["idGuia"]], set())
    assert [x["numeroGuia"] for x in achou] == ["200"]
    assert ig.candidatas(None, sol, lista, lambda x: codigos[x["idGuia"]], {"200"}) == []
