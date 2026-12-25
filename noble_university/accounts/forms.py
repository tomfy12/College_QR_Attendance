from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password

from .models import Student


class StudentSignUpForm(forms.Form):
    full_name = forms.CharField(
        label="Full Name",
        max_length=120,
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "Enter your full name"}
        ),
    )
    enrolment_number = forms.CharField(
        label="Enrolment Number",
        max_length=30,
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "e.g. NU2024BCA001"}
        ),
    )
    email = forms.EmailField(
        label="Email Address",
        widget=forms.EmailInput(
            attrs={"class": "form-control", "placeholder": "student@example.com"}
        ),
    )
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "placeholder": "Create a password"}
        ),
    )
    confirm_password = forms.CharField(
        label="Confirm Password",
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "placeholder": "Re-enter password"}
        ),
    )

    def clean_full_name(self):
        return self.cleaned_data["full_name"].strip()

    def clean_enrolment_number(self):
        enrolment = self.cleaned_data["enrolment_number"].strip().upper()
        if (
            Student.objects.filter(enrolment_number__iexact=enrolment).exists()
            or User.objects.filter(username__iexact=enrolment).exists()
        ):
            raise forms.ValidationError("This enrolment number is already registered.")
        return enrolment

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("This email address is already registered.")
        return email

    def clean_password(self):
        password = self.cleaned_data.get("password")
        if password:
            validate_password(password)
        return password

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        confirm_password = cleaned_data.get("confirm_password")
        if password and confirm_password and password != confirm_password:
            self.add_error("confirm_password", "Passwords do not match.")
        return cleaned_data


class StudentLoginForm(forms.Form):
    enrolment_number = forms.CharField(
        label="Enrolment Number",
        max_length=30,
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "Enter enrolment number"}
        ),
    )
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "placeholder": "Enter password"}
        ),
    )

    def clean_enrolment_number(self):
        return self.cleaned_data["enrolment_number"].strip().upper()
