from django.contrib import admin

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


@admin.register(Semester)
class SemesterAdmin(admin.ModelAdmin):
    list_display = ("name", "number", "academic_year", "is_active")
    list_filter = ("is_active", "academic_year")


@admin.register(Section)
class SectionAdmin(admin.ModelAdmin):
    list_display = ("name", "semester", "strength")
    list_filter = ("semester",)
    search_fields = ("name",)


@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ("name", "section", "strength")
    list_filter = ("section__semester",)
    search_fields = ("name", "section__name")


@admin.register(Faculty)
class FacultyAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "name",
        "email",
        "designation",
        "special_designation_name",
        "weekly_max_hours",
    )
    search_fields = ("code", "name", "email")


@admin.register(Designation)
class DesignationAdmin(admin.ModelAdmin):
    list_display = ("name", "max_weekly_hours")
    search_fields = ("name",)


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "name",
        "semester",
        "theory_hours",
        "tutorial_hours",
        "lab_hours",
        "lab_block_length",
        "elective_group",
        "required_room_type",
    )
    list_filter = ("semester", "required_room_type")
    search_fields = ("code", "name", "elective_group")


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "room_type", "capacity", "equipment", "building")
    list_filter = ("room_type", "building")
    search_fields = ("code", "name", "equipment")


@admin.register(WorkingDay)
class WorkingDayAdmin(admin.ModelAdmin):
    list_display = ("day_order", "name", "is_working")
    list_filter = ("is_working",)


@admin.register(Period)
class PeriodAdmin(admin.ModelAdmin):
    list_display = ("period_number", "label", "start_time", "end_time", "is_break")
    list_filter = ("is_break",)


@admin.register(Allocation)
class AllocationAdmin(admin.ModelAdmin):
    list_display = ("course", "section", "batch", "faculty", "combined_group")
    list_filter = ("section__semester", "faculty")
    search_fields = ("course__code", "faculty__name", "section__name", "combined_group")


@admin.register(Unavailability)
class UnavailabilityAdmin(admin.ModelAdmin):
    list_display = ("target_type", "target_display", "day", "period", "reason")
    list_filter = ("target_type", "day")


@admin.register(FixedActivity)
class FixedActivityAdmin(admin.ModelAdmin):
    list_display = ("allocation", "day", "period", "room", "notes")
    list_filter = ("day",)


@admin.register(Constraint)
class ConstraintAdmin(admin.ModelAdmin):
    list_display = ("name", "constraint_type", "target_type", "value", "is_hard", "weight", "enabled")
    list_filter = ("constraint_type", "is_hard", "enabled")
    search_fields = ("name", "value")


@admin.register(Timetable)
class TimetableAdmin(admin.ModelAdmin):
    list_display = ("name", "semester", "version_number", "status", "generation_status", "created_at")
    list_filter = ("status", "generation_status", "semester")


@admin.register(TimetableEntry)
class TimetableEntryAdmin(admin.ModelAdmin):
    list_display = ("timetable", "allocation", "session_type", "day", "period", "room", "is_locked")
    list_filter = ("timetable", "session_type", "day", "is_locked")
