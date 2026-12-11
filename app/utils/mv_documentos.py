"""Documentos do atendimento (ficha e descrição cirúrgica) impressos pelo SGA.

No MV esses documentos saem da tela de atendimento (REPO_ATE → CD_MODULO) e
são relatórios do gerador novo (Stimulsoft), guardados em REMWEB.REPORT
(MODULE_ID = CD_MODULO, CONTENT = o .mrt em base64). Cada um traz o próprio
SQL (fonte FICHA, e AUXILIAR nas descrições que têm 1º auxiliar) e os textos
fixos: título (Text3), cabeçalho do bloco final (Text69), corpo em HTML
(Text66), assinatura (Text71) e o logo (Image1).

O SGA lê o relatório de lá a cada impressão e roda o MESMO SQL, então o que a
equipe alterar no MV (texto da descrição, consulta) aparece aqui sem mexer no
código. O layout do cabeçalho é o padrão da ficha do MV, montado em HTML.

Documentos usados (levantados em 20/10/2026 no atendimento 40692):
  77   MV - Ficha de Atend CONV_PART - EXTERNO  (USR_MV_-_FICHA_DE_ATEND_CONV_PART_)
  271  FACECTOMIA                               (USR_FACECTOMIA)
e as demais descrições cirúrgicas do atendimento externo (TP_ACAO 'TD') que
usam o mesmo layout (título "DESCRIÇÃO CIRURGICA").

Os termos de consentimento (84 cirurgia, 78 anestesia) não seguem o layout da
ficha: são páginas desenhadas à mão no Stimulsoft (textos soltos em posição
fixa, em cm). Esses o SGA desenha componente a componente, na mesma posição
("layout livre", montar_livre).
"""
import base64
import html
import os
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from datetime import date, datetime

FICHA_EXTERNO = int(os.getenv("SGC_DOC_FICHA_EXTERNO", "77"))
# Termos de consentimento, na ordem em que aparecem no SGA (cirurgia, anestesia)
TERMOS = [int(x) for x in os.getenv("SGC_DOC_TERMOS", "84,78").split(",") if x.strip().isdigit()]
ACAO_EXTERNO = "TD"           # REPO_ATE.TP_ACAO dos documentos do atendimento externo
_CACHE = {}                   # cd_modulo -> (instante, relatório decodificado)
_CACHE_LISTA = {}
_LOCK_LISTA = __import__("threading").Lock()
_TTL = 600


def _sem_acento(s):
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn").upper()


def _ler_report(cd_modulo):
    """Conteúdo (.mrt decodificado) do relatório do módulo, ou None."""
    from conexao_mv import get_mv_connection
    with get_mv_connection() as con:
        with con.cursor() as cur:
            cur.execute("""SELECT REPORT_NAME, CONTENT FROM REMWEB.REPORT
                            WHERE MODULE_ID = :m ORDER BY DT_LAST_MODIFIED DESC""", {"m": cd_modulo})
            r = cur.fetchone()
            if not r or r[1] is None:
                return None
            bruto = r[1].read()
    try:
        return r[0], base64.b64decode(bruto).decode("utf-8")
    except Exception:
        return r[0], bruto


def _componente(xml, nome):
    m = re.search(rf"<{nome} Ref=\"\d+\"[^>]*>(.*?)</{nome}>", xml, re.S)
    return m.group(1) if m else None


def _texto(xml, nome):
    c = _componente(xml, nome)
    if not c:
        return None
    m = re.search(r"<Text>(.*?)</Text>", c, re.S)
    return html.unescape(m.group(1)) if m else None


def _parse(xml):
    fontes = {}
    for alias, sql in re.findall(
            r'type="Stimulsoft\.Report\.Dictionary\.Sti\w*Source"><Alias>(.*?)</Alias>.*?<SqlCommand>(.*?)</SqlCommand>',
            xml, re.S):
        fontes[alias.upper()] = html.unescape(sql)
    logo = None
    img = _componente(xml, "Image1")
    if img:
        m = re.search(r"<ImageBytes>(.*?)</ImageBytes>", img, re.S)
        if m:
            logo = m.group(1).strip()
    return {
        "fontes": fontes,
        "titulo": _texto(xml, "Text3"),
        "cabecalho": _texto(xml, "Text69"),
        "corpo": _texto(xml, "Text66"),
        "assinatura": _texto(xml, "Text71"),
        "local": _texto(xml, "Text84"),
        "logo": logo,
        "auxiliar": "AUXILIAR" in fontes,
        "secundarios": "PROCED. SECUND" in xml,
        "paginas": _paginas(xml),
    }


def _cm(v):
    return [float(x.replace(",", ".")) for x in (v or "0,0,0,0").split(",")]


def _paginas(xml):
    """Páginas do relatório como bandas e componentes em posição fixa (cm).

    As bandas são empilhadas na ordem do relatório, como o Stimulsoft faz ao
    gerar (a posição delas no designer inclui a faixa de título da banda);
    rodapé de página vai para o pé da folha. Só texto, imagem e linha — é o
    que os termos usam."""
    try:
        raiz = ET.fromstring(xml)
    except ET.ParseError:
        return []
    def filhos(el, tag):
        f = el.find(tag)
        return list(f) if f is not None else []

    paginas = []
    for pg in filhos(raiz, "Pages"):
        largura, altura = float(pg.findtext("PageWidth") or 21), float(pg.findtext("PageHeight") or 29.7)
        margens = _cm(pg.findtext("Margins") or "1,1,1,1")
        util = altura - margens[2] - margens[3]
        itens, topo = [], 0.0
        for banda in filhos(pg, "Components"):
            tipo = banda.get("type") or ""
            if not tipo.endswith("Band"):
                continue
            _, _, _, h = _cm(banda.findtext("ClientRectangle"))
            y0 = util - h if tipo == "PageFooterBand" else topo
            if tipo != "PageFooterBand":
                topo += h
            for c in filhos(banda, "Components"):
                x, y, w, hh = _cm(c.findtext("ClientRectangle"))
                item = {"x": x, "y": y0 + y, "w": w, "h": hh}
                t = c.get("type")
                if t == "Text":
                    fonte = (c.findtext("Font") or "Arial,10").split(",")
                    estilo = " ".join(fonte[2:]).lower()
                    item.update(tipo="texto", texto=c.findtext("Text") or "",
                                tamanho=float(fonte[1]) if len(fonte) > 1 else 10,
                                negrito="bold" in estilo, italico="italic" in estilo,
                                sublinhado="underline" in estilo,
                                alinhar={"Center": "center", "Right": "right", "Width": "justify"}.get(
                                    c.findtext("HorAlignment"), "left"),
                                vertical={"Center": "center", "Bottom": "flex-end"}.get(
                                    c.findtext("VertAlignment"), "flex-start"),
                                quebra=c.findtext("WordWrap") == "True")
                elif t == "Image":
                    item.update(tipo="imagem", imagem=(c.findtext("ImageBytes") or "").strip())
                    if not item["imagem"]:
                        continue
                elif t in ("HorizontalLinePrimitive", "VerticalLinePrimitive"):
                    item.update(tipo="linha", vertical_linha=t.startswith("Vertical"))
                else:
                    continue
                itens.append(item)
        paginas.append({"largura": largura, "altura": altura, "margens": margens, "itens": itens})
    return paginas


def relatorio(cd_modulo):
    """Relatório do módulo, já interpretado (cache de 10 min)."""
    agora = time.time()
    c = _CACHE.get(cd_modulo)
    if c and agora - c[0] < _TTL:
        return c[1]
    lido = _ler_report(cd_modulo)
    rel = None
    if lido:
        rel = _parse(lido[1])
        rel["nome"] = lido[0]
    _CACHE[cd_modulo] = (agora, rel)
    return rel


def _layout_ficha(rel):
    """Só os relatórios no layout da ficha (fonte FICHA + título) o SGA monta."""
    return bool(rel and "FICHA" in rel["fontes"] and rel["titulo"] and rel["corpo"])


def _layout_livre(rel):
    return bool(rel and rel["fontes"] and rel["paginas"] and rel["paginas"][0]["itens"])


def _nome_doc(nome):
    """'TERMO DE CONSENTIMENT - CIRURGIA' → 'Termo de consentimento – Cirurgia'."""
    nome = re.sub(r"\bCONSENTIMENT\b", "CONSENTIMENTO", (nome or "").strip(), flags=re.I)
    return " – ".join(p.strip().capitalize() for p in nome.split(" - "))


def documentos():
    """Ficha, termos e descrições cirúrgicas do atendimento externo, na ordem da tela.

    Montar a lista custa ~7 s (cada relatório vem do REMWEB e é interpretado), e
    a cada 10 min quem abria o Centro cirúrgico do dia pagava isso. A lista quase
    nunca muda: passados os 10 min, a tela recebe a lista guardada na hora e uma
    thread a refaz por trás. Só a primeira vez depois do restart espera.
    """
    import threading
    agora = time.time()
    if _CACHE_LISTA.get("docs") is not None:
        if agora - _CACHE_LISTA["t"] >= _TTL and _LOCK_LISTA.acquire(blocking=False):
            def renovar():
                try:
                    _montar_lista()
                except Exception as e:
                    print(f"[MV_DOCUMENTOS] renovar lista: {e}", flush=True)
                finally:
                    _LOCK_LISTA.release()
            threading.Thread(target=renovar, name="mv-documentos", daemon=True).start()
        return _CACHE_LISTA["docs"]
    with _LOCK_LISTA:                  # várias telas abertas juntas montam uma vez só
        if _CACHE_LISTA.get("docs") is None:
            _montar_lista()
    return _CACHE_LISTA["docs"]


def _montar_lista():
    from conexao_mv import fetch_all
    agora = time.time()
    linhas = fetch_all("""
        SELECT r.CD_REPO_ATE, r.DS_RELATORIO, r.CD_MODULO
          FROM DBAMV.REPO_ATE r
         WHERE r.TP_ACAO = :acao AND r.CD_MODULO IS NOT NULL
           AND EXISTS (SELECT 1 FROM DBAMV.EMPRESA_REPO_ATE e
                        WHERE e.CD_REPO_ATE = r.CD_REPO_ATE AND e.CD_MULTI_EMPRESA = 1)
           AND EXISTS (SELECT 1 FROM REMWEB.REPORT x WHERE x.MODULE_ID = r.CD_MODULO)
         ORDER BY r.DS_RELATORIO""", {"acao": ACAO_EXTERNO})
    docs = []
    for r in linhas:
        rel = relatorio(r["CD_MODULO"])
        cod = int(r["CD_REPO_ATE"])
        if cod in TERMOS and _layout_livre(rel):
            docs.append({"codigo": cod, "nome": _nome_doc(r["DS_RELATORIO"]), "tipo": "termo", "cabecalho": ""})
            continue
        if not _layout_ficha(rel):
            continue
        if cod == FICHA_EXTERNO:
            tipo = "ficha"
        elif _sem_acento(rel["titulo"]).startswith("DESCRICAO CIRURGICA"):
            tipo = "descricao"
        else:
            continue
        docs.append({"codigo": cod, "nome": (r["DS_RELATORIO"] or "").strip(), "tipo": tipo,
                     "cabecalho": (rel["cabecalho"] or "").strip()})
    docs.sort(key=lambda d: TERMOS.index(d["codigo"]) if d["tipo"] == "termo" else -1)
    _CACHE_LISTA.update(t=agora, docs=docs)
    return docs


_PALAVRAS_FRACAS = {"CIRURGIA", "TRATAMENTO", "OCULAR", "DE", "DA", "DO", "E", "COM", "VIA", "MV"}


def descricao_sugerida(docs, nomes_procedimentos):
    """A descrição cuja palavra principal (FACECTOMIA, PTERIGIO, LASIK…) está no
    nome do procedimento do aviso. Mais palavras batendo = mais específica
    (PTERÍGIO + AUTO TX ganha de PTERÍGIO quando o aviso é com transplante)."""
    procs = _sem_acento(" ".join(n or "" for n in nomes_procedimentos))
    melhor, nota = None, 0
    for d in docs:
        if d["tipo"] != "descricao":
            continue
        palavras = [p for p in re.findall(r"[A-Z0-9]{3,}", _sem_acento(d["nome"])) if p not in _PALAVRAS_FRACAS]
        if not palavras or palavras[0] not in procs:
            continue
        n = sum(1 for p in palavras if p in procs) * 10 - len(palavras)
        if n > nota:
            melhor, nota = d, n
    return melhor


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%d/%m/%Y")
    if isinstance(v, date):
        return v.strftime("%d/%m/%Y")
    return str(v)


def _valor(linha, campo):
    """Coluna da linha pelo nome do relatório. Nome que não bate (o Stimulsoft
    guarda expressões como 'A || B' com o nome mutilado, e há campos com '_'
    sobrando) cai na única coluna da fonte, quando ela só tem uma."""
    campo = campo.upper()
    if campo in linha:
        return linha[campo]
    if campo.rstrip("_") in linha:
        return linha[campo.rstrip("_")]
    if len(linha) == 1:
        return next(iter(linha.values()))
    return None


def _expandir(texto, dados, agora, escapar=True):
    """Troca {FONTE.CAMPO}, {Today} e {Time} pelos valores, como o Stimulsoft."""
    if not texto:
        return ""

    def troca(m):
        exp = m.group(1).strip()
        if exp == "Today":
            return agora.strftime("%d/%m/%Y")
        if exp == "Time":
            return agora.strftime("%H:%M:%S")
        if "." in exp:
            fonte, campo = exp.split(".", 1)
            v = _fmt(_valor(dados.get(fonte.upper()) or {}, campo))
            return html.escape(v) if escapar else v
        return m.group(0)
    return re.sub(r"\{([A-Za-z_][\w.]*)\}", troca, texto)


def _limpar_html(h):
    """O corpo vem do editor de relatórios do MV; tira o que não é texto formatado."""
    h = re.sub(r"<\s*(script|style|iframe|object|embed)\b.*?<\s*/\s*\1\s*>", "", h, flags=re.S | re.I)
    h = re.sub(r"<\s*(script|iframe|object|embed|link|meta)\b[^>]*>", "", h, flags=re.I)
    h = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", h, flags=re.I)
    return re.sub(r"javascript:", "", h, flags=re.I)


def _consultar(rel, cd_repo_ate, cd_atendimento):
    """Linhas de cada fonte do relatório para o atendimento, ou (None, erro)."""
    from conexao_mv import fetch_all
    dados = {}
    for alias, sql in rel["fontes"].items():
        consulta = re.sub(r"'?\{\(?cdAtendimento\)?\}'?", ":cd", sql).strip().rstrip(";")
        if not re.match(r"(?is)^\s*(select|with)\b", consulta) or ";" in consulta:
            return None, f"Consulta {alias} do documento {cd_repo_ate} não é um SELECT simples."
        dados[alias] = fetch_all(consulta, {"cd": int(cd_atendimento)})
    return dados, None


def montar(cd_repo_ate, cd_atendimento):
    """Tudo o que a página de impressão precisa, ou (None, erro)."""
    from conexao_mv import fetch_all
    rep = fetch_all("""SELECT CD_REPO_ATE, DS_RELATORIO, CD_MODULO, TP_ACAO FROM DBAMV.REPO_ATE
                        WHERE CD_REPO_ATE = :c""", {"c": cd_repo_ate})
    if not rep or not rep[0]["CD_MODULO"]:
        return None, f"Documento {cd_repo_ate} não encontrado no MV."
    rel = relatorio(rep[0]["CD_MODULO"])
    if not _layout_ficha(rel):
        if _layout_livre(rel):
            return montar_livre(rel, rep[0], cd_atendimento)
        return None, f"O documento {cd_repo_ate} não está num layout que o SGA imprime."
    linhas, erro = _consultar(rel, cd_repo_ate, cd_atendimento)
    if erro:
        return None, erro
    dados = {a: (l[0] if l else {}) for a, l in linhas.items()}
    if not dados.get("FICHA"):
        return None, f"Atendimento {cd_atendimento} não encontrado no MV."
    agora = datetime.now()
    f = dados["FICHA"]
    secundarios = [f.get(f"PRC_INTER_{i}") for i in range(1, 11)] if rel["secundarios"] else []
    return {
        "layout": "ficha",
        "codigo": cd_repo_ate,
        "nome": rep[0]["DS_RELATORIO"],
        "titulo": rel["titulo"],
        "cabecalho": _expandir(rel["cabecalho"], dados, agora),
        "corpo": _limpar_html(_expandir(rel["corpo"], dados, agora)),
        "assinatura": _expandir(rel["assinatura"], dados, agora),
        "local": (rel["local"] or "").strip(),
        "logo": rel["logo"],
        "auxiliar": (dados.get("AUXILIAR") or {}).get("DS_INFO_ATENDIMENTO") if rel["auxiliar"] else None,
        "tem_auxiliar": rel["auxiliar"],
        "tem_secundarios": rel["secundarios"],
        "secundarios": [s for s in secundarios if s],
        "f": {k: _fmt(v) for k, v in f.items()},
        "agora": agora,
    }, None


def montar_livre(rel, rep, cd_atendimento):
    """Documento de layout livre (termos): cada componente na posição do MV,
    com os campos já trocados. Fonte com várias linhas (as cirurgias do aviso)
    sai com os valores juntos, separados por vírgula."""
    linhas, erro = _consultar(rel, rep["CD_REPO_ATE"], cd_atendimento)
    if erro:
        return None, erro
    if not any(linhas.values()):
        return None, f"Atendimento {cd_atendimento} não encontrado no MV."
    dados = {}
    for alias, ls in linhas.items():
        junto = {}
        for linha in ls:
            for k, v in linha.items():
                v = _fmt(v).strip()
                if v and v not in junto.setdefault(k, []):
                    junto[k].append(v)
        dados[alias] = {k: ", ".join(v) for k, v in junto.items()}
    agora = datetime.now()
    paginas = []
    for pg in rel["paginas"]:
        itens = []
        for it in pg["itens"]:
            it = dict(it)
            if it["tipo"] == "texto":
                it["texto"] = _expandir(it["texto"], dados, agora, escapar=False).replace("\r\n", "\n")
            itens.append(it)
        paginas.append(dict(pg, itens=itens))
    titulo = next((it["texto"] for it in paginas[0]["itens"]
                   if it["tipo"] == "texto" and it["negrito"] and "TERMO" in it["texto"].upper()), rep["DS_RELATORIO"])
    return {
        "layout": "livre",
        "codigo": rep["CD_REPO_ATE"],
        "nome": rep["DS_RELATORIO"],
        "titulo": titulo,
        "atendimento": cd_atendimento,
        "paginas": paginas,
        "agora": agora,
    }, None
