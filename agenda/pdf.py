"""PDF do dia ou da semana (ReportLab, Python puro). Sem dados sensíveis: título genérico, horário, tags e local."""
from datetime import date, datetime, timedelta
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]


def _dia(texto):
    return date.fromisoformat(texto[:10])


def _linha(ev):
    props = ev["extendedProps"]
    if ev.get("allDay"):
        horario = "Dia inteiro"
    else:
        inicio, fim = datetime.fromisoformat(ev["start"]), datetime.fromisoformat(ev["end"])
        horario = f"{inicio:%H:%M} – {fim:%H:%M}"
    situacao = props.get("situacao_texto", "")
    titulo = props.get("pdf_titulo") or ev["title"]
    if props.get("situacao") == "cancelado":
        titulo += " (cancelado)"
    tags = ", ".join(t["nome"] for t in props["tags"])
    return horario, titulo, tags, props.get("local", "") if props.get("tipo") == "livre" else "", situacao


def gerar_pdf_agenda(eventos, inicio, dias, emitido_em):
    saida = BytesIO()
    doc = SimpleDocTemplate(saida, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=18 * mm,
                            title="Agenda", author="VAP Vistoria")
    estilos = getSampleStyleSheet()
    normal = ParagraphStyle("n", parent=estilos["Normal"], fontName="Helvetica", fontSize=9, leading=11)
    negrito = ParagraphStyle("b", parent=normal, fontName="Helvetica-Bold")
    titulo = ParagraphStyle("t", parent=estilos["Title"], fontName="Helvetica-Bold", fontSize=15, alignment=0)
    dia_estilo = ParagraphStyle("d", parent=normal, fontName="Helvetica-Bold", fontSize=11, spaceBefore=8, spaceAfter=3)

    fim = inicio + timedelta(days=dias - 1)
    periodo = f"{inicio:%d/%m/%Y}" if dias == 1 else f"{inicio:%d/%m/%Y} a {fim:%d/%m/%Y}"
    partes = [Paragraph(f"Agenda – {periodo}", titulo)]
    por_dia = {}
    for ev in eventos:
        por_dia.setdefault(_dia(ev["start"]), []).append(ev)
    if not por_dia:
        partes.append(Paragraph("Nenhum evento neste período.", normal))
    for dia in sorted(por_dia):
        linhas = [[Paragraph(x, negrito) for x in ("Horário", "Evento", "Tags", "Local")]]
        for ev in sorted(por_dia[dia], key=lambda e: (not e.get("allDay"), e["start"])):
            h, t, tg, loc, _ = _linha(ev)
            linhas.append([Paragraph(c, normal) for c in (h, t, tg, loc)])
        tabela = Table(linhas, colWidths=[28 * mm, 70 * mm, 45 * mm, 37 * mm], repeatRows=1)
        tabela.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                                    ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        partes.append(KeepTogether([Paragraph(f"{dia:%d/%m/%Y} – {DIAS[dia.weekday()]}", dia_estilo), tabela]))
        partes.append(Spacer(1, 2 * mm))

    def rodape(canvas, doc_):
        canvas.setFont("Helvetica", 8)
        canvas.drawString(15 * mm, 10 * mm, f"Emitido em {emitido_em:%d/%m/%Y %H:%M}")
        canvas.drawRightString(A4[0] - 15 * mm, 10 * mm, f"Página {doc_.page}")

    doc.build(partes, onFirstPage=rodape, onLaterPages=rodape)
    return saida.getvalue()
