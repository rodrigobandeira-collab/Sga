"""Cadastro de paciente no MV (Oracle DBAMV) — ESCRITA em produção.

DESLIGADO por padrão. Grava no registro real de pacientes do hospital, então só
liga com SGC_CADASTRO_PACIENTE_MV=1 no .env, depois de um teste combinado.
Enquanto desligado, `registrar` valida tudo e devolve o que gravaria, mas NÃO
grava — a tela funciona ponta a ponta sem tocar na produção.

Usa DBAMV.PKG_PACIENTE.PERSISTIRPACIENTE — a rotina que o próprio MV usa para
gravar paciente (não um INSERT direto). Ela valida os campos obrigatórios e
preenche DT_CADASTRO_MANUAL; a PRC_CADASTRA_PACIENTE deixava esse campo nulo e
o INSERT falhava com ORA-01400 (neste MV a coluna é NOT NULL sem default).

A equipe informa nome, nascimento, sexo, telefone, e-mail, nome da mãe e endereço (CEP
+ logradouro; a cidade é resolvida pelo IBGE que o ViaCEP traz). O resto que é
obrigatório para o MV mas não é decisão do usuário vai com valor padrão: situação
'N', empresa 1 (Max Day), país Brasil, data de cadastro e data de cadastro manual
= agora. A checagem de CPF duplicado é da aplicação — o MV não tem índice único
de CPF (já há repetidos lá).
"""
import os
import re
import unicodedata
from datetime import datetime


def habilitado() -> bool:
    return (os.getenv("SGC_CADASTRO_PACIENTE_MV", "0").strip().lower()
            in ("1", "true", "sim", "on"))


def _so_digitos(t):
    return re.sub(r"\D", "", t or "")


def _nome_mv(t):
    """Nome no padrão do MV: maiúsculo, sem acento e só letras, números e espaço.

    O PKG_PACIENTE recusa qualquer outro caractere (isNomeValido:
    '^[A-Za-z0-9[:space:]]+$') — "José" dava ORA-20008, que o MV ainda mostra
    com o texto errado ("O Código do paciente informado não existe", a tradução
    MSG_2 é a mesma para várias mensagens). Ç vira C, apóstrofo e hífen viram espaço.
    """
    t = unicodedata.normalize("NFD", (t or "").upper())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^A-Z0-9\s]", " ", t)
    return " ".join(t.split())


def _valida(dados):
    """Devolve (limpos, erro). Erro preenchido = não passa."""
    nome = _nome_mv(dados.get("nome"))
    if len(nome) < 5 or " " not in nome:
        return None, "Informe o nome completo do paciente."

    nasc = (dados.get("nascimento") or "").strip()
    try:
        # aceita dd/mm/aaaa (o que a tela envia)
        dt = datetime.strptime(nasc, "%d/%m/%Y")
    except ValueError:
        return None, "Data de nascimento inválida (use dd/mm/aaaa)."
    if dt > datetime.now():
        return None, "Data de nascimento no futuro."

    sexo = (dados.get("sexo") or "").strip().upper()[:1]
    if sexo not in ("M", "F"):
        return None, "Informe o sexo (obrigatório)."

    cpf = _so_digitos(dados.get("cpf"))
    if cpf and len(cpf) != 11:
        return None, "CPF deve ter 11 dígitos."

    ddd = _so_digitos(dados.get("ddd"))
    cel = _so_digitos(dados.get("celular"))
    if len(ddd) != 2 or len(cel) < 8:
        return None, "Telefone é obrigatório (DDD com 2 dígitos e número com 8 ou 9)."

    # E-mail: o aviso de cirurgia do MV não aceita paciente sem e-mail de
    # contato; cadastrar sem ele só adiaria o problema para o agendamento.
    email = (dados.get("email") or "").strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(email) > 100:
        return None, "Informe um e-mail válido (obrigatório para o aviso de cirurgia)."

    mae = _nome_mv(dados.get("mae"))
    if len(mae) < 5 or " " not in mae:
        return None, "Nome da mãe é obrigatório (nome completo)."

    cep = _so_digitos(dados.get("cep"))
    if len(cep) != 8:
        return None, "CEP é obrigatório (8 dígitos)."

    endereco = (dados.get("endereco") or "").strip().upper()
    if len(endereco) < 3:
        return None, "Endereço é obrigatório."

    return {
        "nome": nome,
        "nascimento": dt,
        "sexo": sexo,
        "cpf": cpf or None,
        "mae": mae,
        "ddd": ddd,
        "celular": cel[:9],
        "email": email,
        "cep": cep,
        "endereco": endereco,
        "numero": (_so_digitos(dados.get("numero")) or None),
        "bairro": (dados.get("bairro") or "").strip().upper() or None,
        "ibge": _so_digitos(dados.get("ibge")) or None,
    }, None


def registrar(dados):
    """Cadastra o paciente no MV. Devolve (paciente, erro).

    paciente preenchido = gravado (ou, com escrita desligada, simulado):
      {"cd_paciente": <id ou None>, "gravado": bool, "aviso": str}
    """
    limpos, erro = _valida(dados)
    if erro:
        return None, erro

    if not habilitado():
        # Tela pronta, produção intacta. Deixa claro que não gravou.
        return {
            "cd_paciente": None,
            "gravado": False,
            "aviso": "Cadastro validado, mas a gravação no MV está desligada "
                     "(SGC_CADASTRO_PACIENTE_MV=0). Nada foi gravado.",
        }, None

    try:
        from conexao_mv import get_mv_connection
    except Exception as e:
        return None, f"MV indisponível: {e}"

    try:
        conn = get_mv_connection()
    except Exception as e:
        return None, f"Sem conexão com o MV: {e}"

    from datetime import datetime as _dt

    try:
        with conn.cursor() as cur:
            # A empresa da sessão vem vazia numa conexão de fora do MV. Fixa a
            # empresa 1 (Max Day), como no atendimento normal.
            cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])

            # Gera o código pela sequência oficial e o passa: a rotina usa
            # Nvl(pcdPaciente, seq_paciente.NEXTVAL), então sabemos o CD_PACIENTE
            # sem depender de um parâmetro de saída (que ela não tem).
            cur.execute("SELECT DBAMV.SEQ_PACIENTE.NEXTVAL FROM DUAL")
            cd = int(cur.fetchone()[0])

            # Cidade do endereço, resolvida pelo IBGE que o ViaCEP trouxe.
            from app.utils import mv_lookups as _lk
            cd_cidade = _lk.cidade_por_ibge(limpos["ibge"]) if limpos.get("ibge") else None

            agora = _dt.now()
            # PKG_PACIENTE.PERSISTIRPACIENTE é a rotina que o próprio MV usa para
            # gravar paciente: valida os campos obrigatórios (VALIDACAMPOSOBRIGATORIOS)
            # e preenche DT_CADASTRO_MANUAL — o campo que a PRC_CADASTRA_PACIENTE
            # deixava nulo e fazia o INSERT falhar (ORA-01400). Os obrigatórios
            # (situação, empresa, datas) vão com valor padrão, sem escolha do
            # usuário; a equipe só informa nome, nascimento, sexo e telefone.
            cur.callproc("DBAMV.PKG_PACIENTE.PERSISTIRPACIENTE", keyword_parameters={
                "PCDPACIENTE": cd,
                "TP_SITUACAO": "N",
                "CD_MULTI_EMPRESA": 1,
                "DT_CADASTRO": agora,
                "DT_CADASTRO_MANUAL": agora,
                "NM_PACIENTE": limpos["nome"],
                "TP_SEXO": limpos["sexo"],
                "DT_NASCIMENTO": limpos["nascimento"],
                "NR_CPF": limpos["cpf"],
                "NM_MAE": limpos["mae"],
                "NR_DDD_CELULAR": int(limpos["ddd"]) if limpos["ddd"] else None,
                "NR_CELULAR": limpos["celular"],
                "EMAIL": limpos["email"],
                # Endereço (o MV grava junto no mesmo PERSISTIRPACIENTE):
                "NR_CEP": limpos["cep"],
                "DS_ENDERECO": limpos["endereco"],
                "NR_ENDERECO": int(limpos["numero"]) if limpos["numero"] else None,
                "NM_BAIRRO": limpos["bairro"],
                "CD_CIDADE": cd_cidade,
                "CD_PAIS": 76,  # Brasil
            })

            # persistirPaciente grava o endereço só nas colunas da própria
            # PACIENTE; a tela do MV e as guias leem de ENDERECO_PACIENTE. Então
            # grava também lá, com a mesma rotina do MV, marcando como endereço
            # residencial (R) e padrão (S).
            # CD_ENDERECO_PACIENTE fica NULL de propósito: a rotina só INSERE um
            # endereço novo quando ele é nulo (gera a sequência sozinha); com um
            # código, ela tenta ATUALIZAR um endereço que não existe e dá
            # ORA-20997 "Endereço informado não existe".
            cur.callproc("DBAMV.PKG_PACIENTE.PERSISTIRENDERECOPACIENTE", keyword_parameters={
                "CD_PACIENTE": cd,
                "NR_CEP": limpos["cep"],
                "DS_ENDERECO": limpos["endereco"],
                "NR_ENDERECO": int(limpos["numero"]) if limpos["numero"] else None,
                "NM_BAIRRO": limpos["bairro"],
                "CD_CIDADE": cd_cidade,
                "CD_PAIS": 76,
                "TP_ENDERECO": "R",
                "SN_PADRAO": "S",
            })
        conn.commit()

        return {"cd_paciente": cd, "gravado": True,
                "aviso": "Paciente cadastrado no MV."}, None
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        return None, f"Falha ao cadastrar no MV: {str(e).splitlines()[0]}"
    finally:
        try:
            conn.close()
        except Exception:
            pass
