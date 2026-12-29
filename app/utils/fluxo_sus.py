"""Fluxo SUS do Geral (MAX DAY HOSPITAL): lista de espera → exames → apto → agendada.

Pedido de 28/12/2026. Menu próprio (/fluxo_sus), com as guias SUS do Geral que
entram por ele (tabela sus_geral). As primeiras vieram das planilhas de lista de
espera dos ortopedistas (importar_planilhas); entram como paciente sem cadastro
no MV e com o procedimento "A DEFINIR (SUS)" até a equipe escolher o real.

Etapas (statusautorizacao 45 a 49, só deste fluxo):

    45 Contato com o paciente        tentando contato, não responde
    46 Aguardando exames / pré-op    exames, laboratório, parecer, imagem
    47 Apto para cirurgia            → Agendar cirurgia (aviso no MV) → 14
    48 Em espera (não pode agora)    gestante, motivo pessoal, não liberado…
    49 Desistência (SUS)             não deseja, vai operar em outro lugar
    14 Cirurgia Agendada / 15 Realizada / 16 Cancelada: as do Geral.

As passagens à mão ficam em status_transicao_geral (as do Fluxo Geral), entre
45 a 49 e para Cancelada. As guias deste fluxo saem do Fluxo Geral.
"""
import re
import unicodedata
from datetime import date, datetime

from app.utils.database import get_mysql_connection

MARCA = "MAX DAY HOSPITAL"
CONVENIO_SUS = 1   # SUS - INTERNAÇÃO
CONTATO, EXAMES, APTO, ESPERA, DESISTENCIA = 45, 46, 47, 48, 49
AGENDADA, REALIZADA, CANCELADA = 14, 15, 16
ETAPAS = [
    (CONTATO, "Contato com o Paciente (SUS)"),
    (EXAMES, "Aguardando Exames / Pré-operatório (SUS)"),
    (APTO, "Apto para Cirurgia (SUS)"),
    (ESPERA, "Em Espera - Não Pode Agora (SUS)"),
    (DESISTENCIA, "Desistência (SUS)"),
]
PROPRIAS = tuple(s for s, _n in ETAPAS)
ETAPAS_TELA = [e for e in ETAPAS if e[0] != DESISTENCIA] + [(AGENDADA, "Cirurgia Agendada"), (REALIZADA, "Cirurgia Realizada")]
ENCERRADAS = [(DESISTENCIA, "Desistência (SUS)"), (CANCELADA, "Cirurgia Cancelada")]
NOME = dict(ETAPAS_TELA + ENCERRADAS)
AGENDA_DE = (APTO,)
VIVAS = (CONTATO, EXAMES, APTO, ESPERA)
TRANSICOES = ([(de, para) for de in VIVAS for para in VIVAS + (DESISTENCIA, CANCELADA) if de != para]
              + [(DESISTENCIA, para) for para in VIVAS])
PROC_ID, PROC_NOME = "SUSDEF", "A DEFINIR (SUS)"
LADO_A_DEFINIR = "NAO SE APLICA"
PREFIXO = "S"

_PRONTO = False


def _v(r, k, i=0):
    if r is None:
        return None
    return r.get(k) if isinstance(r, dict) else r[i]


def garantir(cur=None):
    """Tabela, etapas e passagens. Uma vez por processo."""
    global _PRONTO
    if _PRONTO:
        return
    proprio = cur is None
    if proprio:
        conn = get_mysql_connection()
        cur = conn.cursor()
    try:
        cur.execute("""CREATE TABLE IF NOT EXISTS sus_geral (
            SolicitacaoID     VARCHAR(20)  NOT NULL PRIMARY KEY,
            ListaArquivo      VARCHAR(200) NULL,
            ListaAba          VARCHAR(80)  NULL,
            ListaLinha        INT          NULL,
            DataEntrada       DATE         NULL,
            Municipio         VARCHAR(120) NULL,
            ProcedimentoTexto VARCHAR(400) NULL,
            StatusLista       VARCHAR(600) NULL,
            MedicoLista       VARCHAR(200) NULL,
            CriadoPor         VARCHAR(150) NULL,
            CriadoEm          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY ux_lista (ListaArquivo, ListaAba, ListaLinha)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
        for sid, nome in ETAPAS:
            cur.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID=%s", (sid,))
            atual = _v(cur.fetchone(), "StatusNome")
            if atual is None:
                cur.execute("""INSERT INTO statusautorizacao (StatusID, StatusNome, Ativo, StatusCategoria)
                               VALUES (%s, %s, 1, 'cirurgia')""", (sid, nome))
            elif atual != nome:
                raise RuntimeError(f"a etapa {sid} já existe com outro nome ({atual})")
        from app.utils import fluxo_geral
        fluxo_geral.garantir(cur)
        for de, para in TRANSICOES:
            cur.execute("INSERT IGNORE INTO status_transicao_geral (StatusOrigemID, StatusDestinoID) VALUES (%s, %s)",
                        (de, para))
        if proprio:
            conn.commit()
        _PRONTO = True
    except Exception as e:
        print(f"[SUS_GERAL] garantir: {e}")
    finally:
        if proprio:
            cur.close()
            conn.close()


def eh_sus(cur, sid):
    if not sid:
        return False
    garantir()
    cur.execute("SELECT 1 FROM sus_geral WHERE SolicitacaoID=%s", (sid,))
    return cur.fetchone() is not None


def etapa_atual(cur, sid):
    cur.execute("""SELECT StatusID FROM autorizacaostatushistorico WHERE SolicitacaoID=%s
                    ORDER BY Posicao DESC, StatusHistoricoID DESC LIMIT 1""", (sid,))
    return _v(cur.fetchone(), "StatusID")


def pode_agendar(cur, sid, etapa):
    return etapa in AGENDA_DE and eh_sus(cur, sid)


def preparar_agendamento(sid, usuario_nome=None):
    """Guia sem prontuário: garante o registro de paciente sem cadastro (nome e
    telefone) para o aviso ir sem CD_PACIENTE, como no Fluxo Particular."""
    from app.utils import paciente_sem_cadastro as psc
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT PacienteID, PacienteNome, PacienteTelefone FROM solicitacoes WHERE SolicitacaoID=%s", (sid,))
        s = cur.fetchone()
        if not s or str(s.get("PacienteID") or "").strip():
            return False
        if not psc.ler(cur, sid):
            cur.execute("""INSERT INTO paciente_sem_cadastro (SolicitacaoID, Nome, Sexo, Telefone, CriadoPor)
                           VALUES (%s, %s, '', %s, %s)""",
                        (sid, (s["PacienteNome"] or "").upper()[:255], re.sub(r"\D", "", s["PacienteTelefone"] or "")[:30] or None,
                         (usuario_nome or "")[:150] or None))
            conn.commit()
        return True
    finally:
        cur.close()
        conn.close()


def enriquecer(cards):
    """Dados da lista de espera em cada card do Fluxo SUS (a.Sus)."""
    ids = [c.get("SolicitacaoID") for c in cards if c.get("SolicitacaoID")]
    if not ids:
        return
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        ph = ",".join(["%s"] * len(ids))
        cur.execute(f"SELECT * FROM sus_geral WHERE SolicitacaoID IN ({ph})", ids)
        por = {r["SolicitacaoID"]: r for r in cur.fetchall()}
    finally:
        cur.close()
        conn.close()
    for c in cards:
        r = por.get(c.get("SolicitacaoID"))
        if r:
            c["Sus"] = r


# --------------------------------------------------------------- planilhas de lista de espera

def _norm(t):
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().upper()
    return re.sub(r"\s+", " ", t).strip()


def _limpo(t):
    return re.sub(r"\s+", " ", str(t or "")).strip()


# Ordem importa: a primeira regra que casa decide.
_REGRAS = [
    (DESISTENCIA, r"NAO DESEJA|NAO QUER OPERAR|NAO TEM CONDIC|NAO VAI FAZER|IMIP"),
    (APTO, r"^AGENDAD"),   # agendado fora do SGI: fica apto para criar o aviso no MV pelo SGI
    (ESPERA, r"NAO PODE|GESTANTE|GRAVIDA|NAO LIBERADO|MONJARO|MANJAURO|SO QUER FAZER|CUIDANDO D|HERNIA INGUINAL PRIMEIRO|INDICACAO MEDICA"),
    (CONTATO, r"TENTANDO|NAO RESPONDE|TELEFONE NAO PEGA|FALAR COM DR|PROCURAR EVOLUC|SEM EVOLUC"),
    (APTO, r"APTO|PRE OP OK|^LAB OK \+ PARECER OK|^LAB E PARECER OK"),
    (EXAMES, r"AGUARD|AGUAD|SOLICIT|EXAME|EXANE|LAB|PARECER|PRE OP|RNM|RX|RESSON|ORIENTAC"),
]


def etapa_do_status(texto):
    t = _norm(texto)
    t = re.sub(r"^\d{1,2}/\d{1,2}(/\d{2,4})?\s*", "", t)
    for etapa, padrao in _REGRAS:
        if re.search(padrao, t):
            return etapa
    return CONTATO   # sem status: começa pelo contato


def _col(cab, *prefixos):
    for i, c in enumerate(cab):
        if any(c.startswith(p) for p in prefixos):
            return i
    return None


def _telefone(v):
    if v is None:
        return ""
    if isinstance(v, float):
        v = str(int(v))
    d = re.sub(r"\D", "", str(v))
    if len(d) in (10, 11):
        return f"({d[:2]}) {d[2:-4]}-{d[-4:]}"
    return _limpo(v)[:30]


def medico_da_aba(arquivo, aba):
    """Médico de cada aba, como as planilhas vieram (28/12/2026)."""
    a, f = _norm(aba), _norm(arquivo)
    if "AVNER" in a:
        return "AVNER ALENCAR"
    if "FRANCISCO" in a:
        return "FRANCISCO COUTO"
    if "LUIGI" in f or "JOAO VICTOR" in f:
        return "LUIGI PAOLO / JOAO VICTOR"
    return ""


def ler_planilhas(caminhos):
    """Linhas das planilhas: [{arquivo, aba, linha, data, nome, telefone, procedimento, status, municipio,
    medico, etapa}]. Linha sem nome é ignorada."""
    import openpyxl
    import os
    saida = []
    for caminho in caminhos:
        arq = os.path.basename(caminho)
        wb = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
        for ws in wb.worksheets:
            cab = None
            for n, r in enumerate(ws.iter_rows(values_only=True), 1):
                if not any(c not in (None, "") for c in r):
                    continue
                if cab is None:
                    cab = [_norm(c) for c in r]
                    iN, iT = _col(cab, "NOME"), _col(cab, "TELEFONE")
                    iP, iS, iM = _col(cab, "PROCED"), _col(cab, "STATU"), _col(cab, "MUNICIPIO")
                    iD = _col(cab, "DATA", "TRIAGEM")
                    if iD is None:
                        iD = 0
                    continue
                nome = _limpo(r[iN] if iN is not None else "").upper()
                if not nome:
                    continue
                dt = r[iD] if iD is not None else None
                status = _limpo(r[iS]) if iS is not None else ""
                saida.append({
                    "arquivo": arq[:200], "aba": ws.title.strip()[:80], "linha": n,
                    "data": dt.date() if isinstance(dt, datetime) else (dt if isinstance(dt, date) else None),
                    "nome": nome[:255], "telefone": _telefone(r[iT]) if iT is not None else "",
                    "procedimento": _limpo(r[iP])[:400] if iP is not None else "",
                    "status": status[:600], "municipio": _limpo(r[iM]).upper()[:120] if iM is not None else "",
                    "medico": medico_da_aba(arq, ws.title), "etapa": etapa_do_status(status),
                })
    return saida


def importar(linhas, usuario_id=0, usuario_nome="Importação da lista de espera", gravar=False):
    """Cria uma guia por linha (já importada fica de fora pela chave arquivo+aba+linha).
    gravar=False: tudo numa transação desfeita no fim (simulação). Devolve (criadas, puladas)."""
    garantir()
    from app.utils import paciente_sem_cadastro as psc
    conn = get_mysql_connection()
    cur = conn.cursor()
    psc.garantir(cur)
    criadas, puladas = [], []
    try:
        conn.start_transaction()
        cur.execute("SET @usuario_id = %s", (usuario_id,))
        cur.execute("SELECT ConvenioNome FROM convenios WHERE ConvenioCod=%s", (CONVENIO_SUS,))
        conv_nome = (cur.fetchone() or ["SUS - INTERNAÇÃO"])[0]
        cur.execute(f"""SELECT MAX(CAST(SUBSTRING(SolicitacaoID, 2) AS UNSIGNED)) FROM solicitacoes
                         WHERE SolicitacaoID REGEXP '^{PREFIXO}[0-9]+$' FOR UPDATE""")
        ultimo = cur.fetchone()[0] or 0
        try:
            cur.execute(f"""SELECT MAX(CAST(SUBSTRING(SolicitacaoID, 2) AS UNSIGNED)) FROM solicitacoes_exclusoes
                             WHERE SolicitacaoID REGEXP '^{PREFIXO}[0-9]+$'""")
            ultimo = max(ultimo, cur.fetchone()[0] or 0)
        except Exception:
            pass
        cur.execute("""SELECT MAX(CAST(SUBSTRING(SolicitacaoProcedID, 2) AS UNSIGNED)) FROM solicitacoes
                        WHERE SolicitacaoProcedID REGEXP '^P[0-9]+$' FOR UPDATE""")
        ultimo_proc = cur.fetchone()[0] or 0
        for l in linhas:
            cur.execute("SELECT SolicitacaoID FROM sus_geral WHERE ListaArquivo=%s AND ListaAba=%s AND ListaLinha=%s",
                        (l["arquivo"], l["aba"], l["linha"]))
            ja = cur.fetchone()
            if ja:
                puladas.append((l, ja[0]))
                continue
            ultimo += 1
            ultimo_proc += 1
            sid, proc = PREFIXO + str(ultimo).zfill(5), "P" + str(ultimo_proc).zfill(5)
            entrada = datetime.combine(l["data"], datetime.min.time()) if l["data"] else datetime.now()
            cur.execute("""INSERT INTO solicitacoes (SolicitacaoID, SolicitacaoProcedID, DataSolicitacao, PacienteID,
                               PacienteNome, PacienteTelefone, ProcedimentoID, ProcedimentoNome, MedicoCod, MedicoNome,
                               ConvenioCod, ConvenioNome, EmpresaCod, EmpresaNome, Marca, CirurgiaISN, Lateralidade,
                               ObservacaoSolicitacao)
                           VALUES (%s, %s, %s, NULL, %s, %s, %s, %s, NULL, %s, %s, %s, 0, 'EXTERNO', %s, NULL, %s, %s)""",
                        (sid, proc, entrada, l["nome"], l["telefone"] or None, PROC_ID, PROC_NOME,
                         l["medico"] or None, CONVENIO_SUS, conv_nome, MARCA, LADO_A_DEFINIR,
                         (f"Lista de espera: {l['procedimento']}" if l["procedimento"] else None)))
            coment = (f"Importada da lista de espera ({l['aba']}): {l['status']}" if l["status"]
                      else f"Importada da lista de espera ({l['aba']})")[:255]
            cur.execute("""INSERT INTO autorizacaostatushistorico
                               (SolicitacaoID, StatusID, Comentario, PendenciaID, DataRegistro, Posicao, DuracaoAnteriorSegundos)
                           VALUES (%s, %s, %s, NULL, NOW(), 1, NULL)""", (sid, l["etapa"], coment))
            cur.execute("""INSERT INTO autorizacao (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                           VALUES (%s, %s, %s, NOW(), %s)""", (sid, cur.lastrowid, l["etapa"], coment))
            cur.execute("""INSERT INTO sus_geral (SolicitacaoID, ListaArquivo, ListaAba, ListaLinha, DataEntrada, Municipio,
                               ProcedimentoTexto, StatusLista, MedicoLista, CriadoPor)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                        (sid, l["arquivo"], l["aba"], l["linha"], l["data"], l["municipio"] or None,
                         l["procedimento"] or None, l["status"] or None, l["medico"] or None, usuario_nome[:150]))
            cur.execute("""INSERT INTO paciente_sem_cadastro (SolicitacaoID, Nome, Sexo, Telefone, CriadoPor)
                           VALUES (%s, %s, '', %s, %s)""",
                        (sid, l["nome"], re.sub(r"\D", "", l["telefone"])[:30] or None, usuario_nome[:150]))
            cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                           VALUES (%s, %s, 'Solicitacao', 'INSERT', %s, 'SGC')""",
                        (sid, usuario_id, f"Fluxo SUS: guia {sid} importada da lista de espera "
                                          f"({l['arquivo']} › {l['aba']} › linha {l['linha']}) por {usuario_nome}"
                                          " · paciente sem cadastro no MV"[:1000]))
            criadas.append((l, sid))
        if gravar:
            conn.commit()
        else:
            conn.rollback()
        return criadas, puladas
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()
