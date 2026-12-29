"""Cirurgia geral com paciente sem cadastro no MV, como o pedido do NEOH.

A guia nasce só com nome, data de nascimento, sexo e telefone. O paciente não é
cadastrado no MV: o aviso de cirurgia vai sem CD_PACIENTE, com o nome, o sexo e
a idade (o MV aceita, e o NEOH faz assim em cerca de 15% dos avisos). A recepção
cadastra o paciente na admissão e liga o cadastro ao aviso, pelo MV ou pelo
Centro cirúrgico do dia do SGI. O verificador abaixo vê esse vínculo no MV e
leva o prontuário para a guia, com um comentário.

Só para Cirurgia geral (MAX DAY HOSPITAL). Na guia, solicitacoes.PacienteID fica
NULL até o vínculo: nenhum outro ponto do SGI consulta o MV com um código que
não existe lá.
"""
import os
import threading
import time
from datetime import date, datetime

MARCA = "MAX DAY HOSPITAL"
INTERVALO_SEG = int(os.getenv("SGC_SEM_CADASTRO_INTERVALO", "300"))

DDL = """
CREATE TABLE IF NOT EXISTS paciente_sem_cadastro (
    SolicitacaoID  VARCHAR(20)  NOT NULL PRIMARY KEY,
    Nome           VARCHAR(255) NOT NULL,
    Nascimento     DATE         NULL,
    Sexo           CHAR(1)      NOT NULL,
    Telefone       VARCHAR(30)  NULL,
    Email          VARCHAR(300) NULL,
    CriadoPor      VARCHAR(150) NULL,
    CriadoEm       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CdAviso        INT          NULL,
    CdPacienteMV   INT          NULL,
    NomeMV         VARCHAR(255) NULL,
    VinculadoEm    DATETIME     NULL,
    KEY ix_psc_pendente (CdPacienteMV, CdAviso)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""
_pronta = False


def garantir(cur):
    global _pronta
    if not _pronta:
        cur.execute(DDL)
        # Pedidos migrados do NEOH podem vir sem nascimento/telefone (o NEOH não
        # obrigava); a tela de criar continua exigindo os dois (validar).
        cur.execute("""SELECT COUNT(*) FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'paciente_sem_cadastro'
                          AND COLUMN_NAME = 'Nascimento' AND IS_NULLABLE = 'NO'""")
        r = cur.fetchone()
        if (r[0] if not isinstance(r, dict) else list(r.values())[0]):
            cur.execute("""ALTER TABLE paciente_sem_cadastro MODIFY Nascimento DATE NULL,
                                                           MODIFY Telefone VARCHAR(30) NULL""")
        _pronta = True


def _data(v):
    """aaaa-mm-dd ou dd/mm/aaaa → date (None se inválida)."""
    if isinstance(v, date):
        return v
    s = str(v or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def idade(nascimento):
    n = _data(nascimento)
    if not n:
        return None
    h = date.today()
    return h.year - n.year - ((h.month, h.day) < (n.month, n.day))


def validar(d):
    """Confere os dados do paciente sem cadastro. Devolve (limpos, erro)."""
    nome = " ".join(str(d.get("nome") or "").split()).upper()
    nasc = _data(d.get("nascimento"))
    sexo = str(d.get("sexo") or "").strip().upper()[:1]
    fone = "".join(ch for ch in str(d.get("telefone") or "") if ch.isdigit())
    falta = [rot for rot, ok in (("nome completo", len(nome.split()) >= 2),
                                 ("data de nascimento", nasc), ("sexo", sexo in ("M", "F")),
                                 ("telefone com DDD", len(fone) >= 10)) if not ok]
    if falta:
        return None, "Paciente sem cadastro: informe " + ", ".join(falta) + "."
    if nasc > date.today() or nasc.year < 1900:
        return None, "Paciente sem cadastro: data de nascimento inválida."
    return {"nome": nome[:255], "nascimento": nasc, "sexo": sexo, "telefone": fone[:30],
            "email": (str(d.get("email") or "").strip()[:300] or None)}, None


def registrar(cur, solicitacao_id, limpos, usuario=None):
    garantir(cur)
    cur.execute("""INSERT INTO paciente_sem_cadastro
                     (SolicitacaoID, Nome, Nascimento, Sexo, Telefone, Email, CriadoPor)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (solicitacao_id, limpos["nome"], limpos["nascimento"], limpos["sexo"],
                 limpos["telefone"], limpos["email"], (usuario or "")[:150] or None))


def ler(cur, solicitacao_id):
    """O registro do paciente sem cadastro da guia, ou None. Aceita cursor dict ou tupla."""
    garantir(cur)
    cur.execute("""SELECT SolicitacaoID, Nome, Nascimento, Sexo, Telefone, Email, CdAviso,
                          CdPacienteMV, NomeMV, VinculadoEm
                     FROM paciente_sem_cadastro WHERE SolicitacaoID = %s""", (solicitacao_id,))
    r = cur.fetchone()
    if r is None:
        return None
    if not isinstance(r, dict):
        r = dict(zip([c[0] for c in cur.description], r))
    r["Idade"] = idade(r["Nascimento"])
    return r


def pendente(cur, solicitacao_id):
    """O registro sem cadastro que ainda vale para o aviso: None se a guia já tem
    prontuário do MV (ligado depois, ex.: Completar dados do Fluxo Particular)."""
    psc = ler(cur, solicitacao_id)
    if not psc or psc.get("CdPacienteMV"):
        return None
    cur.execute("SELECT MAX(PacienteID) AS p FROM solicitacoes WHERE SolicitacaoID = %s", (solicitacao_id,))
    r = cur.fetchone()
    pac = r.get("p") if isinstance(r, dict) else (r[0] if r else None)
    return None if str(pac or "").strip() else psc


def atualizar_nome(cur, solicitacao_id, nome):
    """Nome corrigido na guia (ainda sem prontuário) vale também para o aviso."""
    garantir(cur)
    nome = str(nome or "").strip().upper()[:255]
    if nome:
        cur.execute("""UPDATE paciente_sem_cadastro SET Nome = %s
                        WHERE SolicitacaoID = %s AND CdPacienteMV IS NULL""", (nome, solicitacao_id))


def ligar_prontuario(cur, solicitacao_id, cd_paciente, nome=None):
    """Prontuário ligado à guia antes do aviso: o aviso já vai com o paciente.
    Com aviso já criado sem paciente, fica para a recepção (sincronizar)."""
    garantir(cur)
    cur.execute("""UPDATE paciente_sem_cadastro SET CdPacienteMV = %s, NomeMV = %s, VinculadoEm = NOW()
                    WHERE SolicitacaoID = %s AND CdPacienteMV IS NULL AND CdAviso IS NULL""",
                (int(cd_paciente), (nome or None), solicitacao_id))


def guias_sem_cadastro(cur, ids):
    """{SolicitacaoID: registro} das guias da lista que nasceram sem cadastro."""
    ids = [str(i) for i in ids if i]
    if not ids:
        return {}
    garantir(cur)
    ph = ",".join(["%s"] * len(ids))
    cur.execute(f"""SELECT SolicitacaoID, CdPacienteMV, VinculadoEm FROM paciente_sem_cadastro
                     WHERE SolicitacaoID IN ({ph})""", ids)
    out = {}
    for r in cur.fetchall():
        if not isinstance(r, dict):
            r = dict(zip(("SolicitacaoID", "CdPacienteMV", "VinculadoEm"), r))
        out[r["SolicitacaoID"]] = r
    return out


def marcar_aviso(cur, solicitacao_id, cd_aviso):
    garantir(cur)
    cur.execute("UPDATE paciente_sem_cadastro SET CdAviso = %s WHERE SolicitacaoID = %s",
                (int(cd_aviso), solicitacao_id))


# ---------------------------------------------------------------- vínculo feito pela recepção
def _comentar(cur, sid, texto):
    cur.execute("SELECT MAX(StatusHistoricoID) AS h FROM autorizacaostatushistorico WHERE SolicitacaoID = %s",
                (sid,))
    r = cur.fetchone()
    h = (r.get("h") if isinstance(r, dict) else (r[0] if r else None))
    if h:
        cur.execute("""INSERT INTO statuscomentario (StatusHistoricoID, UsuarioID, ComentarioTexto, DataRegistro)
                       VALUES (%s, NULL, %s, NOW())""", (h, texto[:1000]))


def _completar_particular(cur, sid):
    """Guia do Fluxo Particular: com o prontuário ligado, completa os dados do
    paciente (nome, nascimento, RG, CPF, mãe, endereço, CEP, e-mail, sexo) com
    o cadastro do MV, sem trocar o que já foi digitado."""
    try:
        from app.utils import fluxo_particular as fp
        if fp.eh_particular(cur, sid):
            fp.completar_pelo_caixa(cur, sid, origem="recepção")
    except Exception as e:
        print(f"[SEM_CADASTRO] {sid}: dados do particular não completados: {e}")


def completar_particulares_vinculados():
    """Guias do Fluxo Particular já ligadas a um prontuário pela recepção e com
    os dados ainda incompletos: completa com o cadastro do MV. Devolve quantas mudaram."""
    from app.utils.database import get_mysql_connection
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    feitas = 0
    try:
        garantir(cur)
        cur.execute("""SELECT p.SolicitacaoID FROM paciente_sem_cadastro p
                         JOIN particular_geral g ON g.SolicitacaoID = p.SolicitacaoID COLLATE utf8mb4_unicode_ci
                        WHERE p.CdPacienteMV IS NOT NULL""")
        from app.utils import fluxo_particular as fp
        for r in cur.fetchall():
            if fp.completar_pelo_caixa(cur, r["SolicitacaoID"], origem="recepção"):
                feitas += 1
        conn.commit()
        return feitas
    except Exception as e:
        conn.rollback()
        print(f"[SEM_CADASTRO] completar particulares: {e}")
        return 0
    finally:
        cur.close()
        conn.close()


def sincronizar(solicitacao_id=None):
    """Leva para a guia o paciente que a recepção ligou ao aviso no MV.

    Olha os avisos das guias sem cadastro ainda pendentes; o que já tiver
    CD_PACIENTE no MV vira o prontuário da guia (PacienteID e nome do cadastro),
    com comentário. Devolve quantas guias foram atualizadas.
    """
    from app.utils.database import get_mysql_connection
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    feitas = 0
    try:
        garantir(cur)
        filtro, binds = "", []
        if solicitacao_id:
            filtro, binds = " AND p.SolicitacaoID = %s", [solicitacao_id]
        # O aviso da guia: o registrado aqui ao agendar; sem ele, o que o SGI criou
        # (avisos_sga) ou o vinculado (CirurgiaISN).
        cur.execute(f"""
            SELECT p.SolicitacaoID, p.Nome,
                   COALESCE(p.CdAviso,
                            (SELECT MAX(a.CdAviso) FROM avisos_sga a WHERE a.SolicitacaoID = p.SolicitacaoID),
                            (SELECT MAX(s.CirurgiaISN) FROM solicitacoes s WHERE s.SolicitacaoID = p.SolicitacaoID)
                   ) AS CdAviso
              FROM paciente_sem_cadastro p
             WHERE p.CdPacienteMV IS NULL{filtro}""", binds)
        pend = {int(r["CdAviso"]): r for r in cur.fetchall() if r["CdAviso"]}
        if not pend:
            return 0
        from conexao_mv import fetch_all
        # O Oracle aceita no máximo 1000 itens num IN (a migração do NEOH trouxe ~1.800 guias sem cadastro).
        cods, achados = list(pend), []
        for i in range(0, len(cods), 900):
            ph = ",".join(str(n) for n in cods[i:i + 900])
            # Paciente do aviso; sem ele, o do atendimento ligado ao aviso (a
            # recepção pode vincular o atendimento sem o MV levar o paciente).
            achados += fetch_all(f"""SELECT a.CD_AVISO_CIRURGIA, p.CD_PACIENTE, p.NM_PACIENTE
                                       FROM DBAMV.AVISO_CIRURGIA a
                                       LEFT JOIN DBAMV.ATENDIME t ON t.CD_ATENDIMENTO = a.CD_ATENDIMENTO
                                       JOIN DBAMV.PACIENTE p ON p.CD_PACIENTE = NVL(a.CD_PACIENTE, t.CD_PACIENTE)
                                      WHERE a.CD_AVISO_CIRURGIA IN ({ph})
                                        AND NVL(a.CD_PACIENTE, t.CD_PACIENTE) IS NOT NULL""") or []
        for a in achados or []:
            r = pend.get(int(a["CD_AVISO_CIRURGIA"]))
            if not r:
                continue
            sid, cd_pac, nome = r["SolicitacaoID"], int(a["CD_PACIENTE"]), a["NM_PACIENTE"]
            cur.execute("""UPDATE paciente_sem_cadastro
                              SET CdPacienteMV = %s, NomeMV = %s, VinculadoEm = NOW(), CdAviso = %s
                            WHERE SolicitacaoID = %s AND CdPacienteMV IS NULL""",
                        (cd_pac, nome, int(a["CD_AVISO_CIRURGIA"]), sid))
            if cur.rowcount != 1:
                continue
            cur.execute("SET @usuario_id = 0")
            cur.execute("""UPDATE solicitacoes SET PacienteID = %s, PacienteNome = %s
                            WHERE SolicitacaoID = %s""", (str(cd_pac), nome or r["Nome"], sid))
            outro = (f" (na guia estava {r['Nome']})"
                     if nome and r["Nome"] and nome.strip().upper() != r["Nome"].strip().upper() else "")
            _comentar(cur, sid, f"Paciente vinculado pela recepção ao aviso nº {a['CD_AVISO_CIRURGIA']}: "
                                f"prontuário {cd_pac} — {nome}{outro}.")
            cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                           VALUES (%s, NULL, 'Solicitacao', 'UPDATE', %s, 'SGC')""",
                        (sid, f"Paciente sem cadastro vinculado ao prontuário {cd_pac} "
                              f"(aviso {a['CD_AVISO_CIRURGIA']})"))
            _completar_particular(cur, sid)
            feitas += 1
        conn.commit()
        if feitas:
            print(f"[SEM_CADASTRO] {feitas} guia(s) receberam o prontuário vinculado pela recepção")
        return feitas
    except Exception as e:
        conn.rollback()
        print(f"[SEM_CADASTRO] verificação do vínculo falhou: {e}")
        return 0
    finally:
        cur.close()
        conn.close()


_iniciado = False


def iniciar():
    """Verificador em segundo plano (uma vez por processo). SGC_SEM_CADASTRO=0 desliga."""
    global _iniciado
    if _iniciado or os.getenv("SGC_SEM_CADASTRO", "1").strip() == "0":
        return
    _iniciado = True

    def laco():
        time.sleep(90)
        while True:
            sincronizar()
            completar_particulares_vinculados()
            time.sleep(INTERVALO_SEG)

    threading.Thread(target=laco, name="sem-cadastro-vinculo", daemon=True).start()
