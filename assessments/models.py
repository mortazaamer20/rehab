from django.db import models
from django.conf import settings


class DailyAssessment(models.Model):
    """مُجمِّع التقييم اليومي لمستفيد واحد في يوم واحد.

    يُنشأ تلقائياً عند أول إدخال لأي نشاط، ويُجمِّع سجلات الأنشطة والعيادات
    التي يدخلها مسؤولو الأنشطة كلٌّ على حدة. الحالة العامة (الحضور/المزاج/...)
    صارت تُسجَّل لكل نشاط داخل ActivityRecord.
    """
    beneficiary = models.ForeignKey(
        "beneficiaries.Beneficiary", on_delete=models.CASCADE,
        verbose_name="المستفيد", related_name="daily_assessments"
    )
    date = models.DateField("التاريخ")
    notes = models.TextField("ملاحظات عامة", blank=True)

    assessed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        verbose_name="أنشأه", related_name="daily_assessments"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "تقييم يومي"
        verbose_name_plural = "التقييمات اليومية"
        unique_together = ("beneficiary", "date")
        ordering = ["-date"]

    def __str__(self):
        return f"{self.beneficiary} - {self.date}"

    @property
    def behavioral_score(self):
        """متوسط درجات الحالة العامة عبر كل سجلات الأنشطة لهذا اليوم."""
        vals = [r.behavioral_score for r in self.activity_records.all() if r.behavioral_score is not None]
        return round(sum(vals) / len(vals), 2) if vals else 0.0


class ActivityRecord(models.Model):
    assessment = models.ForeignKey(
        DailyAssessment, on_delete=models.CASCADE,
        verbose_name="التقييم اليومي", related_name="activity_records"
    )
    activity = models.ForeignKey(
        "centers.Activity", on_delete=models.CASCADE,
        verbose_name="النشاط", related_name="records"
    )
    data = models.JSONField("البيانات", default=dict)
    general_data = models.JSONField("بيانات الحالة العامة", default=dict, blank=True)
    score = models.FloatField("الدرجة", default=0)
    max_score = models.FloatField("الدرجة القصوى", default=100)
    behavioral_score = models.FloatField("درجة الحالة العامة", default=0)
    notes = models.TextField("ملاحظات", blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        verbose_name="المسجّل"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "سجل نشاط"
        verbose_name_plural = "سجلات الأنشطة"
        unique_together = ("assessment", "activity")

    def __str__(self):
        return f"{self.assessment.beneficiary} - {self.activity.name} - {self.assessment.date}"

    @property
    def percentage(self):
        if not self.max_score:
            return 0.0
        try:
            return min((self.score / self.max_score) * 100, 100.0)
        except Exception:
            return 0.0


class ClinicRecord(models.Model):
    assessment = models.ForeignKey(
        DailyAssessment, on_delete=models.CASCADE,
        verbose_name="التقييم اليومي", related_name="clinic_records"
    )
    clinic = models.ForeignKey(
        "centers.Clinic", on_delete=models.CASCADE,
        verbose_name="العيادة", related_name="records"
    )
    data = models.JSONField("البيانات", default=dict)
    score = models.FloatField("الدرجة", default=0)
    max_score = models.FloatField("الدرجة القصوى", default=100)
    notes = models.TextField("ملاحظات", blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        verbose_name="المسجّل"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "سجل عيادة"
        verbose_name_plural = "سجلات العيادات"
        unique_together = ("assessment", "clinic")

    def __str__(self):
        return f"{self.assessment.beneficiary} - {self.clinic.name} - {self.assessment.date}"

    @property
    def percentage(self):
        if not self.max_score:
            return 0.0
        try:
            return min((self.score / self.max_score) * 100, 100.0)
        except Exception:
            return 0.0


def activity_record_percentage(rec):
    """Percentage contribution of a single ActivityRecord, or None if it should be
    excluded from any average (excused absence) — the same rule
    RehabilitationIndex.calculate() uses, kept here as the single source of truth
    so other code (e.g. reports) doesn't reimplement and silently diverge from it."""
    attendance = (rec.general_data or {}).get("attendance", "")
    if attendance and "بعذر" in attendance:
        return None
    return min(rec.percentage, 100.0)


def activity_record_percentages(activity_records):
    """List of percentages from ActivityRecord rows, skipping excused absences."""
    return [p for p in (activity_record_percentage(rec) for rec in activity_records) if p is not None]


def clinic_record_percentage(rec):
    """Percentage contribution of a single ClinicRecord (no attendance/excused
    concept for clinics)."""
    return min(rec.percentage, 100.0)


def clinic_record_percentages(clinic_records):
    """List of percentages from ClinicRecord rows."""
    return [clinic_record_percentage(rec) for rec in clinic_records]


def _weighted_center_average(center_samples, center_weights):
    """Average each center's own samples, then combine centers sharing an axis by
    Center.weight. Falls back to a plain average across centers when the
    weights-with-data sum to zero or less — covers Center.weight's default/unset
    value of 0, so installations that haven't set real weights yet keep today's
    equal-weighting behavior. Returns None when there are no samples at all."""
    center_avgs = {cid: sum(vals) / len(vals) for cid, vals in center_samples.items() if vals}
    if not center_avgs:
        return None
    weights = {cid: max(center_weights.get(cid) or 0.0, 0.0) for cid in center_avgs}
    total_weight = sum(weights.values())
    if total_weight <= 0:
        return sum(center_avgs.values()) / len(center_avgs)
    return sum(center_avgs[cid] * weights[cid] for cid in center_avgs) / total_weight


class RehabilitationIndex(models.Model):
    STATUS_CHOICES = [
        ("progressing", "تقدّم مستقر"),
        ("stable", "ثابت"),
        ("regressing", "تراجع يحتاج تدخّل"),
    ]

    assessment = models.OneToOneField(
        DailyAssessment, on_delete=models.CASCADE,
        verbose_name="التقييم اليومي", related_name="rehab_index"
    )
    medical_psychological_score = models.FloatField("الطبي والنفسي", default=0)
    behavioral_score = models.FloatField("السلوكي والانضباطي", default=0)
    skill_technical_score = models.FloatField("المهاري والتقني", default=0)
    social_spiritual_score = models.FloatField("الاجتماعي والروحي", default=0)

    medical_weight = models.FloatField("وزن الطبي", default=40)
    behavioral_weight = models.FloatField("وزن السلوكي", default=20)
    skill_weight = models.FloatField("وزن المهاري", default=20)
    social_weight = models.FloatField("وزن الاجتماعي", default=20)

    total_score = models.FloatField("المؤشر الكلي", default=0)
    status = models.CharField("الحالة", max_length=20, choices=STATUS_CHOICES, default="stable")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "مؤشر التأهيل"
        verbose_name_plural = "مؤشرات التأهيل"

    def __str__(self):
        return f"{self.assessment.beneficiary} - {self.assessment.date} - {self.total_score}%"

    def calculate(self):
        activity_records = self.assessment.activity_records.select_related("activity__center")
        clinic_records = self.assessment.clinic_records.select_related("clinic__center")

        # axis -> {center_id: [percentages]} — samples bucketed per center so centers
        # sharing an axis can be combined by Center.weight instead of pooled flat.
        axis_center_samples = {
            "medical_psychological": {},
            "behavioral": {},
            "skill_technical": {},
            "social_spiritual": {},
        }
        center_weights = {}
        # الحالة العامة لكل جلسة (حضور/مزاج/...) — لا ترتبط بمركز واحد، فتُستثنى من
        # الترجيح حسب وزن المركز وتُحسب كمصدر مستقل للمحور السلوكي.
        behavioral_conduct_samples = []

        for rec in activity_records:
            attendance = (rec.general_data or {}).get("attendance", "")
            # #12: Excused absence — don't penalize (skip entirely from calculation)
            if attendance and "بعذر" in attendance:
                continue
            center = rec.activity.center
            if center.axis in axis_center_samples:
                axis_center_samples[center.axis].setdefault(center.pk, []).append(min(rec.percentage, 100.0))
                center_weights[center.pk] = center.weight
            # Unexcused absence sets behavioral_score=0 explicitly — include it so
            # it penalizes the axis. Skip only when there is genuinely no general data.
            attendance_is_unexcused = attendance and "بدون عذر" in attendance
            if attendance_is_unexcused or rec.behavioral_score:
                behavioral_conduct_samples.append(min(float(rec.behavioral_score), 100.0))

        for rec in clinic_records:
            center = rec.clinic.center
            if center.axis in axis_center_samples:
                axis_center_samples[center.axis].setdefault(center.pk, []).append(min(rec.percentage, 100.0))
                center_weights[center.pk] = center.weight

        def axis_avg(axis_key):
            result = _weighted_center_average(axis_center_samples[axis_key], center_weights)
            return result if result is not None else 0.0

        self.medical_psychological_score = round(axis_avg("medical_psychological"), 2)
        self.skill_technical_score = round(axis_avg("skill_technical"), 2)
        self.social_spiritual_score = round(axis_avg("social_spiritual"), 2)

        # المحور السلوكي: مزيج بوزن متساوٍ بين (أ) مراكز مخصّصة لهذا المحور — موزونة
        # فيما بينها بنفس منطق باقي المحاور — و(ب) الحالة العامة لكل الجلسات عبر كل
        # الأنشطة (غير مرتبطة بمركز واحد). هذا يمنع كثرة الجلسات اليومية من طغيانها
        # على نشاط سلوكي مخصص واحد، أو العكس. إذا غاب أحد المصدرين، يُعتمد الآخر وحده.
        behavioral_center_avg = _weighted_center_average(axis_center_samples["behavioral"], center_weights)
        behavioral_conduct_avg = (
            sum(behavioral_conduct_samples) / len(behavioral_conduct_samples)
            if behavioral_conduct_samples else None
        )
        if behavioral_center_avg is not None and behavioral_conduct_avg is not None:
            behavioral = (behavioral_center_avg + behavioral_conduct_avg) / 2.0
        elif behavioral_center_avg is not None:
            behavioral = behavioral_center_avg
        elif behavioral_conduct_avg is not None:
            behavioral = behavioral_conduct_avg
        else:
            behavioral = 0.0
        self.behavioral_score = round(behavioral, 2)

        total = (
            self.medical_psychological_score * self.medical_weight / 100 +
            self.behavioral_score * self.behavioral_weight / 100 +
            self.skill_technical_score * self.skill_weight / 100 +
            self.social_spiritual_score * self.social_weight / 100
        )
        self.total_score = round(total, 2)

        if self.total_score >= 60:
            self.status = "progressing"
        elif self.total_score >= 40:
            self.status = "stable"
        else:
            self.status = "regressing"

        self.save()


class AssessmentAuditLog(models.Model):
    ACTION_CHOICES = [
        ("created", "أُنشئ"),
        ("edited", "عُدِّل"),
        ("deleted", "حُذف"),
    ]

    assessment = models.ForeignKey(
        DailyAssessment, on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name="التقييم", related_name="audit_logs"
    )
    beneficiary_name = models.CharField("اسم المستفيد", max_length=200)
    assessment_date = models.DateField("تاريخ التقييم")
    action = models.CharField("الإجراء", max_length=20, choices=ACTION_CHOICES)
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        verbose_name="بواسطة", related_name="audit_logs"
    )
    timestamp = models.DateTimeField("وقت الإجراء", auto_now_add=True)
    detail = models.TextField("تفاصيل", blank=True)

    class Meta:
        verbose_name = "سجل تدقيق"
        verbose_name_plural = "سجل التدقيق"
        ordering = ["-timestamp"]

    def __str__(self):
        return f"{self.beneficiary_name} - {self.get_action_display()} - {self.timestamp:%Y/%m/%d %H:%M}"
