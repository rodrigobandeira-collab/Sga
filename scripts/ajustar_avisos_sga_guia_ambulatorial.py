"""Deixa os avisos criados pelo SGA iguais aos do NEOH: ambulatorial + guia com item.

Sem guia, o aviso não aparece na Central de Guias do MV e a recepção não consegue
vincular o atendimento (caso ABIDENEGO, aviso 24028, em 15/10/2026). O NEOH cria,
para cada aviso, uma GUIA de procedimento ('P', pendente) com o paciente e um
IT_GUIA por procedimento (CD_PRO_FAT = CIRURGIA.CD_PRO_FAT — 3.589 de 3.589 itens
de 60 dias seguem essa regra), e marca o aviso como ambulatorial (363 de 399 avisos
de oftalmologia).

Avisos tratados: os da tabela local avisos_sga (criados pelo SGA).
    .venv/bin/python scripts/ajustar_avisos_sga_guia_ambulatorial.py            # mostra
    .venv/bin/python scripts/ajustar_avisos_sga_guia_ambulatorial.py --executar # grava
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from app.utils import painel_cirurgias  # noqa: E402
from app.utils.mv_aviso_cirurgia import garantir_guia  # noqa: E402
from conexao_mv import get_mv_connection  # noqa: E402


def main(executar):
    avisos = sorted(painel_cirurgias.avisos_do_sga())
    with get_mv_connection() as con:
        cur = con.cursor()
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])
        for cd in avisos:
            cur.execute("""SELECT NM_PACIENTE, TP_SITUACAO, SN_AMBULATORIAL FROM DBAMV.AVISO_CIRURGIA
                            WHERE CD_AVISO_CIRURGIA = :a""", {"a": cd})
            linha = cur.fetchone()
            if not linha:
                print(f"{cd}: não existe no MV")
                continue
            nome, sit, amb = linha
            if sit in ("C", "R"):
                print(f"{cd} {nome}: {'cancelado' if sit == 'C' else 'realizado'} — não mexo")
                continue
            if amb != "S":
                cur.execute("""UPDATE DBAMV.AVISO_CIRURGIA SET SN_AMBULATORIAL = 'S'
                                WHERE CD_AVISO_CIRURGIA = :a""", {"a": cd})
            guia, itens_novos = garantir_guia(cur, cd)
            # Como o NEOH grava: sem tipo de internação, telefone num campo só (com DDD).
            cur.execute("""UPDATE DBAMV.AVISO_CIRURGIA
                              SET CD_TIPO_INTERNACAO = NULL,
                                  NR_TELEFONE_CONTATO = NR_DDD_TELEFONE_CONTATO || NR_TELEFONE_CONTATO,
                                  NR_DDD_TELEFONE_CONTATO = NULL
                            WHERE CD_AVISO_CIRURGIA = :a
                              AND (CD_TIPO_INTERNACAO IS NOT NULL OR NR_DDD_TELEFONE_CONTATO IS NOT NULL)""",
                        {"a": cd})
            ajustes = cur.rowcount
            # Pré-internação: os avisos ambulatoriais do NEOH não têm. Só desativa a
            # que não foi usada (sem atendimento e sem leito); a usada fica.
            cur.execute("""UPDATE DBAMV.RES_LEI
                              SET SN_ATIVO = 'N', DT_DESATIVACAO = SYSDATE, NM_USUARIO_DESATIVA = 'SGA'
                            WHERE CD_AVISO_CIRURGIA = :a AND NVL(SN_ATIVO, 'S') = 'S'
                              AND CD_ATENDIMENTO IS NULL AND CD_LEITO IS NULL""", {"a": cd})
            pre = cur.rowcount
            print(f"{cd} {nome}: ambulatorial {'(já era)' if amb == 'S' else '(ajustado)'} · "
                  f"guia {guia} · {itens_novos} item(ns) incluído(s)"
                  f"{' · tipo de internação/telefone ajustados' if ajustes else ''}"
                  f"{' · pré-internação desativada' if pre else ''}")
        if executar:
            con.commit()
            print("Gravado.")
        else:
            con.rollback()
            print("Simulação — nada gravado. Rode com --executar.")


if __name__ == "__main__":
    main("--executar" in sys.argv)
