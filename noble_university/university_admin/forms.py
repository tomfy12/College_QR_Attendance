from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password

from academics.models import Course, Subject, Timetable
from accounts.models import Student


class AdminStudentForm(forms.Form):
    enrolment_number = forms.CharField(
        label="Enrolment Number",
        max_length=30,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. 240430011"}),
    )
    full_name = forms.CharField(
        label="Full Name",
        max_length=120,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Student full name"}),
    )
    email = forms.EmailField(
        label="Email Address",
        widget=forms.EmailInput(attrs={"class": "form-control", "placeholder": "student@example.com"}),
    )
    course = forms.ModelChoiceField(
        queryset=Course.objects.all(),
        required=False,
        empty_label="Unassigned",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    semester = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=8,
        widget=forms.NumberInput(
            attrs={"class": "form-control", "placeholder": "Leave blank if starting soon / unassigned"}
        ),
    )
    password = forms.CharField(
        label="Password",
        required=False,
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "placeholder": "Minimum 8 characters"}
        ),
    )
    is_active = forms.BooleanField(
        label="Account Active",
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    def __init__(self, *args, student=None, **kwargs):
        if student is None:
            raise ValueError("AdminStudentForm can only edit an existing student.")
        self.student = student
        super().__init__(*args, **kwargs)
        self.fields["enrolment_number"].initial = student.enrolment_number
        self.fields["full_name"].initial = student.full_name
        self.fields["email"].initial = student.user.email
        self.fields["course"].initial = student.course
        self.fields["semester"].initial = student.semester
        self.fields["is_active"].initial = student.user.is_active
        self.fields["password"].help_text = "Leave blank to keep existing password."

    def clean_enrolment_number(self):
        enrol = self.cleaned_data["enrolment_number"].strip().upper()
        student_qs = Student.objects.filter(enrolment_number__iexact=enrol)
        user_qs = User.objects.filter(username__iexact=enrol)
        if self.student is not None:
            student_qs = student_qs.exclude(pk=self.student.pk)
            user_qs = user_qs.exclude(pk=self.student.user_id)
        if student_qs.exists() or user_qs.exists():
            raise forms.ValidationError("This enrolment number is already in use.")
        return enrol

    def clean_full_name(self):
        return self.cleaned_data["full_name"].strip()

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        user_qs = User.objects.filter(email__iexact=email)
        if self.student is not None:
            user_qs = user_qs.exclude(pk=self.student.user_id)
        if user_qs.exists():
            raise forms.ValidationError("This email address is already registered.")
        return email

    def clean_password(self):
        password = self.cleaned_data.get("password") or ""
        if password:
            validate_password(password)
        elif self.student is None:
            raise forms.ValidationError("Password is required for a new student account.")
        return password


class AdminFacultyForm(forms.Form):
    username = forms.CharField(
        label="Username",
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. prof_sharma"}),
    )
    first_name = forms.CharField(
        label="First Name",
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    last_name = forms.CharField(
        label="Last Name",
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    email = forms.EmailField(
        label="Email Address",
        widget=forms.EmailInput(attrs={"class": "form-control"}),
    )
    password = forms.CharField(
        label="Password",
        required=False,
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "placeholder": "Minimum 8 characters"}
        ),
    )
    is_active = forms.BooleanField(
        label="Account Active",
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
    can_register_students = forms.BooleanField(
        label="Allow Faculty Student Registration",
        required=False,
        initial=False,
        help_text="Grants explicit permission to register new students from the Faculty Portal.",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    def __init__(self, *args, faculty_user=None, **kwargs):
        self.faculty_user = faculty_user
        super().__init__(*args, **kwargs)
        if faculty_user is not None:
            self.fields["username"].initial = faculty_user.username
            self.fields["first_name"].initial = faculty_user.first_name
            self.fields["last_name"].initial = faculty_user.last_name
            self.fields["email"].initial = faculty_user.email
            self.fields["is_active"].initial = faculty_user.is_active
            self.fields["can_register_students"].initial = (
                faculty_user.user_permissions.filter(
                    content_type__app_label="accounts", codename="add_student"
                ).exists()
            )
            self.fields["password"].help_text = "Leave blank to keep existing password."
        else:
            self.fields["password"].required = True

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        qs = User.objects.filter(username__iexact=username)
        if self.faculty_user is not None:
            qs = qs.exclude(pk=self.faculty_user.pk)
        if qs.exists():
            raise forms.ValidationError("This username is already taken.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        qs = User.objects.filter(email__iexact=email)
        if self.faculty_user is not None:
            qs = qs.exclude(pk=self.faculty_user.pk)
        if qs.exists():
            raise forms.ValidationError("This email address is already registered.")
        return email

    def clean_password(self):
        password = self.cleaned_data.get("password") or ""
        if password:
            validate_password(password)
        elif self.faculty_user is None:
            raise forms.ValidationError("Password is required for a new faculty account.")
        return password


class AdminCourseForm(forms.ModelForm):
    class Meta:
        model = Course
        fields = ("code", "name", "duration_years", "description")
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. BCA"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "duration_years": forms.NumberInput(attrs={"class": "form-control", "min": 1, "max": 6}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()


class AdminSubjectForm(forms.ModelForm):
    class Meta:
        model = Subject
        fields = ("course", "code", "name", "semester")
        widgets = {
            "course": forms.Select(attrs={"class": "form-select"}),
            "code": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. BCA601"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "semester": forms.NumberInput(attrs={"class": "form-control", "min": 1, "max": 10}),
        }

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()


class AdminTimetableForm(forms.ModelForm):
    class Meta:
        model = Timetable
        fields = ("subject", "day_of_week", "start_time", "end_time", "classroom")
        widgets = {
            "subject": forms.Select(attrs={"class": "form-select"}),
            "day_of_week": forms.Select(attrs={"class": "form-select"}),
            "start_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
            "end_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}),
            "classroom": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Lab 101"}),
        }

    def clean_classroom(self):
        return self.cleaned_data["classroom"].strip()
