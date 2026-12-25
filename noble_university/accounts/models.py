from django.contrib.auth.models import User
from django.db import models


class Student(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="student_profile",
    )
    enrolment_number = models.CharField(max_length=30, unique=True)
    full_name = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["enrolment_number"]

    def __str__(self):
        return f"{self.full_name} ({self.enrolment_number})"
