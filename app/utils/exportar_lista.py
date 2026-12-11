"""Exportar a lista que está na tela (Excel e PDF).

Usado pelo Fluxo de Autorização e pela Quimio ocular: a rota monta as linhas
com os MESMOS filtros da tela e chama `resposta(...)`. Uma definição de colunas
serve aos dois formatos:

    colunas = [("Paciente", "PacienteNome", 50), ...]   # título, chave ou função, largura no PDF (mm)
"""
from datetime import datetime
from io import BytesIO

from flask import send_file, session


def _valor(linha, chave):
    v = chave(linha) if callable(chave) else linha.get(chave)
    if isinstance(v, (list, tuple, set)):
        v = "; ".join(str(x) for x in v if x not in (None, ""))
    if v is None:
        return ""
    if isinstance(v, str) and len(v) >= 10 and v[4] == "-" and v[7] == "-" and v[:4].isdigit():
        # Data ISO vinda como texto ('2026-11-05 09:53:36'): no formato da tela.
        try:
            return datetime.fromisoformat(v[:19]).strftime("%d/%m/%Y %H:%M" if len(v) > 10 else "%d/%m/%Y")
        except ValueError:
            pass
    if isinstance(v, datetime):
        return v.strftime("%d/%m/%Y %H:%M")
    if hasattr(v, "strftime"):
        return v.strftime("%d/%m/%Y")
    return v


def _latin1(txt):
    """O FPDF 1.7 com fonte padrão só escreve latin-1: troca o que não cabe."""
    txt = str(txt if txt is not None else "")
    for a, b in (("–", "-"), ("—", "-"), ("…", "..."), ("“", '"'), ("”", '"'),
                 ("’", "'")):
        txt = txt.replace(a, b)
    return txt.encode("latin-1", "replace").decode("latin-1")


def _usuario():
    u = session.get("user")
    if isinstance(u, dict):
        return u.get("Nome") or u.get("Login") or ""
    return str(u or "")


def xlsx(titulo, subtitulo, colunas, linhas):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = (titulo or "Lista")[:31]
    ws.append([titulo])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([subtitulo or ""])
    ws.append([f"Emitido em {datetime.now():%d/%m/%Y %H:%M}"
               + (f" por {_usuario()}" if _usuario() else "") + f" · {len(linhas)} registro(s)"])
    ws.append([])
    ws.append([c[0] for c in colunas])
    cab = ws.max_row
    for cel in ws[cab]:
        cel.font = Font(bold=True, color="FFFFFF")
        cel.fill = PatternFill("solid", fgColor="1F5FAD")
        cel.alignment = Alignment(vertical="center")
    for l in linhas:
        ws.append([_valor(l, c[1]) for c in colunas])
    for i, c in enumerate(colunas, start=1):
        maior = max([len(str(c[0]))] + [len(str(_valor(l, c[1]))) for l in linhas[:500]])
        ws.column_dimensions[get_column_letter(i)].width = min(max(10, maior + 2), 60)
    ws.freeze_panes = ws.cell(row=cab + 1, column=1)
    ws.auto_filter.ref = f"A{cab}:{get_column_letter(len(colunas))}{ws.max_row}"
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _n_linhas(doc, txt, w):
    """Quantas linhas o texto ocupa numa multi_cell de largura w."""
    if not txt:
        return 1
    total = 0
    for par in str(txt).split("\n"):
        total += 1
        atual = ""
        for palavra in par.split(" "):
            teste = (atual + " " + palavra).strip()
            if doc.get_string_width(teste) > w - 2 and atual:
                total += 1
                atual = palavra
            else:
                atual = teste
            # palavra maior que a coluna: a multi_cell quebra no meio
            while doc.get_string_width(atual) > w - 2 and len(atual) > 1:
                total += 1
                corte = max(1, int(len(atual) * (w - 2) / max(doc.get_string_width(atual), 1)))
                atual = atual[corte:]
    return total


def pdf(titulo, subtitulo, colunas, linhas):
    from fpdf import FPDF

    usuario = _usuario()
    gerado = datetime.now().strftime("%d/%m/%Y %H:%M")
    util = 277.0
    total = sum(c[2] for c in colunas) or 1
    larguras = [c[2] * util / total for c in colunas]

    class PDF(FPDF):
        def header(self):
            self.set_font("Arial", "B", 12)
            self.cell(0, 7, _latin1(titulo), ln=1)
            self.set_font("Arial", "", 8)
            if subtitulo:
                self.cell(0, 4.5, _latin1(subtitulo), ln=1)
            self.ln(1.5)
            # Cabeçalho quebra em mais de uma linha quando o título não cabe
            # na largura da coluna (antes era cortado: "No autori").
            self.set_font("Arial", "B", 7.5)
            titulos = [_latin1(c[0]) for c in colunas]
            h = max(_n_linhas(self, t, w) for t, w in zip(titulos, larguras)) * 3.6 + 2
            y, x = self.get_y(), self.l_margin
            self.set_fill_color(31, 95, 173)
            self.rect(x, y, util, h, "F")
            self.set_text_color(255, 255, 255)
            for t, w in zip(titulos, larguras):
                self.set_xy(x, y + 1)
                self.multi_cell(w, 3.6, t, border=0, align="L")
                x += w
            self.set_xy(self.l_margin, y + h)
            self.set_text_color(0, 0, 0)
            self.set_font("Arial", "", 7.5)

        def footer(self):
            self.set_y(-10)
            self.set_font("Arial", "", 7)
            self.set_text_color(110, 110, 110)
            self.cell(0, 5, _latin1(f"Emitido em {gerado}" + (f" por {usuario}" if usuario else "")
                                    + f" | {len(linhas)} registro(s)"))
            self.cell(0, 5, _latin1(f"Página {self.page_no()} de {{nb}}"), align="R")

    doc = PDF(orientation="L", unit="mm", format="A4")
    doc.alias_nb_pages()
    doc.set_margins(10, 10, 10)
    doc.set_auto_page_break(True, 14)
    doc.add_page()
    doc.set_font("Arial", "", 7.5)
    altura = 3.8
    if not linhas:
        doc.ln(3)
        doc.set_text_color(110, 110, 110)
        doc.cell(0, 6, _latin1("Nenhum registro neste recorte."))
    # Coluna com destaque (4º item da definição = True): a 1ª linha do texto
    # vai em negrito e as seguintes em cinza menor (ex.: nome do paciente e,
    # embaixo, prontuário e telefone).
    destaques = [bool(c[3]) if len(c) > 3 else False for c in colunas]

    def _altura_celula(t, w, destaque):
        if not destaque or "\n" not in t:
            if destaque:
                doc.set_font("Arial", "B", 7.5)
            n_l = _n_linhas(doc, t, w)
            doc.set_font("Arial", "", 7.5)
            return n_l * altura
        primeira, resto = t.split("\n", 1)
        doc.set_font("Arial", "B", 7.5)
        n1 = _n_linhas(doc, primeira, w)
        doc.set_font("Arial", "", 6.8)
        n2 = _n_linhas(doc, resto, w)
        doc.set_font("Arial", "", 7.5)
        return n1 * altura + n2 * 3.3

    for n, l in enumerate(linhas):
        textos = [_latin1(_valor(l, c[1])) for c in colunas]
        h = max(_altura_celula(t, w, d) for t, w, d in zip(textos, larguras, destaques)) + 1.8
        if doc.get_y() + h > doc.h - 14:
            doc.add_page()
        y, x = doc.get_y(), doc.l_margin
        if n % 2:
            doc.set_fill_color(244, 246, 249)
            doc.rect(x, y, util, h, "F")
        for t, w, d in zip(textos, larguras, destaques):
            doc.set_xy(x, y + 0.9)
            if d:
                primeira, _, resto = t.partition("\n")
                doc.set_font("Arial", "B", 7.5)
                doc.multi_cell(w, altura, primeira, border=0, align="L")
                if resto:
                    doc.set_x(x)
                    doc.set_font("Arial", "", 6.8)
                    doc.set_text_color(105, 112, 122)
                    doc.multi_cell(w, 3.3, resto, border=0, align="L")
                    doc.set_text_color(0, 0, 0)
                doc.set_font("Arial", "", 7.5)
            else:
                doc.multi_cell(w, altura, t, border=0, align="L")
            x += w
        doc.set_draw_color(225, 228, 233)
        doc.line(doc.l_margin, y + h, doc.l_margin + util, y + h)
        doc.set_xy(doc.l_margin, y + h)
    return BytesIO(doc.output(dest="S").encode("latin-1"))


def resposta(formato, nome, titulo, subtitulo, colunas, linhas, colunas_pdf=None):
    """send_file do Excel ('xlsx') ou do PDF ('pdf').

    `colunas_pdf`: o PDF tem 277 mm de largura; colunas demais viram tiras
    ilegíveis. Quem tem muitas colunas passa aqui uma versão agrupada."""
    carimbo = datetime.now().strftime("%Y%m%d-%H%M")
    if formato == "pdf":
        return send_file(pdf(titulo, subtitulo, colunas_pdf or colunas, linhas), mimetype="application/pdf",
                         as_attachment=True, download_name=f"{nome}-{carimbo}.pdf")
    return send_file(xlsx(titulo, subtitulo, colunas, linhas),
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     as_attachment=True, download_name=f"{nome}-{carimbo}.xlsx")


def descrever_filtros(args, rotulos=None):
    """Texto curto do recorte: 'Busca: maria · Médicos: A, B'."""
    rotulos = rotulos or {"busca": "Busca", "medico": "Médico", "convenio": "Convênio",
                          "orientador": "Orientador", "empresa": "Empresa", "marca": "Marca",
                          "olho": "Olho", "situacao": "Situação"}
    partes = []
    for k, r in rotulos.items():
        vals = [v for v in args.getlist(k) if v.strip()]
        if vals:
            partes.append(f"{r}: {', '.join(vals)}")
    return " · ".join(partes)


def ordem_texto(txt):
    """Chave de ordenação sem acento e sem caixa."""
    import unicodedata
    return unicodedata.normalize("NFD", str(txt or "")).encode("ascii", "ignore").decode().lower()
