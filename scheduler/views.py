import threading
from collections import defaultdict
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import connections
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from .exporter import export_timetable_excel, export_timetable_pdf
from .forms import (
    AllocationForm,
    BatchForm,
    CSVImportForm,
    ConstraintForm,
    CourseForm,
    DesignationForm,
    FacultyForm,
    FixedActivityForm,
    PeriodForm,
    RoomForm,
    SectionForm,
    SemesterForm,
    TimetableEntryEditForm,
    TimetableGenerateForm,
    UnavailabilityForm,
    WorkingDayForm,
)
from .importer import SAMPLE_CSVS, generate_sample_csv, import_csv_data
from .models import (
    Allocation,
    Batch,
    Constraint,
    Course,
    Designation,
    Faculty,
    FixedActivity,
    Period,
    Room,
    Section,
    Semester,
    Timetable,
    TimetableEntry,
    Unavailability,
    WorkingDay,
)
from .solver import generate_timetable as run_cp_sat_solver
from .solver import run_prechecks
from .validators import validate_entry_change


CRUD_REGISTRY = {
    "semester": {
        "model": Semester,
        "form": SemesterForm,
        "verbose": "Semester",
        "verbose_plural": "Semesters",
        "headers": ["Name", "Number", "Academic Year", "Active"],
        "row_fn": lambda o: [o.name, o.number, o.academic_year, "Yes" if o.is_active else "No"],
        "search_fields": ["name", "academic_year"],
    },
    "section": {
        "model": Section,
        "form": SectionForm,
        "verbose": "Section",
        "verbose_plural": "Sections",
        "headers": ["Semester", "Name", "Strength", "Theory Room"],
        "row_fn": lambda o: [str(o.semester), o.name, o.strength, o.theory_room.code if o.theory_room else "-"],
        "search_fields": ["name", "semester__name", "theory_room__code"],
    },
    "batch": {
        "model": Batch,
        "form": BatchForm,
        "verbose": "Batch",
        "verbose_plural": "Batches",
        "headers": ["Section", "Batch Name", "Strength"],
        "row_fn": lambda o: [str(o.section), o.name, o.strength],
        "search_fields": ["name", "section__name"],
    },
    "designation": {
        "model": Designation,
        "form": DesignationForm,
        "verbose": "Designation",
        "verbose_plural": "Designations",
        "headers": ["Designation", "Maximum Weekly Hours"],
        "row_fn": lambda o: [o.name, o.max_weekly_hours],
        "search_fields": ["name"],
    },
    "faculty": {
        "model": Faculty,
        "form": FacultyForm,
        "verbose": "Faculty",
        "verbose_plural": "Faculty",
        "headers": ["Code", "Name", "Email", "Designation", "Special Designation", "Max Weekly Hours", "Courses"],
        "row_fn": lambda o: [
            o.code,
            o.name,
            o.email or "-",
            o.designation.name if o.designation_id else "Not set",
            o.special_designation_name if o.has_special_designation else "-",
            o.weekly_max_hours or "-",
            ", ".join(c.code for c in o.courses.all()) or "-",
        ],
        "search_fields": ["code", "name", "email", "designation__name", "courses__code"],
    },
    "course": {
        "model": Course,
        "form": CourseForm,
        "verbose": "Course",
        "verbose_plural": "Courses",
        "headers": ["Code", "Name", "T/Tu/L", "Lab Block", "Elective", "Room Type"],
        "row_fn": lambda o: [
            o.code,
            o.name,
            f"{o.theory_hours}/{o.tutorial_hours}/{o.lab_hours}",
            o.lab_block_length if o.lab_hours else "-",
            o.elective_group or "-",
            o.get_required_room_type_display(),
        ],
        "search_fields": ["code", "name", "elective_group"],
    },
    "room": {
        "model": Room,
        "form": RoomForm,
        "verbose": "Room",
        "verbose_plural": "Rooms",
        "headers": ["Code", "Name", "Type", "Capacity", "Equipment", "Building"],
        "row_fn": lambda o: [o.code, o.name, o.get_room_type_display(), o.capacity, o.equipment or "-", o.building or "-"],
        "search_fields": ["code", "name", "equipment", "building"],
    },
    "workingday": {
        "model": WorkingDay,
        "form": WorkingDayForm,
        "verbose": "Working Day",
        "verbose_plural": "Working Days",
        "headers": ["Order", "Day", "Working?", "Working Periods"],
        "row_fn": lambda o: [
            o.day_order,
            o.name,
            "Yes" if o.is_working else "No",
            (
                ", ".join(p.label for p in o.working_periods.all()) or "All Teaching Periods"
                if o.is_working
                else "-"
            ),
        ],
        "search_fields": ["name"],
    },
    "period": {
        "model": Period,
        "form": PeriodForm,
        "verbose": "Period",
        "verbose_plural": "Periods & Breaks",
        "headers": ["#", "Label", "Start", "End", "Break?"],
        "row_fn": lambda o: [
            o.period_number,
            o.label,
            o.start_time.strftime("%H:%M"),
            o.end_time.strftime("%H:%M"),
            "Break" if o.is_break else "Teaching",
        ],
        "search_fields": ["label"],
    },
    "allocation": {
        "model": Allocation,
        "form": AllocationForm,
        "verbose": "Allocation",
        "verbose_plural": "Allocations",
        "headers": ["Course", "Section", "Batch", "Faculty", "Combined Group"],
        "row_fn": lambda o: [
            f"{o.course.code} - {o.course.name}",
            str(o.section),
            o.batch.name if o.batch else "Whole Section",
            str(o.faculty),
            o.combined_group or "-",
        ],
        "search_fields": ["course__code", "course__name", "faculty__name", "section__name", "combined_group"],
    },
    "unavailability": {
        "model": Unavailability,
        "form": UnavailabilityForm,
        "verbose": "Unavailability",
        "verbose_plural": "Unavailabilities",
        "headers": ["Type", "Target", "Day", "Period", "Reason"],
        "row_fn": lambda o: [o.get_target_type_display(), o.target_display, o.day.name, o.period.label, o.reason or "-"],
        "search_fields": ["reason", "faculty__name", "room__code", "section__name"],
    },
    "fixedactivity": {
        "model": FixedActivity,
        "form": FixedActivityForm,
        "verbose": "Fixed Activity",
        "verbose_plural": "Fixed Activities",
        "headers": ["Allocation", "Day", "Period", "Room", "Notes"],
        "row_fn": lambda o: [str(o.allocation), o.day.name, o.period.label, o.room.code if o.room else "Any", o.notes or "-"],
        "search_fields": ["allocation__course__code", "notes"],
    },
}


def _get_crud_cfg(entity: str):
    if entity not in CRUD_REGISTRY:
        raise Http404("Unknown data entity.")
    return CRUD_REGISTRY[entity]


@login_required
def dashboard(request):
    stat_cards = [
        {"label": "Semesters", "count": Semester.objects.count(), "icon": "bi-calendar2-week", "url": reverse("crud_list", args=["semester"])},
        {"label": "Sections", "count": Section.objects.count(), "icon": "bi-people", "url": reverse("crud_list", args=["section"])},
        {"label": "Faculty", "count": Faculty.objects.count(), "icon": "bi-person-badge", "url": reverse("crud_list", args=["faculty"])},
        {"label": "Courses", "count": Course.objects.count(), "icon": "bi-book", "url": reverse("crud_list", args=["course"])},
        {"label": "Rooms", "count": Room.objects.count(), "icon": "bi-door-open", "url": reverse("crud_list", args=["room"])},
        {"label": "Allocations", "count": Allocation.objects.count(), "icon": "bi-diagram-3", "url": reverse("crud_list", args=["allocation"])},
        {"label": "Constraints", "count": Constraint.objects.filter(enabled=True).count(), "icon": "bi-sliders", "url": reverse("constraint_list")},
        {"label": "Timetables", "count": Timetable.objects.count(), "icon": "bi-calendar3", "url": reverse("timetable_list")},
    ]
    recent_timetables = Timetable.objects.select_related("semester").all()[:5]
    active_constraints = Constraint.objects.filter(enabled=True)[:8]
    return render(
        request,
        "scheduler/dashboard.html",
        {
            "stat_cards": stat_cards,
            "recent_timetables": recent_timetables,
            "active_constraints": active_constraints,
            "hard_constraints_count": Constraint.objects.filter(enabled=True, is_hard=True).count(),
            "soft_constraints_count": Constraint.objects.filter(enabled=True, is_hard=False).count(),
        },
    )


@login_required
def crud_list(request, entity: str):
    cfg = _get_crud_cfg(entity)
    qs = cfg["model"].objects.all()
    query = request.GET.get("q", "").strip()
    if query:
        q_obj = Q()
        for field in cfg["search_fields"]:
            q_obj |= Q(**{f"{field}__icontains": query})
        qs = qs.filter(q_obj).distinct()

    rows = [{"pk": obj.pk, "values": cfg["row_fn"](obj)} for obj in qs]
    return render(
        request,
        "scheduler/crud_list.html",
        {
            "entity": entity,
            "verbose_name": cfg["verbose"],
            "verbose_name_plural": cfg["verbose_plural"],
            "headers": cfg["headers"],
            "rows": rows,
            "query": query,
        },
    )


@login_required
def crud_create(request, entity: str):
    cfg = _get_crud_cfg(entity)
    form_cls = cfg["form"]
    if request.method == "POST":
        form = form_cls(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, f"{cfg['verbose']} created successfully.")
            return redirect("crud_list", entity=entity)
    else:
        form = form_cls()
    return render(
        request,
        "scheduler/crud_form.html",
        {
            "entity": entity,
            "verbose_name": cfg["verbose"],
            "action": "Add",
            "form": form,
        },
    )


@login_required
def crud_edit(request, entity: str, pk: int):
    cfg = _get_crud_cfg(entity)
    obj = get_object_or_404(cfg["model"], pk=pk)
    form_cls = cfg["form"]
    if request.method == "POST":
        form = form_cls(request.POST, instance=obj)
        if form.is_valid():
            form.save()
            messages.success(request, f"{cfg['verbose']} updated successfully.")
            return redirect("crud_list", entity=entity)
    else:
        form = form_cls(instance=obj)
    return render(
        request,
        "scheduler/crud_form.html",
        {
            "entity": entity,
            "verbose_name": cfg["verbose"],
            "action": "Edit",
            "form": form,
        },
    )


@login_required
def crud_delete(request, entity: str, pk: int):
    cfg = _get_crud_cfg(entity)
    obj = get_object_or_404(cfg["model"], pk=pk)
    if request.method == "POST":
        obj.delete()
        messages.success(request, f"{cfg['verbose']} deleted.")
        return redirect("crud_list", entity=entity)
    return render(
        request,
        "scheduler/crud_confirm_delete.html",
        {
            "entity": entity,
            "verbose_name": cfg["verbose"],
            "obj": obj,
        },
    )


# --- Phase 3: Constraints ---

@login_required
def constraint_list(request):
    query = request.GET.get("q", "").strip()
    qs = Constraint.objects.select_related("faculty", "section", "course", "allocation", "room").all()
    if query:
        qs = qs.filter(Q(name__icontains=query) | Q(constraint_type__icontains=query) | Q(value__icontains=query))
    return render(request, "scheduler/constraint_list.html", {"constraints": qs, "query": query})


@login_required
def constraint_create(request):
    if request.method == "POST":
        form = ConstraintForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Constraint added successfully.")
            return redirect("constraint_list")
    else:
        form = ConstraintForm()
    return render(request, "scheduler/constraint_form.html", {"form": form, "action": "Add"})


@login_required
def constraint_edit(request, pk: int):
    obj = get_object_or_404(Constraint, pk=pk)
    if request.method == "POST":
        form = ConstraintForm(request.POST, instance=obj)
        if form.is_valid():
            form.save()
            messages.success(request, "Constraint updated successfully.")
            return redirect("constraint_list")
    else:
        form = ConstraintForm(instance=obj)
    return render(request, "scheduler/constraint_form.html", {"form": form, "action": "Edit"})


@login_required
def constraint_toggle(request, pk: int):
    if request.method == "POST":
        obj = get_object_or_404(Constraint, pk=pk)
        obj.enabled = not obj.enabled
        obj.save(update_fields=["enabled"])
        state = "enabled" if obj.enabled else "disabled"
        messages.info(request, f"Constraint '{obj.name}' {state}.")
    return redirect("constraint_list")


@login_required
def constraint_delete(request, pk: int):
    obj = get_object_or_404(Constraint, pk=pk)
    if request.method == "POST":
        obj.delete()
        messages.success(request, "Constraint deleted.")
        return redirect("constraint_list")
    return render(
        request,
        "scheduler/crud_confirm_delete.html",
        {"entity": "constraint", "verbose_name": "Constraint", "obj": obj},
    )


# --- Phase 4 & 5: Generate, View, Edit, Version History ---

def _run_solver_thread(timetable_id: int):
    try:
        run_cp_sat_solver(timetable_id)
    finally:
        connections.close_all()


@login_required
def generate_timetable_view(request):
    active_constraints = Constraint.objects.filter(enabled=True)
    if request.method == "POST":
        form = TimetableGenerateForm(request.POST)
        if form.is_valid():
            sections = list(form.cleaned_data["sections"])
            precheck_errors = run_prechecks(sections)
            if precheck_errors:
                return render(
                    request,
                    "scheduler/generate_timetable.html",
                    {
                        "form": form,
                        "active_constraints": active_constraints,
                        "precheck_errors": precheck_errors,
                    },
                )
            next_ver = (Timetable.objects.order_by("-version_number").values_list("version_number", flat=True).first() or 0) + 1
            tt = Timetable.objects.create(
                name=form.cleaned_data["name"],
                semester=form.cleaned_data["semester"],
                time_limit_seconds=form.cleaned_data["time_limit_seconds"],
                version_number=next_ver,
                generation_status="PENDING",
                generation_message="Queued for background generation...",
            )
            tt.sections.set(sections)
            thread = threading.Thread(target=_run_solver_thread, args=(tt.id,), daemon=True)
            thread.start()
            return redirect("timetable_detail", pk=tt.id)
    else:
        default_sem = Semester.objects.filter(is_active=True).first() or Semester.objects.first()
        form = TimetableGenerateForm(
            initial={
                "semester": default_sem,
                "sections": Section.objects.all(),
            }
        )
    return render(
        request,
        "scheduler/generate_timetable.html",
        {
            "form": form,
            "active_constraints": active_constraints,
            "precheck_errors": [],
        },
    )


@login_required
def timetable_status_api(request, pk: int):
    tt = get_object_or_404(Timetable, pk=pk)
    return JsonResponse(
        {
            "id": tt.id,
            "generation_status": tt.generation_status,
            "generation_message": tt.generation_message,
            "solver_stats": tt.solver_stats,
        }
    )


@login_required
def timetable_list(request):
    timetables = Timetable.objects.select_related("semester").prefetch_related("sections").all()
    return render(request, "scheduler/timetable_list.html", {"timetables": timetables})


@login_required
def timetable_set_status(request, pk: int):
    if request.method == "POST":
        tt = get_object_or_404(Timetable, pk=pk)
        new_status = request.POST.get("status")
        if new_status in ("DRAFT", "FINAL"):
            if new_status == "FINAL":
                Timetable.objects.filter(semester=tt.semester, status="FINAL").update(status="DRAFT")
            tt.status = new_status
            tt.save(update_fields=["status", "updated_at"])
            messages.success(request, f"Timetable '{tt.name}' marked as {tt.get_status_display()}.")
    return redirect("timetable_detail", pk=pk)


@login_required
def timetable_delete(request, pk: int):
    tt = get_object_or_404(Timetable, pk=pk)
    if request.method == "POST":
        tt.delete()
        messages.success(request, "Timetable deleted.")
        return redirect("timetable_list")
    return render(
        request,
        "scheduler/crud_confirm_delete.html",
        {"entity": "timetable", "verbose_name": "Timetable", "obj": tt},
    )


@login_required
def timetable_detail(request, pk: int):
    tt = get_object_or_404(Timetable.objects.select_related("semester"), pk=pk)
    view_mode = request.GET.get("view", "section")
    target_id = request.GET.get("target")

    working_days = list(WorkingDay.objects.filter(is_working=True).order_by("day_order"))
    all_periods = list(Period.objects.order_by("period_number"))
    entries_qs = TimetableEntry.objects.filter(timetable=tt).select_related(
        "allocation__course",
        "allocation__faculty",
        "allocation__section",
        "allocation__batch",
        "room",
        "day",
        "period",
    )

    sections = list(tt.sections.select_related("semester").all())
    faculties = list(Faculty.objects.filter(id__in=entries_qs.values_list("allocation__faculty_id", flat=True)).distinct())
    rooms = list(Room.objects.filter(id__in=entries_qs.values_list("room_id", flat=True)).distinct())

    selected_label = ""
    filtered_entries = []
    target_options = []

    if view_mode == "faculty":
        target_options = [(f.id, str(f)) for f in faculties]
        sel_id = int(target_id) if target_id and target_id.isdigit() else (faculties[0].id if faculties else None)
        if sel_id:
            filtered_entries = entries_qs.filter(allocation__faculty_id=sel_id)
            selected_label = next((lbl for oid, lbl in target_options if oid == sel_id), "")
    elif view_mode == "room":
        target_options = [(r.id, str(r)) for r in rooms]
        sel_id = int(target_id) if target_id and target_id.isdigit() else (rooms[0].id if rooms else None)
        if sel_id:
            filtered_entries = entries_qs.filter(room_id=sel_id)
            selected_label = next((lbl for oid, lbl in target_options if oid == sel_id), "")
    else:
        view_mode = "section"
        target_options = [(s.id, str(s)) for s in sections]
        sel_id = int(target_id) if target_id and target_id.isdigit() else (sections[0].id if sections else None)
        if sel_id:
            filtered_entries = entries_qs.filter(allocation__section_id=sel_id)
            selected_label = next((lbl for oid, lbl in target_options if oid == sel_id), "")

    grid = defaultdict(list)
    for e in filtered_entries:
        grid[(e.period_id, e.day_id)].append(e)

    # Build template-friendly rows (days vertical on left, periods horizontal on top)
    grid_rows = []
    for d in working_days:
        cells = [{"period": p, "entries": grid.get((p.id, d.id), [])} for p in all_periods]
        grid_rows.append({"day": d, "cells": cells})

    return render(
        request,
        "scheduler/timetable_detail.html",
        {
            "timetable": tt,
            "view_mode": view_mode,
            "target_options": target_options,
            "selected_target_id": sel_id if target_options else None,
            "selected_label": selected_label,
            "all_periods": all_periods,
            "grid_rows": grid_rows,
        },
    )


@login_required
def timetable_entry_edit(request, entry_id: int):
    entry = get_object_or_404(
        TimetableEntry.objects.select_related("timetable", "allocation__course", "allocation__faculty", "allocation__section", "allocation__batch", "day", "period", "room"),
        pk=entry_id,
    )
    if request.method == "POST":
        form = TimetableEntryEditForm(request.POST, instance=entry)
        if form.is_valid():
            new_day = form.cleaned_data["day"]
            new_period = form.cleaned_data["period"]
            new_room = form.cleaned_data["room"]
            violations = validate_entry_change(entry, new_day, new_period, new_room)
            if violations:
                for v in violations:
                    form.add_error(None, v)
            else:
                form.save()
                messages.success(request, "Timetable entry updated successfully.")
                return redirect("timetable_detail", pk=entry.timetable_id)
    else:
        form = TimetableEntryEditForm(instance=entry)
    return render(
        request,
        "scheduler/timetable_entry_edit.html",
        {"entry": entry, "form": form},
    )


# --- Phase 6: CSV Import & Excel/PDF Export ---

@login_required
def csv_import_view(request):
    import_result = None
    if request.method == "POST":
        form = CSVImportForm(request.POST, request.FILES)
        if form.is_valid():
            entity_type = form.cleaned_data["entity_type"]
            csv_file = form.cleaned_data["csv_file"]
            count, errors = import_csv_data(entity_type, csv_file)
            import_result = {"count": count, "errors": errors, "entity_type": entity_type}
            if count and not errors:
                messages.success(request, f"Successfully imported {count} {entity_type} record(s).")
            elif errors:
                messages.warning(request, f"Imported {count} record(s) with {len(errors)} row error(s).")
    else:
        form = CSVImportForm()

    sample_entities = [(k, k.title()) for k in SAMPLE_CSVS.keys()]
    return render(
        request,
        "scheduler/csv_import.html",
        {"form": form, "sample_entities": sample_entities, "import_result": import_result},
    )


@login_required
def csv_sample_download(request, entity_type: str):
    if entity_type not in SAMPLE_CSVS:
        raise Http404("Unknown sample CSV entity.")
    csv_text = generate_sample_csv(entity_type)
    response = HttpResponse(csv_text, content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="sample_{entity_type}.csv"'
    return response


@login_required
def export_excel_view(request, pk: int):
    tt = get_object_or_404(Timetable, pk=pk)
    data = export_timetable_excel(tt)
    response = HttpResponse(
        data,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="timetable_v{tt.version_number}.xlsx"'
    return response


@login_required
def export_pdf_view(request, pk: int):
    tt = get_object_or_404(Timetable, pk=pk)
    data = export_timetable_pdf(tt)
    response = HttpResponse(data, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="timetable_v{tt.version_number}.pdf"'
    return response
