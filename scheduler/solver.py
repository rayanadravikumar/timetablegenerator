from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from ortools.sat.python import cp_model

from .models import (
    Allocation,
    Constraint,
    Course,
    FixedActivity,
    Period,
    Room,
    Section,
    Timetable,
    TimetableEntry,
    Unavailability,
    WorkingDay,
)


@dataclass
class SessionUnit:
    """Represents a schedulable class unit (1-hr theory/tutorial or L-hr lab block)."""

    uid: str
    allocations: List[Allocation]
    course: Course
    faculty_id: int
    section_ids: List[int]
    batch_id: Optional[int]
    session_type: str  # THEORY, TUTORIAL, LAB
    duration: int
    required_capacity: int
    required_room_type: str
    required_equipment: set
    elective_group: str
    combined_group: str


def _parse_preferred_periods(value: str, teaching_periods: List[Period]) -> set:
    """Parse MORNING, AFTERNOON, ranges (e.g. 1-4), or comma-separated period numbers."""
    val = (value or "").strip().upper()
    if not teaching_periods:
        return set()
    mid = max(1, len(teaching_periods) // 2)
    if val == "MORNING":
        return {p.period_number for p in teaching_periods[:mid]}
    if val == "AFTERNOON":
        return {p.period_number for p in teaching_periods[mid:]}
    result = set()
    for part in val.split(","):
        part = part.strip()
        if part.isdigit():
            result.add(int(part))
        elif "-" in part:
            bounds = part.split("-", 1)
            if bounds[0].strip().isdigit() and bounds[1].strip().isdigit():
                start_n, end_n = int(bounds[0].strip()), int(bounds[1].strip())
                if start_n <= end_n:
                    result.update(range(start_n, end_n + 1))
    return result


def _get_matching_rooms(unit: SessionUnit, rooms: List[Room]) -> List[Room]:
    """Return eligible rooms for a SessionUnit, honoring dedicated section theory_room if set."""
    assigned_room_ids = {
        a.section.theory_room_id
        for a in unit.allocations
        if a.section.theory_room_id is not None
    }
    restrict_to_room_id = None
    if (
        unit.session_type != "LAB"
        and unit.required_room_type == "THEORY"
        and not unit.elective_group
        and len(assigned_room_ids) == 1
        and all(a.section.theory_room_id is not None for a in unit.allocations)
    ):
        restrict_to_room_id = next(iter(assigned_room_ids))

    return [
        r
        for r in rooms
        if (restrict_to_room_id is None or r.id == restrict_to_room_id)
        and r.room_type == unit.required_room_type
        and r.capacity >= unit.required_capacity
        and unit.required_equipment.issubset(r.equipment_set())
    ]


def build_session_units(sections: List[Section]) -> List[SessionUnit]:
    """Convert allocations for selected sections into schedulable SessionUnits."""
    section_ids = [s.id for s in sections]
    allocations = list(
        Allocation.objects.filter(section_id__in=section_ids)
        .select_related("faculty", "faculty__designation", "course", "section", "section__theory_room", "batch")
        .order_by("section_id", "course__code", "batch_id")
    )

    combined_groups: Dict[str, List[Allocation]] = defaultdict(list)
    regular_allocs: List[Allocation] = []

    for alloc in allocations:
        if alloc.combined_group.strip():
            combined_groups[alloc.combined_group.strip()].append(alloc)
        else:
            regular_allocs.append(alloc)

    units: List[SessionUnit] = []

    def _add_units_for_alloc_group(
        group_allocs: List[Allocation],
        combined_code: str = "",
        include_theory_tutorial: bool = True,
        include_lab: bool = True,
    ):
        rep = group_allocs[0]
        course = rep.course
        total_cap = sum(a.student_strength for a in group_allocs)
        sec_ids = [a.section_id for a in group_allocs]
        batch_id = rep.batch_id if len(group_allocs) == 1 else None
        req_eq = course.required_equipment_set()

        if include_theory_tutorial:
            for i in range(course.theory_hours):
                units.append(
                    SessionUnit(
                        uid=f"{'C_' + combined_code if combined_code else 'A_' + str(rep.id)}_T_{i}",
                        allocations=group_allocs,
                        course=course,
                        faculty_id=rep.faculty_id,
                        section_ids=sec_ids,
                        batch_id=batch_id,
                        session_type="THEORY",
                        duration=1,
                        required_capacity=total_cap,
                        required_room_type=course.required_room_type,
                        required_equipment=req_eq,
                        elective_group=course.elective_group.strip(),
                        combined_group=combined_code,
                    )
                )
            for i in range(course.tutorial_hours):
                units.append(
                    SessionUnit(
                        uid=f"{'C_' + combined_code if combined_code else 'A_' + str(rep.id)}_TU_{i}",
                        allocations=group_allocs,
                        course=course,
                        faculty_id=rep.faculty_id,
                        section_ids=sec_ids,
                        batch_id=batch_id,
                        session_type="TUTORIAL",
                        duration=1,
                        required_capacity=total_cap,
                        required_room_type=course.required_room_type,
                        required_equipment=req_eq,
                        elective_group=course.elective_group.strip(),
                        combined_group=combined_code,
                    )
                )
        if include_lab and course.lab_hours > 0:
            num_blocks = course.lab_hours // course.lab_block_length
            for i in range(num_blocks):
                units.append(
                    SessionUnit(
                        uid=f"{'C_' + combined_code if combined_code else 'A_' + str(rep.id)}_L_{i}",
                        allocations=group_allocs,
                        course=course,
                        faculty_id=rep.faculty_id,
                        section_ids=sec_ids,
                        batch_id=batch_id,
                        session_type="LAB",
                        duration=course.lab_block_length,
                        required_capacity=total_cap,
                        required_room_type="LAB",
                        required_equipment=req_eq,
                        elective_group=course.elective_group.strip(),
                        combined_group=combined_code,
                    )
                )

    batched_course_sections = {
        (alloc.course_id, alloc.section_id) for alloc in allocations if alloc.batch_id is not None
    }

    for alloc in regular_allocs:
        is_batch_lab = alloc.batch_id is not None
        _add_units_for_alloc_group(
            [alloc],
            include_theory_tutorial=not is_batch_lab,
            include_lab=is_batch_lab
            or (alloc.course_id, alloc.section_id) not in batched_course_sections,
        )

    for code, group_allocs in combined_groups.items():
        has_batch_lab_allocations = any(
            (alloc.course_id, alloc.section_id) in batched_course_sections for alloc in group_allocs
        )
        _add_units_for_alloc_group(
            group_allocs,
            combined_code=code,
            include_theory_tutorial=all(alloc.batch_id is None for alloc in group_allocs),
            include_lab=not has_batch_lab_allocations,
        )

    return units


def run_prechecks(sections: List[Section]) -> List[str]:
    """Validate data feasibility before invoking CP-SAT. Returns list of human-readable error strings."""
    errors: List[str] = []
    if not sections:
        errors.append("No sections selected for timetable generation.")
        return errors

    working_days = list(WorkingDay.objects.filter(is_working=True).order_by("day_order"))
    if not working_days:
        errors.append("No working days are configured. Enable at least one WorkingDay.")
        return errors

    all_periods = list(Period.objects.order_by("period_number"))
    teaching_periods = [p for p in all_periods if not p.is_break]
    if not teaching_periods:
        errors.append("No teaching periods are configured.")
        return errors

    allowed_nums_by_day = {d.id: d.get_allowed_period_numbers(teaching_periods) for d in working_days}
    total_weekly_slots = sum(len(nums) for nums in allowed_nums_by_day.values())

    units = build_session_units(sections)
    if not units:
        errors.append("No course allocations found for the selected sections.")
        return errors

    batch_allocations = Allocation.objects.filter(
        section__in=sections, batch__isnull=False
    ).select_related("course", "section")
    checked_course_sections = set()
    for alloc in batch_allocations:
        course_section = (alloc.course_id, alloc.section_id)
        if course_section in checked_course_sections:
            continue
        checked_course_sections.add(course_section)
        if not alloc.course.lab_hours:
            errors.append(
                f"Course {alloc.course.code} has a batch allocation for {alloc.section}, but batches "
                "can only be allocated for labs."
            )
            continue
        if (alloc.course.theory_hours or alloc.course.tutorial_hours) and not Allocation.objects.filter(
            section=alloc.section, course=alloc.course, batch__isnull=True
        ).exists():
            errors.append(
                f"Course {alloc.course.code} has batch lab allocations for {alloc.section} but no "
                "whole-section allocation for its theory/tutorial classes."
            )

    rooms = list(Room.objects.all())
    if not rooms:
        errors.append("No rooms are configured.")
        return errors

    # 1. Check room availability for every session unit
    for unit in units:
        matching_rooms = _get_matching_rooms(unit, rooms)
        if not matching_rooms:
            eq_str = ", ".join(sorted(unit.required_equipment)) or "none"
            assigned = {
                a.section.theory_room.code
                for a in unit.allocations
                if a.section.theory_room_id is not None
            }
            if unit.session_type != "LAB" and unit.required_room_type == "THEORY" and len(assigned) == 1:
                errors.append(
                    f"Assigned theory classroom {next(iter(assigned))} is not suitable for {unit.course.code} "
                    f"(need capacity >= {unit.required_capacity}, equipment: {eq_str})."
                )
            else:
                errors.append(
                    f"No suitable {unit.required_room_type} room found for {unit.course.code} "
                    f"(need capacity >= {unit.required_capacity}, equipment: {eq_str})."
                )

    # 2. Check consecutive non-break slots for lab blocks
    period_idx_map = {p.id: idx for idx, p in enumerate(all_periods)}
    for unit in units:
        if unit.duration > 1:
            valid_starts = 0
            for idx in range(len(all_periods) - unit.duration + 1):
                block = all_periods[idx : idx + unit.duration]
                if all(not p.is_break for p in block):
                    valid_starts += 1
            if valid_starts == 0:
                errors.append(
                    f"Lab course {unit.course.code} requires {unit.duration} consecutive non-break periods, "
                    f"but no valid consecutive block exists in the daily period schedule."
                )

    # 3. Check section weekly hours vs available slots (accounting for elective groups once)
    for sec in sections:
        sec_units = [u for u in units if sec.id in u.section_ids]
        whole_non_elec = sum(u.duration for u in sec_units if u.batch_id is None and not u.elective_group)
        elec_hours_by_group: Dict[str, Dict[int, int]] = defaultdict(lambda: defaultdict(int))
        for u in sec_units:
            if u.batch_id is None and u.elective_group:
                elec_hours_by_group[u.elective_group][u.course.id] += u.duration
        elec_total = 0
        for eg, course_hrs in elec_hours_by_group.items():
            hrs_set = set(course_hrs.values())
            if len(hrs_set) > 1:
                errors.append(
                    f"Section {sec} has elective group '{eg}' with mismatched weekly hours across courses."
                )
            elec_total += max(hrs_set) if hrs_set else 0

        batch_hours: Dict[int, int] = defaultdict(int)
        for u in sec_units:
            if u.batch_id is not None:
                batch_hours[u.batch_id] += u.duration
        max_batch_hrs = max(batch_hours.values()) if batch_hours else 0

        required_slots = whole_non_elec + elec_total + max_batch_hrs
        if required_slots > total_weekly_slots:
            errors.append(
                f"Section {sec} requires {required_slots} weekly slots, but only {total_weekly_slots} teaching slots exist."
            )

    # 4. Check faculty weekly load vs hard FACULTY_MAX_WEEKLY_LOAD constraints
    faculty_hours: Dict[int, int] = defaultdict(int)
    faculty_objs = {}
    for u in units:
        faculty_hours[u.faculty_id] += u.duration
        faculty_objs[u.faculty_id] = u.allocations[0].faculty

    for fid, hrs in faculty_hours.items():
        faculty = faculty_objs[fid]
        if hrs > total_weekly_slots:
            errors.append(
                f"Faculty {faculty} has {hrs} allocated hours, exceeding total weekly teaching slots ({total_weekly_slots})."
            )
        if not faculty.designation_id:
            errors.append(f"Faculty {faculty} has no designation with a configured weekly maximum.")
            continue
        weekly_max = faculty.weekly_max_hours
        if weekly_max is None:
            errors.append(f"Faculty {faculty} has a special designation but no weekly maximum configured.")
            continue
        if hrs > weekly_max:
            max_source = "special designation" if faculty.has_special_designation else f"designation {faculty.designation.name}"
            errors.append(
                f"Faculty {faculty} has {hrs} allocated hours, exceeding the {max_source} weekly maximum of {weekly_max}."
            )

    hard_weekly_limits = Constraint.objects.filter(
        enabled=True, is_hard=True, constraint_type="FACULTY_MAX_WEEKLY_LOAD"
    )
    for c in hard_weekly_limits:
        limit = int(c.value.strip())
        if c.target_type == "FACULTY" and c.faculty_id in faculty_hours:
            hrs = faculty_hours[c.faculty_id]
            if hrs > limit:
                errors.append(
                    f"Faculty {c.faculty} has {hrs} hours but the limit is {limit}."
                )
        elif c.target_type == "GLOBAL":
            for fid, hrs in faculty_hours.items():
                if hrs > limit:
                    errors.append(
                        f"Faculty {faculty_objs[fid]} has {hrs} hours but the global limit is {limit}."
                    )

    # 5. Check FixedActivities validity
    section_id_set = {s.id for s in sections}
    for fa in FixedActivity.objects.select_related("allocation", "day", "period", "room"):
        if fa.allocation.section_id in section_id_set:
            if not fa.day.is_working:
                errors.append(f"Fixed activity {fa} is placed on non-working day {fa.day.name}.")
            if fa.period.is_break:
                errors.append(f"Fixed activity {fa} is placed during break {fa.period.label}.")
            if fa.day_id in allowed_nums_by_day and fa.period.period_number not in allowed_nums_by_day[fa.day_id]:
                errors.append(
                    f"Fixed activity {fa} is placed on {fa.day.name} period {fa.period.period_number}, "
                    f"which is outside the configured working periods for that day."
                )

    # Deduplicate while preserving order
    seen = set()
    unique_errors = []
    for err in errors:
        if err not in seen:
            seen.add(err)
            unique_errors.append(err)
    return unique_errors


def generate_timetable(timetable_id: int) -> None:
    """Solve the timetable for the given Timetable ID and persist TimetableEntry rows."""
    timetable = Timetable.objects.get(id=timetable_id)
    timetable.generation_status = "RUNNING"
    timetable.generation_message = "Running pre-checks..."
    timetable.save(update_fields=["generation_status", "generation_message", "updated_at"])

    sections = list(timetable.sections.select_related("semester").all())
    precheck_errors = run_prechecks(sections)
    if precheck_errors:
        timetable.generation_status = "FAILED"
        timetable.generation_message = "Pre-check failed:\n- " + "\n- ".join(precheck_errors)
        timetable.save(update_fields=["generation_status", "generation_message", "updated_at"])
        return

    working_days = list(WorkingDay.objects.filter(is_working=True).order_by("day_order"))
    all_periods = list(Period.objects.order_by("period_number"))
    teaching_periods = [p for p in all_periods if not p.is_break]
    teaching_p_indices = [idx for idx, p in enumerate(all_periods) if not p.is_break]
    p_id_to_idx = {p.id: idx for idx, p in enumerate(all_periods)}
    d_id_to_idx = {d.id: idx for idx, d in enumerate(working_days)}

    rooms = list(Room.objects.all())
    units = build_session_units(sections)
    enabled_constraints = list(Constraint.objects.filter(enabled=True).select_related("faculty", "section", "course", "allocation", "room"))

    model = cp_model.CpModel()
    objective_terms = []

    # Eligible rooms & start periods per unit
    unit_rooms: Dict[int, List[Room]] = {}
    unit_starts: Dict[int, List[int]] = {}
    x: Dict[Tuple[int, int, int, int], cp_model.IntVar] = {}

    for u_idx, unit in enumerate(units):
        matching_rooms = _get_matching_rooms(unit, rooms)
        unit_rooms[u_idx] = matching_rooms

        starts = []
        for idx in range(len(all_periods) - unit.duration + 1):
            block = all_periods[idx : idx + unit.duration]
            if all(not p.is_break for p in block):
                starts.append(idx)
        unit_starts[u_idx] = starts

        for d_idx in range(len(working_days)):
            for p_idx in starts:
                for r in matching_rooms:
                    x[(u_idx, d_idx, p_idx, r.id)] = model.NewBoolVar(f"x_{u_idx}_{d_idx}_{p_idx}_{r.id}")

        # Exact weekly hours: each session unit must be scheduled exactly once
        model.Add(
            sum(
                x[(u_idx, d_idx, p_idx, r.id)]
                for d_idx in range(len(working_days))
                for p_idx in starts
                for r in matching_rooms
            )
            == 1
        )

    # Helper occupancy variables: occ[(u_idx, d_idx, p_idx)]
    occ: Dict[Tuple[int, int, int], cp_model.IntVar] = {}
    room_occ: Dict[Tuple[int, int, int, int], cp_model.IntVar] = {}

    for u_idx, unit in enumerate(units):
        for d_idx in range(len(working_days)):
            for p_idx in teaching_p_indices:
                covering_starts = [
                    s for s in unit_starts[u_idx] if s <= p_idx < s + unit.duration
                ]
                if covering_starts:
                    o_var = model.NewBoolVar(f"occ_{u_idx}_{d_idx}_{p_idx}")
                    model.Add(
                        o_var
                        == sum(
                            x[(u_idx, d_idx, s, r.id)]
                            for s in covering_starts
                            for r in unit_rooms[u_idx]
                        )
                    )
                    occ[(u_idx, d_idx, p_idx)] = o_var

                    for r in unit_rooms[u_idx]:
                        ro_var = model.NewBoolVar(f"rocc_{u_idx}_{d_idx}_{p_idx}_{r.id}")
                        model.Add(ro_var == sum(x[(u_idx, d_idx, s, r.id)] for s in covering_starts))
                        room_occ[(u_idx, d_idx, p_idx, r.id)] = ro_var

    # 1. Faculty clashes
    units_by_faculty: Dict[int, List[int]] = defaultdict(list)
    for u_idx, unit in enumerate(units):
        units_by_faculty[unit.faculty_id].append(u_idx)

    for fid, u_indices in units_by_faculty.items():
        faculty = units[u_indices[0]].allocations[0].faculty
        weekly_max = faculty.weekly_max_hours
        if weekly_max is None:
            raise ValueError(f"Faculty {faculty} has no configured weekly maximum.")
        total_weekly = sum(
            occ[(u_idx, d_idx, p_idx)]
            for u_idx in u_indices
            for d_idx in range(len(working_days))
            for p_idx in teaching_p_indices
            if (u_idx, d_idx, p_idx) in occ
        )
        model.Add(total_weekly <= weekly_max)

    for fid, u_indices in units_by_faculty.items():
        for d_idx in range(len(working_days)):
            for p_idx in teaching_p_indices:
                vars_here = [occ[(u, d_idx, p_idx)] for u in u_indices if (u, d_idx, p_idx) in occ]
                if len(vars_here) > 1:
                    model.Add(sum(vars_here) <= 1)

    # 2. Room clashes
    for r in rooms:
        for d_idx in range(len(working_days)):
            for p_idx in teaching_p_indices:
                vars_here = [
                    room_occ[(u_idx, d_idx, p_idx, r.id)]
                    for u_idx in range(len(units))
                    if (u_idx, d_idx, p_idx, r.id) in room_occ
                ]
                if len(vars_here) > 1:
                    model.Add(sum(vars_here) <= 1)

    # 3. Section, Batch, and Elective Group clashes
    section_busy: Dict[Tuple[int, int, int], cp_model.IntVar] = {}
    for sec in sections:
        sec_units = [u_idx for u_idx, u in enumerate(units) if sec.id in u.section_ids]
        whole_regular = [u for u in sec_units if units[u].batch_id is None and not units[u].elective_group]
        elec_by_group_course: Dict[str, Dict[int, List[int]]] = defaultdict(lambda: defaultdict(list))
        batch_units: Dict[int, List[int]] = defaultdict(list)

        for u in sec_units:
            if units[u].batch_id is None and units[u].elective_group:
                elec_by_group_course[units[u].elective_group][units[u].course.id].append(u)
            elif units[u].batch_id is not None:
                batch_units[units[u].batch_id].append(u)

        for d_idx in range(len(working_days)):
            for p_idx in teaching_p_indices:
                whole_terms = [occ[(u, d_idx, p_idx)] for u in whole_regular if (u, d_idx, p_idx) in occ]

                for eg, course_map in elec_by_group_course.items():
                    eg_var = model.NewBoolVar(f"eg_{sec.id}_{eg}_{d_idx}_{p_idx}")
                    for cid, c_units in course_map.items():
                        c_vars = [occ[(u, d_idx, p_idx)] for u in c_units if (u, d_idx, p_idx) in occ]
                        model.Add(sum(c_vars) == eg_var)
                    whole_terms.append(eg_var)

                whole_occ = model.NewBoolVar(f"whole_{sec.id}_{d_idx}_{p_idx}")
                model.Add(whole_occ == sum(whole_terms))

                batch_occs = []
                for bid, b_units in batch_units.items():
                    b_occ = model.NewBoolVar(f"batch_{sec.id}_{bid}_{d_idx}_{p_idx}")
                    b_vars = [occ[(u, d_idx, p_idx)] for u in b_units if (u, d_idx, p_idx) in occ]
                    model.Add(b_occ == sum(b_vars))
                    # No batch lab while its whole section has theory/regular/elective
                    model.Add(whole_occ + b_occ <= 1)
                    batch_occs.append(b_occ)

                sec_b = model.NewBoolVar(f"secbusy_{sec.id}_{d_idx}_{p_idx}")
                if batch_occs:
                    model.AddMaxEquality(sec_b, [whole_occ] + batch_occs)
                else:
                    model.Add(sec_b == whole_occ)
                section_busy[(sec.id, d_idx, p_idx)] = sec_b

    # 4. Unavailability table (always enforced as hard)
    for unavail in Unavailability.objects.select_related("day", "period"):
        if unavail.day_id not in d_id_to_idx or unavail.period_id not in p_id_to_idx:
            continue
        d_idx = d_id_to_idx[unavail.day_id]
        p_idx = p_id_to_idx[unavail.period_id]
        if unavail.target_type == "FACULTY" and unavail.faculty_id in units_by_faculty:
            for u in units_by_faculty[unavail.faculty_id]:
                if (u, d_idx, p_idx) in occ:
                    model.Add(occ[(u, d_idx, p_idx)] == 0)
        elif unavail.target_type == "ROOM" and unavail.room_id:
            for u in range(len(units)):
                if (u, d_idx, p_idx, unavail.room_id) in room_occ:
                    model.Add(room_occ[(u, d_idx, p_idx, unavail.room_id)] == 0)
        elif unavail.target_type == "SECTION" and (unavail.section_id, d_idx, p_idx) in section_busy:
            model.Add(section_busy[(unavail.section_id, d_idx, p_idx)] == 0)

    # 4b. Day-specific working periods (half-day support from WorkingDay.working_periods)
    for d_idx, day in enumerate(working_days):
        allowed_nums = day.get_allowed_period_numbers(teaching_periods)
        for p_idx in teaching_p_indices:
            if all_periods[p_idx].period_number not in allowed_nums:
                for u_idx in range(len(units)):
                    if (u_idx, d_idx, p_idx) in occ:
                        model.Add(occ[(u_idx, d_idx, p_idx)] == 0)

    # 5. FixedActivity table (always enforced as hard)
    used_fixed_units = set()
    for fa in FixedActivity.objects.select_related("allocation", "day", "period", "room"):
        if fa.day_id not in d_id_to_idx or fa.period_id not in p_id_to_idx:
            continue
        d_idx = d_id_to_idx[fa.day_id]
        p_idx = p_id_to_idx[fa.period_id]
        matching_u = [
            u_idx
            for u_idx, u in enumerate(units)
            if u_idx not in used_fixed_units and any(a.id == fa.allocation_id for a in u.allocations)
        ]
        if matching_u:
            u_idx = matching_u[0]
            used_fixed_units.add(u_idx)
            if fa.room_id and (u_idx, d_idx, p_idx, fa.room_id) in x:
                model.Add(x[(u_idx, d_idx, p_idx, fa.room_id)] == 1)
            elif (u_idx, d_idx, p_idx) in occ:
                model.Add(occ[(u_idx, d_idx, p_idx)] == 1)

    # 6. User-Defined Constraints from Database
    def _apply_limit_constraint(total_expr, limit: int, is_hard: bool, weight: int, tag: str):
        if is_hard:
            model.Add(total_expr <= limit)
        else:
            excess = model.NewIntVar(0, 100, f"excess_{tag}")
            model.Add(excess >= total_expr - limit)
            objective_terms.append(weight * excess)

    for c in enabled_constraints:
        ctype = c.constraint_type

        if ctype == "FACULTY_MAX_WEEKLY_LOAD":
            limit = int(c.value.strip())
            target_fids = [c.faculty_id] if c.target_type == "FACULTY" and c.faculty_id else list(units_by_faculty.keys())
            for fid in target_fids:
                if fid not in units_by_faculty:
                    continue
                total = sum(
                    occ[(u, d_idx, p_idx)]
                    for u in units_by_faculty[fid]
                    for d_idx in range(len(working_days))
                    for p_idx in teaching_p_indices
                    if (u, d_idx, p_idx) in occ
                )
                _apply_limit_constraint(total, limit, c.is_hard, c.weight, f"fwl_{c.id}_{fid}")

        elif ctype == "FACULTY_MAX_DAILY_LOAD":
            limit = int(c.value.strip())
            target_fids = [c.faculty_id] if c.target_type == "FACULTY" and c.faculty_id else list(units_by_faculty.keys())
            for fid in target_fids:
                if fid not in units_by_faculty:
                    continue
                for d_idx in range(len(working_days)):
                    daily = sum(
                        occ[(u, d_idx, p_idx)]
                        for u in units_by_faculty[fid]
                        for p_idx in teaching_p_indices
                        if (u, d_idx, p_idx) in occ
                    )
                    _apply_limit_constraint(daily, limit, c.is_hard, c.weight, f"fdl_{c.id}_{fid}_{d_idx}")

        elif ctype == "FACULTY_MAX_CONSECUTIVE":
            limit = int(c.value.strip())
            target_fids = [c.faculty_id] if c.target_type == "FACULTY" and c.faculty_id else list(units_by_faculty.keys())
            window = limit + 1
            if len(teaching_p_indices) >= window:
                for fid in target_fids:
                    if fid not in units_by_faculty:
                        continue
                    for d_idx in range(len(working_days)):
                        for w_start in range(len(teaching_p_indices) - window + 1):
                            w_indices = teaching_p_indices[w_start : w_start + window]
                            w_sum = sum(
                                occ[(u, d_idx, p_idx)]
                                for u in units_by_faculty[fid]
                                for p_idx in w_indices
                                if (u, d_idx, p_idx) in occ
                            )
                            _apply_limit_constraint(w_sum, limit, c.is_hard, c.weight, f"fcon_{c.id}_{fid}_{d_idx}_{w_start}")

        elif ctype == "SECTION_MAX_CONSECUTIVE":
            limit = int(c.value.strip())
            target_secs = [c.section] if c.target_type == "SECTION" and c.section else sections
            window = limit + 1
            if len(teaching_p_indices) >= window:
                for sec in target_secs:
                    for d_idx in range(len(working_days)):
                        for w_start in range(len(teaching_p_indices) - window + 1):
                            w_indices = teaching_p_indices[w_start : w_start + window]
                            w_sum = sum(section_busy[(sec.id, d_idx, p_idx)] for p_idx in w_indices)
                            _apply_limit_constraint(w_sum, limit, c.is_hard, c.weight, f"scon_{c.id}_{sec.id}_{d_idx}_{w_start}")

        elif ctype == "COURSE_MAX_PER_DAY":
            limit = int(c.value.strip())
            for sec in sections:
                sec_units_by_course: Dict[int, List[int]] = defaultdict(list)
                for u_idx, u in enumerate(units):
                    if sec.id in u.section_ids:
                        if c.target_type == "COURSE" and c.course_id and u.course.id != c.course_id:
                            continue
                        sec_units_by_course[u.course.id].append(u_idx)
                for cid, u_indices in sec_units_by_course.items():
                    for d_idx in range(len(working_days)):
                        starts_today = sum(
                            x[(u, d_idx, s, r.id)]
                            for u in u_indices
                            for s in unit_starts[u]
                            for r in unit_rooms[u]
                        )
                        _apply_limit_constraint(starts_today, limit, c.is_hard, c.weight, f"cmpd_{c.id}_{sec.id}_{cid}_{d_idx}")

        elif ctype in ("COURSE_PREFERRED_PERIODS", "FACULTY_PREFERRED"):
            pref_nums = _parse_preferred_periods(c.value, teaching_periods)
            if not pref_nums:
                continue
            for u_idx, u in enumerate(units):
                if ctype == "COURSE_PREFERRED_PERIODS":
                    if c.target_type == "COURSE" and c.course_id and u.course.id != c.course_id:
                        continue
                else:
                    if c.target_type == "FACULTY" and c.faculty_id and u.faculty_id != c.faculty_id:
                        continue
                for d_idx in range(len(working_days)):
                    for p_idx in teaching_p_indices:
                        if all_periods[p_idx].period_number not in pref_nums and (u_idx, d_idx, p_idx) in occ:
                            if c.is_hard:
                                model.Add(occ[(u_idx, d_idx, p_idx)] == 0)
                            else:
                                objective_terms.append(c.weight * occ[(u_idx, d_idx, p_idx)])

        elif ctype == "MINIMISE_SECTION_GAPS":
            target_secs = [c.section] if c.target_type == "SECTION" and c.section else sections
            gap_vars = []
            for sec in target_secs:
                for d_idx in range(len(working_days)):
                    n_p = len(teaching_p_indices)
                    for i in range(1, n_p - 1):
                        p_idx = teaching_p_indices[i]
                        has_before = model.NewBoolVar(f"hb_{c.id}_{sec.id}_{d_idx}_{i}")
                        has_after = model.NewBoolVar(f"ha_{c.id}_{sec.id}_{d_idx}_{i}")
                        model.AddMaxEquality(
                            has_before,
                            [section_busy[(sec.id, d_idx, teaching_p_indices[j])] for j in range(0, i)],
                        )
                        model.AddMaxEquality(
                            has_after,
                            [section_busy[(sec.id, d_idx, teaching_p_indices[j])] for j in range(i + 1, n_p)],
                        )
                        is_gap = model.NewBoolVar(f"gap_{c.id}_{sec.id}_{d_idx}_{i}")
                        model.Add(is_gap >= has_before + has_after - section_busy[(sec.id, d_idx, p_idx)] - 1)
                        gap_vars.append(is_gap)
            if gap_vars:
                if c.is_hard:
                    limit = int(c.value.strip()) if c.value and c.value.strip().isdigit() else 0
                    model.Add(sum(gap_vars) <= limit)
                else:
                    objective_terms.append(c.weight * sum(gap_vars))

        elif ctype == "SPREAD_COURSES":
            for sec in sections:
                sec_units_by_course: Dict[int, List[int]] = defaultdict(list)
                for u_idx, u in enumerate(units):
                    if sec.id in u.section_ids:
                        if c.target_type == "COURSE" and c.course_id and u.course.id != c.course_id:
                            continue
                        sec_units_by_course[u.course.id].append(u_idx)
                for cid, u_indices in sec_units_by_course.items():
                    for d_idx in range(len(working_days)):
                        starts_today = sum(
                            x[(u, d_idx, s, r.id)]
                            for u in u_indices
                            for s in unit_starts[u]
                            for r in unit_rooms[u]
                        )
                        _apply_limit_constraint(starts_today, 1, c.is_hard, c.weight, f"spr_{c.id}_{sec.id}_{cid}_{d_idx}")

        elif ctype == "BALANCE_DAILY_LOAD":
            target_secs = [c.section] if c.target_type == "SECTION" and c.section else sections
            for sec in target_secs:
                daily_loads = []
                for d_idx in range(len(working_days)):
                    dl = model.NewIntVar(0, len(teaching_p_indices), f"sdl_{c.id}_{sec.id}_{d_idx}")
                    model.Add(dl == sum(section_busy[(sec.id, d_idx, p_idx)] for p_idx in teaching_p_indices))
                    daily_loads.append(dl)
                if len(daily_loads) > 1:
                    max_d = model.NewIntVar(0, len(teaching_p_indices), f"smax_{c.id}_{sec.id}")
                    min_d = model.NewIntVar(0, len(teaching_p_indices), f"smin_{c.id}_{sec.id}")
                    model.AddMaxEquality(max_d, daily_loads)
                    model.AddMinEquality(min_d, daily_loads)
                    diff = model.NewIntVar(0, len(teaching_p_indices), f"sdiff_{c.id}_{sec.id}")
                    model.Add(diff == max_d - min_d)
                    if c.is_hard:
                        limit = int(c.value.strip()) if c.value and c.value.strip().isdigit() else 2
                        model.Add(diff <= limit)
                    else:
                        objective_terms.append(c.weight * diff)

        elif ctype == "MINIMISE_ROOM_CHANGES":
            target_secs = [c.section] if c.target_type == "SECTION" and c.section else sections
            for sec in target_secs:
                sec_units = [u_idx for u_idx, u in enumerate(units) if sec.id in u.section_ids and u.session_type != "LAB"]
                for d_idx in range(len(working_days)):
                    rooms_used_today = []
                    for r in rooms:
                        r_vars = [
                            room_occ[(u, d_idx, p_idx, r.id)]
                            for u in sec_units
                            for p_idx in teaching_p_indices
                            if (u, d_idx, p_idx, r.id) in room_occ
                        ]
                        if r_vars:
                            ru = model.NewBoolVar(f"ru_{c.id}_{sec.id}_{d_idx}_{r.id}")
                            model.AddMaxEquality(ru, r_vars)
                            rooms_used_today.append(ru)
                    if len(rooms_used_today) > 1:
                        extra = model.NewIntVar(0, len(rooms_used_today), f"rextra_{c.id}_{sec.id}_{d_idx}")
                        model.Add(extra >= sum(rooms_used_today) - 1)
                        objective_terms.append(c.weight * extra)

        elif ctype == "AVOID_REPEATED_LAST_PERIOD":
            last_p_idx = teaching_p_indices[-1]
            limit = int(c.value.strip()) if c.value and c.value.strip().isdigit() else 1
            for sec in sections:
                sec_units_by_course: Dict[int, List[int]] = defaultdict(list)
                for u_idx, u in enumerate(units):
                    if sec.id in u.section_ids:
                        if c.target_type == "COURSE" and c.course_id and u.course.id != c.course_id:
                            continue
                        sec_units_by_course[u.course.id].append(u_idx)
                for cid, u_indices in sec_units_by_course.items():
                    last_count = sum(
                        occ[(u, d_idx, last_p_idx)]
                        for u in u_indices
                        for d_idx in range(len(working_days))
                        if (u, d_idx, last_p_idx) in occ
                    )
                    _apply_limit_constraint(last_count, limit, c.is_hard, c.weight, f"lastp_{c.id}_{sec.id}_{cid}")

    if objective_terms:
        model.Minimize(sum(objective_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(timetable.time_limit_seconds)
    solver.parameters.num_search_workers = 4

    status = solver.Solve(model)

    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        TimetableEntry.objects.filter(timetable=timetable).delete()
        entries_to_create = []
        for u_idx, unit in enumerate(units):
            for d_idx, day in enumerate(working_days):
                for s_idx in unit_starts[u_idx]:
                    for r in unit_rooms[u_idx]:
                        if solver.Value(x[(u_idx, d_idx, s_idx, r.id)]) == 1:
                            for offset in range(unit.duration):
                                period = all_periods[s_idx + offset]
                                for alloc in unit.allocations:
                                    entries_to_create.append(
                                        TimetableEntry(
                                            timetable=timetable,
                                            allocation=alloc,
                                            session_type=unit.session_type,
                                            day=day,
                                            period=period,
                                            room=r,
                                        )
                                    )
        TimetableEntry.objects.bulk_create(entries_to_create)
        timetable.generation_status = "COMPLETED"
        timetable.generation_message = (
            f"Solved ({solver.StatusName(status)}) in {solver.WallTime():.2f}s. "
            f"Created {len(entries_to_create)} timetable entries."
        )
        timetable.solver_stats = {
            "status": solver.StatusName(status),
            "wall_time": round(solver.WallTime(), 2),
            "objective_value": solver.ObjectiveValue() if objective_terms else 0,
            "entries_count": len(entries_to_create),
        }
        timetable.save(update_fields=["generation_status", "generation_message", "solver_stats", "updated_at"])
    elif status == cp_model.INFEASIBLE:
        hard_list = [f"{c.name} ({c.get_constraint_type_display()}: {c.value or 'enforced'})" for c in enabled_constraints if c.is_hard]
        timetable.generation_status = "INFEASIBLE"
        timetable.generation_message = (
            "No feasible timetable exists with the current hard constraints. "
            "Likely conflicting constraints or tight resources:\n- "
            + ("\n- ".join(hard_list) if hard_list else "Built-in clash/room/slot rules are over-constrained.")
        )
        timetable.save(update_fields=["generation_status", "generation_message", "updated_at"])
    else:
        timetable.generation_status = "FAILED"
        timetable.generation_message = f"Solver stopped with status: {solver.StatusName(status)}."
        timetable.save(update_fields=["generation_status", "generation_message", "updated_at"])
