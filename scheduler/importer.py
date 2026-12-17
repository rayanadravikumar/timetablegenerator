import csv
import io
from typing import Dict, List, Tuple

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Allocation, Batch, Course, Faculty, Room, Section, Semester

SAMPLE_CSVS: Dict[str, Tuple[List[str], List[List[str]]]] = {
    "semester": (
        ["name", "number", "academic_year", "is_active"],
        [
            ["Odd Semester 3", "3", "2026-27", "true"],
            ["Odd Semester 5", "5", "2026-27", "true"],
        ],
    ),
    "section": (
        ["semester_number", "academic_year", "name", "strength"],
        [
            ["3", "2026-27", "A", "60"],
            ["3", "2026-27", "B", "60"],
        ],
    ),
    "batch": (
        ["semester_number", "academic_year", "section_name", "name", "strength"],
        [
            ["3", "2026-27", "A", "A1", "30"],
            ["3", "2026-27", "A", "A2", "30"],
        ],
    ),
    "faculty": (
        ["code", "name", "email"],
        [
            ["AT", "Dr. Alan Turing", "turing@college.edu"],
            ["GH", "Prof. Grace Hopper", "hopper@college.edu"],
        ],
    ),
    "course": (
        [
            "code",
            "name",
            "semester_number",
            "academic_year",
            "theory_hours",
            "tutorial_hours",
            "lab_hours",
            "lab_block_length",
            "elective_group",
            "required_room_type",
            "required_equipment",
        ],
        [
            ["CS301", "Data Structures", "3", "2026-27", "3", "1", "0", "2", "", "THEORY", "projector"],
            ["CS301L", "Data Structures Lab", "3", "2026-27", "0", "0", "2", "2", "", "LAB", "computers"],
        ],
    ),
    "room": (
        ["code", "name", "room_type", "capacity", "equipment", "building"],
        [
            ["LH-101", "Lecture Hall 101", "THEORY", "70", "projector,whiteboard", "Main Block"],
            ["CL-301", "Computer Lab 1", "LAB", "35", "computers,projector", "CS Block"],
        ],
    ),
    "allocation": (
        [
            "faculty_code",
            "course_code",
            "semester_number",
            "academic_year",
            "section_name",
            "batch_name",
            "combined_group",
        ],
        [
            ["AT", "CS301", "3", "2026-27", "A", "", ""],
            ["AT", "CS301L", "3", "2026-27", "A", "A1", ""],
        ],
    ),
}


def generate_sample_csv(entity_type: str) -> str:
    """Return CSV string with header and sample rows for the given entity type."""
    headers, rows = SAMPLE_CSVS[entity_type]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    return buf.getvalue()


def _parse_bool(val: str) -> bool:
    return (val or "").strip().lower() in ("1", "true", "yes", "y")


def import_csv_data(entity_type: str, uploaded_file) -> Tuple[int, List[str]]:
    """
    Parse and import CSV rows for `entity_type`.
    Returns (created_or_updated_count, list_of_row_errors).
    """
    raw = uploaded_file.read().decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(raw))
    expected_headers = SAMPLE_CSVS[entity_type][0]
    if not reader.fieldnames:
        return 0, ["CSV file is empty or missing headers."]
    missing_cols = [h for h in expected_headers if h not in reader.fieldnames]
    if missing_cols:
        return 0, [f"Missing required CSV columns: {', '.join(missing_cols)}"]

    errors: List[str] = []
    success_count = 0

    with transaction.atomic():
        for row_num, row in enumerate(reader, start=2):
            try:
                if entity_type == "semester":
                    obj, _ = Semester.objects.update_or_create(
                        number=int(row["number"].strip()),
                        academic_year=row["academic_year"].strip(),
                        defaults={
                            "name": row["name"].strip(),
                            "is_active": _parse_bool(row["is_active"]),
                        },
                    )
                    obj.full_clean()
                    obj.save()

                elif entity_type == "section":
                    sem = Semester.objects.get(
                        number=int(row["semester_number"].strip()),
                        academic_year=row["academic_year"].strip(),
                    )
                    obj, _ = Section.objects.update_or_create(
                        semester=sem,
                        name=row["name"].strip(),
                        defaults={"strength": int(row["strength"].strip())},
                    )
                    obj.full_clean()
                    obj.save()

                elif entity_type == "batch":
                    sem = Semester.objects.get(
                        number=int(row["semester_number"].strip()),
                        academic_year=row["academic_year"].strip(),
                    )
                    sec = Section.objects.get(semester=sem, name=row["section_name"].strip())
                    obj, _ = Batch.objects.update_or_create(
                        section=sec,
                        name=row["name"].strip(),
                        defaults={"strength": int(row["strength"].strip())},
                    )
                    obj.full_clean()
                    obj.save()

                elif entity_type == "faculty":
                    obj, _ = Faculty.objects.update_or_create(
                        code=row["code"].strip(),
                        defaults={
                            "name": row["name"].strip(),
                            "email": row["email"].strip(),
                        },
                    )
                    obj.full_clean()
                    obj.save()

                elif entity_type == "course":
                    sem = Semester.objects.get(
                        number=int(row["semester_number"].strip()),
                        academic_year=row["academic_year"].strip(),
                    )
                    obj, _ = Course.objects.update_or_create(
                        code=row["code"].strip(),
                        defaults={
                            "name": row["name"].strip(),
                            "semester": sem,
                            "theory_hours": int(row["theory_hours"].strip() or 0),
                            "tutorial_hours": int(row["tutorial_hours"].strip() or 0),
                            "lab_hours": int(row["lab_hours"].strip() or 0),
                            "lab_block_length": int(row["lab_block_length"].strip() or 2),
                            "elective_group": row["elective_group"].strip(),
                            "required_room_type": row["required_room_type"].strip().upper() or "THEORY",
                            "required_equipment": row["required_equipment"].strip(),
                        },
                    )
                    obj.full_clean()
                    obj.save()

                elif entity_type == "room":
                    obj, _ = Room.objects.update_or_create(
                        code=row["code"].strip(),
                        defaults={
                            "name": row["name"].strip(),
                            "room_type": row["room_type"].strip().upper(),
                            "capacity": int(row["capacity"].strip()),
                            "equipment": row["equipment"].strip(),
                            "building": row["building"].strip(),
                        },
                    )
                    obj.full_clean()
                    obj.save()

                elif entity_type == "allocation":
                    fac = Faculty.objects.get(code=row["faculty_code"].strip())
                    course = Course.objects.get(code=row["course_code"].strip())
                    sem = Semester.objects.get(
                        number=int(row["semester_number"].strip()),
                        academic_year=row["academic_year"].strip(),
                    )
                    sec = Section.objects.get(semester=sem, name=row["section_name"].strip())
                    b_name = row["batch_name"].strip()
                    batch = Batch.objects.get(section=sec, name=b_name) if b_name else None
                    obj, _ = Allocation.objects.update_or_create(
                        faculty=fac,
                        course=course,
                        section=sec,
                        batch=batch,
                        defaults={"combined_group": row["combined_group"].strip()},
                    )
                    obj.full_clean()
                    obj.save()

                success_count += 1
            except (
                Semester.DoesNotExist,
                Section.DoesNotExist,
                Batch.DoesNotExist,
                Faculty.DoesNotExist,
                Course.DoesNotExist,
                ValueError,
                ValidationError,
            ) as exc:
                errors.append(f"Row {row_num}: {exc}")

    return success_count, errors
