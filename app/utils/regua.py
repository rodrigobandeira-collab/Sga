"""Régua de escalonamento: guia parada além do prazo da etapa avisa alguém,
e quanto mais tempo passa, mais alto o aviso sobe.

O PRAZO é o de Configurações › Tempos e alertas (etapa, convênio, padrão —
tempos.Alertas). A régua diz o que acontece DEPOIS dele: cada regra é um nível
("X horas após o prazo, avisar os perfis Y"), e pode valer para uma etapa só
ou todas, para um convênio só ou todos.

Dois canais, com ritmos diferentes, a pedido do hospital:

  AVISO NO SISTEMA  quando a guia atinge o nível, cada usuário ativo dos perfis
                    do nível recebe um Lembrete (o popup que já existe). UMA vez
                    por passagem da guia pela etapa: o disparo é registrado pelo
                    StatusHistoricoID, que muda quando a guia muda de etapa.
  E-MAIL            UM por dia por pessoa, no horário configurado, com a lista
                    de todas as guias com prazo vencido nos níveis que a avisam.
                    Vai para o e-mail do cadastro do usuário do perfil. Precisa
                    de SMTP (Configurações › E-mail (SMTP)); sem ele, não envia e registra.

Quem roda é um verificador dentro do próprio serviço (iniciar_verificador),
a cada 15 minutos, com trava no MySQL para não rodar duas vezes ao mesmo tempo.
"""
import os
import threading
import time
from datetime import date, datetime

from app.utils.esquema import uma_vez

TODAS = 0
# Etapas de fim de linha: a guia está parada nelas porque acabou, não porque
# alguém esqueceu. Cirurgia Realizada, Cancelada, Não Realizará, Desistência,
# Tratando por outro sistema.
TERMINAIS = {15, 16, 17, 24, 37}
INTERVALO_SEG = 15 * 60
CHAVE_HORA_EMAIL = "regua_hora_email"      # configuracoes_tempo, StatusID 0
HORA_EMAIL_PADRAO = 7

DDL = [
    """
    CREATE TABLE IF NOT EXISTS regua_regras (
        RegraID         INT AUTO_INCREMENT PRIMARY KEY,
        StatusID        INT NOT NULL DEFAULT 0,
        ConvenioCod     INT NULL,
        Nivel           INT NOT NULL DEFAULT 1,
        HorasAposPrazo  INT NOT NULL DEFAULT 0,
        AvisoSistema    TINYINT(1) NOT NULL DEFAULT 1,
        Email           TINYINT(1) NOT NULL DEFAULT 0,
        Ativo           TINYINT(1) NOT NULL DEFAULT 1,
        AtualizadoEm    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        AtualizadoPor   VARCHAR(150) NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS regua_regra_perfis (
        RegraID   INT NOT NULL,
        PerfilID  INT NOT NULL,
        PRIMARY KEY (RegraID, PerfilID)
    ) ENGINE=InnoDB
    """,
    """
    CREATE TABLE IF NOT EXISTS regua_disparos (
        StatusHistoricoID INT NOT NULL,
        RegraID           INT NOT NULL,
        SolicitacaoID     VARCHAR(20) NOT NULL,
        DisparadoEm       DATETIME NOT NULL,
        Destinatarios     INT NOT NULL DEFAULT 0,
        PRIMARY KEY (StatusHistoricoID, RegraID)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS regua_emails (
        Dia        DATE NOT NULL,
        UsuarioID  INT NOT NULL,
        Email      VARCHAR(255) NULL,
        Guias      INT NOT NULL DEFAULT 0,
        Situacao   VARCHAR(20) NOT NULL,
        Detalhe    VARCHAR(500) NULL,
        EnviadoEm  DATETIME NOT NULL,
        PRIMARY KEY (Dia, UsuarioID)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
]


def garantir(cur):
    if uma_vez("regua_escalonamento"):
        for ddl in DDL:
            cur.execute(ddl)


def _d(cur, r):
    return r if isinstance(r, dict) else dict(zip(cur.column_names, r))


# --------------------------------------------------------------- regras
def regras(cur, so_ativas=False):
    """Lista de regras, cada uma com "Perfis": [PerfilID...]."""
    garantir(cur)
    cur.execute("SELECT * FROM regua_regras" + (" WHERE Ativo = 1" if so_ativas else "")
                + " ORDER BY StatusID, ConvenioCod, Nivel, HorasAposPrazo")
    lista = [_d(cur, r) for r in cur.fetchall()]
    cur.execute("SELECT RegraID, PerfilID FROM regua_regra_perfis")
    perfis = {}
    for r in cur.fetchall():
        r = _d(cur, r)
        perfis.setdefault(r["RegraID"], []).append(int(r["PerfilID"]))
    for r in lista:
        r["Perfis"] = sorted(perfis.get(r["RegraID"], []))
    return lista


def salvar_regras(cur, lista, usuario=None):
    """Troca todas as regras. Os disparos antigos ficam (histórico)."""
    garantir(cur)
    cur.execute("DELETE FROM regua_regra_perfis")
    cur.execute("DELETE FROM regua_regras")
    gravadas = 0
    for r in lista or []:
        try:
            status = int(r.get("StatusID") or 0)
            conv = r.get("ConvenioCod")
            conv = int(conv) if str(conv or "").strip() not in ("", "0") else None
            nivel = max(1, int(r.get("Nivel") or 1))
            horas = max(0, int(r.get("HorasAposPrazo") or 0))
        except (TypeError, ValueError):
            continue
        perfis = sorted({int(p) for p in (r.get("Perfis") or []) if str(p).isdigit()})
        if not perfis:
            continue
        # Mantém o RegraID quando veio: o disparo já feito continua valendo e a
        # guia não é avisada de novo só porque alguém salvou a tela.
        rid = r.get("RegraID")
        rid = int(rid) if str(rid or "").isdigit() else None
        cur.execute("""INSERT INTO regua_regras
                          (RegraID, StatusID, ConvenioCod, Nivel, HorasAposPrazo,
                           AvisoSistema, Email, Ativo, AtualizadoPor)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (rid, status, conv, nivel, horas,
                     1 if r.get("AvisoSistema", True) else 0, 1 if r.get("Email") else 0,
                     1 if r.get("Ativo", True) else 0, (usuario or "")[:150] or None))
        rid = rid or cur.lastrowid
        cur.executemany("INSERT INTO regua_regra_perfis (RegraID, PerfilID) VALUES (%s, %s)",
                        [(rid, p) for p in perfis])
        gravadas += 1
    return gravadas


def hora_email(cur):
    try:
        cur.execute("SELECT Valor FROM configuracoes_tempo WHERE Chave = %s AND StatusID = 0",
                    (CHAVE_HORA_EMAIL,))
        r = cur.fetchone()
        if r:
            return int(_d(cur, r)["Valor"])
    except Exception:
        pass
    return HORA_EMAIL_PADRAO


def salvar_hora_email(cur, hora, usuario=None):
    h = max(0, min(23, int(hora)))
    cur.execute("""INSERT INTO configuracoes_tempo (Chave, StatusID, Valor, AtualizadoPor)
                   VALUES (%s, 0, %s, %s)
                   ON DUPLICATE KEY UPDATE Valor = VALUES(Valor), AtualizadoPor = VALUES(AtualizadoPor)""",
                (CHAVE_HORA_EMAIL, h, (usuario or "")[:150]))


# --------------------------------------------------------------- atrasos
def atrasadas(cur, agora=None):
    """Guias paradas além do prazo, com os níveis da régua já atingidos.

    Cada item: SolicitacaoID, PacienteNome, StatusID, StatusNome, ConvenioCod,
    ConvenioNome, StatusHistoricoID, HorasParado, Prazo, HorasAtraso,
    Niveis (regras atingidas), Proxima (próxima regra, se houver).
    """
    from app.utils import tempos
    garantir(cur)
    agora = agora or datetime.now()
    alertas = tempos.carregar(cur)
    todas = regras(cur, so_ativas=True)
    # Etapa atual = a última do HISTÓRICO (maior Posicao), o mesmo critério da
    # tela de Solicitações. Ler só de `autorizacao` deixava de fora as guias da
    # fila de entrada, que ainda não têm linha lá.
    cur.execute("""
        SELECT h.SolicitacaoID, h.StatusID, h.StatusHistoricoID, h.DataRegistro,
               st.StatusNome, s.PacienteNome, s.ConvenioCod, s.ConvenioNome, s.Marca,
               s.Procedimentos, s.ProcedimentoIDs
          FROM autorizacaostatushistorico h
          JOIN (SELECT SolicitacaoID, MAX(Posicao) AS p
                  FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
            ON u.SolicitacaoID = h.SolicitacaoID AND u.p = h.Posicao
          JOIN (SELECT SolicitacaoID, MIN(PacienteNome) AS PacienteNome,
                       MAX(ConvenioCod) AS ConvenioCod, MAX(ConvenioNome) AS ConvenioNome,
                       MAX(Marca) AS Marca,
                       GROUP_CONCAT(DISTINCT ProcedimentoNome ORDER BY ProcedimentoNome
                                    SEPARATOR ' + ') AS Procedimentos,
                       GROUP_CONCAT(DISTINCT ProcedimentoID) AS ProcedimentoIDs
                  FROM solicitacoes GROUP BY SolicitacaoID) s ON s.SolicitacaoID = h.SolicitacaoID
          LEFT JOIN statusautorizacao st ON st.StatusID = h.StatusID
         WHERE h.DataRegistro IS NOT NULL
           -- Guia de quimio com todas as aplicações canceladas não aparece em
           -- tela nenhuma (a Quimio só mostra aplicação viva): cobrar o atraso
           -- dela era apontar para um card que ninguém acha.
           AND NOT EXISTS (SELECT 1 FROM aplicacao_ocular ap
                            WHERE ap.SolicitacaoID = h.SolicitacaoID
                            GROUP BY ap.SolicitacaoID
                           HAVING SUM(ap.Cancelada = 0) = 0)
    """)
    linhas = [_d(cur, x) for x in cur.fetchall()]
    # "Todas as etapas" = as que alguma tela de trabalho mostra (Configurações ›
    # Etapas por tela), fora as de fim de linha.
    try:
        cur.execute("SELECT DISTINCT StatusID FROM status_etapas_tela")
        em_tela = {int(_d(cur, x)["StatusID"]) for x in cur.fetchall()}
    except Exception:
        em_tela = set()
    saida = []
    for r in linhas:
        if r["StatusID"] in TERMINAIS or (em_tela and r["StatusID"] not in em_tela):
            continue
        horas = (agora - r["DataRegistro"]).total_seconds() / 3600
        prazo = alertas.horas(r["StatusID"], r["ConvenioCod"])
        if horas < prazo:
            continue
        atraso = horas - prazo
        aplic = [g for g in todas
                 if g["StatusID"] in (TODAS, r["StatusID"])
                 and (g["ConvenioCod"] is None or g["ConvenioCod"] == r["ConvenioCod"])]
        aplic.sort(key=lambda g: (g["HorasAposPrazo"], g["Nivel"]))
        r.update(HorasParado=horas, Prazo=prazo, HorasAtraso=atraso,
                 Niveis=[g for g in aplic if atraso >= g["HorasAposPrazo"]],
                 Proxima=next((g for g in aplic if atraso < g["HorasAposPrazo"]), None))
        r["NivelAtual"] = max((g["Nivel"] for g in r["Niveis"]), default=0)
        saida.append(r)
    saida.sort(key=lambda x: -x["HorasAtraso"])
    return saida


def _usuarios_dos_perfis(cur, perfis):
    if not perfis:
        return []
    marcas = ", ".join(["%s"] * len(perfis))
    cur.execute(f"""SELECT UsuarioID, Nome, Email, PerfilID FROM usuarios
                     WHERE Ativo = 1 AND PerfilID IN ({marcas})""", list(perfis))
    return [_d(cur, r) for r in cur.fetchall()]


def _horas_txt(h):
    h = int(h)
    return f"{h // 24}d {h % 24}h" if h >= 24 else f"{h}h"


# --------------------------------------------------------------- disparos
def disparar_avisos(cur, conn):
    """Lembrete no sistema para cada nível recém-atingido. Devolve quantos."""
    feitos = 0
    for g in atrasadas(cur):
        for regra in g["Niveis"]:
            if not regra["AvisoSistema"]:
                continue
            cur.execute("""SELECT 1 FROM regua_disparos
                            WHERE StatusHistoricoID = %s AND RegraID = %s""",
                        (g["StatusHistoricoID"] or 0, regra["RegraID"]))
            if cur.fetchone():
                continue
            destinos = _usuarios_dos_perfis(cur, regra["Perfis"])
            msg = (f"Régua nível {regra['Nivel']}: {g['PacienteNome'] or ''} está em "
                   f"“{g['StatusNome'] or g['StatusID']}” há {_horas_txt(g['HorasParado'])} "
                   f"(prazo {_horas_txt(g['Prazo'])}, atraso {_horas_txt(g['HorasAtraso'])})"
                   + (f" · {g['ConvenioNome']}" if g.get("ConvenioNome") else "") + ".")
            for u in destinos:
                cur.execute("""INSERT INTO lembretes_autorizacao
                                  (UsuarioID, SolicitacaoID, DataHora, Mensagem, Concluido)
                               VALUES (%s, %s, NOW(), %s, 0)""",
                            (u["UsuarioID"], g["SolicitacaoID"], msg[:500]))
            cur.execute("""INSERT INTO regua_disparos
                              (StatusHistoricoID, RegraID, SolicitacaoID, DisparadoEm, Destinatarios)
                           VALUES (%s, %s, %s, NOW(), %s)""",
                        (g["StatusHistoricoID"] or 0, regra["RegraID"], g["SolicitacaoID"], len(destinos)))
            conn.commit()
            feitos += 1
    return feitos


def smtp_config():
    """Servidor de e-mail: Configurações › E-mail (SMTP), ou SGC_SMTP_* no .env."""
    from app.utils import smtp
    return smtp.config()


def _enviar_email(cfg, para, assunto, html, texto):
    import smtplib
    from email.message import EmailMessage
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = assunto, cfg["from"], para
    # Mensagem automática: evita resposta automática ("fora do escritório") de volta.
    m["Auto-Submitted"] = "auto-generated"
    m["X-Auto-Response-Suppress"] = "All"
    m.set_content(texto)
    m.add_alternative(html, subtype="html")
    if cfg["port"] == 465:
        s = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=20)
    else:
        s = smtplib.SMTP(cfg["host"], cfg["port"], timeout=20)
        if cfg["tls"]:
            s.starttls()
    try:
        if cfg["user"]:
            s.login(cfg["user"], cfg["password"])
        s.send_message(m)
    finally:
        s.quit()


def montar_emails(cur):
    """{UsuarioID: {"usuario", "guias": [...]}} — o resumo de cada pessoa."""
    por_usuario = {}
    for g in atrasadas(cur):
        for regra in g["Niveis"]:
            if not regra["Email"]:
                continue
            for u in _usuarios_dos_perfis(cur, regra["Perfis"]):
                item = por_usuario.setdefault(u["UsuarioID"], {"usuario": u, "guias": {}})
                atual = item["guias"].get(g["SolicitacaoID"])
                if not atual or regra["Nivel"] > atual["_nivel"]:
                    item["guias"][g["SolicitacaoID"]] = dict(g, _nivel=regra["Nivel"])
    for item in por_usuario.values():
        item["guias"] = sorted(item["guias"].values(), key=lambda x: -x["HorasAtraso"])
    return por_usuario


def enviar_resumo_diario(cur, conn, forcar=False, agora=None):
    """Envia o resumo do dia a quem ainda não recebeu. Devolve (enviados, aviso)."""
    garantir(cur)
    agora = agora or datetime.now()
    if not forcar and agora.hour < hora_email(cur):
        return 0, None
    hoje = agora.date()
    cfg = smtp_config()
    enviados = 0
    for uid, item in montar_emails(cur).items():
        cur.execute("SELECT 1 FROM regua_emails WHERE Dia = %s AND UsuarioID = %s", (hoje, uid))
        if cur.fetchone() and not forcar:
            continue
        u = item["usuario"]
        email = (u.get("Email") or "").strip()
        situacao, detalhe = "enviado", None
        if not email:
            situacao, detalhe = "sem_email", "Usuário sem e-mail no cadastro."
        elif not cfg:
            situacao, detalhe = "sem_smtp", "Servidor de e-mail não configurado (Configurações › E-mail)."
        else:
            assunto, html, texto = montar_mensagem(cur, u["Nome"], item["guias"], agora)
            try:
                _enviar_email(cfg, email, assunto, html, texto)
                enviados += 1
            except Exception as e:
                situacao, detalhe = "erro", str(e)[:500]
        cur.execute("""REPLACE INTO regua_emails (Dia, UsuarioID, Email, Guias, Situacao, Detalhe, EnviadoEm)
                       VALUES (%s, %s, %s, %s, %s, %s, NOW())""",
                    (hoje, uid, email or None, len(item["guias"]), situacao, detalhe))
        conn.commit()
    return enviados, (None if cfg else "SMTP não configurado")


# --------------------------------------------------------------- mensagem
URL_SISTEMA = os.getenv("SGC_URL_PUBLICA", "https://agendamento.maxdayhospital.com").rstrip("/")


def _detalhes(cur, ids):
    """Procedimentos, médico, telefone, lateralidade e orientador de cada guia."""
    if not ids:
        return {}
    marcas = ", ".join(["%s"] * len(ids))
    cur.execute(f"""SELECT SolicitacaoID, MIN(PacienteID) AS PacienteID,
                           GROUP_CONCAT(ProcedimentoNome ORDER BY SolicitacaoProcedID SEPARATOR '||') AS Procs,
                           MAX(MedicoNome) AS MedicoNome, MAX(PacienteTelefone) AS Telefone,
                           GROUP_CONCAT(DISTINCT NULLIF(Lateralidade, '') SEPARATOR '/') AS Lados
                      FROM solicitacoes WHERE SolicitacaoID IN ({marcas})
                     GROUP BY SolicitacaoID""", list(ids))
    det = {r["SolicitacaoID"]: r for r in (_d(cur, x) for x in cur.fetchall())}
    try:
        from app.utils import orientador
        for sid, o in orientador.da_solicitacao(cur, list(ids)).items():
            if sid in det:
                det[sid]["Orientador"] = o["OrientadorNome"]
    except Exception:
        pass
    return det


def _procs_txt(procs):
    """"2× FACECTOMIA…" em vez do nome repetido."""
    from collections import Counter
    itens = [p for p in (procs or "").split("||") if p]
    return "; ".join((f"{n}× {p}" if n > 1 else p) for p, n in Counter(itens).items()) or "—"


def _esc(v):
    import html as _h
    return _h.escape(str(v if v is not None else ""))


def montar_mensagem(cur, nome, guias, agora=None, simulacao=False):
    """(assunto, html, texto) do resumo: totais por etapa em cima, a lista embaixo.

    HTML em tabelas e estilo inline porque é o que Outlook e Gmail respeitam.
    """
    agora = agora or datetime.now()
    det = _detalhes(cur, [g["SolicitacaoID"] for g in guias])
    por_etapa = {}
    for g in guias:
        por_etapa.setdefault(g["StatusNome"] or str(g["StatusID"]), []).append(g)
    etapas = sorted(por_etapa.items(), key=lambda kv: -max(x["HorasAtraso"] for x in kv[1]))

    def nivel_de(g):
        return g.get("_nivel", g.get("NivelAtual", 0)) or 0

    cor_nivel = {0: ("#eef1f5", "#6b7480"), 1: ("#fff4d6", "#8a5a00"), 2: ("#ffe3cc", "#9a3d00")}
    th = ("padding:8px 10px;text-align:left;font-size:11px;letter-spacing:.04em;text-transform:uppercase;"
          "color:#6b7480;background:#f4f6f9;border-bottom:1px solid #e2e5ea")
    td = "padding:8px 10px;font-size:13px;color:#1c2126;border-bottom:1px solid #eef0f3;vertical-align:top"

    resumo = "".join(
        f"<tr><td style='{td}'><b>{_esc(nome_e)}</b></td>"
        f"<td style='{td};text-align:center'>{len(lista)}</td>"
        f"<td style='{td}'>{_horas_txt(max(x['HorasAtraso'] for x in lista))}</td>"
        f"<td style='{td}'>{_horas_txt(sum(x['HorasAtraso'] for x in lista) / len(lista))}</td>"
        f"<td style='{td};text-align:center'>{max(nivel_de(x) for x in lista) or '—'}</td></tr>"
        for nome_e, lista in etapas)

    blocos = []
    for nome_e, lista in etapas:
        linhas = []
        for g in sorted(lista, key=lambda x: -x["HorasAtraso"]):
            d = det.get(g["SolicitacaoID"], {})
            n = nivel_de(g)
            fundo, tinta = cor_nivel.get(n, ("#fde2e1", "#af2c1f"))
            lados = f" · {_esc(d.get('Lados'))}" if d.get("Lados") else ""
            tel = f" · {_esc(d.get('Telefone'))}" if d.get("Telefone") else ""
            linhas.append(
                f"<tr><td style='{td}'><b>{_esc(g['PacienteNome'])}</b><br>"
                f"<span style='color:#6b7480;font-size:12px'>guia {_esc(g['SolicitacaoID'])} · "
                f"pront. {_esc(d.get('PacienteID'))}{tel}</span></td>"
                f"<td style='{td}'>{_esc(_procs_txt(d.get('Procs')))}{lados}</td>"
                f"<td style='{td}'>{_esc(d.get('MedicoNome') or '—')}</td>"
                f"<td style='{td}'>{_esc(g.get('ConvenioNome') or '—')}</td>"
                f"<td style='{td}'>{_esc(d.get('Orientador') or '—')}</td>"
                f"<td style='{td};white-space:nowrap'>{_horas_txt(g['HorasParado'])}<br>"
                f"<span style='color:#6b7480;font-size:12px'>prazo {_horas_txt(g['Prazo'])}</span></td>"
                f"<td style='{td};white-space:nowrap;color:#af2c1f'><b>{_horas_txt(g['HorasAtraso'])}</b></td>"
                f"<td style='{td};text-align:center'><span style='display:inline-block;padding:2px 9px;"
                f"border-radius:10px;background:{fundo};color:{tinta};font-weight:bold'>{n or '—'}</span></td></tr>")
        blocos.append(
            f"<h3 style='margin:26px 0 8px;font-size:15px;color:#1c2126'>{_esc(nome_e)} "
            f"<span style='font-weight:normal;color:#6b7480'>· {len(lista)} guia(s)</span></h3>"
            "<table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse;border:1px solid #e2e5ea'>"
            f"<tr><th style='{th}'>Paciente</th><th style='{th}'>Procedimento</th><th style='{th}'>Médico</th>"
            f"<th style='{th}'>Convênio</th><th style='{th}'>Orientador</th><th style='{th}'>Parada há</th>"
            f"<th style='{th}'>Atraso</th><th style='{th}'>Nível</th></tr>{''.join(linhas)}</table>")

    aviso_sim = ("<div style='background:#fff4d6;color:#8a5a00;padding:10px 12px;border-radius:6px;"
                 "font-size:13px;margin-bottom:14px'><b>SIMULAÇÃO</b> — exemplo do e-mail diário, com as "
                 "guias que estão com prazo vencido agora.</div>") if simulacao else ""
    html = (
        "<div style='font-family:Arial,Helvetica,sans-serif;max-width:1000px;color:#1c2126'>"
        f"{aviso_sim}"
        "<h2 style='margin:0 0 4px;font-size:19px'>Guias com prazo vencido</h2>"
        f"<p style='margin:0 0 16px;color:#6b7480;font-size:13px'>{agora.strftime('%d/%m/%Y %H:%M')} · "
        f"{len(guias)} guia(s) em {len(etapas)} etapa(s)</p>"
        "<p style='margin:0 0 12px;color:#8e969f;font-size:12px'>Mensagem automática — não responda este e-mail.</p>"
        f"<p style='font-size:14px'>Olá, {_esc(nome)}. Estas guias estão paradas além do prazo da etapa:</p>"
        "<h3 style='margin:18px 0 8px;font-size:15px'>Resumo por etapa</h3>"
        "<table cellpadding='0' cellspacing='0' style='border-collapse:collapse;border:1px solid #e2e5ea;min-width:520px'>"
        f"<tr><th style='{th}'>Etapa</th><th style='{th};text-align:center'>Guias</th><th style='{th}'>Maior atraso</th>"
        f"<th style='{th}'>Atraso médio</th><th style='{th};text-align:center'>Nível máx.</th></tr>{resumo}"
        f"<tr><td style='{td};background:#f4f6f9'><b>Total</b></td>"
        f"<td style='{td};background:#f4f6f9;text-align:center'><b>{len(guias)}</b></td>"
        f"<td style='{td};background:#f4f6f9' colspan='3'></td></tr></table>"
        + "".join(blocos) +
        f"<p style='margin:24px 0 0'><a href='{URL_SISTEMA}/painel/atrasos' "
        "style='background:#2c6fb7;color:#fff;text-decoration:none;padding:9px 16px;border-radius:6px;font-size:13px'>"
        "Abrir o painel de atrasos</a></p>"
        "<p style='color:#8e969f;font-size:11.5px;margin-top:20px'>Enviado pelo SGI uma vez por dia, "
        "conforme a régua de escalonamento (Configurações › Tempos e alertas).<br>"
        "<b>Este é um e-mail automático: não responda.</b> As respostas não são lidas; "
        "para tratar uma guia, use o SGI.</p></div>")

    texto = [f"Guias com prazo vencido — {agora.strftime('%d/%m/%Y %H:%M')} — {len(guias)} guia(s)",
             "Mensagem automática — não responda este e-mail.", ""]
    for nome_e, lista in etapas:
        texto.append(f"{nome_e} ({len(lista)})")
        for g in sorted(lista, key=lambda x: -x["HorasAtraso"]):
            d = det.get(g["SolicitacaoID"], {})
            texto.append(f"  - {g['PacienteNome']} · {g['SolicitacaoID']} · {_procs_txt(d.get('Procs'))} · "
                         f"{d.get('MedicoNome') or '—'} · {g.get('ConvenioNome') or '—'} · "
                         f"parada {_horas_txt(g['HorasParado'])} · atraso {_horas_txt(g['HorasAtraso'])}")
        texto.append("")
    assunto = (("[SIMULAÇÃO] " if simulacao else "")
               + f"SGI · {len(guias)} guia(s) com prazo vencido em {len(etapas)} etapa(s)")
    return assunto, html, "\n".join(texto)


def enviar_simulacao(cur, para, nome):
    """Manda para `para` o e-mail diário montado com TODAS as guias vencidas agora."""
    cfg = smtp_config()
    if not cfg:
        raise RuntimeError("Servidor de e-mail não configurado.")
    guias = atrasadas(cur)
    if not guias:
        raise RuntimeError("Nenhuma guia com prazo vencido agora.")
    assunto, html, texto = montar_mensagem(cur, nome, guias, simulacao=True)
    _enviar_email(cfg, para, assunto, html, texto)
    return len(guias)


# --------------------------------------------------------------- verificador
def rodar_uma_vez():
    """Uma passada: avisos no sistema e, no horário, o resumo por e-mail."""
    from app.utils.database import get_mysql_connection
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        garantir(cur)
        conn.commit()
        cur.execute("SELECT GET_LOCK('sgc_regua', 0) AS ok")
        if not _d(cur, cur.fetchone())["ok"]:
            return
        try:
            n = disparar_avisos(cur, conn)
            e, _ = enviar_resumo_diario(cur, conn)
            if n or e:
                print(f"[REGUA] {n} aviso(s) no sistema, {e} e-mail(s).")
        finally:
            cur.execute("SELECT RELEASE_LOCK('sgc_regua')")
            cur.fetchall()
    except Exception as ex:
        conn.rollback()
        print(f"[REGUA] falha: {ex}")
    finally:
        cur.close()
        conn.close()


_iniciado = False


def iniciar_verificador():
    """Liga o verificador em segundo plano (uma vez por processo).

    Desligável com SGC_REGUA=0 — scripts e testes não devem disparar avisos.
    """
    global _iniciado
    if _iniciado or os.getenv("SGC_REGUA", "1").strip() == "0":
        return
    _iniciado = True

    def laco():
        time.sleep(60)     # deixa o serviço subir antes da primeira passada
        while True:
            rodar_uma_vez()
            time.sleep(INTERVALO_SEG)

    threading.Thread(target=laco, name="regua-escalonamento", daemon=True).start()
