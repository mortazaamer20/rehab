import csv
from collections import defaultdict
from datetime import date, timedelta

from django.shortcuts import render, get_object_or_404
from django.contrib import messages
from django.http import HttpResponse
from django.db.models import Avg, Count, Q, Subquery, OuterRef, CharField

from accounts.views import require_perm
from beneficiaries.models import Beneficiary
from assessments.models import (
    DailyAssessment, RehabilitationIndex, ActivityRecord, ClinicRecord,
    activity_record_percentage, activity_record_percentages,
    clinic_record_percentage, clinic_record_percentages,
)
from centers.models import Center

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    HAS_OPENPYXL = True
except ImportError:
    HAS_OPENPYXL = False


def _date_range_filter(field_name, date_from, date_to):
    """Build a **kwargs dict for .filter() from optional date_from/date_to strings."""
    filters = {}
    if date_from:
        filters[f"{field_name}__gte"] = date_from
    if date_to:
        filters[f"{field_name}__lte"] = date_to
    return filters


def _validated_date_params(request):
    """Read date_from/date_to GET params, validating their format. An empty string
    means "no filter" (valid). A non-empty, malformed value (e.g. "not-a-date") would
    otherwise reach the ORM unvalidated and raise an unhandled ValidationError/500 the
    moment the queryset is evaluated — so invalid values are dropped here and a
    message is queued instead. Returns (date_from, date_to) as strings, safe to pass
    straight into .filter() or _date_range_filter()."""
    date_from = request.GET.get("date_from", "")
    date_to = request.GET.get("date_to", "")
    valid = True
    if date_from:
        try:
            date.fromisoformat(date_from)
        except ValueError:
            date_from = ""
            valid = False
    if date_to:
        try:
            date.fromisoformat(date_to)
        except ValueError:
            date_to = ""
            valid = False
    if not valid:
        messages.error(request, "صيغة التاريخ المُدخلة غير صحيحة — تم تجاهل الفلترة بالتاريخ.")
    return date_from, date_to


def _grouped_stats(records, group_key, percentage, beneficiary_key, name_field):
    """Group records by group_key(rec), computing a percentage-based average score
    (via percentage(rec), which returns None to exclude a record from the average
    without excluding it from the session/beneficiary counts — e.g. excused
    absences still count as a session but don't count toward the score)."""
    groups = defaultdict(lambda: {"percentages": [], "beneficiaries": set(), "count": 0})
    for rec in records:
        g = groups[group_key(rec)]
        g["count"] += 1
        g["beneficiaries"].add(beneficiary_key(rec))
        pct = percentage(rec)
        if pct is not None:
            g["percentages"].append(pct)
    stats = [
        {
            name_field: name,
            "avg_score": round(sum(g["percentages"]) / len(g["percentages"]), 1) if g["percentages"] else 0,
            "count": g["count"],
            "unique_beneficiaries": len(g["beneficiaries"]),
        }
        for name, g in groups.items()
    ]
    stats.sort(key=lambda s: s[name_field])
    return stats


def _beneficiary_pooled_performance(activity_records, clinic_records, limit=20):
    """Per-beneficiary average, pooling activity + clinic percentages together —
    matches how RehabilitationIndex.calculate() pools activity+clinic samples
    within an axis, instead of an activity-only figure."""
    groups = defaultdict(lambda: {"percentages": [], "sessions": 0, "name": "", "ref_number": ""})
    for rec in activity_records:
        b = rec.assessment.beneficiary
        g = groups[b.pk]
        g["sessions"] += 1
        g["name"] = b.full_name
        g["ref_number"] = b.ref_number
        pct = activity_record_percentage(rec)
        if pct is not None:
            g["percentages"].append(pct)
    for rec in clinic_records:
        b = rec.assessment.beneficiary
        g = groups[b.pk]
        g["sessions"] += 1
        g["name"] = b.full_name
        g["ref_number"] = b.ref_number
        g["percentages"].append(clinic_record_percentage(rec))
    performance = [
        {
            "assessment__beneficiary__full_name": g["name"],
            "assessment__beneficiary__ref_number": g["ref_number"],
            "avg_score": round(sum(g["percentages"]) / len(g["percentages"]), 1) if g["percentages"] else 0,
            "total_sessions": g["sessions"],
        }
        for g in groups.values()
    ]
    performance.sort(key=lambda p: -p["avg_score"])
    return performance[:limit]


def _activity_center_stats(activity_records):
    """Per-activity (grouped with its center's name) percentage average, skipping
    excused absences — used by individual_report's activity breakdown table."""
    groups = defaultdict(lambda: {"percentages": [], "count": 0, "center_name": ""})
    for rec in activity_records:
        g = groups[rec.activity_id]
        g["count"] += 1
        g["center_name"] = rec.activity.center.name
        g["activity_name"] = rec.activity.name
        pct = activity_record_percentage(rec)
        if pct is not None:
            g["percentages"].append(pct)
    stats = [
        {
            "activity__name": g["activity_name"],
            "activity__center__name": g["center_name"],
            "avg_score": round(sum(g["percentages"]) / len(g["percentages"]), 1) if g["percentages"] else 0,
            "count": g["count"],
        }
        for g in groups.values()
    ]
    stats.sort(key=lambda s: -s["avg_score"])
    return stats


def _daily_trend_stats(activity_records):
    """Per-day percentage average across activity records, skipping excused
    absences — same rule as RehabilitationIndex.calculate()."""
    groups = defaultdict(list)
    for rec in activity_records:
        pct = activity_record_percentage(rec)
        if pct is not None:
            groups[rec.assessment.date].append(pct)
    return [
        {"assessment__date": d, "avg_score": round(sum(pcts) / len(pcts), 1), "count": len(pcts)}
        for d, pcts in sorted(groups.items())
    ]


@require_perm("reports", "view")
def reports_home(request):
    centers = Center.objects.filter(is_active=True)
    beneficiaries = Beneficiary.objects.filter(status="active")
    return render(request, "reports/home.html", {
        "centers": centers,
        "beneficiaries": beneficiaries,
    })


@require_perm("reports", "view")
def individual_report(request):
    beneficiary_id = request.GET.get("beneficiary")
    date_from, date_to = _validated_date_params(request)
    export_format = request.GET.get("export", "")

    if not beneficiary_id:
        return render(request, "reports/individual_select.html", {
            "beneficiaries": Beneficiary.objects.filter(status="active"),
        })

    b = get_object_or_404(Beneficiary, pk=beneficiary_id)
    qs = RehabilitationIndex.objects.filter(
        assessment__beneficiary=b
    ).select_related("assessment").order_by("-assessment__date")

    if date_from:
        qs = qs.filter(assessment__date__gte=date_from)
    if date_to:
        qs = qs.filter(assessment__date__lte=date_to)

    indices = list(qs)

    stats = _calculate_individual_stats(indices)

    activity_records = ActivityRecord.objects.filter(
        assessment__beneficiary=b
    ).select_related("activity__center")
    if date_from:
        activity_records = activity_records.filter(assessment__date__gte=date_from)
    if date_to:
        activity_records = activity_records.filter(assessment__date__lte=date_to)

    # Percentage-based (score/max_score, capped at 100) and excused-absence-aware —
    # matches RehabilitationIndex.calculate()'s math, instead of averaging raw
    # `score` values that can come from differently-scaled fields.
    activity_stats = _activity_center_stats(activity_records)

    if export_format == "excel" and HAS_OPENPYXL:
        return _export_individual_excel(b, indices, stats, activity_stats, date_from, date_to)
    elif export_format == "csv":
        return _export_individual_csv(b, indices, date_from, date_to)

    return render(request, "reports/individual_report.html", {
        "b": b, "indices": indices, "stats": stats,
        "activity_stats": activity_stats,
        "date_from": date_from, "date_to": date_to,
    })


@require_perm("reports", "view")
def center_report(request):
    center_id = request.GET.get("center")
    date_from, date_to = _validated_date_params(request)
    export_format = request.GET.get("export", "")

    if not center_id:
        return render(request, "reports/center_select.html", {
            "centers": Center.objects.filter(is_active=True),
        })

    center = get_object_or_404(Center, pk=center_id)

    activity_records = list(ActivityRecord.objects.filter(
        activity__center=center
    ).select_related("activity", "assessment__beneficiary").filter(
        **_date_range_filter("assessment__date", date_from, date_to)
    ))
    clinic_records = list(ClinicRecord.objects.filter(
        clinic__center=center
    ).select_related("clinic", "assessment__beneficiary").filter(
        **_date_range_filter("assessment__date", date_from, date_to)
    ))

    # Percentage-based (score/max_score, capped at 100) and excused-absence-aware —
    # matches RehabilitationIndex.calculate()'s math, instead of averaging raw
    # `score` values that can come from wildly different scales (e.g. a 1-5 rating
    # vs. a 1-100 clinic field) and treating an excused absence as a real 0.
    activity_stats = _grouped_stats(
        activity_records,
        group_key=lambda r: r.activity.name,
        percentage=activity_record_percentage,
        beneficiary_key=lambda r: r.assessment.beneficiary_id,
        name_field="activity__name",
    )
    clinic_stats = _grouped_stats(
        clinic_records,
        group_key=lambda r: r.clinic.name,
        percentage=clinic_record_percentage,
        beneficiary_key=lambda r: r.assessment.beneficiary_id,
        name_field="clinic__name",
    )

    beneficiary_performance = _beneficiary_pooled_performance(activity_records, clinic_records)
    daily_trend = _daily_trend_stats(activity_records)

    if export_format == "excel" and HAS_OPENPYXL:
        return _export_center_excel(center, activity_stats, clinic_stats, beneficiary_performance, daily_trend, date_from, date_to)
    elif export_format == "csv":
        return _export_center_csv(center, activity_stats, clinic_stats, date_from, date_to)

    return render(request, "reports/center_report.html", {
        "center": center, "activity_stats": activity_stats, "clinic_stats": clinic_stats,
        "beneficiary_performance": beneficiary_performance, "daily_trend": daily_trend,
        "date_from": date_from, "date_to": date_to,
    })


@require_perm("reports", "view")
def group_report(request):
    date_from, date_to = _validated_date_params(request)
    status_filter = request.GET.get("status", "active")
    export_format = request.GET.get("export", "")

    qs = RehabilitationIndex.objects.select_related("assessment__beneficiary")
    if date_from:
        qs = qs.filter(assessment__date__gte=date_from)
    if date_to:
        qs = qs.filter(assessment__date__lte=date_to)
    if status_filter:
        qs = qs.filter(assessment__beneficiary__status=status_filter)

    overall_stats = qs.aggregate(
        avg_total=Avg("total_score"),
        avg_medical=Avg("medical_psychological_score"),
        avg_behavioral=Avg("behavioral_score"),
        avg_skill=Avg("skill_technical_score"),
        avg_social=Avg("social_spiritual_score"),
        total_assessments=Count("id"),
    )

    status_distribution = qs.values("status").annotate(count=Count("id")).order_by("status")

    latest_status_sq = RehabilitationIndex.objects.filter(
        assessment__beneficiary=OuterRef("assessment__beneficiary")
    ).order_by("-assessment__date").values("status")[:1]

    per_beneficiary = qs.values(
        "assessment__beneficiary__full_name",
        "assessment__beneficiary__ref_number",
        "assessment__beneficiary__pk",
    ).annotate(
        avg_score=Avg("total_score"),
        sessions=Count("id"),
        latest_status=Subquery(latest_status_sq, output_field=CharField()),
        avg_medical=Avg("medical_psychological_score"),
        avg_behavioral=Avg("behavioral_score"),
        avg_skill=Avg("skill_technical_score"),
        avg_social=Avg("social_spiritual_score"),
    ).order_by("-avg_score")

    daily_trend = qs.values("assessment__date").annotate(
        avg_score=Avg("total_score"),
        count=Count("id"),
    ).order_by("assessment__date")

    if export_format == "excel" and HAS_OPENPYXL:
        return _export_group_excel(overall_stats, status_distribution, per_beneficiary, daily_trend, date_from, date_to)
    elif export_format == "csv":
        return _export_group_csv(per_beneficiary, date_from, date_to)

    return render(request, "reports/group_report.html", {
        "overall_stats": overall_stats, "status_distribution": status_distribution,
        "per_beneficiary": per_beneficiary, "daily_trend": list(daily_trend),
        "date_from": date_from, "date_to": date_to, "status_filter": status_filter,
    })


@require_perm("reports", "view")
def period_report(request):
    date_from, date_to = _validated_date_params(request)
    export_format = request.GET.get("export", "")

    if not date_from or not date_to:
        today = date.today()
        return render(request, "reports/period_select.html", {
            "default_from": (today - timedelta(days=30)).isoformat(),
            "default_to": today.isoformat(),
        })

    qs = RehabilitationIndex.objects.filter(
        assessment__date__gte=date_from, assessment__date__lte=date_to
    ).select_related("assessment__beneficiary")

    daily_stats = qs.values("assessment__date").annotate(
        avg_score=Avg("total_score"),
        count=Count("id"),
        progressing=Count("id", filter=Q(status="progressing")),
        stable=Count("id", filter=Q(status="stable")),
        regressing=Count("id", filter=Q(status="regressing")),
    ).order_by("assessment__date")

    # Percentage-based and pooled (activity + clinic together), matching how
    # RehabilitationIndex.calculate() combines samples within an axis — instead of
    # averaging raw `score` and arbitrarily picking activities-only or clinics-only
    # when a center has both.
    center_performance = []
    for center in Center.objects.filter(is_active=True):
        a_records = ActivityRecord.objects.filter(
            activity__center=center,
            **_date_range_filter("assessment__date", date_from, date_to),
        )
        c_records = ClinicRecord.objects.filter(
            clinic__center=center,
            **_date_range_filter("assessment__date", date_from, date_to),
        )
        samples = activity_record_percentages(a_records) + clinic_record_percentages(c_records)
        avg_score = round(sum(samples) / len(samples), 1) if samples else 0
        center_performance.append({
            "name": center.name, "axis": center.get_axis_display(),
            "avg_score": avg_score,
        })

    overall = qs.aggregate(
        avg_total=Avg("total_score"),
        avg_medical=Avg("medical_psychological_score"),
        avg_behavioral=Avg("behavioral_score"),
        avg_skill=Avg("skill_technical_score"),
        avg_social=Avg("social_spiritual_score"),
        total=Count("id"),
    )

    if export_format == "excel" and HAS_OPENPYXL:
        return _export_period_excel(daily_stats, center_performance, overall, date_from, date_to)

    return render(request, "reports/period_report.html", {
        "daily_stats": list(daily_stats), "center_performance": center_performance,
        "overall": overall, "date_from": date_from, "date_to": date_to,
    })


# === Helper functions ===

def _calculate_individual_stats(indices):
    if not indices:
        return {"count": 0}
    scores = [float(i.total_score) for i in indices]
    return {
        "count": len(scores),
        "avg": round(sum(scores) / len(scores), 1),
        "min": round(min(scores), 1),
        "max": round(max(scores), 1),
        "latest": round(scores[0], 1) if scores else 0,
        "trend": "up" if len(scores) >= 2 and scores[0] > scores[1] else ("down" if len(scores) >= 2 and scores[0] < scores[1] else "stable"),
        "avg_medical": round(sum(float(i.medical_psychological_score) for i in indices) / len(indices), 1),
        "avg_behavioral": round(sum(float(i.behavioral_score) for i in indices) / len(indices), 1),
        "avg_skill": round(sum(float(i.skill_technical_score) for i in indices) / len(indices), 1),
        "avg_social": round(sum(float(i.social_spiritual_score) for i in indices) / len(indices), 1),
    }


def _make_excel_response(wb, filename):
    response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    wb.save(response)
    return response


def _style_header(ws, row=1):
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(start_color="0891B2", end_color="0891B2", fill_type="solid")
    for cell in ws[row]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")


def _export_individual_excel(b, indices, stats, activity_stats, date_from, date_to):
    wb = Workbook()

    ws = wb.active
    ws.title = "مؤشر التأهيل"
    ws.sheet_view.rightToLeft = True
    headers = ["التاريخ", "الطبي والنفسي", "السلوكي", "المهاري", "الاجتماعي", "المؤشر الكلي", "الحالة"]
    ws.append(headers)
    _style_header(ws)
    for idx in indices:
        ws.append([
            str(idx.assessment.date),
            float(idx.medical_psychological_score),
            float(idx.behavioral_score),
            float(idx.skill_technical_score),
            float(idx.social_spiritual_score),
            float(idx.total_score),
            idx.get_status_display(),
        ])

    ws2 = wb.create_sheet("أداء الأنشطة")
    ws2.sheet_view.rightToLeft = True
    ws2.append(["المركز", "النشاط", "متوسط الدرجة", "عدد الجلسات"])
    _style_header(ws2)
    for s in activity_stats:
        ws2.append([
            s["activity__center__name"],
            s["activity__name"],
            round(s["avg_score"], 1) if s["avg_score"] else 0,
            s["count"],
        ])

    ws3 = wb.create_sheet("ملخص")
    ws3.sheet_view.rightToLeft = True
    ws3.append(["المستفيد", b.full_name])
    ws3.append(["الرقم المرجعي", b.ref_number])
    ws3.append(["الفترة", f"{date_from or 'الكل'} إلى {date_to or 'الكل'}"])
    ws3.append(["عدد التقييمات", stats.get("count", 0)])
    ws3.append(["المتوسط العام", stats.get("avg", 0)])
    ws3.append(["أعلى مؤشر", stats.get("max", 0)])
    ws3.append(["أدنى مؤشر", stats.get("min", 0)])

    return _make_excel_response(wb, f"تقرير_{b.ref_number}_{date.today()}.xlsx")


def _export_individual_csv(b, indices, date_from, date_to):
    response = HttpResponse(content_type="text/csv; charset=utf-8-sig")
    response["Content-Disposition"] = f'attachment; filename="report_{b.ref_number}_{date.today()}.csv"'
    response.write("﻿")
    writer = csv.writer(response)
    writer.writerow(["التاريخ", "الطبي والنفسي", "السلوكي", "المهاري", "الاجتماعي", "المؤشر الكلي", "الحالة"])
    for idx in indices:
        writer.writerow([
            str(idx.assessment.date), float(idx.medical_psychological_score),
            float(idx.behavioral_score), float(idx.skill_technical_score),
            float(idx.social_spiritual_score), float(idx.total_score), idx.get_status_display(),
        ])
    return response


def _export_center_excel(center, activity_stats, clinic_stats, beneficiary_performance, daily_trend, date_from, date_to):
    wb = Workbook()
    ws = wb.active
    ws.title = "أداء الأنشطة"
    ws.sheet_view.rightToLeft = True
    ws.append(["النشاط", "متوسط الدرجة", "عدد الجلسات", "عدد المستفيدين"])
    _style_header(ws)
    for s in activity_stats:
        ws.append([s["activity__name"], round(s["avg_score"] or 0, 1), s["count"], s["unique_beneficiaries"]])

    if clinic_stats:
        ws2 = wb.create_sheet("أداء العيادات")
        ws2.sheet_view.rightToLeft = True
        ws2.append(["العيادة", "متوسط الدرجة", "عدد الجلسات", "عدد المستفيدين"])
        _style_header(ws2)
        for s in clinic_stats:
            ws2.append([s["clinic__name"], round(s["avg_score"] or 0, 1), s["count"], s["unique_beneficiaries"]])

    ws3 = wb.create_sheet("أداء المستفيدين")
    ws3.sheet_view.rightToLeft = True
    ws3.append(["الاسم", "الرقم المرجعي", "متوسط الدرجة", "عدد الجلسات"])
    _style_header(ws3)
    for p in beneficiary_performance:
        ws3.append([
            p["assessment__beneficiary__full_name"],
            p["assessment__beneficiary__ref_number"],
            round(p["avg_score"] or 0, 1), p["total_sessions"],
        ])

    if daily_trend:
        ws4 = wb.create_sheet("الأداء اليومي")
        ws4.sheet_view.rightToLeft = True
        ws4.append(["التاريخ", "متوسط الدرجة", "عدد الجلسات"])
        _style_header(ws4)
        for d in daily_trend:
            ws4.append([str(d["assessment__date"]), round(d["avg_score"] or 0, 1), d["count"]])

    return _make_excel_response(wb, f"تقرير_{center.slug}_{date.today()}.xlsx")


def _export_center_csv(center, activity_stats, clinic_stats, date_from, date_to):
    response = HttpResponse(content_type="text/csv; charset=utf-8-sig")
    response["Content-Disposition"] = f'attachment; filename="report_{center.slug}_{date.today()}.csv"'
    response.write("﻿")
    writer = csv.writer(response)
    writer.writerow(["النوع", "الاسم", "متوسط الدرجة", "عدد الجلسات", "عدد المستفيدين"])
    for s in activity_stats:
        writer.writerow(["نشاط", s["activity__name"], round(s["avg_score"] or 0, 1), s["count"], s["unique_beneficiaries"]])
    for s in clinic_stats:
        writer.writerow(["عيادة", s["clinic__name"], round(s["avg_score"] or 0, 1), s["count"], s["unique_beneficiaries"]])
    return response


def _export_group_excel(overall_stats, status_distribution, per_beneficiary, daily_trend, date_from, date_to):
    wb = Workbook()
    ws = wb.active
    ws.title = "أداء المستفيدين"
    ws.sheet_view.rightToLeft = True
    ws.append(["الاسم", "الرقم المرجعي", "المتوسط", "عدد التقييمات", "الطبي", "السلوكي", "المهاري", "الاجتماعي"])
    _style_header(ws)
    for p in per_beneficiary:
        ws.append([
            p["assessment__beneficiary__full_name"], p["assessment__beneficiary__ref_number"],
            round(p["avg_score"] or 0, 1), p["sessions"],
            round(p["avg_medical"] or 0, 1), round(p["avg_behavioral"] or 0, 1),
            round(p["avg_skill"] or 0, 1), round(p["avg_social"] or 0, 1),
        ])

    ws2 = wb.create_sheet("ملخص عام")
    ws2.sheet_view.rightToLeft = True
    ws2.append(["الفترة", f"{date_from or 'الكل'} إلى {date_to or 'الكل'}"])
    ws2.append(["إجمالي التقييمات", overall_stats.get("total_assessments", 0)])
    ws2.append(["المتوسط العام", round(overall_stats.get("avg_total") or 0, 1)])
    ws2.append(["متوسط الطبي والنفسي", round(overall_stats.get("avg_medical") or 0, 1)])
    ws2.append(["متوسط السلوكي", round(overall_stats.get("avg_behavioral") or 0, 1)])
    ws2.append(["متوسط المهاري", round(overall_stats.get("avg_skill") or 0, 1)])
    ws2.append(["متوسط الاجتماعي", round(overall_stats.get("avg_social") or 0, 1)])

    return _make_excel_response(wb, f"تقرير_جماعي_{date.today()}.xlsx")


def _export_group_csv(per_beneficiary, date_from, date_to):
    response = HttpResponse(content_type="text/csv; charset=utf-8-sig")
    response["Content-Disposition"] = f'attachment; filename="group_report_{date.today()}.csv"'
    response.write("﻿")
    writer = csv.writer(response)
    writer.writerow(["الاسم", "الرقم المرجعي", "المتوسط", "عدد التقييمات", "الطبي", "السلوكي", "المهاري", "الاجتماعي"])
    for p in per_beneficiary:
        writer.writerow([
            p["assessment__beneficiary__full_name"], p["assessment__beneficiary__ref_number"],
            round(p["avg_score"] or 0, 1), p["sessions"],
            round(p["avg_medical"] or 0, 1), round(p["avg_behavioral"] or 0, 1),
            round(p["avg_skill"] or 0, 1), round(p["avg_social"] or 0, 1),
        ])
    return response


def _export_period_excel(daily_stats, center_performance, overall, date_from, date_to):
    wb = Workbook()
    ws = wb.active
    ws.title = "الأداء اليومي"
    ws.sheet_view.rightToLeft = True
    ws.append(["التاريخ", "المتوسط", "عدد التقييمات", "تقدّم", "ثابت", "تراجع"])
    _style_header(ws)
    for d in daily_stats:
        ws.append([
            str(d["assessment__date"]),
            round(d["avg_score"] or 0, 1), d["count"],
            d["progressing"], d["stable"], d["regressing"],
        ])

    ws2 = wb.create_sheet("أداء المراكز")
    ws2.sheet_view.rightToLeft = True
    ws2.append(["المركز", "المحور", "متوسط الدرجة"])
    _style_header(ws2)
    for c in center_performance:
        ws2.append([c["name"], c["axis"], c["avg_score"]])

    ws3 = wb.create_sheet("ملخص")
    ws3.sheet_view.rightToLeft = True
    ws3.append(["الفترة", f"{date_from} إلى {date_to}"])
    ws3.append(["إجمالي التقييمات", overall.get("total", 0)])
    ws3.append(["المتوسط العام", round(overall.get("avg_total") or 0, 1)])

    return _make_excel_response(wb, f"تقرير_فترة_{date_from}_{date_to}.xlsx")


@require_perm("beneficiaries", "delete")
def beneficiary_data_delete(request, pk):
    b = get_object_or_404(Beneficiary, pk=pk)
    if request.method == "POST":
        DailyAssessment.objects.filter(beneficiary=b).delete()
        b.full_name = "محذوف"
        b.national_id = ""
        b.phone = ""
        b.emergency_contact = ""
        b.emergency_phone = ""
        b.address = ""
        b.admission_reason = ""
        b.notes = ""
        b.status = "discharged"
        if b.photo:
            b.photo.delete(save=False)
        b.save()
        b.admission_episodes.update(admission_reason="", discharge_reason="")
        from django.contrib import messages
        messages.success(request, "تم حذف بيانات المستفيد الشخصية بنجاح (حق الحذف)")
        return render(request, "reports/data_deleted.html", {"name": b.full_name})
    return render(request, "reports/data_delete_confirm.html", {"beneficiary": b})
