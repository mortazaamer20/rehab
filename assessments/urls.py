from django.urls import path
from . import views

app_name = "assessments"

urlpatterns = [
    path("", views.assessment_list, name="list"),
    path("create/", views.assessment_create, name="create"),
    path("<int:pk>/", views.assessment_detail, name="detail"),
    path("<int:pk>/edit/", views.assessment_edit, name="edit"),
    path("<int:pk>/delete/", views.assessment_delete, name="delete"),
    path("audit-log/", views.audit_log, name="audit_log"),
    path("check-existing/", views.check_existing_assessment, name="check_existing"),
    path("beneficiary-enrolled/<int:pk>/", views.beneficiary_enrolled, name="beneficiary_enrolled"),
]
