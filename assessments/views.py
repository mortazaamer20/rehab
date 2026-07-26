import json
from datetime import date

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.urls import reverse
from django.utils.html import escape

from accounts.views import require_perm
from beneficiaries.models import Beneficiary
from centers.models import Activity, Clinic, GeneralField
from .models import DailyAssessment, ActivityRecord, ClinicRecord, RehabilitationIndex, AssessmentAuditLog
from .forms import DailyAssessmentForm


def _log(assessment, action, user, detail="", before=None, after=None):
    if before is not None or after is not None:
        d = {}
        if detail:
            d["text"] = detail
        if before is not None:
            d["before"] = before
        if after is not None:
            d["after"] = after
        detail = json.dumps(d, ensure_ascii=False)
    AssessmentAuditLog.objects.create(
        assessment=assessment if action != "deleted" else None,
        beneficiary_name=assessment.beneficiary.full_name,
        assessment_date=assessment.date,
        action=action,
        performed_by=user,
        detail=detail,
    )


@require_perm("assessments", "view")
def assessment_list(request):
    qs = DailyAssessment.objects.select_related("beneficiary", "assessed_by", "rehab_index").order_by("-date")
    q = request.GET.get("q", "").strip()
    d = request.GET.get("date", "")
    if q:
        qs = qs.filter(Q(beneficiary__full_name__icontains=q) | Q(beneficiary__ref_number__icontains=q))
    if d:
        qs = qs.filter(date=d)
    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page", 1))
    template = "assessments/assessment_list_partial.html" if request.htmx else "assessments/assessment_list.html"
    return render(request, template, {"assessments": page_obj, "page_obj": page_obj, "q": q, "date_filter": d})


def _scoped_activities(user):
    return user.get_accessible_activities().select_related("center").prefetch_related("fields") \
        .order_by("center__order", "center__name", "order", "name")


def _scoped_clinics(user):
    return user.get_accessible_clinics().select_related("center").prefetch_related("fields") \
        .order_by("center__order", "center__name", "order", "name")


def _general_fields():
    return GeneralField.objects.filter(is_active=True).order_by("order", "name")


@require_perm("assessments", "add")
def assessment_create(request):
    beneficiary_id = request.GET.get("beneficiary")
    initial = {"date": date.today()}
    if beneficiary_id:
        initial["beneficiary"] = beneficiary_id
    form = DailyAssessmentForm(request.POST or None, initial=initial)
    form.fields["beneficiary"].queryset = Beneficiary.objects.filter(status="active")

    activities = _scoped_activities(request.user)
    # #1: Filter to enrolled activities when beneficiary is known
    if beneficiary_id:
        try:
            ben = Beneficiary.objects.get(pk=beneficiary_id)
            enrolled_ids = set(ben.enrolled_activities.values_list("pk", flat=True))
            if enrolled_ids:
                activities = activities.filter(pk__in=enrolled_ids)
        except Beneficiary.DoesNotExist:
            pass

    clinics = _scoped_clinics(request.user)
    general_fields = list(_general_fields())

    if request.method == "POST" and form.is_valid():
        beneficiary = form.cleaned_data["beneficiary"]

        # #10: Block non-admins from adding assessment for discharged/suspended beneficiaries
        if beneficiary.status in ("discharged", "suspended") and not request.user.is_superuser:
            messages.error(request, f"لا يمكن إضافة تقييم لمستفيد في حالة {beneficiary.get_status_display()}.")
            return redirect("beneficiaries:detail", pk=beneficiary.pk)

        assessment, created = DailyAssessment.objects.get_or_create(
            beneficiary=beneficiary,
            date=form.cleaned_data["date"],
            defaults={"assessed_by": request.user, "notes": form.cleaned_data.get("notes", "")},
        )
        if not created and form.cleaned_data.get("notes"):
            assessment.notes = form.cleaned_data["notes"]
            assessment.save()

        _save_activity_records(request, assessment, activities, general_fields, prune=False)
        _save_clinic_records(request, assessment, clinics, prune=False)

        rehab_index, _ = RehabilitationIndex.objects.get_or_create(assessment=assessment)
        rehab_index.calculate()

        _log(assessment, "created" if created else "edited", request.user)
        messages.success(request, f"تم حفظ التقييم - مؤشر التأهيل: {rehab_index.total_score}%")
        return redirect("assessments:detail", pk=assessment.pk)

    # Pass protected_beneficiary flag for warning banner in form
    protected = False
    if beneficiary_id:
        try:
            _b = Beneficiary.objects.get(pk=beneficiary_id)
            protected = _b.status in ("discharged", "suspended")
        except Beneficiary.DoesNotExist:
            pass

    return render(request, "assessments/assessment_form.html", {
        "form": form, "activities": activities, "clinics": clinics,
        "general_fields": general_fields, "title": "تقييم يومي جديد",
        "protected_beneficiary": protected,
    })


@require_perm("assessments", "edit")
def assessment_edit(request, pk):
    assessment = get_object_or_404(DailyAssessment, pk=pk)

    # #10: Block non-admins from editing assessment for discharged/suspended beneficiaries
    if assessment.beneficiary.status in ("discharged", "suspended") and not request.user.is_superuser:
        messages.error(request, "لا يمكن تعديل تقييم لمستفيد خرج أو معلّق. تواصل مع المدير.")
        return redirect("assessments:detail", pk=assessment.pk)

    form = DailyAssessmentForm(request.POST or None, instance=assessment)
    form.fields["beneficiary"].queryset = Beneficiary.objects.filter(
        Q(status="active") | Q(pk=assessment.beneficiary_id)
    )

    activities = _scoped_activities(request.user)
    # #1: Filter to enrolled activities for this beneficiary
    enrolled_ids = set(assessment.beneficiary.enrolled_activities.values_list("pk", flat=True))
    if enrolled_ids:
        activities = activities.filter(pk__in=enrolled_ids)

    clinics = _scoped_clinics(request.user)
    general_fields = list(_general_fields())

    accessible_activity_ids = set(activities.values_list("pk", flat=True))
    accessible_clinic_ids = set(clinics.values_list("pk", flat=True))

    existing_activity_data = {}
    for rec in assessment.activity_records.all():
        if rec.activity_id not in accessible_activity_ids:
            continue
        data = dict(rec.data or {})
        for gk, gv in (rec.general_data or {}).items():
            data["__g_" + gk] = gv
        data["__notes__"] = rec.notes or ""
        existing_activity_data[rec.activity_id] = data

    existing_clinic_data = {}
    for rec in assessment.clinic_records.all():
        if rec.clinic_id not in accessible_clinic_ids:
            continue
        data = dict(rec.data or {})
        data["__notes__"] = rec.notes or ""
        existing_clinic_data[rec.clinic_id] = data

    if request.method == "POST" and form.is_valid():
        # #11: Capture scores before edit
        before_data = None
        try:
            old_idx = assessment.rehab_index
            before_data = {
                "total": round(float(old_idx.total_score), 1),
                "medical": round(float(old_idx.medical_psychological_score), 1),
                "behavioral": round(float(old_idx.behavioral_score), 1),
                "skill": round(float(old_idx.skill_technical_score), 1),
                "social": round(float(old_idx.social_spiritual_score), 1),
            }
        except Exception:
            pass

        form.save()
        _save_activity_records(request, assessment, activities, general_fields)
        _save_clinic_records(request, assessment, clinics)

        rehab_index, _ = RehabilitationIndex.objects.get_or_create(assessment=assessment)
        rehab_index.calculate()

        # #11: Capture scores after edit
        after_data = {
            "total": round(float(rehab_index.total_score), 1),
            "medical": round(float(rehab_index.medical_psychological_score), 1),
            "behavioral": round(float(rehab_index.behavioral_score), 1),
            "skill": round(float(rehab_index.skill_technical_score), 1),
            "social": round(float(rehab_index.social_spiritual_score), 1),
        }
        _log(assessment, "edited", request.user, before=before_data, after=after_data)
        messages.success(request, "تم تحديث التقييم")
        return redirect("assessments:detail", pk=assessment.pk)

    return render(request, "assessments/assessment_form.html", {
        "form": form, "activities": activities, "clinics": clinics,
        "general_fields": general_fields, "title": "تعديل التقييم", "editing": True,
        # Passed as plain dicts (not pre-serialized strings) — the template uses the
        # `json_script` filter, which escapes `</script>` and other HTML-significant
        # characters properly. The old `json.dumps(...)` + `|safe` + hand-built
        # `<script>` tag did not, allowing a `</script>` inside any free-text field
        # value (enterable by any user with assessments add/edit permission) to break
        # out of the tag and inject live markup.
        "existing_activity_data": {str(k): v for k, v in existing_activity_data.items()},
        "existing_clinic_data": {str(k): v for k, v in existing_clinic_data.items()},
        "assessment_pk": assessment.pk,
        "assessment_date": assessment.date.isoformat(),
    })


@require_perm("assessments", "view")
def assessment_detail(request, pk):
    assessment = get_object_or_404(
        DailyAssessment.objects.select_related("beneficiary", "assessed_by", "rehab_index"),
        pk=pk
    )
    activity_records = list(
        assessment.activity_records.select_related("activity__center", "recorded_by").prefetch_related("activity__fields").all()
    )
    clinic_records = list(
        assessment.clinic_records.select_related("clinic__center", "recorded_by").prefetch_related("clinic__fields").all()
    )

    general_labels = {f.field_key: f.name for f in GeneralField.objects.all()}
    general_labels["late_minutes"] = "دقائق التأخير"

    for rec in activity_records:
        labels = {f.field_key: f.name for f in rec.activity.fields.all()}
        rec.detail_items = [
            {"label": labels.get(k, k), "value": v}
            for k, v in (rec.data or {}).items()
        ]
        rec.general_items = [
            {"label": general_labels.get(k, k), "value": v}
            for k, v in (rec.general_data or {}).items()
        ]
    for rec in clinic_records:
        field_map = {f.field_key: f for f in rec.clinic.fields.all()}
        items = []
        for k, v in (rec.data or {}).items():
            f = field_map.get(k)
            label = f.name if f else k
            unit = f.unit if f and f.unit else ""
            items.append({"label": label, "value": v, "unit": unit})
        rec.detail_items = items

    return render(request, "assessments/assessment_detail.html", {
        "assessment": assessment, "activity_records": activity_records, "clinic_records": clinic_records
    })


@require_perm("assessments", "delete")
def assessment_delete(request, pk):
    assessment = get_object_or_404(DailyAssessment, pk=pk)

    # #10: Block non-admins from deleting for discharged/suspended beneficiaries
    if assessment.beneficiary.status in ("discharged", "suspended") and not request.user.is_superuser:
        messages.error(request, "لا يمكن حذف تقييم لمستفيد خرج أو معلّق.")
        return redirect("assessments:detail", pk=assessment.pk)

    if request.method == "POST":
        _log(assessment, "deleted", request.user)
        assessment.delete()
        messages.success(request, "تم حذف التقييم")
        return redirect("assessments:list")
    return render(request, "assessments/assessment_confirm_delete.html", {"assessment": assessment})


def _general_score(request, prefix, general_fields):
    data = {}
    total = 0.0
    total_max = 0.0
    has = False
    for field in general_fields:
        value = request.POST.get(prefix + "__g_" + field.field_key, "").strip()
        if value:
            has = True
            data[field.field_key] = value
            if field.counts_in_score and field.field_type in ("rating", "rating10", "number", "boolean"):
                try:
                    val = float(value)
                    total += val
                    total_max += float(field.max_score) if field.max_score else (
                        10.0 if field.field_type == "rating10" else (1.0 if field.field_type == "boolean" else 5.0)
                    )
                except (ValueError, TypeError):
                    pass
    score = round(min(total / total_max * 100, 100.0), 2) if total_max > 0 else 0.0
    return data, score, has


def _save_activity_records(request, assessment, activities, general_fields, prune=True):
    for activity in activities:
        prefix = f"activity_{activity.pk}_"
        data = {}
        total_score = 0.0
        total_max = 0.0
        has_data = False

        for field in activity.fields.all():
            value = request.POST.get(prefix + field.field_key, "").strip()
            if value:
                has_data = True
                data[field.field_key] = value
                if field.field_type in ("rating", "rating10", "number"):
                    try:
                        fval = float(value)
                        fmax = float(field.max_score)
                        # is_inverse: lower value = better outcome (e.g. reaction time, error count)
                        contribution = (fmax - fval) if field.is_inverse else fval
                        total_score += max(0.0, contribution)
                        total_max += fmax
                    except (ValueError, TypeError):
                        pass

        general_data, behavioral, has_general = _general_score(request, prefix, general_fields)
        late_minutes = request.POST.get(prefix + "__g_late_minutes", "").strip()
        if late_minutes:
            general_data["late_minutes"] = late_minutes
            has_general = True
        notes = request.POST.get(prefix + "notes", "").strip()

        if not (has_data or has_general or notes):
            if prune:
                assessment.activity_records.filter(activity=activity).delete()
            continue

        attendance = general_data.get("attendance", "")
        score_pct = round(total_score / total_max * 100, 2) if total_max > 0 else 0.0
        score_pct = min(score_pct, 100.0)

        # #13: Unexcused absence — clear activity-specific scores, behavioral is 0
        if attendance and "بدون عذر" in attendance:
            data = {}
            score_pct = 0.0
            behavioral = 0.0

        # #6: Late attendance deduction from behavioral score only
        elif attendance and "متأخر" in attendance:
            try:
                late_mins = int(late_minutes or 0)
            except (ValueError, TypeError):
                late_mins = 0
            if late_mins > 30:
                deduction = 30.0
            elif late_mins > 15:
                deduction = 20.0
            elif late_mins > 0:
                deduction = 10.0
            else:
                deduction = 0.0
            behavioral = max(0.0, behavioral - deduction)

        # Freeze historical scores: if the submitted inputs for this activity are identical
        # to what's already stored, skip the rewrite. Otherwise, saving an unrelated part of
        # an old assessment would silently re-score untouched records against field
        # definitions (max_score, is_inverse, ...) that may have changed since the fields
        # were originally added/edited in centers settings.
        existing_record = assessment.activity_records.filter(activity=activity).first()
        if (
            existing_record
            and existing_record.data == data
            and existing_record.general_data == general_data
            and existing_record.notes == notes
        ):
            continue

        ActivityRecord.objects.update_or_create(
            assessment=assessment, activity=activity,
            defaults={
                "data": data, "general_data": general_data,
                "score": score_pct, "max_score": 100, "behavioral_score": behavioral,
                "notes": notes, "recorded_by": request.user,
            },
        )


def _save_clinic_records(request, assessment, clinics, prune=True):
    for clinic in clinics:
        prefix = f"clinic_{clinic.pk}_"
        data = {}
        has_data = False
        total_score = 0.0
        total_max = 0.0

        for field in clinic.fields.all():
            value = request.POST.get(prefix + field.field_key, "").strip()
            if value:
                has_data = True
                data[field.field_key] = value
                if field.field_type in ("rating", "rating10", "number"):
                    try:
                        val = float(value)
                        if field.normal_min is not None and field.normal_max is not None:
                            # Range-based: already direction-agnostic (in-range = 1 point
                            # regardless of whether high or low values are "good").
                            if field.normal_min <= val <= field.normal_max:
                                total_score += 1.0
                            total_max += 1.0
                        else:
                            fmax = 5.0 if field.field_type == "rating" else (10.0 if field.field_type == "rating10" else 100.0)
                            # is_inverse: lower value = better outcome (e.g. pain severity,
                            # seizure/relapse count) — mirrors ActivityField.is_inverse.
                            contribution = (fmax - val) if field.is_inverse else val
                            total_score += max(0.0, contribution)
                            total_max += fmax
                    except (ValueError, TypeError):
                        pass

        notes = request.POST.get(prefix + "notes", "").strip()
        if has_data or notes:
            existing_record = assessment.clinic_records.filter(clinic=clinic).first()
            # Freeze historical scores: skip the rewrite when inputs are unchanged from what's
            # already stored, so unrelated edits to an old assessment don't silently re-score
            # this clinic against field definitions that may have changed since.
            if existing_record and existing_record.data == data and existing_record.notes == notes:
                continue
            score_pct = round(total_score / total_max * 100, 2) if total_max > 0 else 0.0
            score_pct = min(score_pct, 100.0)
            ClinicRecord.objects.update_or_create(
                assessment=assessment, clinic=clinic,
                defaults={
                    "data": data, "score": score_pct, "max_score": 100,
                    "notes": notes, "recorded_by": request.user,
                },
            )
        elif prune:
            assessment.clinic_records.filter(clinic=clinic).delete()


# #9: Check if a beneficiary already has an assessment on a given date
@require_perm("assessments", "view")
def check_existing_assessment(request):
    beneficiary_id = request.GET.get("beneficiary")
    assessment_date = request.GET.get("date")
    current_pk = request.GET.get("current", "")
    if beneficiary_id and assessment_date:
        qs = DailyAssessment.objects.filter(beneficiary_id=beneficiary_id, date=assessment_date)
        if current_pk:
            try:
                qs = qs.exclude(pk=int(current_pk))
            except ValueError:
                pass
        existing = qs.select_related("assessed_by").first()
        if existing:
            detail_url = reverse("assessments:detail", args=[existing.pk])
            # assessor is a user-editable free-text field (User.full_name) — escape it
            # before embedding in this hand-built HTML fragment, which bypasses Django's
            # template auto-escaping entirely.
            assessor = escape(existing.assessed_by.full_name if existing.assessed_by else "مستخدم")
            html = (
                f'<div style="margin-bottom:12px;padding:10px 14px;border-radius:8px;'
                f'background:#fef3c7;border:1px solid #d97706;color:#92400e;font-size:0.9rem;">'
                f'<i class="bi bi-exclamation-triangle" style="margin-left:6px;"></i>'
                f'يوجد تقييم لهذا المستفيد بتاريخ <strong>{existing.date.strftime("%Y/%m/%d")}</strong> '
                f'أنشأه <strong>{assessor}</strong>. '
                f'<a href="{detail_url}" style="color:#92400e;font-weight:bold;text-decoration:underline;">عرض التقييم</a>'
                f' — ستُضاف سجلاتك تلقائياً إلى التقييم الحالي.</div>'
            )
            return HttpResponse(html)
    return HttpResponse('<div id="existing-assessment-warning"></div>')


# #1: JSON endpoint for enrolled activities of a beneficiary
@require_perm("assessments", "view")
def beneficiary_enrolled(request, pk):
    b = get_object_or_404(Beneficiary, pk=pk)
    enrolled_ids = list(b.enrolled_activities.values_list("pk", flat=True))
    return JsonResponse({"enrolled_ids": enrolled_ids})


@require_perm("assessments", "view")
def audit_log(request):
    qs = AssessmentAuditLog.objects.select_related("performed_by", "assessment__beneficiary").order_by("-timestamp")
    q = request.GET.get("q", "").strip()
    action_filter = request.GET.get("action", "")
    if q:
        qs = qs.filter(beneficiary_name__icontains=q)
    if action_filter:
        qs = qs.filter(action=action_filter)
    paginator = Paginator(qs, 50)
    page_obj = paginator.get_page(request.GET.get("page", 1))

    # #11: Parse JSON detail for before/after data
    for entry in page_obj:
        try:
            d = json.loads(entry.detail or "{}")
            if isinstance(d, dict) and ("before" in d or "after" in d):
                entry.detail_text = d.get("text", "")
                entry.before_data = d.get("before")
                entry.after_data = d.get("after")
            else:
                entry.detail_text = entry.detail
                entry.before_data = None
                entry.after_data = None
        except (json.JSONDecodeError, ValueError):
            entry.detail_text = entry.detail
            entry.before_data = None
            entry.after_data = None

    return render(request, "assessments/audit_log.html", {
        "page_obj": page_obj, "q": q, "action_filter": action_filter,
    })
