"""Orçamento do Geral particular: o que só a impressão usa.

O MV guarda o orçamento (itens, total, observação), mas não o que a folha que
vai para o paciente precisa dizer: tipo de anestesia, regime (Day Clinic,
pernoite, diária), quanto tempo de sala está incluso e os itens incluídos
combinados (ex.: "1 BRIDION, 1 BIS, 2 IOBANS"). Isso mora aqui, por orçamento.

As parcelas no cartão saem do valor à vista com a taxa da maquininha embutida
(valor / (1 - taxa)), truncado no centavo — é a conta da planilha que a
Central usava.
"""
from datetime import datetime
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP

from app.utils.database import get_mysql_connection

ANESTESIAS = ["GERAL", "SEDAÇÃO", "RAQUIDIANA", "PERIDURAL", "BLOQUEIO",
              "LOCAL", "LOCAL + SEDAÇÃO", "RAQUI + SEDAÇÃO"]
REGIMES = [("AMBULATORIAL", "Ambulatorial"), ("DAY_CLINIC", "Day Clinic"), ("PERNOITE", "Pernoite"), ("DIARIA", "Diária")]
REGIME_TEXTO = {
    "AMBULATORIAL": "Ambulatorial (sem internação: alta logo após o procedimento e a recuperação)",
    "DAY_CLINIC": "Day Clinic (período compreendido entre 07:00 e 19:00 horas)",
    "PERNOITE": "Pernoite (alta até 07:00 do dia seguinte)",
    "DIARIA": "Diária (alta até 16:00 do dia seguinte)",
}
HORAS_SALA_PADRAO = 2

# (rótulo, nº de parcelas, taxa %): débito e crédito em 1x a 10x. Tabela da
# máquina Lucree (MAX DAY CARE LTDA, juros por conta do cliente), a mesma do
# caixa do Max (agenda_mv/cartao_juros.py). Antes estava a tabela do modelo em
# PDF (0,49 / 1,99 / 3,99...), que dava valores menores que o da maquininha.
TAXAS_CARTAO = [("Débito", 1, "1.46"), ("1x", 1, "5.46"),
                ("2x", 2, "6.80"), ("3x", 3, "7.40"), ("4x", 4, "8.00"),
                ("5x", 5, "8.60"), ("6x", 6, "9.20"),
                ("7x", 7, "11.13"), ("8x", 8, "11.73"), ("9x", 9, "12.33"), ("10x", 10, "12.93")]

VALOR_HORA_EXCEDENTE = Decimal("800")
TAXA_CANCELAMENTO_PCT = 30
REFEICAO_OPCIONAL = Decimal("85")
EMPRESA = {
    "razao": "MAX DAY HOSPITAL LTDA", "cnpj": "02.434.658/0001-37",
    "telefone": "81 2011-4050", "instagram": "@maxdayhospital", "site": "maxdayhospital.com",
    "endereco": "Shopping RioMar, loja 201 · Av. República do Líbano, 251 · Pina · Recife-PE · 51110-160",
    "banco": "Bradesco", "agencia": "6342", "conta": "58824-5", "pix": "02.434.658/0001-37 (CNPJ)",
    "whatsapp": "81 9 7340-7500",
}

_PRONTO = False


def garantir(cur=None):
    global _PRONTO
    if _PRONTO:
        return
    proprio = cur is None
    if proprio:
        conn = get_mysql_connection()
        cur = conn.cursor()
    try:
        cur.execute("""CREATE TABLE IF NOT EXISTS orcamento_geral_impressao (
            NumeroMV      INT NOT NULL PRIMARY KEY,
            Procedimento  VARCHAR(255) NULL,
            Anestesia     VARCHAR(40) NULL,
            Regime        VARCHAR(20) NULL,
            HorasSala     TINYINT NULL,
            Inclusos      VARCHAR(600) NULL,
            AtualizadoEm  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            AtualizadoPor VARCHAR(150) NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
        if proprio:
            conn.commit()
        _PRONTO = True
    finally:
        if proprio:
            cur.close()
            conn.close()


def do_form(f):
    """Campos imp_* do formulário → dict para gravar (e para reexibir)."""
    g = lambda k: " ".join(str(f.get(k) or "").split())
    horas = g("imp_horas")
    regime = g("imp_regime")
    return {
        "Procedimento": g("imp_procedimento").upper()[:255] or None,
        "Anestesia": g("imp_anestesia").upper()[:40] or None,
        "Regime": regime if regime in dict(REGIMES) else "DAY_CLINIC",
        "HorasSala": max(1, min(int(horas), 24)) if horas.isdigit() else HORAS_SALA_PADRAO,
        "Inclusos": g("imp_inclusos").upper()[:600] or None,
    }


def salvar(numero, f, usuario=None):
    garantir()
    d = do_form(f)
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("""REPLACE INTO orcamento_geral_impressao
                           (NumeroMV, Procedimento, Anestesia, Regime, HorasSala, Inclusos, AtualizadoEm, AtualizadoPor)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                    (int(numero), d["Procedimento"], d["Anestesia"], d["Regime"], d["HorasSala"],
                     d["Inclusos"], datetime.now(), (usuario or "")[:150] or None))
        conn.commit()
    finally:
        cur.close()
        conn.close()


def ler(numero):
    garantir()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT * FROM orcamento_geral_impressao WHERE NumeroMV = %s", (int(numero),))
        return cur.fetchone() or {}
    finally:
        cur.close()
        conn.close()


def para_form(numero):
    """Gravado → campos imp_* do formulário (edição)."""
    r = ler(numero) if numero else {}
    return {"imp_procedimento": r.get("Procedimento") or "", "imp_anestesia": r.get("Anestesia") or "",
            "imp_regime": r.get("Regime") or "DAY_CLINIC",
            "imp_horas": str(r.get("HorasSala") or HORAS_SALA_PADRAO), "imp_inclusos": r.get("Inclusos") or ""}


def _trunc(v):
    return v.quantize(Decimal("0.01"), rounding=ROUND_DOWN)


def parcelas_cartao(total):
    """[(rótulo, valor da parcela, total no cartão)] a partir do valor à vista."""
    # Conta igual à do simulador da Lucree (e do caixa): em centavos com duas
    # casas a mais, arredondando; o valor mostrado é truncado no centavo.
    cent = (Decimal(str(total or 0)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    linhas = []
    for rot, n, taxa in TAXAS_CARTAO:
        trans = (cent / (1 - Decimal(taxa) / 100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        parc = (trans / n).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        linhas.append((rot, _trunc(parc / 100), _trunc(trans / 100)))
    return linhas


_UNI = ["", "UM", "DOIS", "TRÊS", "QUATRO", "CINCO", "SEIS", "SETE", "OITO", "NOVE", "DEZ",
        "ONZE", "DOZE", "TREZE", "QUATORZE", "QUINZE", "DEZESSEIS", "DEZESSETE", "DEZOITO", "DEZENOVE"]
_DEZ = ["", "", "VINTE", "TRINTA", "QUARENTA", "CINQUENTA", "SESSENTA", "SETENTA", "OITENTA", "NOVENTA"]
_CEN = ["", "CENTO", "DUZENTOS", "TREZENTOS", "QUATROCENTOS", "QUINHENTOS", "SEISCENTOS",
        "SETECENTOS", "OITOCENTOS", "NOVECENTOS"]


def _ate_mil(n):
    if n == 0:
        return ""
    if n == 100:
        return "CEM"
    c, r = divmod(n, 100)
    partes = [_CEN[c]] if c else []
    if r:
        if r < 20:
            partes.append(_UNI[r])
        else:
            d, u = divmod(r, 10)
            partes.append(_DEZ[d] + (f" E {_UNI[u]}" if u else ""))
    return " E ".join(partes)


def _inteiro(n):
    if n == 0:
        return "ZERO"
    grupos = []
    for nome_s, nome_p in (("", ""), ("MIL", "MIL"), ("MILHÃO", "MILHÕES"), ("BILHÃO", "BILHÕES")):
        n, g = divmod(n, 1000)
        grupos.append((g, nome_s, nome_p))
        if not n:
            break
    partes = []
    for i, (g, s, p) in reversed(list(enumerate(grupos))):
        if not g:
            continue
        if i == 1 and g == 1:
            partes.append("MIL")
        else:
            partes.append(_ate_mil(g) + (f" {s if g == 1 else p}" if s else ""))
    # "MIL E DUZENTOS", "DOIS MIL E CINQUENTA"; "MIL DUZENTOS E TRINTA" fica sem o E.
    if len(partes) > 1:
        ultimo = grupos[0][0]
        if ultimo and (ultimo < 100 or ultimo % 100 == 0):
            return " ".join(partes[:-1]) + " E " + partes[-1]
    return " ".join(partes)


def por_extenso(valor):
    """9200 → 'NOVE MIL E DUZENTOS REAIS'."""
    v = Decimal(str(valor or 0)).quantize(Decimal("0.01"))
    reais, cent = int(v), int((v - int(v)) * 100)
    partes = []
    if reais:
        sufixo = "REAL" if reais == 1 else ("DE REAIS" if reais % 1_000_000 == 0 else "REAIS")
        partes.append(f"{_inteiro(reais)} {sufixo}")
    if cent:
        partes.append(f"{_inteiro(cent)} {'CENTAVO' if cent == 1 else 'CENTAVOS'}")
    return " E ".join(partes) or "ZERO REAIS"
