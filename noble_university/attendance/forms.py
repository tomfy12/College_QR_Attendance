from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password

from academics.models import Course
from accounts.models import BATCH_RULES, Student


def _build_batch_choices():
    choices = [("", "Select admission batch...")]
    for prefix, rule in sorted(BATCH_RULES.items()):
        if rule["semester"] is not None:
            label = f"{rule['batch_year']} Batch (Prefix {prefix} – Semester {rule['semester']})"
        else:
            label = f"{rule['batch_year']} Batch (Prefix {prefix} – Starting Soon)"
        choices.append((prefix, label))
    return choices


def _build_semester_choices():
    choices = [("", "Not Applicable (Starting Soon Batch)")]
    for sem in range(1, 9):
        choices.append((str(sem), f"Semester {sem}"))
    return choices


class FacultyStudentRegistrationForm(forms.Form):
    full_name = forms.CharField(
        label="Student Full Name",
        max_length=120,
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "e.g. Aarav Patel"}
        ),
    )
    email = forms.EmailField(
        label="Email Address",
        widget=forms.EmailInput(
            attrs={"class": "form-control", "placeholder": "student@example.com"}
        ),
    )
    enrolment_number = forms.CharField(
        label="Enrolment Number",
        max_length=30,
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "e.g. 240430011"}
        ),
    )
    course = forms.ModelChoiceField(
        label="Course",
        queryset=Course.objects.order_by("code"),
        empty_label="Select course...",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    batch = forms.ChoiceField(
        label="Admission Batch",
        choices=_build_batch_choices,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    semester = forms.ChoiceField(
        label="Semester",
        required=False,
        choices=_build_semester_choices,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    student_password = forms.CharField(
        label="Student Account Password",
        widget=forms.PasswordInput(
            attrs={
                "id": "id_student_password",
                "class": "form-control",
                "placeholder": "Create student login password",
                "autocomplete": "new-password",
            }
        ),
    )
    confirm_student_password = forms.CharField(
        label="Confirm Student Password",
        widget=forms.PasswordInput(
            attrs={
                "id": "id_confirm_student_password",
                "class": "form-control",
                "placeholder": "Re-enter student password",
                "autocomplete": "new-password",
            }
        ),
    )
    faculty_password = forms.CharField(
        label="Your Faculty Password (Confirmation)",
        widget=forms.PasswordInput(
            attrs={
                "id": "id_faculty_password",
                "class": "form-control",
                "placeholder": "Enter your own faculty password to authorize",
                "autocomplete": "current-password",
            }
        ),
    )

    def __init__(self, *args, faculty_user=None, **kwargs):
        self.faculty_user = faculty_user
        super().__init__(*args, **kwargs)

    def clean_full_name(self):
        value = self.cleaned_data["full_name"].strip()
        if not value:
            raise forms.ValidationError("Student full name is required.")
        return value

    def clean_enrolment_number(self):
        enrol = self.cleaned_data["enrolment_number"].strip().upper()
        if (
            Student.objects.filter(enrolment_number__iexact=enrol).exists()
            or User.objects.filter(username__iexact=enrol).exists()
        ):
            raise forms.ValidationError("This enrolment number is already registered.")
        return enrol

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("This email address is already registered.")
        return email

    def clean_semester(self):
        raw = (self.cleaned_data.get("semester") or "").strip()
        if not raw:
            return None
        try:
            return int(raw)
        except ValueError:
            raise forms.ValidationError("Please select a valid semester.")

    def clean_student_password(self):
        password = self.cleaned_data.get("student_password") or ""
        if password:
            validate_password(password)
        return password

    def clean(self):
        cleaned_data = super().clean()

        student_pw = cleaned_data.get("student_password")
        confirm_pw = cleaned_data.get("confirm_student_password")
        if student_pw and confirm_pw and student_pw != confirm_pw:
            self.add_error("confirm_student_password", "Student passwords do not match.")

        batch = cleaned_data.get("batch")
        enrol = cleaned_data.get("enrolment_number")
        semester = cleaned_data.get("semester")

        if batch:
            rule = BATCH_RULES.get(batch)
            if rule is None:
                self.add_error("batch", "Please select a valid admission batch.")
            else:
                if enrol and not enrol.startswith(batch):
                    self.add_error(
                        "enrolment_number",
                        f"Enrolment number for the {rule['batch_year']} batch must start with '{batch}'.",
                    )
                expected_sem = rule["semester"]
                if expected_sem is None:
                    if semester is not None:
                        self.add_error(
                            "semester",
                            f"{rule['batch_year']} batch is marked 'Starting Soon' and cannot have an active semester.",
                        )
                elif semester != expected_sem:
                    self.add_error(
                        "semester",
                        f"{rule['batch_year']} batch students must be assigned to Semester {expected_sem}.",
                    )

        faculty_password = cleaned_data.get("faculty_password") or ""
        if (
            self.faculty_user is None
            or not self.faculty_user.is_authenticated
            or not self.faculty_user.check_password(faculty_password)
        ):
            self.add_error(
                "faculty_password",
                "Incorrect faculty password. Student registration was rejected.",
            )

        return cleaned_data
