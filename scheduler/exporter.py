import io
from collections import defaultdict

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Flowable, PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

from .models import Faculty, Period, Timetable, TimetableEntry, WorkingDay


class _VerticalText(Flowable):
    """Draws rotated vertical text (top-to-bottom) centered inside a merged break column."""

    def __init__(self, text: str, font_name: str = "Times-Bold", font_size: int = 9):
        super().__init__()
        self.text = text
        self.font_name = font_name
        self.font_size = font_size
        self.width = 18
        self.height = 90

    def draw(self):
        canvas = self.canv
        canvas.saveState()
        canvas.setFont(self.font_name, self.font_size)
        canvas.translate(self.width / 2.0, self.height / 2.0)
        canvas.rotate(-90)
        canvas.drawCentredString(0, -self.font_size / 3.0, self.text)
        canvas.restoreState()


def _to_roman(num: int) -> str:
    """Convert a positive integer semester number to Roman numerals."""
    val_map = [(10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
    res = []
    n = max(1, int(num))
    for v, sym in val_map:
        while n >= v:
            res.append(sym)
            n -= v
    return "".join(res)


def _format_time_range(start_t, end_t) -> str:
    """Format time range like '8.00-9.00 AM' or '11.30-12.30 PM'."""
    s_h = start_t.hour % 12 or 12
    e_h = end_t.hour % 12 or 12
    ampm = "AM" if end_t.hour < 12 else "PM"
    return f"{s_h}.{start_t.minute:02d}-{e_h}.{end_t.minute:02d} {ampm}"


def _entry_signature(entry: TimetableEntry, is_faculty: bool = False):
    """Signature used to detect identical consecutive periods for horizontal cell merging."""
    if is_faculty:
        return (
            entry.allocation.course_id,
            entry.allocation.section_id,
            entry.allocation.batch_id,
            entry.room_id,
            entry.session_type,
        )
    return (
        entry.allocation.course_id,
        entry.allocation.faculty_id,
        entry.allocation.batch_id,
        entry.room_id,
        entry.session_type,
    )


def _format_slot_items(entries_list, is_faculty: bool = False):
    """Return list of (top_line, room_code) tuples, collapsing combined-group duplicates for faculty."""
    if not entries_list:
        return []

    if is_faculty:
        grouped = defaultdict(list)
        order = []
        for e in entries_list:
            key = (e.allocation.course_id, e.room_id, e.session_type, e.allocation.batch_id)
            if key not in grouped:
                order.append(key)
            grouped[key].append(e)

        items = []
        for key in order:
            grp = grouped[key]
            rep = grp[0]
            sec_names = ", ".join(sorted({f"Sem-{x.allocation.section.semester.number} {x.allocation.section.name}" for x in grp}))
            batch_str = f" [{rep.allocation.batch.name}]" if rep.allocation.batch_id else ""
            top_line = f"{rep.allocation.course.code} ({sec_names}{batch_str})"
            items.append((top_line, rep.room.code))
        return items

    items = []
    for e in entries_list:
        course_code = e.allocation.course.code
        fac_code = e.allocation.faculty.code
        if e.allocation.batch_id:
            top_line = f"{course_code} ({fac_code}) [{e.allocation.batch.name}]"
        else:
            top_line = f"{course_code} ({fac_code})"
        items.append((top_line, e.room.code))
    return items


def _build_cell_flowable(entries_list, cell_style, subcell_style, col_span_width, is_faculty: bool = False):
    """Format one or more TimetableEntry items for a PDF cell."""
    items = _format_slot_items(entries_list, is_faculty=is_faculty)
    if not items:
        return ""

    if len(items) == 1:
        top_line, room_code = items[0]
        return Paragraph(f"{top_line}<br/><b>({room_code})</b>", cell_style)

    sub_rows = [[Paragraph(f"{top_line} <b>[{room_code}]</b>", subcell_style)] for top_line, room_code in items]
    sub_tbl = Table(sub_rows, colWidths=[max(40, col_span_width - 4)])
    sub_style = [
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
    ]
    for r_idx in range(1, len(sub_rows)):
        sub_style.append(("LINEABOVE", (0, r_idx), (-1, r_idx), 0.5, colors.black))
    sub_tbl.setStyle(TableStyle(sub_style))
    return sub_tbl


def _append_pdf_grid(
    elements,
    left_title: str,
    right_title: str,
    working_days,
    all_periods,
    entry_grid,
    styles_bundle,
    is_faculty: bool = False,
):
    """Append one timetable page (top header + grid table) to PDF elements."""
    avail_width = 797
    day_col_width = 78
    break_col_width = 24

    top_tbl = Table(
        [[
            Paragraph(left_title, styles_bundle["header_left"]),
            Paragraph(right_title, styles_bundle["header_right"]),
        ]],
        colWidths=[avail_width * 0.5, avail_width * 0.5],
    )
    top_tbl.setStyle(
        TableStyle([
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ])
    )
    elements.append(top_tbl)

    non_break_count = sum(1 for p in all_periods if not p.is_break)
    break_cols = [c_idx for c_idx, p in enumerate(all_periods, start=1) if p.is_break]
    slot_width = max(
        52,
        (avail_width - day_col_width - len(break_cols) * break_col_width) / max(1, non_break_count),
    )
    col_widths = [day_col_width] + [break_col_width if p.is_break else slot_width for p in all_periods]

    header_row = ["DAYS"]
    for p in all_periods:
        if p.is_break:
            header_row.append(_VerticalText(p.label, font_name="Times-Bold", font_size=8.5))
        else:
            header_row.append(_format_time_range(p.start_time, p.end_time))

    table_data = [header_row]
    style_cmds = [
        ("FONTNAME", (0, 0), (-1, 0), "Times-Bold"),
        ("FONTNAME", (0, 1), (0, -1), "Times-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.6, colors.black),
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]

    last_row_idx = len(working_days)
    for bc in break_cols:
        if last_row_idx > 0:
            style_cmds.append(("SPAN", (bc, 0), (bc, last_row_idx)))
        style_cmds.append(("LEFTPADDING", (bc, 0), (bc, last_row_idx), 1))
        style_cmds.append(("RIGHTPADDING", (bc, 0), (bc, last_row_idx), 1))

    for r_idx, d in enumerate(working_days, start=1):
        row = [d.name.upper()]
        p_idx = 0
        while p_idx < len(all_periods):
            p = all_periods[p_idx]
            c_idx = p_idx + 1
            if p.is_break:
                row.append("")
                p_idx += 1
                continue

            cur_entries = entry_grid.get((d.id, p.id), [])
            cur_sig = (
                tuple(sorted(_entry_signature(e, is_faculty=is_faculty) for e in cur_entries))
                if cur_entries
                else None
            )

            span_len = 1
            if cur_sig is not None:
                while p_idx + span_len < len(all_periods):
                    next_p = all_periods[p_idx + span_len]
                    if next_p.is_break:
                        break
                    next_entries = entry_grid.get((d.id, next_p.id), [])
                    next_sig = (
                        tuple(sorted(_entry_signature(e, is_faculty=is_faculty) for e in next_entries))
                        if next_entries
                        else None
                    )
                    if next_sig == cur_sig:
                        span_len += 1
                    else:
                        break

            cell_flowable = _build_cell_flowable(
                cur_entries,
                styles_bundle["cell"],
                styles_bundle["subcell"],
                slot_width * span_len,
                is_faculty=is_faculty,
            )
            row.append(cell_flowable)
            for _ in range(1, span_len):
                row.append("")
            if span_len > 1:
                style_cmds.append(("SPAN", (c_idx, r_idx), (c_idx + span_len - 1, r_idx)))
            p_idx += span_len

        table_data.append(row)

    row_heights = [26] + [44] * len(working_days)
    tbl = Table(table_data, colWidths=col_widths, rowHeights=row_heights)
    tbl.setStyle(TableStyle(style_cmds))
    elements.append(tbl)


def _write_excel_sheet(
    wb: openpyxl.Workbook,
    sheet_name: str,
    left_title: str,
    right_title: str,
    working_days,
    all_periods,
    entry_grid,
    is_faculty: bool = False,
):
    """Create one Excel worksheet styled in the classic timetable format."""
    ws = wb.create_sheet(title=sheet_name[:31])
    thin = Side(border_style="thin", color="000000")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    bold_font = Font(name="Times New Roman", size=10, bold=True)
    header_title_font = Font(name="Times New Roman", size=11, bold=True)
    cell_font = Font(name="Times New Roman", size=9.5)

    total_cols = 1 + len(all_periods)
    mid_col = max(2, total_cols // 2)

    # Row 1: Top header bar
    ws.cell(row=1, column=1, value=left_title).font = header_title_font
    ws.cell(row=1, column=1).alignment = Alignment(horizontal="left", vertical="center")
    if mid_col > 1:
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=mid_col)
    if mid_col + 1 <= total_cols:
        ws.cell(row=1, column=mid_col + 1, value=right_title).font = header_title_font
        ws.cell(row=1, column=mid_col + 1).alignment = Alignment(horizontal="right", vertical="center")
        if mid_col + 1 < total_cols:
            ws.merge_cells(start_row=1, start_column=mid_col + 1, end_row=1, end_column=total_cols)
    ws.row_dimensions[1].height = 24

    # Row 2: DAYS + time slots
    ws.cell(row=2, column=1, value="DAYS").font = bold_font
    ws.cell(row=2, column=1).alignment = Alignment(horizontal="center", vertical="center")
    ws.cell(row=2, column=1).border = border
    ws.cell(row=2, column=1).fill = white_fill

    last_day_row = 2 + len(working_days)
    for idx, p in enumerate(all_periods, start=2):
        cell = ws.cell(row=2, column=idx)
        cell.font = bold_font
        cell.border = border
        cell.fill = white_fill
        if p.is_break:
            cell.value = p.label
            cell.alignment = Alignment(horizontal="center", vertical="center", text_rotation=90, wrap_text=True)
            if last_day_row >= 2:
                ws.merge_cells(start_row=2, start_column=idx, end_row=last_day_row, end_column=idx)
                for r in range(2, last_day_row + 1):
                    ws.cell(row=r, column=idx).border = border
                    ws.cell(row=r, column=idx).fill = white_fill
        else:
            cell.value = _format_time_range(p.start_time, p.end_time)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[2].height = 26

    # Day rows with horizontal merging for consecutive identical sessions
    for r_idx, d in enumerate(working_days, start=3):
        day_cell = ws.cell(row=r_idx, column=1, value=d.name.upper())
        day_cell.font = bold_font
        day_cell.alignment = Alignment(horizontal="center", vertical="center")
        day_cell.border = border
        day_cell.fill = white_fill

        p_idx = 0
        while p_idx < len(all_periods):
            p = all_periods[p_idx]
            col_idx = p_idx + 2
            if p.is_break:
                p_idx += 1
                continue

            cur_entries = entry_grid.get((d.id, p.id), [])
            cur_sig = (
                tuple(sorted(_entry_signature(e, is_faculty=is_faculty) for e in cur_entries))
                if cur_entries
                else None
            )

            span_len = 1
            if cur_sig is not None:
                while p_idx + span_len < len(all_periods):
                    next_p = all_periods[p_idx + span_len]
                    if next_p.is_break:
                        break
                    next_entries = entry_grid.get((d.id, next_p.id), [])
                    next_sig = (
                        tuple(sorted(_entry_signature(e, is_faculty=is_faculty) for e in next_entries))
                        if next_entries
                        else None
                    )
                    if next_sig == cur_sig:
                        span_len += 1
                    else:
                        break

            items = _format_slot_items(cur_entries, is_faculty=is_faculty)
            if len(items) == 1:
                text = f"{items[0][0]}\n({items[0][1]})"
            elif len(items) > 1:
                text = "\n---\n".join(f"{top} [{rm}]" for top, rm in items)
            else:
                text = ""

            c = ws.cell(row=r_idx, column=col_idx, value=text)
            c.font = cell_font
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            for offset in range(span_len):
                sc = ws.cell(row=r_idx, column=col_idx + offset)
                sc.border = border
                sc.fill = white_fill
            if span_len > 1:
                ws.merge_cells(start_row=r_idx, start_column=col_idx, end_row=r_idx, end_column=col_idx + span_len - 1)
            p_idx += span_len

        ws.row_dimensions[r_idx].height = 46

    ws.column_dimensions["A"].width = 16
    for idx, p in enumerate(all_periods, start=2):
        col_letter = openpyxl.utils.get_column_letter(idx)
        ws.column_dimensions[col_letter].width = 6 if p.is_break else 20


def _collect_grids(timetable: Timetable):
    """Fetch working days, periods, sections, faculty, and per-section / per-faculty entry grids."""
    working_days = list(WorkingDay.objects.filter(is_working=True).order_by("day_order"))
    all_periods = list(Period.objects.order_by("period_number"))
    sections = list(timetable.sections.select_related("semester", "theory_room").all())

    entries = list(
        TimetableEntry.objects.filter(timetable=timetable)
        .select_related(
            "allocation__course",
            "allocation__faculty",
            "allocation__section__semester",
            "allocation__batch",
            "room",
            "day",
            "period",
        )
        .order_by("day__day_order", "period__period_number", "allocation__section__name", "allocation__batch__name")
    )

    sec_grids = defaultdict(lambda: defaultdict(list))
    fac_grids = defaultdict(lambda: defaultdict(list))
    fac_map = {}

    for e in entries:
        sec_grids[e.allocation.section_id][(e.day_id, e.period_id)].append(e)
        fac = e.allocation.faculty
        fac_map[fac.id] = fac
        fac_grids[fac.id][(e.day_id, e.period_id)].append(e)

    faculties = sorted(fac_map.values(), key=lambda f: (f.name, f.code))
    return working_days, all_periods, sections, faculties, sec_grids, fac_grids


def export_timetable_excel(timetable: Timetable) -> bytes:
    """Generate an Excel (.xlsx) workbook with classic-format sheets for all sections and all faculty."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    working_days, all_periods, sections, faculties, sec_grids, fac_grids = _collect_grids(timetable)

    if not sections and not faculties:
        ws = wb.create_sheet("Empty")
        ws["A1"] = "No sections or entries in this timetable."
    else:
        for sec in sections:
            sem_roman = _to_roman(sec.semester.number)
            left_title = f"CLASS: {sem_roman} SEMESTER ({sec.name})"
            venue = sec.theory_room.code if sec.theory_room_id else "Respective Venues mentioned"
            right_title = f"LECTURE HALL : {venue}"
            sheet_name = f"Sem{sec.semester.number}-{sec.name}"
            _write_excel_sheet(
                wb, sheet_name, left_title, right_title, working_days, all_periods, sec_grids[sec.id], is_faculty=False
            )

        for fac in faculties:
            left_title = f"FACULTY: {fac.name.upper()} ({fac.code})"
            right_title = "LECTURE HALL : Respective Venues mentioned"
            sheet_name = f"FAC-{fac.code}"
            _write_excel_sheet(
                wb, sheet_name, left_title, right_title, working_days, all_periods, fac_grids[fac.id], is_faculty=True
            )

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_timetable_pdf(timetable: Timetable) -> bytes:
    """Generate a landscape PDF report in the classic format for all sections and all faculty."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=22,
        rightMargin=22,
        topMargin=22,
        bottomMargin=22,
    )
    styles = getSampleStyleSheet()
    styles_bundle = {
        "header_left": ParagraphStyle(
            "TTHeaderLeft", parent=styles["Normal"], fontName="Times-Bold", fontSize=11, alignment=TA_LEFT
        ),
        "header_right": ParagraphStyle(
            "TTHeaderRight", parent=styles["Normal"], fontName="Times-Bold", fontSize=10, alignment=TA_RIGHT
        ),
        "cell": ParagraphStyle(
            "TTCell", parent=styles["Normal"], fontName="Times-Roman", fontSize=8.5, leading=10.5, alignment=TA_CENTER
        ),
        "subcell": ParagraphStyle(
            "TTSubCell", parent=styles["Normal"], fontName="Times-Roman", fontSize=8, leading=9.5, alignment=TA_CENTER
        ),
    }

    working_days, all_periods, sections, faculties, sec_grids, fac_grids = _collect_grids(timetable)
    elements = []
    page_idx = 0

    for sec in sections:
        if page_idx > 0:
            elements.append(PageBreak())
        sem_roman = _to_roman(sec.semester.number)
        left_title = f"CLASS: {sem_roman} SEMESTER ({sec.name})"
        venue_text = sec.theory_room.code if sec.theory_room_id else "Respective Venues mentioned"
        right_title = f"<b>LECTURE HALL :</b> {venue_text}"
        _append_pdf_grid(
            elements,
            left_title,
            right_title,
            working_days,
            all_periods,
            sec_grids[sec.id],
            styles_bundle,
            is_faculty=False,
        )
        page_idx += 1

    for fac in faculties:
        if page_idx > 0:
            elements.append(PageBreak())
        left_title = f"FACULTY: {fac.name.upper()} ({fac.code})"
        right_title = "<b>LECTURE HALL :</b> Respective Venues mentioned"
        _append_pdf_grid(
            elements,
            left_title,
            right_title,
            working_days,
            all_periods,
            fac_grids[fac.id],
            styles_bundle,
            is_faculty=True,
        )
        page_idx += 1

    if page_idx == 0:
        elements.append(Paragraph("No sections in this timetable.", styles["Normal"]))

    doc.build(elements)
    return buf.getvalue()
