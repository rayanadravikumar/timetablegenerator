from typing import List

from .models import Constraint, Period, TimetableEntry, Unavailability, WorkingDay


def validate_entry_change(entry: TimetableEntry, new_day: WorkingDay, new_period: Period, new_room) -> List[str]:
    """
    Validate moving/editing a TimetableEntry against all built-in rules
    and enabled hard constraints. Returns a list of violation messages (empty if valid).
    """
    errors: List[str] = []
    timetable = entry.timetable
    alloc = entry.allocation
    course = alloc.course

    # 1. Working day, working period (half-day), & break checks
    if not new_day.is_working:
        errors.append(f"{new_day.name} is a non-working day.")
    if new_period.is_break:
        errors.append(f"{new_period.label} is a break period.")
    else:
        teaching_periods = list(Period.objects.filter(is_break=False).order_by("period_number"))
        allowed_nums = new_day.get_allowed_period_numbers(teaching_periods)
        if new_period.period_number not in allowed_nums:
            errors.append(f"{new_period.label} is not a working period on {new_day.name}.")

    # 2. Room type, capacity, equipment, and dedicated theory room checks
    expected_room_type = "LAB" if entry.session_type == "LAB" else course.required_room_type
    if new_room.room_type != expected_room_type:
        errors.append(
            f"Room {new_room.code} is {new_room.get_room_type_display()}, but {course.code} ({entry.session_type}) requires {expected_room_type}."
        )
    if (
        entry.session_type != "LAB"
        and expected_room_type == "THEORY"
        and not course.elective_group.strip()
        and alloc.section.theory_room_id
        and new_room.id != alloc.section.theory_room_id
    ):
        errors.append(
            f"Section {alloc.section} is allotted dedicated theory classroom {alloc.section.theory_room.code}; cannot move to {new_room.code}."
        )
    if new_room.capacity < alloc.student_strength:
        errors.append(
            f"Room {new_room.code} capacity ({new_room.capacity}) is less than required strength ({alloc.student_strength})."
        )
    missing_eq = course.required_equipment_set() - new_room.equipment_set()
    if missing_eq:
        errors.append(
            f"Room {new_room.code} is missing required equipment: {', '.join(sorted(missing_eq))}."
        )

    # 3. Unavailability checks
    if Unavailability.objects.filter(
        target_type="FACULTY", faculty=alloc.faculty, day=new_day, period=new_period
    ).exists():
        errors.append(f"Faculty {alloc.faculty} is marked unavailable on {new_day.name} {new_period.label}.")
    if Unavailability.objects.filter(
        target_type="ROOM", room=new_room, day=new_day, period=new_period
    ).exists():
        errors.append(f"Room {new_room.code} is marked unavailable on {new_day.name} {new_period.label}.")
    if Unavailability.objects.filter(
        target_type="SECTION", section=alloc.section, day=new_day, period=new_period
    ).exists():
        errors.append(f"Section {alloc.section} is marked unavailable on {new_day.name} {new_period.label}.")

    # Other entries at the target slot in this timetable
    others_at_slot = list(
        TimetableEntry.objects.filter(
            timetable=timetable, day=new_day, period=new_period
        )
        .exclude(id=entry.id)
        .select_related("allocation__faculty", "allocation__course", "allocation__section", "allocation__batch", "room")
    )

    comb_group = alloc.combined_group.strip()
    elec_group = course.elective_group.strip()

    for other in others_at_slot:
        o_alloc = other.allocation
        is_same_combined = bool(comb_group and o_alloc.combined_group.strip() == comb_group)

        # Faculty clash (allowed only for same combined group)
        if o_alloc.faculty_id == alloc.faculty_id and not is_same_combined:
            errors.append(f"Faculty clash: {alloc.faculty} already teaches {o_alloc.course.code} at this slot.")

        # Room clash (allowed only for same combined group)
        if other.room_id == new_room.id and not is_same_combined:
            errors.append(f"Room clash: {new_room.code} is already booked by {o_alloc.course.code} ({o_alloc.section}).")

        # Section & Batch clash
        if o_alloc.section_id == alloc.section_id:
            is_same_elective = bool(
                elec_group
                and o_alloc.course.elective_group.strip() == elec_group
                and alloc.batch_id is None
                and o_alloc.batch_id is None
            )
            if alloc.batch_id is None and o_alloc.batch_id is None:
                if not is_same_elective:
                    errors.append(f"Section clash: {alloc.section} already has {o_alloc.course.code} at this slot.")
            elif alloc.batch_id is None and o_alloc.batch_id is not None:
                errors.append(
                    f"Section/Batch clash: batch {o_alloc.batch.name} of {alloc.section} has {o_alloc.course.code} at this slot."
                )
            elif alloc.batch_id is not None and o_alloc.batch_id is None:
                errors.append(
                    f"Batch/Section clash: whole section {alloc.section} has {o_alloc.course.code} at this slot."
                )
            elif alloc.batch_id == o_alloc.batch_id:
                errors.append(
                    f"Batch clash: batch {alloc.batch.name} already has {o_alloc.course.code} at this slot."
                )

    # 4. Enabled hard constraints
    hard_constraints = Constraint.objects.filter(enabled=True, is_hard=True)
    for c in hard_constraints:
        if c.constraint_type == "FACULTY_MAX_DAILY_LOAD":
            if c.target_type == "GLOBAL" or (c.target_type == "FACULTY" and c.faculty_id == alloc.faculty_id):
                limit = int(c.value.strip())
                # Count distinct slots for this faculty on new_day
                day_slots = set(
                    TimetableEntry.objects.filter(
                        timetable=timetable, day=new_day, allocation__faculty=alloc.faculty
                    )
                    .exclude(id=entry.id)
                    .values_list("period_id", flat=True)
                )
                day_slots.add(new_period.id)
                if len(day_slots) > limit:
                    errors.append(
                        f"Hard constraint '{c.name}' violated: {alloc.faculty} would have {len(day_slots)} periods on {new_day.name} (limit {limit})."
                    )
        elif c.constraint_type == "COURSE_MAX_PER_DAY":
            if c.target_type == "GLOBAL" or (c.target_type == "COURSE" and c.course_id == course.id):
                limit = int(c.value.strip())
                count_today = (
                    TimetableEntry.objects.filter(
                        timetable=timetable,
                        day=new_day,
                        allocation__section=alloc.section,
                        allocation__course=course,
                    )
                    .exclude(id=entry.id)
                    .count()
                    + 1
                )
                if count_today > limit:
                    errors.append(
                        f"Hard constraint '{c.name}' violated: {course.code} would appear {count_today} times on {new_day.name} (limit {limit})."
                    )

    return errors
