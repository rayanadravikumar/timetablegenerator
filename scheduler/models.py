from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


class Semester(models.Model):
    """Academic semester or term."""

    name = models.CharField(max_length=80)
    number = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    academic_year = models.CharField(max_length=20, default="2026-27")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["number", "academic_year"]
        unique_together = ("number", "academic_year")

    def __str__(self):
        return f"{self.name} ({self.academic_year})"


class Section(models.Model):
    """Student section/class within a semester."""

    semester = models.ForeignKey(Semester, on_delete=models.CASCADE, related_name="sections")
    name = models.CharField(max_length=30)
    strength = models.PositiveIntegerField(default=60, validators=[MinValueValidator(1)])
    theory_room = models.ForeignKey(
        "Room",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_sections",
        help_text="Optional dedicated theory classroom for this section (e.g., CL01 for CSE A).",
    )

    class Meta:
        ordering = ["semester__number", "name"]
        unique_together = ("semester", "name")

    def clean(self):
        if self.theory_room_id and self.theory_room.room_type != "THEORY":
            raise ValidationError(
                {"theory_room": f"Room {self.theory_room.code} is not a Theory Classroom."}
            )

    def __str__(self):
        return f"Sem-{self.semester.number} {self.name}"


class Batch(models.Model):
    """Sub-group of a section for lab/tutorial sessions."""

    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="batches")
    name = models.CharField(max_length=30)
    strength = models.PositiveIntegerField(default=30, validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["section", "name"]
        unique_together = ("section", "name")
        verbose_name_plural = "Batches"

    def clean(self):
        if self.section_id and self.strength > self.section.strength:
            raise ValidationError(
                {"strength": f"Batch strength ({self.strength}) cannot exceed section strength ({self.section.strength})."}
            )

    def __str__(self):
        return f"{self.section} ({self.name})"


class Designation(models.Model):
    """Faculty designation with its strict weekly teaching-hour maximum."""

    name = models.CharField(max_length=100, unique=True)
    max_weekly_hours = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "Designations"

    def __str__(self):
        return f"{self.name} (max {self.max_weekly_hours} hrs/week)"


class Faculty(models.Model):
    """Teaching staff member."""

    name = models.CharField(max_length=120)
    code = models.CharField(max_length=20, unique=True)
    email = models.EmailField(blank=True)
    designation = models.ForeignKey(
        Designation,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="faculty",
    )
    has_special_designation = models.BooleanField(
        default=False,
        help_text="Enable for roles such as HOD, Coordinator, or Dean.",
    )
    special_designation_name = models.CharField(
        max_length=100,
        blank=True,
        help_text="Enter the special role title when special designation is enabled.",
    )
    special_designation_max_weekly_hours = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="Required when special designation is enabled; overrides the designation maximum.",
    )
    courses = models.ManyToManyField(
        "Course",
        blank=True,
        related_name="qualified_faculty",
        help_text="Courses this faculty member can teach.",
    )

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "Faculty"

    def clean(self):
        if self.has_special_designation:
            errors = {}
            if not self.special_designation_name.strip():
                errors["special_designation_name"] = "Enter the special designation title."
            if not self.special_designation_max_weekly_hours:
                errors["special_designation_max_weekly_hours"] = (
                    "Enter a weekly maximum for the special designation."
                )
            if errors:
                raise ValidationError(errors)

    @property
    def weekly_max_hours(self):
        if self.has_special_designation:
            return self.special_designation_max_weekly_hours
        if self.designation_id:
            return self.designation.max_weekly_hours
        return None

    def __str__(self):
        return f"{self.name} ({self.code})"


class Room(models.Model):
    """Classroom, laboratory, or seminar hall."""

    ROOM_TYPE_CHOICES = [
        ("THEORY", "Theory Classroom"),
        ("LAB", "Laboratory"),
        ("SEMINAR", "Seminar Hall"),
    ]

    name = models.CharField(max_length=80)
    code = models.CharField(max_length=20, unique=True)
    room_type = models.CharField(max_length=15, choices=ROOM_TYPE_CHOICES, default="THEORY")
    capacity = models.PositiveIntegerField(default=60, validators=[MinValueValidator(1)])
    equipment = models.CharField(
        max_length=255,
        blank=True,
        help_text="Comma-separated equipment tags (e.g., projector, computers, oscilloscope)",
    )
    building = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ["room_type", "code"]

    def equipment_set(self):
        """Return normalized set of available equipment tags."""
        return {item.strip().lower() for item in self.equipment.split(",") if item.strip()}

    def __str__(self):
        return f"{self.code} ({self.get_room_type_display()}, cap {self.capacity})"


class Course(models.Model):
    """Course/subject with weekly theory, tutorial, and lab hours."""

    ROOM_TYPE_CHOICES = Room.ROOM_TYPE_CHOICES

    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=150)
    semester = models.ForeignKey(Semester, on_delete=models.CASCADE, related_name="courses")
    theory_hours = models.PositiveIntegerField(default=3)
    tutorial_hours = models.PositiveIntegerField(default=0)
    lab_hours = models.PositiveIntegerField(default=0)
    lab_block_length = models.PositiveIntegerField(
        default=2,
        validators=[MinValueValidator(1)],
        help_text="Number of consecutive periods per lab session",
    )
    elective_group = models.CharField(
        max_length=50,
        blank=True,
        help_text="Courses with the same elective group share a timetable slot",
    )
    required_room_type = models.CharField(max_length=15, choices=ROOM_TYPE_CHOICES, default="THEORY")
    required_equipment = models.CharField(
        max_length=255,
        blank=True,
        help_text="Comma-separated required equipment tags",
    )

    class Meta:
        ordering = ["code"]

    def clean(self):
        if self.theory_hours + self.tutorial_hours + self.lab_hours == 0:
            raise ValidationError("A course must have at least 1 weekly hour (theory, tutorial, or lab).")
        if self.lab_hours > 0 and self.lab_hours % self.lab_block_length != 0:
            raise ValidationError(
                {
                    "lab_block_length": (
                        f"Lab hours ({self.lab_hours}) must be divisible by lab block length ({self.lab_block_length})."
                    )
                }
            )

    @property
    def total_hours(self):
        return self.theory_hours + self.tutorial_hours + self.lab_hours

    def required_equipment_set(self):
        """Return normalized set of required equipment tags."""
        return {item.strip().lower() for item in self.required_equipment.split(",") if item.strip()}

    def __str__(self):
        return f"{self.code} - {self.name}"


class WorkingDay(models.Model):
    """Day of the week configured as working or non-working."""

    DAY_CHOICES = [
        (0, "Monday"),
        (1, "Tuesday"),
        (2, "Wednesday"),
        (3, "Thursday"),
        (4, "Friday"),
        (5, "Saturday"),
        (6, "Sunday"),
    ]

    name = models.CharField(max_length=20)
    day_order = models.PositiveSmallIntegerField(choices=DAY_CHOICES, unique=True)
    is_working = models.BooleanField(default=True)
    working_periods = models.ManyToManyField(
        "Period",
        blank=True,
        limit_choices_to={"is_break": False},
        related_name="working_days",
        help_text="Teaching periods active on this day. Leave all unchecked for a full day (all teaching periods).",
    )

    class Meta:
        ordering = ["day_order"]

    def get_allowed_period_numbers(self, teaching_periods) -> set:
        """Return set of allowed period_numbers for this day (all teaching periods if none explicitly selected)."""
        if not self.is_working:
            return set()
        selected = set(self.working_periods.filter(is_break=False).values_list("period_number", flat=True))
        return selected if selected else {p.period_number for p in teaching_periods}

    def __str__(self):
        status = "Working" if self.is_working else "Off"
        return f"{self.name} ({status})"


class Period(models.Model):
    """Time slot in a day, which may be a teaching period or a break."""

    period_number = models.PositiveIntegerField(unique=True, validators=[MinValueValidator(1)])
    label = models.CharField(max_length=40)
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_break = models.BooleanField(default=False)

    class Meta:
        ordering = ["period_number"]

    def clean(self):
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError({"end_time": "End time must be after start time."})

    def __str__(self):
        kind = "Break" if self.is_break else "Period"
        return f"{self.label} ({self.start_time.strftime('%H:%M')}-{self.end_time.strftime('%H:%M')}) [{kind}]"


class Allocation(models.Model):
    """Assigns a faculty member to teach a course for a section or a specific batch."""

    faculty = models.ForeignKey(Faculty, on_delete=models.CASCADE, related_name="allocations")
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="allocations")
    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="allocations")
    batch = models.ForeignKey(
        Batch,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="allocations",
        help_text=(
            "Batches apply to labs only. Leave blank for whole-section theory/tutorials "
            "or a lab attended by all batches together."
        ),
    )
    combined_group = models.CharField(
        max_length=50,
        blank=True,
        help_text="Allocations with the same combined group code share the same slot and room.",
    )

    class Meta:
        ordering = ["section", "course__code", "batch__name"]
        unique_together = ("faculty", "course", "section", "batch")

    def clean(self):
        if self.batch_id and self.section_id and self.batch.section_id != self.section_id:
            raise ValidationError({"batch": "Selected batch does not belong to the selected section."})
        if self.batch_id and self.course_id and not self.course.lab_hours:
            raise ValidationError({"batch": "Batches can only be selected for courses with lab hours."})

    @property
    def student_strength(self):
        return self.batch.strength if self.batch_id else self.section.strength

    def __str__(self):
        target = f"{self.section} / {self.batch.name}" if self.batch_id else str(self.section)
        return f"{self.course.code} -> {target} ({self.faculty.code})"


class Unavailability(models.Model):
    """Marks a faculty member, room, or section unavailable at a specific day and period."""

    TARGET_CHOICES = [
        ("FACULTY", "Faculty"),
        ("ROOM", "Room"),
        ("SECTION", "Section"),
    ]

    target_type = models.CharField(max_length=15, choices=TARGET_CHOICES, default="FACULTY")
    faculty = models.ForeignKey(Faculty, on_delete=models.CASCADE, null=True, blank=True, related_name="unavailabilities")
    room = models.ForeignKey(Room, on_delete=models.CASCADE, null=True, blank=True, related_name="unavailabilities")
    section = models.ForeignKey(Section, on_delete=models.CASCADE, null=True, blank=True, related_name="unavailabilities")
    day = models.ForeignKey(WorkingDay, on_delete=models.CASCADE, related_name="unavailabilities")
    period = models.ForeignKey(Period, on_delete=models.CASCADE, related_name="unavailabilities")
    reason = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["target_type", "day__day_order", "period__period_number"]
        verbose_name_plural = "Unavailabilities"

    def clean(self):
        if self.target_type == "FACULTY" and not self.faculty_id:
            raise ValidationError({"faculty": "Please select a faculty member."})
        if self.target_type == "ROOM" and not self.room_id:
            raise ValidationError({"room": "Please select a room."})
        if self.target_type == "SECTION" and not self.section_id:
            raise ValidationError({"section": "Please select a section."})

    @property
    def target_display(self):
        if self.target_type == "FACULTY" and self.faculty:
            return str(self.faculty)
        if self.target_type == "ROOM" and self.room:
            return str(self.room)
        if self.target_type == "SECTION" and self.section:
            return str(self.section)
        return self.target_type

    def __str__(self):
        return f"{self.target_display} unavailable on {self.day.name} {self.period.label}"


class FixedActivity(models.Model):
    """Pins an allocation to a specific day and period (and optionally a room)."""

    allocation = models.ForeignKey(Allocation, on_delete=models.CASCADE, related_name="fixed_activities")
    day = models.ForeignKey(WorkingDay, on_delete=models.CASCADE, related_name="fixed_activities")
    period = models.ForeignKey(Period, on_delete=models.CASCADE, related_name="fixed_activities")
    room = models.ForeignKey(Room, on_delete=models.SET_NULL, null=True, blank=True, related_name="fixed_activities")
    notes = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["day__day_order", "period__period_number"]
        verbose_name_plural = "Fixed Activities"

    def clean(self):
        if self.period_id and self.period.is_break:
            raise ValidationError({"period": "Cannot fix an activity during a break period."})
        if self.day_id and not self.day.is_working:
            raise ValidationError({"day": "Cannot fix an activity on a non-working day."})

    def __str__(self):
        return f"Fixed: {self.allocation} @ {self.day.name} {self.period.label}"


class Constraint(models.Model):
    """User-defined scheduling constraint configurable as hard or weighted soft."""

    CONSTRAINT_TYPE_CHOICES = [
        ("FACULTY_UNAVAILABLE", "Faculty Unavailable Slots"),
        ("FACULTY_PREFERRED", "Faculty Preferred Slots"),
        ("FACULTY_MAX_WEEKLY_LOAD", "Maximum Weekly Load per Faculty"),
        ("FACULTY_MAX_DAILY_LOAD", "Maximum Daily Load per Faculty"),
        ("FACULTY_MAX_CONSECUTIVE", "Maximum Consecutive Periods per Faculty"),
        ("SECTION_MAX_CONSECUTIVE", "Maximum Consecutive Periods per Section"),
        ("COURSE_MAX_PER_DAY", "Maximum Times a Course Appears per Day"),
        ("FIXED_ACTIVITY", "Fixed Day and Period for an Activity"),
        ("COURSE_PREFERRED_PERIODS", "Preferred Periods for a Course"),
        ("MINIMISE_SECTION_GAPS", "Minimise Section Gaps"),
        ("SPREAD_COURSES", "Spread Courses Across the Week"),
        ("BALANCE_DAILY_LOAD", "Balance Daily Load (Sections & Faculty)"),
        ("MINIMISE_ROOM_CHANGES", "Minimise Room Changes"),
        ("AVOID_REPEATED_LAST_PERIOD", "Avoid Repeated Last-Period Classes"),
    ]

    TARGET_TYPE_CHOICES = [
        ("GLOBAL", "All / Global"),
        ("FACULTY", "Specific Faculty"),
        ("SECTION", "Specific Section"),
        ("COURSE", "Specific Course"),
        ("ALLOCATION", "Specific Allocation"),
        ("ROOM", "Specific Room"),
    ]

    name = models.CharField(max_length=150)
    constraint_type = models.CharField(max_length=40, choices=CONSTRAINT_TYPE_CHOICES)
    target_type = models.CharField(max_length=20, choices=TARGET_TYPE_CHOICES, default="GLOBAL")
    faculty = models.ForeignKey(Faculty, on_delete=models.CASCADE, null=True, blank=True)
    section = models.ForeignKey(Section, on_delete=models.CASCADE, null=True, blank=True)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, null=True, blank=True)
    allocation = models.ForeignKey(Allocation, on_delete=models.CASCADE, null=True, blank=True)
    room = models.ForeignKey(Room, on_delete=models.CASCADE, null=True, blank=True)
    value = models.CharField(
        max_length=100,
        blank=True,
        help_text="Numeric limit (e.g. 18, 4, 2) or slot preference (e.g. MORNING, AFTERNOON, 1,2,3)",
    )
    is_hard = models.BooleanField(default=True, help_text="Hard constraints must be satisfied; soft constraints are optimised by weight.")
    weight = models.PositiveIntegerField(default=10, validators=[MinValueValidator(1)])
    enabled = models.BooleanField(default=True)

    class Meta:
        ordering = ["-enabled", "-is_hard", "constraint_type", "name"]

    def clean(self):
        if self.target_type == "FACULTY" and not self.faculty_id:
            raise ValidationError({"faculty": "Select a faculty member for this target type."})
        if self.target_type == "SECTION" and not self.section_id:
            raise ValidationError({"section": "Select a section for this target type."})
        if self.target_type == "COURSE" and not self.course_id:
            raise ValidationError({"course": "Select a course for this target type."})
        if self.target_type == "ALLOCATION" and not self.allocation_id:
            raise ValidationError({"allocation": "Select an allocation for this target type."})
        if self.target_type == "ROOM" and not self.room_id:
            raise ValidationError({"room": "Select a room for this target type."})

        numeric_types = {
            "FACULTY_MAX_WEEKLY_LOAD",
            "FACULTY_MAX_DAILY_LOAD",
            "FACULTY_MAX_CONSECUTIVE",
            "SECTION_MAX_CONSECUTIVE",
            "COURSE_MAX_PER_DAY",
        }
        if self.constraint_type in numeric_types:
            if not self.value or not self.value.strip().isdigit() or int(self.value.strip()) < 1:
                raise ValidationError({"value": "Enter a positive integer value for this constraint."})

    @property
    def target_display(self):
        if self.target_type == "FACULTY" and self.faculty:
            return str(self.faculty)
        if self.target_type == "SECTION" and self.section:
            return str(self.section)
        if self.target_type == "COURSE" and self.course:
            return str(self.course)
        if self.target_type == "ALLOCATION" and self.allocation:
            return str(self.allocation)
        if self.target_type == "ROOM" and self.room:
            return str(self.room)
        return "All / Global"

    def __str__(self):
        mode = "Hard" if self.is_hard else f"Soft (w={self.weight})"
        return f"{self.name} [{self.get_constraint_type_display()} - {mode}]"


class Timetable(models.Model):
    """Generated or manually edited timetable version."""

    STATUS_CHOICES = [
        ("DRAFT", "Draft"),
        ("FINAL", "Final"),
    ]
    GENERATION_STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("RUNNING", "Running"),
        ("COMPLETED", "Completed"),
        ("FAILED", "Failed"),
        ("INFEASIBLE", "Infeasible"),
    ]

    name = models.CharField(max_length=120)
    semester = models.ForeignKey(Semester, on_delete=models.CASCADE, related_name="timetables")
    sections = models.ManyToManyField(Section, related_name="timetables", blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="DRAFT")
    generation_status = models.CharField(max_length=15, choices=GENERATION_STATUS_CHOICES, default="PENDING")
    generation_message = models.TextField(blank=True)
    time_limit_seconds = models.PositiveIntegerField(default=30, validators=[MinValueValidator(1)])
    version_number = models.PositiveIntegerField(default=1)
    solver_stats = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} (v{self.version_number} - {self.get_status_display()})"


class TimetableEntry(models.Model):
    """Single scheduled slot in a timetable."""

    SESSION_TYPE_CHOICES = [
        ("THEORY", "Theory"),
        ("TUTORIAL", "Tutorial"),
        ("LAB", "Lab"),
    ]

    timetable = models.ForeignKey(Timetable, on_delete=models.CASCADE, related_name="entries")
    allocation = models.ForeignKey(Allocation, on_delete=models.CASCADE, related_name="timetable_entries")
    session_type = models.CharField(max_length=12, choices=SESSION_TYPE_CHOICES, default="THEORY")
    day = models.ForeignKey(WorkingDay, on_delete=models.CASCADE, related_name="timetable_entries")
    period = models.ForeignKey(Period, on_delete=models.CASCADE, related_name="timetable_entries")
    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name="timetable_entries")
    is_locked = models.BooleanField(default=False)

    class Meta:
        ordering = ["day__day_order", "period__period_number", "allocation__section"]

    def __str__(self):
        return f"{self.allocation} @ {self.day.name} {self.period.label} in {self.room.code}"
