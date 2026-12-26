from django.contrib.auth.models import User
from django.db import models

BATCH_RULES = {
    "24": {
        "batch_year": 2024,
        "semester": 6,
        "status": "ACTIVE",
        "label": "Semester 6",
    },
    "25": {
        "batch_year": 2025,
        "semester": 4,
        "status": "ACTIVE",
        "label": "Semester 4",
    },
    "26": {
        "batch_year": 2026,
        "semester": 2,
        "status": "ACTIVE",
        "label": "Semester 2",
    },
    "27": {
        "batch_year": 2027,
        "semester": None,
        "status": "STARTING_SOON",
        "label": "Starting Soon – Your Batch",
    },
}


def get_batch_info(enrolment_number):
    cleaned = (enrolment_number or "").strip()
    if len(cleaned) < 2 or not cleaned[:2].isdigit():
        return None
    rule = BATCH_RULES.get(cleaned[:2])
    return dict(rule) if rule is not None else None


class Student(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="student_profile",
    )
    enrolment_number = models.CharField(max_length=30, unique=True)
    full_name = models.CharField(max_length=120)
    course = models.ForeignKey(
        "academics.Course",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="students",
    )
    semester = models.PositiveSmallIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["enrolment_number"]

    @property
    def admission_batch(self):
        info = get_batch_info(self.enrolment_number)
        return info["batch_year"] if info else None

    @property
    def academic_status(self):
        if self.course is None:
            return {
                "status": "UNASSIGNED",
                "batch_year": None,
                "semester": None,
                "label": "Not Assigned",
                "is_starting_soon": False,
            }

        info = get_batch_info(self.enrolment_number)
        batch_year = info["batch_year"] if info else None

        if info and info["status"] == "STARTING_SOON":
            return {
                "status": "STARTING_SOON",
                "batch_year": batch_year,
                "semester": None,
                "label": info["label"],
                "is_starting_soon": True,
            }

        if self.semester is not None:
            return {
                "status": "ACTIVE",
                "batch_year": batch_year,
                "semester": self.semester,
                "label": f"Semester {self.semester}",
                "is_starting_soon": False,
            }

        return {
            "status": "UNSPECIFIED",
            "batch_year": batch_year,
            "semester": None,
            "label": "Not specified",
            "is_starting_soon": False,
        }

    def __str__(self):
        return f"{self.full_name} ({self.enrolment_number})"


def sync_batch_semesters():
    updated = 0
    for student in Student.objects.filter(course__isnull=False):
        info = get_batch_info(student.enrolment_number)
        if info is None:
            continue
        target_semester = info["semester"]
        if student.semester != target_semester:
            student.semester = target_semester
            student.save(update_fields=["semester"])
            updated += 1
    return updated
