from collections import defaultdict
import io
import openpyxl
from django.core.management import call_command
from django.core.exceptions import ValidationError
from django.test import TestCase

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
from .solver import build_session_units, generate_timetable, run_prechecks
from .validators import validate_entry_change
from .forms import FacultyForm


class SolverAndRulesTests(TestCase):
    def setUp(self):
        call_command("seed_demo")
        self.semester = Semester.objects.first()
        self.sections = list(Section.objects.all())

    def test_prechecks_pass_on_demo_data(self):
        errors = run_prechecks(self.sections)
        self.assertEqual(errors, [])

    def test_prechecks_detect_faculty_overload(self):
        c = Constraint.objects.get(constraint_type="FACULTY_MAX_WEEKLY_LOAD")
        c.value = "1"
        c.save()
        errors = run_prechecks(self.sections)
        self.assertTrue(any("limit is 1" in e for e in errors))

    def test_prechecks_enforce_designation_weekly_maximum(self):
        faculty = Faculty.objects.get(code="AT")
        designation = Designation.objects.create(name="Limited Professor", max_weekly_hours=1)
        faculty.designation = designation
        faculty.save()

        errors = run_prechecks(self.sections)
        self.assertTrue(any("designation Limited Professor weekly maximum of 1" in e for e in errors))

    def test_special_designation_weekly_maximum_overrides_regular_maximum(self):
        faculty = Faculty.objects.get(code="AT")
        designation = Designation.objects.create(name="Special Override Test", max_weekly_hours=1)
        faculty.designation = designation
        faculty.has_special_designation = True
        faculty.special_designation_max_weekly_hours = 18
        faculty.save()

        errors = run_prechecks(self.sections)
        self.assertFalse(any("designation Special Override Test weekly maximum" in e for e in errors))

    def test_faculty_form_requires_special_weekly_maximum(self):
        faculty = Faculty.objects.get(code="AT")
        form = FacultyForm(
            data={
                "code": "NEW",
                "name": "New Faculty",
                "email": "",
                "designation": faculty.designation_id,
                "has_special_designation": "on",
                "special_designation_name": "",
                "special_designation_max_weekly_hours": "",
                "courses": [],
            }
        )

        self.assertFalse(form.is_valid())
        self.assertIn("special_designation_name", form.errors)
        self.assertIn("special_designation_max_weekly_hours", form.errors)

    def test_faculty_form_saves_manual_special_designation(self):
        faculty = Faculty.objects.get(code="AT")
        form = FacultyForm(
            data={
                "code": "NEW",
                "name": "New Faculty",
                "email": "",
                "designation": faculty.designation_id,
                "has_special_designation": "on",
                "special_designation_name": "Dean",
                "special_designation_max_weekly_hours": "8",
                "courses": [],
            }
        )

        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(saved.special_designation_name, "Dean")
        self.assertEqual(saved.weekly_max_hours, 8)

    def test_batch_allocations_only_create_lab_units_for_mixed_course(self):
        section = Section.objects.get(name="A")
        course = Course.objects.create(
            code="MIXED1",
            name="Mixed Theory and Lab",
            semester=self.semester,
            theory_hours=2,
            tutorial_hours=1,
            lab_hours=2,
            lab_block_length=2,
        )
        faculty = Faculty.objects.get(code="AT")
        Allocation.objects.create(faculty=faculty, course=course, section=section)
        for batch in Batch.objects.filter(section=section):
            Allocation.objects.create(faculty=faculty, course=course, section=section, batch=batch)

        units = [unit for unit in build_session_units([section]) if unit.course.id == course.id]
        self.assertEqual(
            [(unit.session_type, unit.batch_id) for unit in units if unit.session_type != "LAB"],
            [("THEORY", None), ("THEORY", None), ("TUTORIAL", None)],
        )
        lab_batch_ids = {unit.batch_id for unit in units if unit.session_type == "LAB"}
        self.assertEqual(lab_batch_ids, set(Batch.objects.filter(section=section).values_list("id", flat=True)))
        self.assertEqual(sum(unit.duration for unit in units if unit.session_type == "LAB"), 4)

    def test_unbatched_lab_is_allocated_to_the_whole_section(self):
        section = Section.objects.get(name="A")
        course = Course.objects.create(
            code="FULLLAB",
            name="Whole Section Lab",
            semester=self.semester,
            theory_hours=0,
            tutorial_hours=0,
            lab_hours=2,
            lab_block_length=2,
        )
        allocation = Allocation.objects.create(
            faculty=Faculty.objects.get(code="AT"),
            course=course,
            section=section,
        )

        lab_units = [
            unit for unit in build_session_units([section])
            if unit.course.id == course.id and unit.session_type == "LAB"
        ]
        self.assertEqual(len(lab_units), 1)
        self.assertIsNone(lab_units[0].batch_id)
        self.assertEqual(lab_units[0].required_capacity, section.strength)
        self.assertEqual(lab_units[0].allocations, [allocation])

    def test_prechecks_require_whole_section_allocation_for_mixed_course(self):
        section = Section.objects.get(name="A")
        course = Course.objects.create(
            code="MIXED2",
            name="Mixed Course Without Whole Section Allocation",
            semester=self.semester,
            theory_hours=1,
            tutorial_hours=1,
            lab_hours=2,
            lab_block_length=2,
        )
        faculty = Faculty.objects.get(code="AT")
        for batch in Batch.objects.filter(section=section):
            Allocation.objects.create(faculty=faculty, course=course, section=section, batch=batch)

        errors = run_prechecks([section])
        self.assertTrue(any("no whole-section allocation" in error for error in errors))

    def test_batch_cannot_be_assigned_to_theory_or_tutorial_only_course(self):
        section = Section.objects.get(name="A")
        allocation = Allocation(
            faculty=Faculty.objects.get(code="AT"),
            course=Course.objects.get(code="CS301"),
            section=section,
            batch=Batch.objects.get(section=section, name="A1"),
        )
        with self.assertRaises(ValidationError):
            allocation.full_clean()
        allocation.save()
        errors = run_prechecks([section])
        self.assertTrue(any("batches can only be allocated for labs" in error for error in errors))

    def test_generated_timetable_satisfies_all_rules_and_hard_constraints(self):
        tt = Timetable.objects.create(
            name="Test Demo Timetable",
            semester=self.semester,
            time_limit_seconds=30,
        )
        tt.sections.set(self.sections)
        generate_timetable(tt.id)
        tt.refresh_from_db()

        self.assertEqual(tt.generation_status, "COMPLETED", msg=tt.generation_message)
        entries = list(
            TimetableEntry.objects.filter(timetable=tt).select_related(
                "allocation__faculty",
                "allocation__course",
                "allocation__section",
                "allocation__batch",
                "day",
                "period",
                "room",
            )
        )
        self.assertGreater(len(entries), 0)

        # 1. Exact weekly hours for every allocation
        hours_by_alloc = defaultdict(int)
        for e in entries:
            hours_by_alloc[e.allocation_id] += 1
        for alloc in Allocation.objects.filter(section__in=self.sections):
            self.assertEqual(
                hours_by_alloc[alloc.id],
                alloc.course.total_hours,
                msg=f"Weekly hours mismatch for {alloc}",
            )

        # 2. Respect breaks and non-working days
        for e in entries:
            self.assertTrue(e.day.is_working)
            self.assertFalse(e.period.is_break)

        # 3. Room type, capacity, and equipment match
        for e in entries:
            expected_type = "LAB" if e.session_type == "LAB" else e.allocation.course.required_room_type
            self.assertEqual(e.room.room_type, expected_type)
            self.assertGreaterEqual(e.room.capacity, e.allocation.student_strength)
            self.assertTrue(e.allocation.course.required_equipment_set().issubset(e.room.equipment_set()))

        # 4. No faculty or room clashes (except combined groups)
        fac_slots = defaultdict(set)
        room_slots = defaultdict(set)
        for e in entries:
            group_key = e.allocation.combined_group.strip() or f"ALLOC_{e.allocation_id}"
            fac_slots[(e.allocation.faculty_id, e.day_id, e.period_id)].add(group_key)
            room_slots[(e.room_id, e.day_id, e.period_id)].add(group_key)
        for k, groups in fac_slots.items():
            self.assertEqual(len(groups), 1, msg=f"Faculty clash at {k}: {groups}")
        for k, groups in room_slots.items():
            self.assertEqual(len(groups), 1, msg=f"Room clash at {k}: {groups}")

        # 5. Combined classes share slot and room
        comb_entries = defaultdict(list)
        for e in entries:
            if e.allocation.combined_group.strip():
                comb_entries[e.allocation.combined_group.strip()].append(e)
        for cg, cg_list in comb_entries.items():
            slots_by_alloc = defaultdict(set)
            for e in cg_list:
                slots_by_alloc[e.allocation_id].add((e.day_id, e.period_id, e.room_id))
            slot_sets = list(slots_by_alloc.values())
            for s_set in slot_sets[1:]:
                self.assertEqual(s_set, slot_sets[0], msg=f"Combined group {cg} did not share slot and room")

        # 6. Section & Batch clashes + no batch lab while whole section has theory + electives share slot
        sec_slot_entries = defaultdict(list)
        for e in entries:
            sec_slot_entries[(e.allocation.section_id, e.day_id, e.period_id)].append(e)
        for (sec_id, d_id, p_id), slot_list in sec_slot_entries.items():
            whole = [e for e in slot_list if e.allocation.batch_id is None]
            batch = [e for e in slot_list if e.allocation.batch_id is not None]
            if whole and batch:
                self.fail(f"Batch class scheduled during whole-section class for section {sec_id}")
            if len(whole) > 1:
                eg_names = {e.allocation.course.elective_group.strip() for e in whole}
                self.assertEqual(len(eg_names), 1)
                self.assertNotIn("", eg_names, msg=f"Non-elective section clash in section {sec_id}")
            batch_ids = [e.allocation.batch_id for e in batch]
            self.assertEqual(len(batch_ids), len(set(batch_ids)), msg=f"Batch clash in section {sec_id}")

        # 7. Labs in consecutive periods, never across a break
        all_periods = list(Period.objects.order_by("period_number"))
        p_idx_map = {p.id: idx for idx, p in enumerate(all_periods)}
        lab_by_alloc_day = defaultdict(list)
        for e in entries:
            if e.session_type == "LAB":
                lab_by_alloc_day[(e.allocation_id, e.day_id)].append(p_idx_map[e.period_id])
        for (aid, did), indices in lab_by_alloc_day.items():
            indices.sort()
            self.assertEqual(
                indices,
                list(range(indices[0], indices[0] + len(indices))),
                msg=f"Lab periods not consecutive for allocation {aid} on day {did}: {indices}",
            )

        # 8. Unavailability and FixedActivity respected
        for ua in Unavailability.objects.filter(target_type="FACULTY"):
            clash = [
                e for e in entries
                if e.allocation.faculty_id == ua.faculty_id and e.day_id == ua.day_id and e.period_id == ua.period_id
            ]
            self.assertEqual(clash, [])
        for fa in FixedActivity.objects.all():
            matched = [
                e for e in entries
                if e.allocation_id == fa.allocation_id and e.day_id == fa.day_id and e.period_id == fa.period_id
            ]
            self.assertEqual(len(matched), 1)

        # 9. Hard faculty daily load & weekly load constraints
        fac_daily = defaultdict(set)
        fac_weekly = defaultdict(set)
        for e in entries:
            fac_daily[(e.allocation.faculty_id, e.day_id)].add(e.period_id)
            fac_weekly[e.allocation.faculty_id].add((e.day_id, e.period_id))
        for k, periods_set in fac_daily.items():
            self.assertLessEqual(len(periods_set), 4)
        for fid, slots_set in fac_weekly.items():
            self.assertLessEqual(len(slots_set), 18)
            self.assertLessEqual(
                len(slots_set),
                Faculty.objects.get(id=fid).weekly_max_hours,
            )

    def test_manual_edit_rejects_clash(self):
        tt = Timetable.objects.create(name="Edit Test", semester=self.semester, time_limit_seconds=30)
        tt.sections.set(self.sections)
        generate_timetable(tt.id)
        entries = list(TimetableEntry.objects.filter(timetable=tt, session_type="THEORY"))
        e1 = entries[0]
        # Find another entry for the same section at a different slot
        e2 = next(
            e for e in entries
            if e.id != e1.id and e.allocation.section_id == e1.allocation.section_id and (e.day_id != e1.day_id or e.period_id != e1.period_id)
        )
        errors = validate_entry_change(e1, e2.day, e2.period, e1.room)
        self.assertTrue(len(errors) > 0)

    def test_half_day_working_periods_and_dedicated_theory_room(self):
        # Assign dedicated theory room LH-101 to Section A
        cse_a = Section.objects.get(name="A")
        lh101 = Room.objects.get(code="LH-101")
        lh102 = Room.objects.get(code="LH-102")
        cse_a.theory_room = lh101
        cse_a.save()

        # Enable Saturday as a half day via WorkingDay.working_periods: only morning periods 1,2,4,5
        saturday = WorkingDay.objects.get(day_order=5)
        saturday.is_working = True
        saturday.save()
        saturday.working_periods.set(Period.objects.filter(period_number__in=[1, 2, 4, 5]))

        tt = Timetable.objects.create(name="Half Day + Room Test", semester=self.semester, time_limit_seconds=30)
        tt.sections.set([cse_a])
        generate_timetable(tt.id)
        tt.refresh_from_db()
        self.assertEqual(tt.generation_status, "COMPLETED", msg=tt.generation_message)

        entries = list(
            TimetableEntry.objects.filter(timetable=tt).select_related(
                "allocation__course", "allocation__section", "period", "room"
            )
        )
        # Verify no Saturday afternoon classes
        for e in entries:
            if e.day_id == saturday.id:
                self.assertIn(e.period.period_number, {1, 2, 4, 5})
            # Verify all non-elective THEORY classes for CSE A use LH-101
            if e.session_type != "LAB" and e.allocation.course.required_room_type == "THEORY" and not e.allocation.course.elective_group.strip():
                self.assertEqual(e.room_id, lh101.id)

        # Verify validator rejects moving a non-elective THEORY entry to LH-102 or to Saturday period 7
        theory_entry = next(
            e
            for e in entries
            if e.session_type == "THEORY"
            and e.allocation.course.required_room_type == "THEORY"
            and not e.allocation.course.elective_group.strip()
        )
        p7 = Period.objects.get(period_number=7)
        room_errs = validate_entry_change(theory_entry, theory_entry.day, theory_entry.period, lh102)
        self.assertTrue(any("dedicated theory classroom" in err for err in room_errs))
        day_errs = validate_entry_change(theory_entry, saturday, p7, lh101)
        self.assertTrue(any("not a working period" in err for err in day_errs))


class WebViewsAndImportExportTests(TestCase):
    def setUp(self):
        call_command("seed_demo")

    def test_login_required_redirects_anonymous(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.url)

    def test_authenticated_pages_and_crud(self):
        logged_in = self.client.login(username="admin", password="admin123")
        self.assertTrue(logged_in)

        for url in [
            "/",
            "/data/workingday/",
            "/data/designation/",
            "/data/designation/add/",
            "/data/faculty/",
            "/data/faculty/add/",
            "/data/course/",
            "/constraints/",
            "/import/",
            "/generate/",
            "/timetables/",
        ]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, msg=f"Failed GET {url}")

        # Verify department CRUD is removed
        self.assertEqual(self.client.get("/data/department/").status_code, 404)

    def test_csv_sample_and_import_and_exports(self):
        self.client.login(username="admin", password="admin123")
        resp = self.client.get("/import/sample/semester/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("name,number,academic_year,is_active", resp.content.decode("utf-8"))

        # Generate a timetable and test Excel & PDF export (both sections and faculty)
        sem = Semester.objects.first()
        secs = list(Section.objects.all())
        tt = Timetable.objects.create(name="Export Test", semester=sem, time_limit_seconds=15)
        tt.sections.set(secs)
        generate_timetable(tt.id)
        tt.refresh_from_db()
        self.assertEqual(tt.generation_status, "COMPLETED")

        xlsx_resp = self.client.get(f"/timetables/{tt.id}/export/excel/")
        self.assertEqual(xlsx_resp.status_code, 200)
        self.assertIn("spreadsheetml", xlsx_resp["Content-Type"])
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_resp.content))
        self.assertIn("Sem3-A", wb.sheetnames)
        self.assertTrue(any(s.startswith("FAC-") for s in wb.sheetnames))

        pdf_resp = self.client.get(f"/timetables/{tt.id}/export/pdf/")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp["Content-Type"], "application/pdf")
        self.assertTrue(pdf_resp.content.startswith(b"%PDF"))

