#!/usr/bin/env python3
"""Valida (gravando de verdade) o cadastro de paciente no MV.

O cadastro grava no registro real de pacientes do hospital via a procedure
oficial DBAMV.PRC_CADASTRA_PACIENTE, que faz commit interno — não há como testar
sem criar o paciente. Este script cria UM paciente com os dados informados e
mostra o cadastro resultante, para conferir a integração de ponta a ponta.

Uso (pede confirmação antes de gravar):

    .venv/bin/python Script/validar_cadastro_paciente_mv.py \\
        --cpf 08159948425 --nome "Rodrigo Bandeira da Silva" \\
        --nascimento 12/08/1989 --sexo M --mae "Ana Lucia ..." \\
        --ddd 81 --celular 985813307

A empresa é fixada em 1 (Max Day) automaticamente. Se o CPF já existir no MV,
não cria: mostra o(s) existente(s).
"""
import argparse
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from dotenv import load_dotenv
load_dotenv(RAIZ / ".env")


def _instant_client():
    if os.environ.get("SGC_IC_REEXEC") == "1":
        return
    from conexao_mv import _resolver_instant_client
    d = _resolver_instant_client(os.getenv("ORACLE_CLIENT_LIB_DIR", "").strip())
    if not d:
        return
    d = str(d)
    if d in [os.path.normpath(x) for x in os.environ.get("LD_LIBRARY_PATH", "").split(":") if x]:
        return
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = f"{d}:{os.environ.get('LD_LIBRARY_PATH','')}".rstrip(":")
    env["SGC_IC_REEXEC"] = "1"
    os.execve(sys.executable, [sys.executable] + sys.argv, env)


_instant_client()


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cpf", required=True)
    ap.add_argument("--nome", required=True)
    ap.add_argument("--nascimento", required=True, help="dd/mm/aaaa")
    ap.add_argument("--sexo", default="", help="M ou F")
    ap.add_argument("--ddd", required=True)
    ap.add_argument("--celular", required=True)
    ap.add_argument("--mae", dest="mae", default=None)
    ap.add_argument("--cep", required=True, help="CEP (endereço vem do ViaCEP)")
    ap.add_argument("--numero", default="")
    ap.add_argument("--endereco", default="", help="opcional; sobrepõe o ViaCEP")
    ap.add_argument("--sim", action="store_true", help="não perguntar, gravar direto")
    a = ap.parse_args()

    # força a gravação neste processo, independente do .env
    os.environ["SGC_CADASTRO_PACIENTE_MV"] = "1"
    from app.utils import mv_cadastro, mv_lookups

    existentes = mv_lookups.paciente_por_cpf(a.cpf)
    if existentes:
        print(f"CPF {a.cpf} JA existe no MV - nao vou criar de novo:")
        for e in existentes:
            print(f"   {e['PacienteID']}  {e['PacienteNome']}")
        return 1

    print("Vai CRIAR este paciente no MV (producao):")
    print(f"   Nome ......: {a.nome}")
    print(f"   CPF .......: {a.cpf}")
    print(f"   Nascimento : {a.nascimento}")
    print(f"   Sexo ......: {a.sexo or '-'}")
    print(f"   Mae .......: {a.mae or '-'}")
    print(f"   Telefone ..: ({a.ddd}) {a.celular}")
    print(f"   Empresa ...: 1 (Max Day)")
    if not a.sim:
        if input("\nConfirmar gravacao? (digite SIM): ").strip().upper() != "SIM":
            print("Cancelado. Nada foi gravado.")
            return 1

    # Endereço pelo ViaCEP (mesma fonte da tela)
    import json as _json, urllib.request as _url
    end = {"endereco": a.endereco, "bairro": "", "ibge": ""}
    cep = "".join(c for c in a.cep if c.isdigit())
    try:
        with _url.urlopen(f"https://viacep.com.br/ws/{cep}/json/", timeout=8) as r:
            v = _json.load(r)
        if not v.get("erro"):
            end["endereco"] = a.endereco or (v.get("logradouro") or "").upper()
            end["bairro"] = (v.get("bairro") or "").upper()
            end["ibge"] = v.get("ibge") or ""
            print(f"   Endereco ..: {end['endereco']}, {a.numero or 's/n'} - {end['bairro']} ({v.get('localidade')}/{v.get('uf')})")
    except Exception as e:
        print(f"   (ViaCEP falhou: {e})")

    dados = {"cpf": a.cpf, "nome": a.nome, "nascimento": a.nascimento,
             "sexo": a.sexo, "mae": a.mae, "ddd": a.ddd, "celular": a.celular,
             "cep": cep, "endereco": end["endereco"], "numero": a.numero,
             "bairro": end["bairro"], "ibge": end["ibge"]}
    pac, erro = mv_cadastro.registrar(dados)
    if erro:
        print(f"\nFALHOU: {erro}")
        return 1

    print(f"\nGRAVADO. Codigo MV: {pac.get('cd_paciente')}")
    det = mv_lookups.paciente_detalhe(pac.get("cd_paciente"))
    if det:
        print("Cadastro conferido no MV:")
        for k, v in det.items():
            print(f"   {k:<14} {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
