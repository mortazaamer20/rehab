import json
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q

from accounts.views import require_perm
from centers.models import Activity
from .models import Beneficiary, AdmissionEpisode
from .forms import BeneficiaryForm, ReadmissionForm


@require_perm("beneficiaries", "view")
def beneficiary_list(request):
    qs = Beneficiary.objects.all()
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    admission_type = request.GET.get("admission_type", "")
    beneficiary_type = request.GET.get("beneficiary_type", "")
    if q:
        qs = qs.filter(Q(full_name__icontains=q) | Q(ref_number__icontains=q))
    if status:
        qs = qs.filter(status=status)
    if admission_type:
        qs = qs.filter(admission_type=admission_type)
    if beneficiary_type:
        qs = qs.filter(beneficiary_type=beneficiary_type)
    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page", 1))
    template = "beneficiaries/beneficiary_list_partial.html" if request.htmx else "beneficiaries/beneficiary_list.html"
    return render(request, template, {
        "beneficiaries": page_obj, "page_obj": page_obj, "q": q, "status": status,
        "admission_type": admission_type, "beneficiary_type": beneficiary_type,
    })


@require_perm("beneficiaries", "view")
def beneficiary_detail(request, pk):
    b = get_object_or_404(
        Beneficiary.objects.prefetch_related("enrolled_activities__center", "admission_episodes"),
        pk=pk,
    )
    # Scope to the current admission only — otherwise a re-admitted
    # beneficiary's chart/history mixes a prior stay's assessments with the
    # current one. Past stays are shown separately via admission_episodes.
    assessments = list(
        b.daily_assessments.filter(date__gte=b.admission_date)
        .select_related("rehab_index").order_by("-date")[:60]
    )
    chart_points = []
    for a in reversed(assessments):
        idx = getattr(a, "rehab_index", None)
        if idx:
            chart_points.append({"label": f"{a.date.month}/{a.date.day}", "value": round(idx.total_score, 1)})
    return render(request, "beneficiaries/beneficiary_detail.html", {
        "b": b,
        "assessments": assessments,
        "chart_data": json.dumps(chart_points),
    })


@require_perm("beneficiaries", "add")
def beneficiary_create(request):
    form = BeneficiaryForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        b = form.save(commit=False)
        b.created_by = request.user
        b.save()
        messages.success(request, "تم إضافة المستفيد بنجاح")
        return redirect("beneficiaries:detail", pk=b.pk)
    return render(request, "beneficiaries/beneficiary_form.html", {"form": form, "title": "إضافة مستفيد"})


@require_perm("beneficiaries", "edit")
def beneficiary_edit(request, pk):
    b = get_object_or_404(Beneficiary, pk=pk)
    # #10: Block non-admins from editing discharged/suspended beneficiaries
    if b.status in ("discharged", "suspended") and not request.user.is_superuser:
        messages.error(request, "لا يمكن تعديل بيانات مستفيد خرج أو معلّق. تواصل مع المدير.")
        return redirect("beneficiaries:detail", pk=b.pk)

    old_status = b.status  # snapshot before the form binds/saves over `b`
    form = BeneficiaryForm(request.POST or None, request.FILES or None, instance=b)
    if request.method == "POST" and form.is_valid():
        new_status = form.cleaned_data["status"]
        closing_now = old_status not in ("discharged", "transferred") and \
            new_status in ("discharged", "transferred")
        if old_status == "transferred" and new_status == "active":
            # This path has no gating for ordinary staff (unlike discharged/
            # suspended reactivation, which is superuser-only above) — warn
            # instead of blocking, and point at the dedicated re-admit flow
            # which keeps the admission-episode history intact.
            messages.warning(
                request,
                "تم تفعيل مستفيد كان \"محوّلاً\" مباشرة من نموذج التعديل. "
                "إذا كان هذا دخولاً جديداً فعلياً، يفضّل استخدام \"إعادة قبول\" "
                "بدل هذا النموذج للحفاظ على سجل دورات الدخول."
            )
        if closing_now:
            AdmissionEpisode.objects.create(
                beneficiary=b,
                admission_date=b.admission_date,
                admission_type=b.admission_type,
                expected_discharge_date=b.expected_discharge_date,
                actual_discharge_date=form.cleaned_data["actual_discharge_date"],
                status_at_close=new_status,
                admission_reason=b.admission_reason,
                closed_by=request.user,
            )
        form.save()
        messages.success(request, "تم تحديث بيانات المستفيد")
        return redirect("beneficiaries:detail", pk=b.pk)
    return render(request, "beneficiaries/beneficiary_form.html", {"form": form, "title": "تعديل مستفيد", "b": b})


@require_perm("beneficiaries", "edit")
def beneficiary_readmit(request, pk):
    b = get_object_or_404(Beneficiary, pk=pk)
    if b.status == "active":
        messages.error(request, "المستفيد نشط بالفعل.")
        return redirect("beneficiaries:detail", pk=b.pk)
    form = ReadmissionForm(request.POST or None, beneficiary=b)
    if request.method == "POST" and form.is_valid():
        b.admission_date = form.cleaned_data["admission_date"]
        b.admission_type = form.cleaned_data["admission_type"]
        b.expected_discharge_date = form.cleaned_data.get("expected_discharge_date")
        b.admission_reason = form.cleaned_data.get("admission_reason", "")
        b.status = "active"
        b.actual_discharge_date = None
        b.is_extended = False
        b.extension_until = None
        b.save()
        messages.success(request, "تم إعادة قبول المستفيد كدخول جديد")
        return redirect("beneficiaries:detail", pk=b.pk)
    return render(request, "beneficiaries/beneficiary_readmit_form.html", {"form": form, "b": b})


@require_perm("beneficiaries", "delete")
def beneficiary_delete(request, pk):
    b = get_object_or_404(Beneficiary, pk=pk)
    # #10: Block non-admins from deleting discharged/suspended beneficiaries
    if b.status in ("discharged", "suspended") and not request.user.is_superuser:
        messages.error(request, "لا يمكن حذف مستفيد خرج أو معلّق.")
        return redirect("beneficiaries:detail", pk=b.pk)
    if request.method == "POST":
        b.delete()
        messages.success(request, "تم حذف المستفيد")
        return redirect("beneficiaries:list")
    return render(request, "beneficiaries/beneficiary_confirm_delete.html", {"b": b})


@require_perm("beneficiaries", "edit")
def beneficiary_activities(request, pk):
    b = get_object_or_404(Beneficiary, pk=pk)
    all_activities = Activity.objects.filter(is_active=True).select_related("center").order_by("center__order", "center__name", "order", "name")
    if request.method == "POST":
        selected_ids = set(request.POST.getlist("activities"))
        selected_ids = {int(i) for i in selected_ids if i.isdigit()}
        b.enrolled_activities.set(Activity.objects.filter(pk__in=selected_ids))
        messages.success(request, "تم تحديث مصفوفة الرغبات والقدرات المعتمدة")
        return redirect("beneficiaries:detail", pk=b.pk)
    enrolled_ids = set(b.enrolled_activities.values_list("pk", flat=True))
    return render(request, "beneficiaries/enrolled_activities.html", {
        "b": b,
        "all_activities": all_activities,
        "enrolled_ids": enrolled_ids,
    })
