"""Cobertura do item de agendamento pelo convênio/plano, como o MV confere ao lançar na conta (mesma regra do SGI,
agenda_mv/conv_itens.py):

  1. preço na tabela do convênio/plano: TAB_CONVENIO (preço próprio) ou a regra do plano (EMPRESA_CON_PLA -> ITREGRA ->
     VAL_PRO, CBHPM com porte e UCO), a vigência até a data; sem preço próprio, ser o procedimento de um pacote
     automático do convênio com o pacote na tabela;
  2. sem proibição 'NA' (não autorizado) em PACK_FFCV_PROIBICAO.FNC_FFCV_PROIBICAO ('FC' e 'AG' continuam valendo).
Convênio que não é C/P (SUS) não tem essa tabela no MV: não confere. O procedimento do item é o do item de
agendamento, ou o do exame de imagem/laboratório dele; item sem procedimento fica valendo.
"""
from datetime import datetime

MULTI_EMPRESA = 1
PROIBE = {"NA": "não autorizado pelo convênio"}

_SQL_PRECO = """SELECT cd, ds, vl, hon, ope, cd_gru_fat FROM (
  SELECT x.*, ROW_NUMBER() OVER (PARTITION BY x.cd ORDER BY x.prio, x.dv DESC) AS rn FROM (
    SELECT pf.CD_PRO_FAT AS cd, pf.DS_PRO_FAT AS ds, g.CD_GRU_FAT AS cd_gru_fat, tc.VL_TAB_CONVENIO AS vl, tc.VL_TAB_CONVENIO AS hon, 0 AS ope,
           tc.DT_VIGENCIA AS dv, CASE WHEN tc.CD_CON_PLA IS NOT NULL THEN 0 ELSE 1 END AS prio
      FROM DBAMV.TAB_CONVENIO tc
      JOIN DBAMV.PRO_FAT pf ON pf.CD_PRO_FAT = tc.CD_PRO_FAT AND NVL(pf.SN_ATIVO, 'S') = 'S'
      JOIN DBAMV.GRU_PRO g ON g.CD_GRU_PRO = pf.CD_GRU_PRO
     WHERE tc.CD_CONVENIO = :c AND (tc.CD_CON_PLA = :p OR tc.CD_CON_PLA IS NULL) AND tc.DT_VIGENCIA <= :dt AND NVL(tc.SN_ATIVO, 'S') = 'S'
       AND NVL(tc.CD_MULTI_EMPRESA, :e) = :e AND tc.CD_PRESTADOR IS NULL AND tc.CD_SETOR IS NULL AND NVL(tc.SN_HORARIO_ESPECIAL, 'N') = 'N'
       AND (tc.DT_VIGENCIA_FINAL_CONTRATO IS NULL OR tc.DT_VIGENCIA_FINAL_CONTRATO >= :dt) {filtro}
    UNION ALL
    SELECT r.cd, r.ds, r.cd_gru_fat,
           CASE WHEN r.porte IS NOT NULL THEN (r.vh * r.porte + r.vo * NVL(r.uco, 0)) ELSE r.vt END * r.perc,
           CASE WHEN r.porte IS NOT NULL THEN r.vh * r.porte ELSE r.vh END * r.perc,
           CASE WHEN r.porte IS NOT NULL THEN r.vo * NVL(r.uco, 0) ELSE r.vo END * r.perc,
           r.dv, 2
      FROM (SELECT pf.CD_PRO_FAT AS cd, pf.DS_PRO_FAT AS ds, g.CD_GRU_FAT AS cd_gru_fat, v.VL_TOTAL AS vt, NVL(v.VL_HONORARIO, 0) AS vh, NVL(v.VL_OPERACIONAL, 0) AS vo,
                   NVL(ir.VL_PERCETUAL_PAGO, 100) / 100 AS perc, v.DT_VIGENCIA AS dv,
                   -- tabela CBHPM (TAB_FAT tipo H): o VAL_PRO traz quantas vezes o porte (honorario) e quantas UCO (operacional);
                   -- o valor e o do porte do procedimento e da UCO na tabela, como o MV lanca
                   CASE WHEN t.TP_TAB_FAT = 'H' THEN (SELECT vp.VL_PORTE_MEDICO FROM DBAMV.PORTE_MEDICO_PRO_FAT pm
                                                         JOIN DBAMV.VAL_PORTE_MEDICO vp ON vp.CD_TAB_FAT = pm.CD_TAB_FAT AND vp.CD_PORTE_MEDICO = pm.CD_PORTE_MEDICO AND vp.DT_VIGENCIA <= :dt
                                                        WHERE pm.CD_TAB_FAT = ir.CD_TAB_FAT AND pm.CD_PRO_FAT = pf.CD_PRO_FAT AND pm.DT_VIGENCIA <= :dt
                                                        ORDER BY pm.DT_VIGENCIA DESC, vp.DT_VIGENCIA DESC FETCH FIRST 1 ROWS ONLY) END AS porte,
                   CASE WHEN t.TP_TAB_FAT = 'H' THEN (SELECT u.VL_UCO FROM DBAMV.VAL_UCO u WHERE u.CD_TAB_FAT = ir.CD_TAB_FAT AND u.DT_VIGENCIA <= :dt
                                                        ORDER BY u.DT_VIGENCIA DESC FETCH FIRST 1 ROWS ONLY) END AS uco
              FROM DBAMV.EMPRESA_CON_PLA ec
              JOIN DBAMV.ITREGRA ir ON ir.CD_REGRA = ec.CD_REGRA
              JOIN DBAMV.TAB_FAT t ON t.CD_TAB_FAT = ir.CD_TAB_FAT
              JOIN DBAMV.VAL_PRO v ON v.CD_TAB_FAT = ir.CD_TAB_FAT AND v.DT_VIGENCIA <= :dt
              JOIN DBAMV.PRO_FAT pf ON pf.CD_PRO_FAT = v.CD_PRO_FAT AND pf.CD_GRU_PRO = ir.CD_GRU_PRO AND NVL(pf.SN_ATIVO, 'S') = 'S'
              JOIN DBAMV.GRU_PRO g ON g.CD_GRU_PRO = pf.CD_GRU_PRO
             WHERE ec.CD_CONVENIO = :c AND ec.CD_CON_PLA = :p AND ec.CD_MULTI_EMPRESA = :e {filtro}) r) x)
 WHERE rn = 1 AND vl > 0 ORDER BY ds"""


def _q(cur, sql, **b):
    cur.execute(sql, b)
    cols = [d[0].lower() for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _precos(cur, cd_convenio, cd_con_pla, cds, dt):
    out = {}
    cds = sorted({str(x) for x in cds if x})
    for i in range(0, len(cds), 200):
        lote = cds[i:i + 200]
        b = {"c": int(cd_convenio), "p": int(cd_con_pla or 0), "e": MULTI_EMPRESA, "dt": dt}
        b.update({f"x{k}": x for k, x in enumerate(lote)})
        filtro = "AND pf.CD_PRO_FAT IN (" + ", ".join(f":x{k}" for k in range(len(lote))) + ")"
        for r in _q(cur, _SQL_PRECO.format(filtro=filtro), **b):
            out[r["cd"]] = float(r["vl"] or 0)
    return out


def _procedimentos(cur, cds):
    cds = sorted({int(c) for c in cds if c})
    out = {}
    for i in range(0, len(cds), 500):
        b = {f"i{k}": c for k, c in enumerate(cds[i:i + 500])}
        for r in _q(cur, f"""SELECT ia.CD_ITEM_AGENDAMENTO AS cd, NVL(ia.CD_PRO_FAT, NVL(x.EXA_RX_CD_PRO_FAT, l.CD_PRO_FAT)) AS pf
                                FROM DBAMV.ITEM_AGENDAMENTO ia LEFT JOIN DBAMV.EXA_RX x ON x.CD_EXA_RX = ia.CD_EXA_RX
                                LEFT JOIN DBAMV.EXA_LAB l ON l.CD_EXA_LAB = ia.CD_EXA_LAB
                               WHERE ia.CD_ITEM_AGENDAMENTO IN ({", ".join(":" + k for k in b)})""", **b):
            out[int(r["cd"])] = r["pf"]
    return out


def avaliar(cd_convenio, cd_con_pla, itens, dt=None):
    """{cd_item: {"ok", "motivo", "cd_pro_fat", "vl"}}. itens: [(cd_item, tp)] com tp 'A' (consulta) ou 'E' (exame)."""
    from conexao_mv import get_mv_connection
    dt = dt or datetime.now()
    con = get_mv_connection()
    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [MULTI_EMPRESA])  # a função de proibição lê a empresa da sessão
        tipo = (_q(cur, "SELECT TP_CONVENIO AS t FROM DBAMV.CONVENIO WHERE CD_CONVENIO = :c", c=int(cd_convenio)) or [{}])[0].get("t")
        pfs = _procedimentos(cur, [i for i, _ in itens])
        if tipo not in ("C", "P"):
            return {cd: {"ok": True, "motivo": None, "cd_pro_fat": pfs.get(cd), "vl": None} for cd, _ in itens}
        planos = [int(cd_con_pla)] if cd_con_pla else [r["p"] for r in _q(
            cur, "SELECT CD_CON_PLA AS p FROM DBAMV.CON_PLA WHERE CD_CONVENIO = :c AND SN_ATIVO = 'S'", c=int(cd_convenio))]
        todos = sorted({str(p) for p in pfs.values() if p})
        ok_pf, motivo, valor = set(), {}, {}
        for pla in planos:
            precos = _precos(cur, cd_convenio, pla, todos, dt)
            falta = [pf for pf in todos if pf not in precos]
            for i in range(0, len(falta), 500):  # pacote automático do convênio: o preço vai no pacote
                b = {f"x{k}": v for k, v in enumerate(falta[i:i + 500])}
                pac = _q(cur, f"""SELECT p.CD_PRO_FAT AS pf, p.CD_PRO_FAT_PACOTE AS pct FROM DBAMV.PACOTE p
                                   WHERE p.CD_CONVENIO = :c AND (p.CD_CON_PLA IS NULL OR p.CD_CON_PLA = :p) AND p.SN_AUTOMATICO = 'S'
                                     AND p.CD_MULTI_EMPRESA = :e AND p.DT_VIGENCIA <= :d AND (p.DT_VIGENCIA_FINAL IS NULL OR p.DT_VIGENCIA_FINAL >= TRUNC(:d))
                                     AND p.CD_PRO_FAT IN ({", ".join(":" + k for k in b)})""",
                         c=int(cd_convenio), p=pla, e=MULTI_EMPRESA, d=dt, **b)
                if pac:
                    vpct = _precos(cur, cd_convenio, pla, {x["pct"] for x in pac}, dt)
                    for x in pac:
                        if x["pct"] in vpct and x["pf"] not in precos:
                            precos[x["pf"]] = vpct[x["pct"]]
            for pf in todos:
                if pf in ok_pf:
                    continue
                if pf not in precos:
                    motivo.setdefault(pf, "sem preço na tabela do convênio")
                    continue
                for cd, tp in itens:
                    if pfs.get(cd) != pf:
                        continue
                    pr = (_q(cur, "SELECT DBAMV.PACK_FFCV_PROIBICAO.FNC_FFCV_PROIBICAO(:pf, :c, :p, :t, :d, NULL, NULL, NULL) AS t FROM DUAL",
                             pf=pf, c=int(cd_convenio), p=pla, t=tp, d=dt) or [{}])[0].get("t")
                    if pr in PROIBE:
                        motivo[pf] = PROIBE[pr]
                        break
                else:
                    ok_pf.add(pf)
                    valor[pf] = precos[pf]
        out = {}
        for cd, _ in itens:
            pf = pfs.get(cd)
            if not pf:
                out[cd] = {"ok": True, "motivo": None, "cd_pro_fat": None, "vl": None}
            else:
                out[cd] = {"ok": pf in ok_pf, "motivo": None if pf in ok_pf else motivo.get(pf), "cd_pro_fat": pf, "vl": valor.get(pf)}
        return out
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass
