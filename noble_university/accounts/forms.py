from django import forms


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
