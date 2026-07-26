from datetime import date, timedelta
from decimal import Decimal
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count, Q
from django.urls import reverse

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

    # Derive pending_count from the same "currently active AND not assessed today"
    # queryset used for pending_beneficiaries below, instead of the separate
    # `active_beneficiaries - today_count` subtraction. The subtraction could diverge:
    # today_count includes assessments for beneficiaries who were active when assessed
    # but have since changed status (e.g. discharged later the same day), so
    # active_beneficiaries - today_count could undercount pending — even reaching 0
    # while pending_beneficiaries still lists someone truly unassessed.
    assessed_today_ids = set(
        DailyAssessment.objects.filter(date=today).values_list("beneficiary_id", flat=True)
    )
    pending_qs = (
        Beneficiary.objects.filter(status="active")
        .exclude(pk__in=assessed_today_ids)
        .order_by("full_name")
    )
    pending_count = pending_qs.count()
    pending_beneficiaries = pending_qs[:15]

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

    # Extensions that have run past their own end date and still need the admin to
    # either extend again or clear the flag — surfaced the same way regression
    # warnings are, so a stale extension doesn't just sit silently on a profile page.
    expired_extensions = (
        Beneficiary.objects.filter(is_extended=True, extension_until__lt=today)
        .order_by("extension_until")
    )

    # Leaderboard: top beneficiaries by average rehab index, per period (day/week/total)
    def _leaderboard(queryset, limit=10):
        rows = (
            queryset
            .values(
                "assessment__beneficiary_id",
                "assessment__beneficiary__full_name",
                "assessment__beneficiary__ref_number",
            )
            .annotate(avg_score=Avg("total_score"), sessions=Count("id"))
            .order_by("-avg_score")[:limit]
        )
        return [
            {
                "pk": r["assessment__beneficiary_id"],
                "full_name": r["assessment__beneficiary__full_name"],
                "ref_number": r["assessment__beneficiary__ref_number"],
                "avg_score": round(r["avg_score"], 1),
                "sessions": r["sessions"],
                "url": reverse("beneficiaries:detail", args=[r["assessment__beneficiary_id"]]),
            }
            for r in rows
        ]

    leaderboard_daily = _leaderboard(RehabilitationIndex.objects.filter(assessment__date=today))
    leaderboard_weekly = _leaderboard(RehabilitationIndex.objects.filter(assessment__date__gte=week_ago))
    leaderboard_total = _leaderboard(RehabilitationIndex.objects.all())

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
        "expired_extensions": expired_extensions,
        "leaderboard_daily": leaderboard_daily,
        "leaderboard_weekly": leaderboard_weekly,
        "leaderboard_total": leaderboard_total,
    })


@require_perm("reports", "view")
def beneficiary_report(request, pk):
    from beneficiaries.models import Beneficiary as B
    from django.shortcuts import get_object_or_404
    b = get_object_or_404(B, pk=pk)
    # Scope to the current admission only, matching beneficiary_detail — a
    # re-admitted beneficiary's report shouldn't mix a prior stay's data in.
    assessments = DailyAssessment.objects.filter(
        beneficiary=b, date__gte=b.admission_date
    ).select_related("rehab_index").order_by("-date")[:30]
    indices = RehabilitationIndex.objects.filter(
        assessment__beneficiary=b, assessment__date__gte=b.admission_date
    ).order_by("-assessment__date")[:30]
    return render(request, "dashboard/beneficiary_report.html", {
        "b": b, "assessments": assessments, "indices": indices
    })
