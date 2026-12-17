from datetime import time
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from scheduler.models import (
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
    Unavailability,
    WorkingDay,
)


class Command(BaseCommand):
    help = "Seed demo data, sample constraints, and a demo user for the College Timetable Generator."

    @transaction.atomic
    def handle(self, *args, **options):
        User = get_user_model()
        user, created = User.objects.get_or_create(
            username="admin",
            defaults={"email": "admin@college.edu", "is_staff": True, "is_superuser": True},
        )
        if created:
            user.set_password("admin123")
            user.save()
            self.stdout.write(self.style.SUCCESS("Created demo user: admin / admin123"))
        else:
            self.stdout.write("Demo user 'admin' already exists.")

        # Semester
        sem3, _ = Semester.objects.get_or_create(
            number=3,
            academic_year="2026-27",
            defaults={"name": "Odd Semester 3", "is_active": True},
        )

        # Sections & Batches
        cse_a, _ = Section.objects.get_or_create(semester=sem3, name="A", defaults={"strength": 60})
        cse_b, _ = Section.objects.get_or_create(semester=sem3, name="B", defaults={"strength": 60})
        ece_a, _ = Section.objects.get_or_create(semester=sem3, name="C", defaults={"strength": 50})

        a1, _ = Batch.objects.get_or_create(section=cse_a, name="A1", defaults={"strength": 30})
        a2, _ = Batch.objects.get_or_create(section=cse_a, name="A2", defaults={"strength": 30})
        b1, _ = Batch.objects.get_or_create(section=cse_b, name="B1", defaults={"strength": 30})
        b2, _ = Batch.objects.get_or_create(section=cse_b, name="B2", defaults={"strength": 30})
        e1, _ = Batch.objects.get_or_create(section=ece_a, name="E1", defaults={"strength": 25})
        e2, _ = Batch.objects.get_or_create(section=ece_a, name="E2", defaults={"strength": 25})

        # Working Days
        days_data = [
            (0, "Monday", True),
            (1, "Tuesday", True),
            (2, "Wednesday", True),
            (3, "Thursday", True),
            (4, "Friday", True),
            (5, "Saturday", False),
            (6, "Sunday", False),
        ]
        days = {}
        for order, name, is_working in days_data:
            day_obj, _ = WorkingDay.objects.get_or_create(
                day_order=order,
                defaults={"name": name, "is_working": is_working},
            )
            days[order] = day_obj

        # Periods (including breaks)
        periods_data = [
            (1, "P1", time(9, 0), time(9, 50), False),
            (2, "P2", time(9, 50), time(10, 40), False),
            (3, "Morning Break", time(10, 40), time(11, 0), True),
            (4, "P3", time(11, 0), time(11, 50), False),
            (5, "P4", time(11, 50), time(12, 40), False),
            (6, "Lunch Break", time(12, 40), time(13, 30), True),
            (7, "P5", time(13, 30), time(14, 20), False),
            (8, "P6", time(14, 20), time(15, 10), False),
            (9, "P7", time(15, 10), time(16, 0), False),
        ]
        periods = {}
        for num, label, start, end, is_break in periods_data:
            p_obj, _ = Period.objects.get_or_create(
                period_number=num,
                defaults={"label": label, "start_time": start, "end_time": end, "is_break": is_break},
            )
            periods[num] = p_obj

        # Rooms
        rooms_data = [
            ("LH-101", "Lecture Hall 101", "THEORY", 70, "projector,whiteboard", "Main Block"),
            ("LH-102", "Lecture Hall 102", "THEORY", 70, "projector,whiteboard", "Main Block"),
            ("LH-103", "Lecture Hall 103", "THEORY", 60, "projector", "Main Block"),
            ("SH-201", "Seminar Hall 201", "SEMINAR", 130, "projector,audio", "Main Block"),
            ("CL-301", "Computer Lab 1", "LAB", 35, "computers,projector", "CS Block"),
            ("CL-302", "Computer Lab 2", "LAB", 35, "computers,projector", "CS Block"),
            ("EL-303", "Electronics Lab 1", "LAB", 30, "oscilloscope,kits", "EC Block"),
        ]
        rooms = {}
        for code, name, rtype, cap, eq, bldg in rooms_data:
            r_obj, _ = Room.objects.get_or_create(
                code=code,
                defaults={"name": name, "room_type": rtype, "capacity": cap, "equipment": eq, "building": bldg},
            )
            rooms[code] = r_obj

        # Faculty
        faculty_data = [
            ("AT", "Dr. Alan Turing", "turing@college.edu"),
            ("GH", "Prof. Grace Hopper", "hopper@college.edu"),
            ("AL", "Dr. Ada Lovelace", "lovelace@college.edu"),
            ("ED", "Prof. Edsger Dijkstra", "dijkstra@college.edu"),
            ("CS", "Dr. Claude Shannon", "shannon@college.edu"),
            ("NT", "Prof. Nikola Tesla", "tesla@college.edu"),
        ]
        assistant_professor, _ = Designation.objects.get_or_create(
            name="Assistant Professor",
            defaults={"max_weekly_hours": 18},
        )
        fac = {}
        for code, name, email in faculty_data:
            f_obj, _ = Faculty.objects.get_or_create(
                code=code,
                defaults={
                    "name": name,
                    "email": email,
                    "designation": assistant_professor,
                },
            )
            if not f_obj.designation_id:
                f_obj.designation = assistant_professor
                f_obj.save(update_fields=["designation"])
            fac[code] = f_obj

        # Courses
        cs301, _ = Course.objects.get_or_create(
            code="CS301",
            defaults={
                "name": "Data Structures",
                "semester": sem3,
                "theory_hours": 3,
                "tutorial_hours": 1,
                "lab_hours": 0,
                "lab_block_length": 2,
                "required_room_type": "THEORY",
                "required_equipment": "projector",
            },
        )
        cs301l, _ = Course.objects.get_or_create(
            code="CS301L",
            defaults={
                "name": "Data Structures Lab",
                "semester": sem3,
                "theory_hours": 0,
                "tutorial_hours": 0,
                "lab_hours": 2,
                "lab_block_length": 2,
                "required_room_type": "LAB",
                "required_equipment": "computers",
            },
        )
        cs302, _ = Course.objects.get_or_create(
            code="CS302",
            defaults={
                "name": "Operating Systems",
                "semester": sem3,
                "theory_hours": 3,
                "tutorial_hours": 0,
                "lab_hours": 0,
                "lab_block_length": 2,
                "required_room_type": "THEORY",
                "required_equipment": "projector",
            },
        )
        cs303, _ = Course.objects.get_or_create(
            code="CS303",
            defaults={
                "name": "Database Systems",
                "semester": sem3,
                "theory_hours": 3,
                "tutorial_hours": 0,
                "lab_hours": 0,
                "lab_block_length": 2,
                "required_room_type": "THEORY",
                "required_equipment": "projector",
            },
        )
        cs304, _ = Course.objects.get_or_create(
            code="CS304",
            defaults={
                "name": "Discrete Mathematics",
                "semester": sem3,
                "theory_hours": 3,
                "tutorial_hours": 1,
                "lab_hours": 0,
                "lab_block_length": 2,
                "required_room_type": "SEMINAR",
                "required_equipment": "projector",
            },
        )
        cs3e1, _ = Course.objects.get_or_create(
            code="CS3E1",
            defaults={
                "name": "Machine Learning Basics",
                "semester": sem3,
                "theory_hours": 3,
                "tutorial_hours": 0,
                "lab_hours": 0,
                "elective_group": "ELEC-A",
                "required_room_type": "THEORY",
            },
        )
        cs3e2, _ = Course.objects.get_or_create(
            code="CS3E2",
            defaults={
                "name": "Cloud Computing Basics",
                "semester": sem3,
                "theory_hours": 3,
                "tutorial_hours": 0,
                "lab_hours": 0,
                "elective_group": "ELEC-A",
                "required_room_type": "THEORY",
            },
        )
        ec301, _ = Course.objects.get_or_create(
            code="EC301",
            defaults={
                "name": "Digital Logic Design",
                "semester": sem3,
                "theory_hours": 3,
                "tutorial_hours": 0,
                "lab_hours": 0,
                "required_room_type": "THEORY",
            },
        )
        ec301l, _ = Course.objects.get_or_create(
            code="EC301L",
            defaults={
                "name": "Digital Logic Lab",
                "semester": sem3,
                "theory_hours": 0,
                "tutorial_hours": 0,
                "lab_hours": 2,
                "lab_block_length": 2,
                "required_room_type": "LAB",
                "required_equipment": "oscilloscope",
            },
        )
        ec302, _ = Course.objects.get_or_create(
            code="EC302",
            defaults={
                "name": "Signals & Systems",
                "semester": sem3,
                "theory_hours": 3,
                "tutorial_hours": 1,
                "lab_hours": 0,
                "required_room_type": "THEORY",
            },
        )

        # Allocations
        alloc_specs = [
            # CSE-A
            (fac["AT"], cs301, cse_a, None, ""),
            (fac["AT"], cs301l, cse_a, a1, ""),
            (fac["GH"], cs301l, cse_a, a2, ""),
            (fac["GH"], cs302, cse_a, None, ""),
            (fac["AL"], cs303, cse_a, None, ""),
            (fac["ED"], cs304, cse_a, None, "COMB-DM"),
            (fac["AT"], cs3e1, cse_a, None, ""),
            (fac["AL"], cs3e2, cse_a, None, ""),
            # CSE-B
            (fac["GH"], cs301, cse_b, None, ""),
            (fac["AT"], cs301l, cse_b, b1, ""),
            (fac["AL"], cs301l, cse_b, b2, ""),
            (fac["AL"], cs302, cse_b, None, ""),
            (fac["GH"], cs303, cse_b, None, ""),
            (fac["ED"], cs304, cse_b, None, "COMB-DM"),
            # ECE-A
            (fac["CS"], ec301, ece_a, None, ""),
            (fac["CS"], ec301l, ece_a, e1, ""),
            (fac["NT"], ec301l, ece_a, e2, ""),
            (fac["NT"], ec302, ece_a, None, ""),
        ]
        allocs = []
        for f_obj, c_obj, s_obj, b_obj, comb in alloc_specs:
            a_obj, _ = Allocation.objects.get_or_create(
                faculty=f_obj,
                course=c_obj,
                section=s_obj,
                batch=b_obj,
                defaults={"combined_group": comb},
            )
            allocs.append(a_obj)
            f_obj.courses.add(c_obj)

        # Sample Unavailability
        Unavailability.objects.get_or_create(
            target_type="FACULTY",
            faculty=fac["AT"],
            day=days[0],
            period=periods[1],
            defaults={"reason": "Departmental Committee Meeting"},
        )

        # Sample FixedActivity
        FixedActivity.objects.get_or_create(
            allocation=allocs[5],  # Combined DM
            day=days[1],
            period=periods[1],
            defaults={"room": rooms["SH-201"], "notes": "Combined Lecture Slot"},
        )

        # Sample Constraints
        constraints_data = [
            ("Global Faculty Weekly Load Limit", "FACULTY_MAX_WEEKLY_LOAD", "GLOBAL", None, None, None, "18", True, 10, True),
            ("Global Faculty Daily Load Limit", "FACULTY_MAX_DAILY_LOAD", "GLOBAL", None, None, None, "4", True, 10, True),
            ("Faculty Max Consecutive Periods", "FACULTY_MAX_CONSECUTIVE", "GLOBAL", None, None, None, "3", True, 10, True),
            ("Section Max Consecutive Periods", "SECTION_MAX_CONSECUTIVE", "GLOBAL", None, None, None, "4", True, 10, True),
            ("Max Same Course Per Day", "COURSE_MAX_PER_DAY", "GLOBAL", None, None, None, "2", True, 10, True),
            ("Minimise Section Gaps", "MINIMISE_SECTION_GAPS", "GLOBAL", None, None, None, "", False, 20, True),
            ("Spread Courses Across Week", "SPREAD_COURSES", "GLOBAL", None, None, None, "", False, 15, True),
            ("Balance Daily Load", "BALANCE_DAILY_LOAD", "GLOBAL", None, None, None, "", False, 10, True),
            ("Prefer Morning for Data Structures", "COURSE_PREFERRED_PERIODS", "COURSE", None, None, cs301, "MORNING", False, 12, True),
            ("Avoid Repeated Last Period", "AVOID_REPEATED_LAST_PERIOD", "GLOBAL", None, None, None, "1", False, 8, True),
        ]
        for name, ctype, ttype, f_obj, s_obj, c_obj, val, is_hard, weight, enabled in constraints_data:
            Constraint.objects.get_or_create(
                name=name,
                constraint_type=ctype,
                defaults={
                    "target_type": ttype,
                    "faculty": f_obj,
                    "section": s_obj,
                    "course": c_obj,
                    "value": val,
                    "is_hard": is_hard,
                    "weight": weight,
                    "enabled": enabled,
                },
            )

        self.stdout.write(self.style.SUCCESS("Demo data and sample constraints seeded successfully!"))
