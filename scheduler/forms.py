from django import forms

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
    TimetableEntry,
    Unavailability,
    WorkingDay,
)


class BootstrapFormMixin:
    """Applies Bootstrap 5 classes to form widgets automatically."""

    def _apply_bootstrap(self):
        for field_name, field in self.fields.items():
            widget = field.widget
            if isinstance(widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple)):
                widget.attrs.setdefault("class", "form-check-input")
            elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
                widget.attrs.setdefault("class", "form-select")
            else:
                widget.attrs.setdefault("class", "form-control")


class SemesterForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Semester
        fields = ["name", "number", "academic_year", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class SectionForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Section
        fields = ["semester", "name", "strength", "theory_room"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["theory_room"].queryset = Room.objects.filter(room_type="THEORY")
        self.fields["theory_room"].empty_label = "Any Theory Classroom (Auto)"
        self._apply_bootstrap()


class BatchForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Batch
        fields = ["section", "name", "strength"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class DesignationForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Designation
        fields = ["name", "max_weekly_hours"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["name"].help_text = "Type the designation title, for example Assistant Professor."
        self.fields["max_weekly_hours"].label = "Maximum Weekly Hours"
        self._apply_bootstrap()


class FacultyForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Faculty
        fields = [
            "code",
            "name",
            "email",
            "designation",
            "has_special_designation",
            "special_designation_name",
            "special_designation_max_weekly_hours",
            "courses",
        ]
        widgets = {
            "courses": forms.CheckboxSelectMultiple(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["courses"].queryset = Course.objects.order_by("code")
        self.fields["designation"].queryset = Designation.objects.order_by("name")
        self.fields["designation"].required = True
        self.fields["designation"].empty_label = "Select a designation"
        self.fields["designation"].help_text = "Create designations in Setup Data before assigning them."
        self.fields["has_special_designation"].label = "Has a special designation (HOD, Coordinator, Dean, etc.)"
        self.fields["special_designation_name"].label = "Special Designation"
        self.fields["special_designation_name"].help_text = "Type the role title, for example HOD or Coordinator."
        self.fields["special_designation_max_weekly_hours"].label = "Special Designation Maximum Weekly Hours"
        self.fields["special_designation_max_weekly_hours"].widget.attrs["min"] = 1
        self.fields["special_designation_name"].widget.attrs["maxlength"] = 100
        self._apply_bootstrap()

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data.get("has_special_designation"):
            cleaned_data["special_designation_name"] = ""
            cleaned_data["special_designation_max_weekly_hours"] = None
        return cleaned_data


class CourseForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Course
        fields = [
            "code",
            "name",
            "semester",
            "theory_hours",
            "tutorial_hours",
            "lab_hours",
            "lab_block_length",
            "elective_group",
            "required_room_type",
            "required_equipment",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class RoomForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Room
        fields = ["code", "name", "room_type", "capacity", "equipment", "building"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class WorkingDayForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = WorkingDay
        fields = ["day_order", "name", "is_working", "working_periods"]
        widgets = {
            "working_periods": forms.CheckboxSelectMultiple(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["working_periods"].queryset = Period.objects.filter(is_break=False).order_by("period_number")
        self._apply_bootstrap()


class PeriodForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Period
        fields = ["period_number", "label", "start_time", "end_time", "is_break"]
        widgets = {
            "start_time": forms.TimeInput(attrs={"type": "time"}),
            "end_time": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class AllocationForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Allocation
        fields = ["faculty", "course", "section", "batch", "combined_group"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["batch"].label = "Batch (labs only)"
        self.fields["batch"].empty_label = "Whole section (all batches together)"
        self._apply_bootstrap()


class UnavailabilityForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Unavailability
        fields = ["target_type", "faculty", "room", "section", "day", "period", "reason"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class FixedActivityForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = FixedActivity
        fields = ["allocation", "day", "period", "room", "notes"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class ConstraintForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Constraint
        fields = [
            "name",
            "constraint_type",
            "target_type",
            "faculty",
            "section",
            "course",
            "allocation",
            "room",
            "value",
            "is_hard",
            "weight",
            "enabled",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class TimetableGenerateForm(BootstrapFormMixin, forms.Form):
    name = forms.CharField(max_length=120, initial="Generated Timetable")
    semester = forms.ModelChoiceField(queryset=Semester.objects.all())
    sections = forms.ModelMultipleChoiceField(
        queryset=Section.objects.select_related("semester").all(),
        widget=forms.CheckboxSelectMultiple,
        required=True,
    )
    time_limit_seconds = forms.IntegerField(min_value=5, max_value=300, initial=30)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name, field in self.fields.items():
            if field_name == "sections":
                field.widget.attrs.setdefault("class", "form-check-input")
            elif isinstance(field.widget, forms.Select):
                field.widget.attrs.setdefault("class", "form-select")
            else:
                field.widget.attrs.setdefault("class", "form-control")


class TimetableEntryEditForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = TimetableEntry
        fields = ["day", "period", "room", "is_locked"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["day"].queryset = WorkingDay.objects.filter(is_working=True)
        self.fields["period"].queryset = Period.objects.filter(is_break=False)
        self._apply_bootstrap()


class CSVImportForm(BootstrapFormMixin, forms.Form):
    ENTITY_CHOICES = [
        ("semester", "Semesters"),
        ("section", "Sections"),
        ("batch", "Batches"),
        ("faculty", "Faculty"),
        ("course", "Courses"),
        ("room", "Rooms"),
        ("allocation", "Allocations"),
    ]

    entity_type = forms.ChoiceField(choices=ENTITY_CHOICES)
    csv_file = forms.FileField(help_text="Upload a UTF-8 CSV file matching the sample header format.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()
