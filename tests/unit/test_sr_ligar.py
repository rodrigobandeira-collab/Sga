"""Saúde Recife: ligar pela carteira a guia sem nº do pedido (candidatas e a regra de uma só)."""
from datetime import datetime

import pytest

from app.utils import sauderecife_auto as sa
from app.utils import sauderecife_portal as sp


class CurFalso:
    """Cursor mínimo: guarda o que foi executado e devolve as linhas programadas por trecho do SQL."""

    def __init__(self, respostas=None):
        self.respostas = respostas or {}
        self.feitos = []
        self._ultimo = []

    def execute(self, sql, params=None):
        self.feitos.append((sql, params))
        self._ultimo = next((v for k, v in self.respostas.items() if k in sql), [])

    def fetchall(self):
        return list(self._ultimo)

    def fetchone(self):
        return self._ultimo[0] if self._ultimo else None


class ConnFalsa:
    def commit(self):
        pass

    def rollback(self):
        pass


def _g(aut, sit, data, tipo="Internação Eletiva"):
    return {"autorizacao": aut, "tipo": tipo, "situacao": sit, "data": datetime.strptime(data, "%d/%m/%Y")}


@pytest.fixture
def portal(monkeypatch):
    guias = {"CART1": [
        _g("1000001", "Solicitado(a) Internação", "01/12/2026"),
        _g("1000002", "Realizado(a)", "02/12/2026"),          # já usada
        _g("1000003", "Cancelado(a)", "02/12/2026"),          # cancelada
        _g("1000004", "Autorizado(a)", "01/01/2026"),         # antiga demais
        _g("1000005", "Autorizado(a)", "03/12/2026"),         # procedimento diferente
        _g("1000006", "Confirmado(a)", "03/12/2026", "Consulta"),
        _g("1000007", "Autorizado(a)", "03/12/2026"),         # já é de outra guia do SGI
    ]}
    procs = {"1000001": ["30101522"], "1000004": ["30101522"], "1000005": ["99999999"], "1000007": ["30101522"]}
    monkeypatch.setattr(sp, "guias_do_beneficiario", lambda c, dias=365, portal=None: guias.get(c, []))
    monkeypatch.setattr(sp, "consultar_guia",
                        lambda a, portal=None: {"situacao": "x", "procedimentos": [{"codigo": c} for c in procs.get(a, [])]})
    monkeypatch.setattr(sa, "_carteira", lambda pid, motivo=None, portal=None: "CART1" if str(pid) == "10" else None)


def test_candidatas_filtra_situacao_data_procedimento_e_dona(portal):
    r = {"SolicitacaoID": "N1", "PacienteID": "10", "Data": datetime(2026, 11, 25)}
    cands = sa._candidatas_portal(CurFalso(), None, r, {"30101522"}, {"1000007"}, {})
    assert [c["autorizacao"] for c in cands] == ["1000001"]


def test_candidatas_sem_carteira_usa_a_do_neoh(portal):
    cur = CurFalso({"Carteirinha:%": []})
    r = {"SolicitacaoID": "N2", "PacienteID": None, "Data": datetime(2026, 11, 25)}
    assert sa._candidatas_portal(cur, None, r, {"30101522"}, set(), {}) is None


def test_ligar_uma_so_grava_e_duas_guias_na_mesma_ficam_para_a_equipe(monkeypatch):
    sem_num = [
        {"SolicitacaoID": "A", "StatusID": 6, "TUSS": "30101522", "PacienteID": "1", "Data": datetime(2026, 12, 1)},
        {"SolicitacaoID": "B", "StatusID": 6, "TUSS": "30306027", "PacienteID": "2", "Data": datetime(2026, 12, 1)},
        {"SolicitacaoID": "C", "StatusID": 6, "TUSS": "30306027", "PacienteID": "2", "Data": datetime(2026, 12, 1)},
    ]
    cands = {"A": [{"autorizacao": "2000001", "tipo": "Exame", "situacao": "Autorizado(a)"}],
             "B": [{"autorizacao": "2000002", "tipo": "Exame", "situacao": "Autorizado(a)"}],
             "C": [{"autorizacao": "2000002", "tipo": "Exame", "situacao": "Autorizado(a)"}]}
    sa._LIGAR_TENTADA.clear()
    monkeypatch.setattr(sa, "_sem_numero", lambda cur: sem_num)
    monkeypatch.setattr(sa, "_candidatas_portal", lambda cur, p, r, alvo, donas, cache: cands[r["SolicitacaoID"]])
    monkeypatch.setattr(sa, "chave", lambda nome: True)
    monkeypatch.setattr(sa, "_usuario_automacao", lambda cur: 1)
    gravadas, registros = [], {}
    from app.utils import operadora
    monkeypatch.setattr(operadora, "salvar", lambda cur, sid, ped, aut, u=None: gravadas.append((sid, ped)))
    monkeypatch.setattr(sa, "_comentar", lambda cur, sid, t: None)
    monkeypatch.setattr(sa, "_registrar", lambda cur, sid, etapa, msg=None, autorizacao=None, guia=None: registros.__setitem__(sid, etapa))
    resumo = {"ligadas": [], "ligar_manual": 0}
    sa._ligar(ConnFalsa(), CurFalso(), None, resumo)
    assert gravadas == [("A", "2000001")]
    assert registros == {"A": "acompanhando", "B": "ligar", "C": "ligar"}
    assert resumo["ligar_manual"] == 2
