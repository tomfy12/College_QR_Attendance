from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone

from academics.models import Course, Subject
from accounts.models import Student


class QRSession(models.Model):
    course = models.ForeignKey(
        Course,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="qr_sessions",
    )
    semester = models.PositiveSmallIntegerField(null=True, blank=True)
    subject = models.ForeignKey(
        Subject,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="qr_sessions",
    )
    attendance_date = models.DateField(default=timezone.localdate)
    created_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="created_qr_sessions",
    )
    token_hash = models.CharField(max_length=64, unique=True)
    session_code_hash = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["course", "semester", "is_active", "expires_at"],
                name="qr_course_sem_active_idx",
            )
        ]

    @property
    def target_course(self):
        if self.course is not None:
            return self.course
        return self.subject.course if self.subject is not None else None

    @property
    def target_semester(self):
        if self.semester is not None:
            return self.semester
        return self.subject.semester if self.subject is not None else None

    @property
    def display_label(self):
        course = self.target_course
        sem = self.target_semester
        if self.subject is not None:
            return f"{self.subject.code} – {self.subject.name} (Sem {self.subject.semester})"
        if course is not None and sem is not None:
            return f"{course.code} – Semester {sem}"
        if sem is not None:
            return f"Semester {sem}"
        return "Attendance Session"

    def is_valid(self):
        return self.is_active and timezone.now() <= self.expires_at

    def __str__(self):
        return f"{self.display_label} ({self.created_at:%d %b %Y %H:%M})"


class Attendance(models.Model):
    STATUS_PRESENT = "PRESENT"
    STATUS_ABSENT = "ABSENT"
    STATUS_CHOICES = [
        (STATUS_PRESENT, "Present"),
        (STATUS_ABSENT, "Absent"),
    ]

    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name="attendance_records",
    )
    subject = models.ForeignKey(
        Subject,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="attendance_records",
    )
    session = models.ForeignKey(
        QRSession,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="attendance_records",
    )
    date = models.DateField()
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default=STATUS_PRESENT,
    )
    is_legacy_lecture = models.BooleanField(default=False)
    remarks = models.CharField(max_length=120, blank=True)
    marked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-marked_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "session"],
                condition=models.Q(session__isnull=False),
                name="unique_student_qr_session",
            ),
            models.UniqueConstraint(
                fields=["student", "date"],
                condition=models.Q(is_legacy_lecture=False),
                name="unique_student_daily_attendance",
            ),
        ]
        indexes = [
            models.Index(fields=["date"], name="att_date_idx"),
            models.Index(fields=["student", "date"], name="att_student_date_idx"),
        ]

    def __str__(self):
        return f"{self.student.enrolment_number} - {self.date} ({self.status})"
