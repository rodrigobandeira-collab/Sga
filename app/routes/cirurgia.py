from flask import Blueprint, request, jsonify, render_template, session
from app.utils.database import get_mysql_connection
from app.utils.decorators import perfil_required, login_required as login_sessao  # ✅ garante o controle de perfis
from flask_login import login_required, current_user
from datetime import datetime
import os
import re
import unicodedata

# ======================================================
# 🔹 Criação do Blueprint
# ======================================================
bp = Blueprint('cirurgia', __name__, url_prefix='/cirurgia')

# ======================================================
# 🔹 Função auxiliar — código da extensão
# ======================================================
def get_extensao_codigo(caminho):
    """Retorna um código numérico para a extensão do arquivo."""
    ext = os.path.splitext(caminho)[1].lower().replace('.', '')
    mapa = {
        "pdf": 1,
        "jpg": 2,
        "jpeg": 2,
        "png": 3,
        "bmp": 4,
        "tif": 5,
        "tiff": 5,
        "doc": 6,
        "docx": 7,
        "xls": 8,
        "xlsx": 9,
        "txt": 10,
        "csv": 11,
        "zip": 12,
    }
    return mapa.get(ext, 99)  # 99 = tipo desconhecido


# ======================================================
# 🔹 Função auxiliar — retorna o código conforme a extensão
# ======================================================
def get_extensao_codigo(caminho: str) -> int:
    """
    Retorna o código numérico correspondente à extensão do arquivo.
      0 → mp4
      1 → bmp
      2 → docx
      3 → gif
      4 → jpg
      5 → NULL / desconhecida
      6 → txt
      7 → xlsx
      8 → png
      9 → jpeg
    """
    if not caminho:
        return 5  # sem extensão

    ext = caminho.split('.')[-1].lower().strip() if '.' in caminho else ''
    mapping = {
        "mp4": 0,
        "bmp": 1,
        "docx": 2,
        "gif": 3,
        "jpg": 4,
        "pdf": 5,
        "jpeg": 13,
        "txt": 6,
        "xlsx": 8,
        "png": 10

    }
    return mapping.get(ext, 5)

# ======================================================
# 🔹 Sincronizar anexos — usa CIR_Num no ANX_CodFatoGerador
# ======================================================
def sincronizar_anexos(solicitacao_id, cir_num, conn_sql=None, cur_sql=None):
    """Cópia de anexos para o ERP — desativada.

    Copiava os anexos do MySQL para a tabela Anexo do NAJA (SQL Server),
    que saiu de operação. Sem o NAJA não há destino; vira no-op.
    """
    return {"found": 0, "inserted": 0, "error": "NAJA desativado."}

# ======================================================
# 🔹 Tela de Agendamento — apenas exibe dados (sem mover status)
# ======================================================
@bp.route('/agendar/<solicitacao_id>')
@login_sessao       # aceita a sessão do SGA, como as telas de onde se chega aqui
@perfil_required("Solicitacao")     # a mesma regra de /inserir, para onde o formulário envia
def agendar_cirurgia(solicitacao_id):
    autorizacao_id = request.args.get("autorizacao")
    origem_raw = request.args.get("origem", "")  # Captura página de origem
    # Decodifica origem se estiver codificada
    origem = origem_raw
    if origem_raw:
        try:
            from urllib.parse import unquote
            origem = unquote(origem_raw)
            print(f"[CIRURGIA] Origem recebida (raw): '{origem_raw}', decodificada: '{origem}'")
        except:
            origem = origem_raw
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)

    try:
        solicitacao_id = str(solicitacao_id).strip()

        # =====================================================
        # 🔹 1) Buscar DADOS PRINCIPAIS da solicitação
        #    (pega somente 1, porque nome do paciente é igual em todos)
        # =====================================================
        cur.execute("""
            SELECT 
                SolicitacaoID,
                PacienteID AS PacienteCodigo,
                PacienteNome,
                PacienteTelefone,
                ConvenioCod AS ConvenioCodigo,
                ConvenioNome,
                CirurgiaISN
            FROM solicitacoes
            WHERE SolicitacaoID = %s
            ORDER BY SolicitacaoProcedID
            LIMIT 1
        """, (solicitacao_id,))
        solicitacao = cur.fetchone()

        if not solicitacao:
            return f"❌ Solicitação {solicitacao_id} não encontrada.", 404

        # =====================================================
        # 🔹 2) Buscar TODOS os procedimentos dessa solicitação
        # =====================================================
        cur.execute("""
            SELECT 
                SolicitacaoProcedID,
                ProcedimentoID,
                ProcedimentoNome,
                Lateralidade
            FROM solicitacoes
            WHERE SolicitacaoID = %s
            ORDER BY SolicitacaoProcedID
        """, (solicitacao_id,))
        proc_rows = cur.fetchall()

        procedimentos = []
        for r in proc_rows:
            procedimentos.append({
                "SolicitacaoProcedID": r["SolicitacaoProcedID"],
                "ProcedimentoID": r["ProcedimentoID"],
                "ProcedimentoNome": r["ProcedimentoNome"],
                "Lateralidade": r.get("Lateralidade"),
            })

        solicitacao["Procedimentos"] = procedimentos

        # Salas do centro cirúrgico vêm do MV (DBAMV.SAL_CIR); antes vinham da
        # tabela SalaCirurgia do NAJA (SQL Server), desativada.
        from app.utils import mv_aviso_cirurgia
        solicitacao["SalasCirurgia"] = mv_aviso_cirurgia.salas()
        solicitacao["AutorizacaoID"] = autorizacao_id or ""

        print(f"[OK] Carregado: {len(procedimentos)} procedimentos para a solicitação {solicitacao_id}")

        # =====================================================
        # 🔹 4) Comentários de toda a jornada do paciente (guias e exames)
        # =====================================================
        solicitacao["Comentarios"] = comentarios_jornada(
            cur, solicitacao_id, solicitacao.get("PacienteCodigo"))
        grupos = {}
        for c in solicitacao["Comentarios"]:
            grupos.setdefault(c["OrigemRotulo"], {"rotulo": c["OrigemRotulo"],
                                                  "atual": c["Atual"], "itens": []})["itens"].append(c)
        solicitacao["ComentariosGrupos"] = list(grupos.values())

        try:
            _preencher_da_solicitacao(cur, solicitacao)
        except Exception as e:
            print(f"[CIRURGIA] pré-preenchimento de {solicitacao_id}: {e}")

        # Cirurgia geral com paciente sem cadastro no MV: o aviso vai só com nome,
        # nascimento (idade), sexo e telefone; a recepção vincula o cadastro na admissão.
        try:
            from app.utils import paciente_sem_cadastro
            psc = paciente_sem_cadastro.pendente(cur, solicitacao_id)
            if psc:
                solicitacao["SemCadastro"] = psc
                pmv = solicitacao.setdefault("PacienteMV", {})
                pmv["sexo"] = psc["Sexo"]
                pmv["nascimento"] = psc["Nascimento"].strftime("%Y-%m-%d") if psc["Nascimento"] else ""
                pmv["email"] = pmv.get("email") or psc.get("Email") or ""
                if not solicitacao.get("PacienteTelefone"):
                    solicitacao["PacienteTelefone"] = psc["Telefone"] or ""
        except Exception as e:
            print(f"[CIRURGIA] paciente sem cadastro de {solicitacao_id}: {e}")

        return render_template("agendar_cirurgia.html", solicitacao=solicitacao, origem=origem)

    except Exception as e:
        print(f"[ERRO] Erro ao buscar solicitação {solicitacao_id}: {e}")
        import traceback; traceback.print_exc()
        return f"❌ Erro ao buscar solicitação: {e}", 500
    finally:
        cur.close()
        conn.close()

_SO_OLHO = re.compile(
    r"^(NO |EM |DO )?(OLHOS? )?(DIREIT[OA]|ESQUERD[OA]|OD|OE|AO|BILATERAL|"
    r"AMBOS( OS)*( OLHOS)?|DIREIT[OA] E ESQUERD[OA]|ESQUERD[OA] E DIREIT[OA])$")


def _so_lateralidade(linha):
    """A linha só diz o olho ("Olho esquerdo", "OE", "AMBOS OS OLHOS")?

    É o que o médico escreve na observação do pedido no PEP em 2 de cada 3
    guias. O olho que vale é a Lateralidade da guia, que o orientador confere e
    corrige — a observação fica como veio. Repetida no aviso e no mapa, ela
    contradizia a lateralidade corrigida: "Olho esquerdo" + "FACO OD"
    (EDILOURDES, M101391), "EYLIA OD" + "OLHO ESQUERDO" (VILMA, M95816).
    """
    t = unicodedata.normalize("NFKD", linha or "").encode("ascii", "ignore").decode()
    t = re.sub(r"[^A-Z ]", " ", t.upper())
    return bool(_SO_OLHO.match(re.sub(r"\s+", " ", t).strip()))


def observacoes_sga(cur, solicitacao_ids):
    """Observação da guia no SGA, por solicitação: {SolicitacaoID: texto}.

    Cada procedimento da guia tem a sua ObservacaoSolicitacao e quase sempre
    repetem; junta as diferentes, uma por linha. Linha que só diz o olho fica
    de fora (ver _so_lateralidade): o olho do aviso e do mapa é o da
    lateralidade da guia, não o da observação do PEP.
    """
    ids = [str(i) for i in (solicitacao_ids or []) if i]
    if not ids:
        return {}
    cur.execute(f"""SELECT SolicitacaoID, ObservacaoSolicitacao FROM solicitacoes
                     WHERE SolicitacaoID IN ({', '.join(['%s'] * len(ids))})
                     ORDER BY SolicitacaoProcedID""", ids)
    out = {}
    for r in cur.fetchall():
        linhas = out.setdefault(str(r["SolicitacaoID"]), [])
        # O PEP separa linhas com \r sozinho; sem normalizar, o PDF e o aviso
        # recebiam tudo colado numa linha só.
        for txt in re.split(r"[\r\n]+", r["ObservacaoSolicitacao"] or ""):
            txt = txt.strip()
            if txt and not _so_lateralidade(txt) and txt not in linhas:
                linhas.append(txt)
    return {k: "\n".join(v) for k, v in out.items() if v}


def comentarios_jornada(cur, solicitacao_id, paciente_id):
    """Comentários de toda a jornada do paciente, para escolher os que vão ao aviso.

    Junta os comentários das etapas de todas as guias do paciente (não só a que
    está sendo agendada) e os dos pedidos de exame. O prontuário vem com e sem
    zeros à esquerda (guias '21297', exames '028988'), por isso a comparação é
    sem os zeros. A guia atual vem primeiro; dentro de cada origem, por data.
    """
    pac = str(paciente_id or "").strip().lstrip("0")
    cur.execute("""
        SELECT sc.ComentarioID, sc.ComentarioTexto, sc.DataRegistro,
               u.Nome AS UsuarioNome, ash.SolicitacaoID AS Origem,
               st.StatusNome AS Etapa, 'guia' AS Tipo
          FROM autorizacaostatushistorico ash
          JOIN statuscomentario sc ON sc.StatusHistoricoID = ash.StatusHistoricoID
          LEFT JOIN statusautorizacao st ON st.StatusID = ash.StatusID
          LEFT JOIN usuarios u ON u.UsuarioID = sc.UsuarioID
         WHERE ash.SolicitacaoID = %s
            OR (%s <> '' AND ash.SolicitacaoID IN (
                    SELECT SolicitacaoID FROM solicitacoes
                     WHERE TRIM(LEADING '0' FROM PacienteID) = %s))
        UNION ALL
        SELECT sc.ComentarioID, sc.ComentarioTexto, sc.DataRegistro,
               u.Nome, sc.PedidoChave, NULL, 'exame'
          FROM statuscomentario sc
          LEFT JOIN usuarios u ON u.UsuarioID = sc.UsuarioID
         WHERE %s <> '' AND sc.PedidoChave IN (
                SELECT CONCAT('EX', UPPER(LEFT(TipoExame, 1)), PedidoID)
                  FROM solicitacoes_exames
                 WHERE TRIM(LEADING '0' FROM PacienteID) = %s)
    """, (solicitacao_id, pac, pac, pac, pac))
    vistos, saida = set(), []
    for c in cur.fetchall():
        texto = (c.get("ComentarioTexto") or "").strip()
        if not texto or c["ComentarioID"] in vistos:
            continue
        vistos.add(c["ComentarioID"])
        dr = c.get("DataRegistro")
        c["ComentarioTexto"] = texto
        c["DataRegistroStr"] = dr.strftime("%Y-%m-%d %H:%M:%S") if hasattr(dr, "strftime") else str(dr or "")
        c["DataCurta"] = dr.strftime("%d/%m/%Y %H:%M") if hasattr(dr, "strftime") else ""
        c["Atual"] = str(c.get("Origem")) == str(solicitacao_id)
        c["OrigemRotulo"] = (("Esta guia" if c["Atual"] else f"Guia {c['Origem']}")
                             if c["Tipo"] == "guia" else f"Pedido de exame {c['Origem']}")
        saida.append(c)
    saida.sort(key=lambda c: (not c["Atual"], c["Tipo"] != "guia", str(c["Origem"]),
                              c.get("DataRegistroStr") or ""))
    return saida


def _preencher_da_solicitacao(cur, solicitacao):
    """O que a solicitação e o cadastro do MV já sabem, para o formulário vir pronto.

    Médico, lateralidade de cada item, o procedimento do MV já vinculado e os
    dados do paciente no MV. Antes o formulário abria com cirurgião, vínculo e
    cadastro em branco, e a lateralidade nunca vinha marcada: a guia guarda
    OD/OE e o formulário só reconhecia D/E.
    """
    from app.utils import mv_aviso_cirurgia, mv_lookups
    sid = solicitacao["SolicitacaoID"]
    cur.execute("""SELECT MedicoCod, MedicoNome, Origem,
                          (SELECT MAX(NULLIF(x.CID, '')) FROM solicitacoes x
                            WHERE x.SolicitacaoID = solicitacoes.SolicitacaoID) AS CID
                     FROM solicitacoes
                    WHERE SolicitacaoID = %s ORDER BY SolicitacaoProcedID LIMIT 1""", (sid,))
    r = cur.fetchone() or {}
    # CID da guia (o mesmo cobrado para autorizar) já vem no CID-01 do aviso.
    solicitacao["CID"] = r.get("CID") or ""
    # Observação da guia já vem no campo que vai para o aviso. Antes o campo
    # abria vazio e o aviso saía só com "Aviso gerado pelo SGC — solicitação X":
    # o mapa impresso (que lê o MV) nunca mostrava o que a equipe escreveu.
    solicitacao["ObservacaoSGA"] = observacoes_sga(cur, [sid]).get(str(sid), "")
    if r.get("MedicoCod"):
        solicitacao["Cirurgiao"] = f'{r["MedicoCod"]} - {r.get("MedicoNome") or ""}'.strip()
    origem = r.get("Origem")
    lado = {"OD": "D", "D": "D", "DIREITO": "D", "RTE": "D",
            "OE": "E", "E": "E", "ESQUERDO": "E", "LFT": "E",
            "AO": "A", "A": "A", "AMBOS": "A", "BILATERAL": "A",
            # Cirurgia geral sem lado: vai ao MV como 'N'.
            "NAO SE APLICA": "N", "N": "N"}
    for p in solicitacao.get("Procedimentos", []):
        p["Lado"] = lado.get(str(p.get("Lateralidade") or "").strip().upper(), "")
        p["Vinculado"] = mv_aviso_cirurgia.vinculo_sugerido(p.get("ProcedimentoID"), origem)

    pac = {}
    try:
        if str(solicitacao.get("PacienteCodigo") or "").isdigit():
            pac = mv_lookups.paciente_detalhe(int(solicitacao["PacienteCodigo"])) or {}
    except Exception as e:
        print(f"[CIRURGIA] cadastro do paciente no MV não lido: {e}")
    nasc = pac.get("Nascimento") or ""
    if len(nasc) == 10 and nasc[2] == "/":
        nasc = f"{nasc[6:]}-{nasc[3:5]}-{nasc[:2]}"
    solicitacao["PacienteMV"] = {
        "cpf": "".join(ch for ch in (pac.get("CPF") or "") if ch.isdigit()),
        "nascimento": nasc,
        "sexo": {"Masculino": "M", "Feminino": "F"}.get(pac.get("Sexo") or "", ""),
        "mae": pac.get("Mae") or "",
        "cep": "".join(ch for ch in (pac.get("CEP") or "") if ch.isdigit()),
        "endereco": pac.get("Logradouro") or pac.get("Endereco") or "",
        "numero": "".join(ch for ch in (pac.get("Numero") or "") if ch.isdigit()),
        "bairro": pac.get("Bairro") or "",
        "celular": "".join(ch for ch in (pac.get("Telefone") or "") if ch.isdigit())[:11],
        "email": pac.get("Email") or "",
    }


@bp.route('/agendar_sus/<solicitacao_id>')
@login_required
def agendar_cirurgia_sus(solicitacao_id):
    autorizacao_id = request.args.get("autorizacao")
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)

    try:
        solicitacao_id = str(solicitacao_id).strip()

        # =====================================================
        # 🔹 1) Buscar DADOS PRINCIPAIS da solicitação
        #    (pega somente 1, porque nome do paciente é igual em todos)
        # =====================================================
        cur.execute("""
            SELECT 
                SolicitacaoID,
                PacienteID AS PacienteCodigo,
                PacienteNome,
                PacienteTelefone,
                ConvenioCod AS ConvenioCodigo,
                ConvenioNome,
                CirurgiaISN
            FROM solicitacoes
            WHERE SolicitacaoID = %s
            ORDER BY SolicitacaoProcedID
            LIMIT 1
        """, (solicitacao_id,))
        solicitacao = cur.fetchone()

        if not solicitacao:
            return f"❌ Solicitação {solicitacao_id} não encontrada.", 404

        # =====================================================
        # 🔹 2) Buscar TODOS os procedimentos dessa solicitação
        # =====================================================
        cur.execute("""
            SELECT 
                SolicitacaoProcedID,
                ProcedimentoID,
                ProcedimentoNome,
                Lateralidade
            FROM solicitacoes
            WHERE SolicitacaoID = %s
            ORDER BY SolicitacaoProcedID
        """, (solicitacao_id,))
        proc_rows = cur.fetchall()

        procedimentos = []
        for r in proc_rows:
            procedimentos.append({
                "SolicitacaoProcedID": r["SolicitacaoProcedID"],
                "ProcedimentoID": r["ProcedimentoID"],
                "ProcedimentoNome": r["ProcedimentoNome"],
                "Lateralidade": r.get("Lateralidade"),
            })

        solicitacao["Procedimentos"] = procedimentos

        # As salas cirúrgicas vinham da tabela SalaCirurgia do NAJA (SQL Server),
        # que saiu de operação. Sem essa fonte, a lista fica vazia.
        solicitacao["SalasCirurgia"] = []
        solicitacao["AutorizacaoID"] = autorizacao_id or ""

        print(f"[OK] Carregado: {len(procedimentos)} procedimentos para a solicitação SUS {solicitacao_id}")

        # =====================================================
        # 🔹 4) Buscar COMENTÁRIOS da solicitação (apenas usuários; sem "Sistema"/Status alterado)
        # =====================================================
        cur.execute("""
            SELECT
                sc.ComentarioID,
                sc.ComentarioTexto,
                sc.DataRegistro,
                u.Nome AS UsuarioNome
            FROM autorizacaostatushistorico ash
            INNER JOIN statuscomentario sc
                ON sc.StatusHistoricoID = ash.StatusHistoricoID
            LEFT JOIN usuarios u
                ON u.UsuarioID = sc.UsuarioID
            WHERE ash.SolicitacaoID = %s
            ORDER BY sc.DataRegistro ASC
        """, (solicitacao_id,))

        raw = cur.fetchall()
        for c in raw:
            dr = c.get("DataRegistro")
            c["DataRegistroStr"] = dr.strftime("%Y-%m-%d %H:%M:%S") if dr and hasattr(dr, "strftime") else (str(dr) if dr else "")
        solicitacao["Comentarios"] = raw

        return render_template("agendar_cirurgia_sus.html", solicitacao=solicitacao)

    except Exception as e:
        print(f"[ERRO] Erro ao buscar solicitação SUS {solicitacao_id}: {e}")
        import traceback; traceback.print_exc()
        return f"❌ Erro ao buscar solicitação: {e}", 500
    finally:
        cur.close()
        conn.close()


# ======================================================
# 🔹 Inserir Cirurgia (aceita JSON ou FORM) + telemetria steps
#     Fluxo:
#       1) Gera CIR_Num e PRC_Isn e atualiza tabela Codigo
#       2) Insere Cirurgia/Produtos (sem commit)
#       3) Sincroniza anexos com ANX_CodFatoGerador = CIR_Num (mesma transação)
#       4) Commit no SQL Server; depois atualiza MySQL e move status
#       5) Em erro: rollback e retorna mensagem + steps
# ======================================================
# ======================================================
# 🧩 INSERIR CIRURGIA — SQL Server + Atualização MySQL + Auditoria (Seguro)
# ======================================================

def _aviso_vivo(cur, solicitacao_id):
    """Mensagem de recusa se a guia já tem aviso de cirurgia vivo no MV (não cancelado nem
    suspenso — a guia em Cirurgia Suspensa reagenda com aviso novo), ou None.
    Olha os avisos que o SGI criou para ela (avisos_sga) e o vinculado (solicitacoes.CirurgiaISN)."""
    from app.utils import painel_cirurgias
    painel_cirurgias.garantir(cur)
    cur.execute("""SELECT CdAviso, CriadoEm, CriadoPor FROM avisos_sga WHERE SolicitacaoID = %s
                   UNION SELECT CirurgiaISN, NULL, NULL FROM solicitacoes
                    WHERE SolicitacaoID = %s AND CirurgiaISN IS NOT NULL""", (solicitacao_id, solicitacao_id))
    linhas = {int(r["CdAviso"]): r for r in cur.fetchall() if r["CdAviso"]}
    if not linhas:
        return None
    from conexao_mv import fetch_all
    ph = ",".join(str(n) for n in linhas)
    vivos = fetch_all(f"""SELECT a.CD_AVISO_CIRURGIA, a.TP_SITUACAO, g.DT_INICIO_AGE_CIR
                            FROM DBAMV.AVISO_CIRURGIA a LEFT JOIN DBAMV.AGE_CIR g ON g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                           WHERE a.CD_AVISO_CIRURGIA IN ({ph}) AND a.TP_SITUACAO <> 'C'
                             AND NOT (a.TP_SITUACAO = 'P' AND NVL(a.SN_SUSPENSAO, 'N') = 'S')""")
    if not vivos:
        return None
    v = vivos[0]
    r = linhas.get(int(v["CD_AVISO_CIRURGIA"])) or {}
    quando = f" para {v['DT_INICIO_AGE_CIR']:%d/%m/%Y %H:%M}" if v.get("DT_INICIO_AGE_CIR") else ""
    por = (f", criado por {r['CriadoPor']} em {r['CriadoEm']:%d/%m %H:%M}" if r.get("CriadoPor") and r.get("CriadoEm") else "")
    return (f"Esta guia já tem o aviso de cirurgia nº {v['CD_AVISO_CIRURGIA']} no MV{quando}{por}. "
            f"Para mudar data ou sala, transfira o aviso; para agendar de novo, cancele-o antes.")


@bp.route('/inserir', methods=['POST'])
@login_required
@perfil_required("Solicitacao")
def inserir_cirurgia():
    """Efetiva o agendamento da cirurgia: cria o AVISO DE CIRURGIA no MV e move a
    solicitação de 'Liberada' (12) para 'Cirurgia Agendada' (14).

    Antes gravava no NAJA (SQL Server), desativado. Agora usa o MV via
    app/utils/mv_aviso_cirurgia (funções DBAMV.PKG_FSCC_AVISO_CIRURGIA). A
    gravação real depende de SGC_AVISO_CIRURGIA_MV=1; desligada, valida e devolve
    o que gravaria, sem tocar na produção — e o status NÃO é movido (nada foi
    agendado de fato). O código do aviso fica em solicitacoes.CirurgiaISN.
    """
    from app.utils import mv_aviso_cirurgia

    dados = request.get_json(silent=True) or request.form.to_dict() or {}
    solicitacao_id = str(dados.get("solicitacaoId") or dados.get("SolicitacaoID") or "").strip()
    if not solicitacao_id:
        return jsonify({"status": "error", "msg": "Solicitação não informada."}), 400

    # Um aviso por guia. Em 30/11/2026 a M102727 ganhou dois avisos (26284 e 26287) com 70 s de diferença:
    # dois usuários estavam com a tela de agendar aberta e os dois salvaram. A trava (GET_LOCK) segura o
    # agendamento simultâneo da mesma guia, e a conferência recusa guia que já tem aviso vivo no MV.
    trava = get_mysql_connection()
    tcur = trava.cursor(dictionary=True, buffered=True)
    try:
        tcur.execute("SELECT GET_LOCK(%s, 0) AS ok", (f"sgi_aviso_{solicitacao_id}",))
        if not (tcur.fetchone() or {}).get("ok"):
            return jsonify({"status": "error",
                            "msg": "Outro usuário está agendando esta guia agora. Atualize a tela e confira."}), 409
        vivo = _aviso_vivo(tcur, solicitacao_id)
        if vivo:
            return jsonify({"status": "error", "msg": vivo}), 409
        # Guia com paciente sem cadastro no MV (cirurgia geral): decide o servidor, não a
        # tela. O aviso vai sem CD_PACIENTE e o paciente NÃO é cadastrado no MV aqui.
        from app.utils import paciente_sem_cadastro
        # Prontuário ligado depois (Completar dados): vale o paciente da guia, não o nome provisório.
        psc = paciente_sem_cadastro.pendente(tcur, solicitacao_id)
        if psc:
            dados["semCadastro"] = True
            dados["pacienteCodigo"] = ""
            dados["pacienteNome"] = psc["Nome"]
            if psc["Nascimento"]:
                dados["nascimento"] = psc["Nascimento"].strftime("%d/%m/%Y")
            dados["sexo"] = dados.get("sexo") or psc["Sexo"]
            if not "".join(ch for ch in str(dados.get("telefonePaciente") or "") if ch.isdigit()):
                dados["telefonePaciente"] = psc["Telefone"] or ""
        resultado, erro = mv_aviso_cirurgia.criar_aviso(dados)
        if not erro and resultado.get("gravado"):
            # Registra o aviso como do SGI ainda com a trava: é por este registro que o próximo vê que já tem.
            try:
                from app.utils import painel_cirurgias
                painel_cirurgias.registrar(tcur, resultado["cd_aviso"], solicitacao_id,
                                           (session.get("user") or {}).get("Nome"))
                if dados.get("semCadastro"):
                    paciente_sem_cadastro.marcar_aviso(tcur, solicitacao_id, resultado["cd_aviso"])
                trava.commit()
            except Exception as e:
                print(f"[CIRURGIA] aviso {resultado.get('cd_aviso')} criado, mas não registrado como do SGI: {e}")
    finally:
        try:
            tcur.execute("SELECT RELEASE_LOCK(%s)", (f"sgi_aviso_{solicitacao_id}",))
        except Exception:
            pass
        tcur.close(); trava.close()
    if erro:
        return jsonify({"status": "error", "msg": erro}), 400

    redirect_url = "/autorizacao_orientador?status_id=14"

    # Modo validação (gravação desligada): não move status, avisa que não gravou.
    if not resultado.get("gravado"):
        return jsonify({"status": "ok", "gravado": False,
                        "msg": resultado["aviso"], "redirect": redirect_url})

    cd_aviso = resultado["cd_aviso"]

    # Aviso criado no MV → move 12 → 14 (mesmo padrão de autorizacao.vincular_cirurgia).
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute("SELECT StatusID FROM autorizacao WHERE SolicitacaoID=%s", (solicitacao_id,))
        row = cur.fetchone()
        # Geral agenda direto de AUTORIZADO (9), como no NEOH (app/utils/fluxo_geral.py).
        from app.utils import fluxo_geral
        # Cirurgia Suspensa (40): reagendar é o mesmo agendar, com aviso novo.
        reagendando = bool(row) and row["StatusID"] == 40
        pode_agendar = bool(row) and (row["StatusID"] in (12, 40) or (
            row["StatusID"] in fluxo_geral.AGENDA_DE and fluxo_geral.eh_geral(cur, solicitacao_id)))
        # Fluxo Particular: agendamento rápido também direto de Solicitações.
        if bool(row) and not pode_agendar:
            from app.utils import fluxo_particular
            pode_agendar = (fluxo_particular.eh_particular(cur, solicitacao_id)
                            and fluxo_particular.pode_agendar_rapido(cur, solicitacao_id, row["StatusID"]))
        # Fluxo SUS do Geral: agenda de Apto para Cirurgia (47) e volta ao quadro dele.
        try:
            from app.utils import fluxo_sus as _fsus
            if bool(row) and _fsus.eh_sus(cur, solicitacao_id):
                if not pode_agendar:
                    pode_agendar = _fsus.pode_agendar(cur, solicitacao_id, row["StatusID"])
                from urllib.parse import quote as _q
                redirect_url = f"/fluxo_sus?status_id=14&busca={_q(str(solicitacao_id))}"
        except Exception as e:
            print(f"[CIRURGIA] destino do SUS: {e}")
        # Guia do Fluxo Particular: depois de agendar, volta ao quadro dele. Com o
        # orçamento pago (ou sem orçamento) vai para Cirurgia Agendada (14); ainda
        # aguardando pagamento, para Cirurgia Agendada (Aguardando Pagamento) (44),
        # que passa sozinha para a 14 quando o pagamento fecha (23/12/2026).
        destino_id, destino_nome, destino_pgto = 14, "Cirurgia Agendada", ""
        try:
            from app.utils import fluxo_particular as _fpr
            if _fpr.eh_particular(cur, solicitacao_id):
                if pode_agendar:
                    destino_id, destino_nome, destino_pgto = _fpr.destino_agendamento(cur, solicitacao_id)
                from urllib.parse import quote
                redirect_url = f"/fluxo_particular?status_id={destino_id}&busca={quote(str(solicitacao_id))}"
        except Exception as e:
            print(f"[CIRURGIA] destino do particular: {e}")
        if pode_agendar:
            cur.execute("UPDATE solicitacoes SET CirurgiaISN=%s WHERE SolicitacaoID=%s",
                        (cd_aviso, solicitacao_id))
            cur.execute("""SELECT COALESCE(MAX(Posicao),0)+1 AS NovaPos
                             FROM autorizacaostatushistorico WHERE SolicitacaoID=%s""",
                        (solicitacao_id,))
            nova_pos = cur.fetchone()["NovaPos"]
            coment = (f"Cirurgia reagendada: novo aviso de cirurgia nº {cd_aviso} criado no MV"
                      if reagendando else f"Aviso de cirurgia nº {cd_aviso} criado no MV")
            coment += f" — Status: {destino_nome}"
            if destino_pgto:
                coment += f" ({destino_pgto})"
            if dados.get("semCadastro"):
                coment += (" (paciente sem cadastro no MV: a recepção vincula o cadastro ao aviso"
                           " na admissão)")
            cur.execute("""INSERT INTO autorizacaostatushistorico
                             (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                           VALUES (%s, %s, %s, NOW(), %s)""",
                        (solicitacao_id, destino_id, coment[:255], nova_pos))
            hist_id = cur.lastrowid
            cur.execute("""UPDATE autorizacao SET StatusHistoricoID=%s, StatusID=%s,
                             DataRegistro=NOW(), Comentario=%s WHERE SolicitacaoID=%s""",
                        (hist_id, destino_id, coment[:255], solicitacao_id))
            cur.execute("""UPDATE agendamentos SET StatusAgendamento='Cirurgia Agendada'
                            WHERE SolicitacaoID=%s""", (solicitacao_id,))
            conn.commit()
            try:
                from app.routes.autorizacao import limpar_contadores
                limpar_contadores()
            except Exception:
                pass
        else:
            # Aviso gravado, mas a solicitação não estava em 12: não força o status,
            # só registra o número do aviso.
            cur.execute("UPDATE solicitacoes SET CirurgiaISN=%s WHERE SolicitacaoID=%s",
                        (cd_aviso, solicitacao_id))
            conn.commit()
    except Exception as e:
        conn.rollback()
        # O aviso JÁ foi criado no MV; avisa para não perder o rastro.
        return jsonify({"status": "error",
                        "msg": (f"Aviso nº {cd_aviso} criado no MV, mas falhou ao mover o "
                                f"status no SGI: {e}. Ajuste o status manualmente.")}), 500
    finally:
        cur.close()
        conn.close()

    return jsonify({"status": "ok", "gravado": True,
                    "msg": f"Cirurgia agendada — aviso nº {cd_aviso} criado no MV.",
                    "redirect": redirect_url})
