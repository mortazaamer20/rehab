from datetime import date, timedelta
from decimal import Decimal
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count, Q

from accounts.views import require_perm
from beneficiaries.models import Beneficiary
from assessments.models import DailyAssessment, RehabilitationIndex


def _first_accessible_url(user):
    """Return the URL of the first section this user can view, or None."""
    checks = [
        ("assessments", "view", "assessments:list"),
        ("beneficiaries", "view", "beneficiaries:list"),
        ("reports", "view", "reports:home"),
        ("centers", "view", "centers:list"),
        ("settings", "view", "centers:general_field_list"),
        ("users", "view", "accounts:user_list"),
        ("roles", "view", "accounts:role_list"),
    ]
    for resource, action, url_name in checks:
        if user.has_resource_perm(resource, action):
            return redirect(url_name)
    return None


@login_required
def dashboard_home(request):
    if getattr(request.user, "must_change_password", False):
        return redirect("accounts:change_password")

    if not (request.user.is_superuser or request.user.has_resource_perm("dashboard", "view")):
        fallback = _first_accessible_url(request.user)
        if fallback:
            return fallback
        return render(request, "components/no_permissions.html", status=403)
    today = date.today()
    yesterday = today - timedelta(days=1)
    active_beneficiaries = Beneficiary.objects.filter(status="active").count()
    total_beneficiaries = Beneficiary.objects.count()

    today_assessments = DailyAssessment.objects.filter(date=today)
    today_count = today_assessments.count()
    pending_count = active_beneficiaries - today_count

    today_indices = RehabilitationIndex.objects.filter(assessment__date=today)
    avg_score = today_indices.aggregate(avg=Avg("total_score"))["avg"] or 0

    progressing = today_indices.filter(status="progressing").count()
    stable = today_indices.filter(status="stable").count()
    regressing = today_indices.filter(status="regressing").count()

    # #8: Yesterday data for toggle
    yesterday_indices = RehabilitationIndex.objects.filter(assessment__date=yesterday)
    progressing_y = yesterday_indices.filter(status="progressing").count()
    stable_y = yesterday_indices.filter(status="stable").count()
    regressing_y = yesterday_indices.filter(status="regressing").count()
    avg_score_y = round(float(yesterday_indices.aggregate(avg=Avg("total_score"))["avg"] or 0.0), 1)
    axis_averages_y = yesterday_indices.aggregate(
        medical=Avg("medical_psychological_score"),
        behavioral=Avg("behavioral_score"),
        skill=Avg("skill_technical_score"),
        social=Avg("social_spiritual_score"),
    )

    recent_assessments = DailyAssessment.objects.select_related(
        "beneficiary", "rehab_index"
    ).order_by("-date", "-created_at")[:20]

    week_ago = today - timedelta(days=7)
    weekly_avg = RehabilitationIndex.objects.filter(
        assessment__date__gte=week_ago
    ).values("assessment__date").annotate(
        avg_score=Avg("total_score")
    ).order_by("assessment__date")

    axis_averages = today_indices.aggregate(
        medical=Avg("medical_psychological_score"),
        behavioral=Avg("behavioral_score"),
        skill=Avg("skill_technical_score"),
        social=Avg("social_spiritual_score"),
    )

    assessed_today_ids = set(
        DailyAssessment.objects.filter(date=today).values_list("beneficiary_id", flat=True)
    )
    pending_beneficiaries = (
        Beneficiary.objects.filter(status="active")
        .exclude(pk__in=assessed_today_ids)
        .order_by("full_name")[:15]
    )

    # #7: Regression warnings — today (red) and yesterday (orange) separately
    regressing_today = (
        DailyAssessment.objects
        .filter(date=today, rehab_index__status="regressing")
        .select_related("beneficiary", "rehab_index")
        .order_by("beneficiary__full_name")
    )
    regressing_yesterday = (
        DailyAssessment.objects
        .filter(date=yesterday, rehab_index__status="regressing")
        .select_related("beneficiary", "rehab_index")
        .order_by("beneficiary__full_name")
    )

    return render(request, "dashboard/home.html", {
        "today": today,
        "yesterday": yesterday,
        "active_beneficiaries": active_beneficiaries,
        "total_beneficiaries": total_beneficiaries,
        "today_count": today_count,
        "pending_count": pending_count,
        "avg_score": round(avg_score, 1),
        "progressing": progressing,
        "stable": stable,
        "regressing": regressing,
        "progressing_y": progressing_y,
        "stable_y": stable_y,
        "regressing_y": regressing_y,
        "avg_score_y": avg_score_y,
        "axis_averages_y": axis_averages_y,
        "recent_assessments": recent_assessments,
        "weekly_avg": list(weekly_avg),
        "axis_averages": axis_averages,
        "pending_beneficiaries": pending_beneficiaries,
        "regressing_today": regressing_today,
        "regressing_yesterday": regressing_yesterday,
    })


@require_perm("reports", "view")
def beneficiary_report(request, pk):
    from beneficiaries.models import Beneficiary as B
    from django.shortcuts import get_object_or_404
    b = get_object_or_404(B, pk=pk)
    assessments = DailyAssessment.objects.filter(beneficiary=b).select_related("rehab_index").order_by("-date")[:30]
    indices = RehabilitationIndex.objects.filter(assessment__beneficiary=b).order_by("-assessment__date")[:30]
    return render(request, "dashboard/beneficiary_report.html", {
        "b": b, "assessments": assessments, "indices": indices
    })
