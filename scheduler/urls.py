from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("login/", auth_views.LoginView.as_view(template_name="scheduler/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", views.dashboard, name="dashboard"),

    # Setup Data CRUD
    path("data/<str:entity>/", views.crud_list, name="crud_list"),
    path("data/<str:entity>/add/", views.crud_create, name="crud_create"),
    path("data/<str:entity>/<int:pk>/edit/", views.crud_edit, name="crud_edit"),
    path("data/<str:entity>/<int:pk>/delete/", views.crud_delete, name="crud_delete"),

    # Constraints
    path("constraints/", views.constraint_list, name="constraint_list"),
    path("constraints/add/", views.constraint_create, name="constraint_create"),
    path("constraints/<int:pk>/edit/", views.constraint_edit, name="constraint_edit"),
    path("constraints/<int:pk>/toggle/", views.constraint_toggle, name="constraint_toggle"),
    path("constraints/<int:pk>/delete/", views.constraint_delete, name="constraint_delete"),

    # CSV Import
    path("import/", views.csv_import_view, name="csv_import"),
    path("import/sample/<str:entity_type>/", views.csv_sample_download, name="csv_sample_download"),

    # Generation & Timetables
    path("generate/", views.generate_timetable_view, name="generate_timetable"),
    path("timetables/", views.timetable_list, name="timetable_list"),
    path("timetables/<int:pk>/", views.timetable_detail, name="timetable_detail"),
    path("timetables/<int:pk>/status-api/", views.timetable_status_api, name="timetable_status_api"),
    path("timetables/<int:pk>/set-status/", views.timetable_set_status, name="timetable_set_status"),
    path("timetables/<int:pk>/delete/", views.timetable_delete, name="timetable_delete"),
    path("timetables/<int:pk>/export/excel/", views.export_excel_view, name="export_excel"),
    path("timetables/<int:pk>/export/pdf/", views.export_pdf_view, name="export_pdf"),
    path("entries/<int:entry_id>/edit/", views.timetable_entry_edit, name="timetable_entry_edit"),
]
