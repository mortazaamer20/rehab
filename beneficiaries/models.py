from django.db import models
from django.conf import settings


class Beneficiary(models.Model):
    GENDER_CHOICES = [
        ("male", "ذكر"),
        ("female", "أنثى"),
    ]
    STATUS_CHOICES = [
        ("active", "نشط"),
        ("discharged", "خرج"),
        ("suspended", "معلّق"),
        ("transferred", "محوّل"),
    ]
    ADMISSION_TYPE_CHOICES = [
        ("inpatient", "رقود"),
        ("outpatient", "خارجي"),
    ]
    BENEFICIARY_TYPE_CHOICES = [
        ("civilian", "مدني"),
        ("military", "عسكري"),
    ]

    ref_number = models.CharField("الرقم المرجعي", max_length=50, unique=True)
    full_name = models.CharField("الاسم الكامل", max_length=300)
    gender = models.CharField("الجنس", max_length=10, choices=GENDER_CHOICES)
    date_of_birth = models.DateField("تاريخ الميلاد")
    national_id = models.CharField("رقم الهوية", max_length=50, blank=True)
    phone = models.CharField("رقم الهاتف", max_length=20, blank=True)
    emergency_contact = models.CharField("جهة اتصال الطوارئ", max_length=200, blank=True)
    emergency_phone = models.CharField("هاتف الطوارئ", max_length=20)
    address = models.TextField("العنوان", blank=True)

    admission_date = models.DateField("تاريخ الدخول")
    admission_type = models.CharField(
        "نوع الدخول", max_length=20, choices=ADMISSION_TYPE_CHOICES, default="inpatient"
    )
    beneficiary_type = models.CharField(
        "نوع المستفيد", max_length=20, choices=BENEFICIARY_TYPE_CHOICES, default="civilian"
    )
    expected_discharge_date = models.DateField("تاريخ الخروج المتوقع", null=True, blank=True)
    actual_discharge_date = models.DateField("تاريخ الخروج الفعلي", null=True, blank=True)
    status = models.CharField("الحالة", max_length=20, choices=STATUS_CHOICES, default="active")
    is_extended = models.BooleanField("تمديد بقاء المستفيد", default=False, blank=True)
    extension_until = models.DateField("تاريخ نهاية التمديد", null=True, blank=True)
    admission_reason = models.TextField("سبب الدخول", blank=True)
    medical_history = models.TextField("التاريخ المرضي", blank=True)
    notes = models.TextField("ملاحظات", blank=True)

    photo = models.ImageField("الصورة الشخصية", upload_to="beneficiaries/photos/", blank=True)
    enrolled_activities = models.ManyToManyField(
        "centers.Activity",
        blank=True,
        related_name="enrolled_beneficiaries",
        verbose_name="الأنشطة المعتمدة",
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        verbose_name="أنشئ بواسطة", related_name="created_beneficiaries"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "مستفيد"
        verbose_name_plural = "المستفيدون"
        ordering = ["-admission_date", "full_name"]

    def __str__(self):
        return f"{self.ref_number} - {self.full_name}"

    @property
    def age(self):
        from datetime import date
        today = date.today()
        return today.year - self.date_of_birth.year - (
            (today.month, today.day) < (self.date_of_birth.month, self.date_of_birth.day)
        )

    @property
    def extension_expired(self):
        """True when a marked extension has run past its own end date and still
        needs the admin's attention (extend again, or clear the flag)."""
        from datetime import date
        return bool(self.is_extended and self.extension_until and self.extension_until < date.today())


class AdmissionEpisode(models.Model):
    """Archived record of a closed admission, created automatically whenever a
    beneficiary's status transitions to discharged/transferred. Lets a
    beneficiary be re-admitted later while keeping their prior stay as history,
    without needing a direct FK from DailyAssessment (episode membership is
    derived from the admission/discharge date range instead)."""

    beneficiary = models.ForeignKey(
        Beneficiary, on_delete=models.CASCADE,
        verbose_name="المستفيد", related_name="admission_episodes"
    )
    admission_date = models.DateField("تاريخ الدخول")
    admission_type = models.CharField(
        "نوع الدخول", max_length=20, choices=Beneficiary.ADMISSION_TYPE_CHOICES
    )
    expected_discharge_date = models.DateField("تاريخ الخروج المتوقع", null=True, blank=True)
    actual_discharge_date = models.DateField("تاريخ الخروج الفعلي")
    status_at_close = models.CharField(
        "الحالة عند الإغلاق", max_length=20, choices=Beneficiary.STATUS_CHOICES
    )
    admission_reason = models.TextField("سبب الدخول", blank=True)
    discharge_reason = models.TextField("سبب الخروج / ملاحظات الإغلاق", blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        verbose_name="أُغلقت بواسطة", related_name="closed_admission_episodes"
    )
    closed_at = models.DateTimeField("تاريخ الإغلاق", auto_now_add=True)

    class Meta:
        verbose_name = "دورة دخول سابقة"
        verbose_name_plural = "دورات الدخول السابقة"
        ordering = ["-admission_date"]

    def __str__(self):
        return f"{self.beneficiary.ref_number} - {self.admission_date} → {self.actual_discharge_date}"

    @property
    def assessments(self):
        """Assessments belonging to this episode specifically, derived from its
        own admission/discharge date range rather than a direct link."""
        return self.beneficiary.daily_assessments.filter(
            date__gte=self.admission_date, date__lte=self.actual_discharge_date
        )

    @property
    def avg_score(self):
        from django.db.models import Avg
        result = self.assessments.aggregate(avg=Avg("rehab_index__total_score"))["avg"]
        return round(result, 1) if result is not None else None
