from datetime import date

from django import forms
from .models import Beneficiary

MAX_PHOTO_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB


class BeneficiaryForm(forms.ModelForm):
    class Meta:
        model = Beneficiary
        fields = [
            "ref_number", "full_name", "gender", "date_of_birth",
            "national_id", "phone", "emergency_contact", "emergency_phone",
            "address", "admission_date", "admission_type", "beneficiary_type",
            "expected_discharge_date", "actual_discharge_date", "status",
            "is_extended", "extension_until",
            "admission_reason", "medical_history", "notes", "photo",
        ]
        widgets = {
            "ref_number": forms.TextInput(attrs={"class": "form-input"}),
            "full_name": forms.TextInput(attrs={"class": "form-input"}),
            "gender": forms.Select(attrs={"class": "form-select"}),
            "date_of_birth": forms.DateInput(attrs={"class": "form-input", "type": "date"}),
            "national_id": forms.TextInput(attrs={"class": "form-input"}),
            "phone": forms.TextInput(attrs={"class": "form-input"}),
            "emergency_contact": forms.TextInput(attrs={"class": "form-input"}),
            "emergency_phone": forms.TextInput(attrs={"class": "form-input"}),
            "address": forms.Textarea(attrs={"class": "form-input", "rows": 2}),
            "admission_date": forms.DateInput(attrs={"class": "form-input", "type": "date"}),
            "admission_type": forms.Select(attrs={"class": "form-select"}),
            "beneficiary_type": forms.Select(attrs={"class": "form-select"}),
            "expected_discharge_date": forms.DateInput(attrs={"class": "form-input", "type": "date"}),
            "actual_discharge_date": forms.DateInput(attrs={"class": "form-input", "type": "date"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "is_extended": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
            "extension_until": forms.DateInput(attrs={"class": "form-input", "type": "date"}),
            "admission_reason": forms.Textarea(attrs={"class": "form-input", "rows": 3}),
            "medical_history": forms.Textarea(attrs={"class": "form-input", "rows": 4}),
            "notes": forms.Textarea(attrs={"class": "form-input", "rows": 3}),
        }

    def clean_date_of_birth(self):
        dob = self.cleaned_data.get("date_of_birth")
        if dob and dob > date.today():
            raise forms.ValidationError("تاريخ الميلاد لا يمكن أن يكون بالمستقبل.")
        return dob

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if photo and hasattr(photo, "size") and photo.size > MAX_PHOTO_SIZE_BYTES:
            raise forms.ValidationError("حجم الصورة كبير جداً (الحد الأقصى 5 ميغابايت).")
        return photo

    def clean(self):
        cleaned = super().clean()
        admission_date = cleaned.get("admission_date")
        expected = cleaned.get("expected_discharge_date")
        actual = cleaned.get("actual_discharge_date")
        status = cleaned.get("status")
        is_extended = cleaned.get("is_extended")
        extension_until = cleaned.get("extension_until")

        if admission_date and expected and expected < admission_date:
            self.add_error("expected_discharge_date", "تاريخ الخروج المتوقع لا يمكن أن يكون قبل تاريخ الدخول.")
        if admission_date and actual and actual < admission_date:
            self.add_error("actual_discharge_date", "تاريخ الخروج الفعلي لا يمكن أن يكون قبل تاريخ الدخول.")

        # #1: changing status to "discharged" without recording when is a real data-
        # integrity gap (length-of-stay, occupancy, and re-admission logic all depend
        # on this date existing) — require it at the point of the status change.
        if status == "discharged" and not actual:
            self.add_error("actual_discharge_date", "تاريخ الخروج الفعلي مطلوب عند تغيير الحالة إلى \"خرج\".")

        # #2: an extension flag with no end date carries no real information (nobody
        # can tell how long the extension is, or when to revisit it) — require both
        # directions of the pairing, and make sure the new date is actually further
        # out than what was originally expected.
        if is_extended and not extension_until:
            self.add_error("extension_until", "يجب تحديد تاريخ نهاية التمديد عند تفعيل خيار التمديد.")
        if extension_until and not is_extended:
            self.add_error("is_extended", "فعّل خيار \"تمديد بقاء المستفيد\" عند تحديد تاريخ نهاية التمديد.")
        if expected and extension_until and extension_until <= expected:
            self.add_error("extension_until", "تاريخ نهاية التمديد يجب أن يكون بعد تاريخ الخروج المتوقع الأصلي.")

        return cleaned


class ReadmissionForm(forms.Form):
    """Starts a new admission for a beneficiary who was previously discharged/
    transferred. Deliberately only touches the fields a new admission needs —
    everything else (name, national ID, phone...) stays untouched on the
    existing Beneficiary row."""

    admission_date = forms.DateField(
        label="تاريخ الدخول الجديد",
        widget=forms.DateInput(attrs={"class": "form-input", "type": "date"}),
    )
    admission_type = forms.ChoiceField(
        label="نوع الدخول",
        choices=Beneficiary.ADMISSION_TYPE_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    expected_discharge_date = forms.DateField(
        label="تاريخ الخروج المتوقع",
        required=False,
        widget=forms.DateInput(attrs={"class": "form-input", "type": "date"}),
    )
    admission_reason = forms.CharField(
        label="سبب الدخول",
        required=False,
        widget=forms.Textarea(attrs={"class": "form-input", "rows": 3}),
    )

    def __init__(self, *args, beneficiary=None, **kwargs):
        self.beneficiary = beneficiary
        super().__init__(*args, **kwargs)

    def clean_admission_date(self):
        admission_date = self.cleaned_data["admission_date"]
        last_episode = self.beneficiary.admission_episodes.order_by("-actual_discharge_date").first()
        if last_episode and admission_date <= last_episode.actual_discharge_date:
            raise forms.ValidationError(
                f"تاريخ الدخول الجديد يجب أن يكون بعد تاريخ الخروج الفعلي السابق "
                f"({last_episode.actual_discharge_date:%Y-%m-%d})."
            )
        return admission_date

    def clean(self):
        cleaned = super().clean()
        admission_date = cleaned.get("admission_date")
        expected = cleaned.get("expected_discharge_date")
        if admission_date and expected and expected < admission_date:
            self.add_error("expected_discharge_date", "تاريخ الخروج المتوقع لا يمكن أن يكون قبل تاريخ الدخول.")
        return cleaned
