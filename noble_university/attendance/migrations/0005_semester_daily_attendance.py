import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models
from django.db.migrations.exceptions import IrreversibleError
from django.utils import timezone


def backfill_legacy_data(apps, schema_editor):
    QRSession = apps.get_model("attendance", "QRSession")
    Attendance = apps.get_model("attendance", "Attendance")

    sessions = list(QRSession.objects.select_related("subject").all())
    for session in sessions:
        if session.subject_id is not None:
            session.course_id = session.subject.course_id
            session.semester = session.subject.semester
        session.attendance_date = timezone.localdate(session.created_at)
    if sessions:
        QRSession.objects.bulk_update(
            sessions, ["course_id", "semester", "attendance_date"]
        )

    Attendance.objects.all().update(is_legacy_lecture=True)


def validate_rollback_safety(apps, schema_editor):
    """Halt rollback before schema changes if semester-wise (subject=NULL) sessions exist."""
    QRSession = apps.get_model("attendance", "QRSession")
    null_subject_qs = QRSession.objects.filter(subject__isnull=True)
    null_count = null_subject_qs.count()
    if null_count > 0:
        sample_ids = list(
            null_subject_qs.order_by("id").values_list("id", flat=True)[:5]
        )
        raise IrreversibleError(
            f"Cannot reverse attendance.0005_semester_daily_attendance: "
            f"{null_count} semester-wise QRSession record(s) have subject=NULL "
            f"(sample IDs: {sample_ids}), which violates the non-null QRSession.subject "
            f"constraint in attendance.0004. No QRSession or Attendance records were "
            f"modified or deleted, and no arbitrary subjects were assigned. To reverse "
            f"this migration safely, keep 0005 applied or explicitly archive/migrate those "
            f"semester-wise QRSession records outside this migration after taking a backup."
        )


class Migration(migrations.Migration):

    dependencies = [
        ("academics", "0002_timetable"),
        ("attendance", "0004_qrsession_session_code_hash"),
    ]

    operations = [
        migrations.AddField(
            model_name="qrsession",
            name="attendance_date",
            field=models.DateField(default=django.utils.timezone.localdate),
        ),
        migrations.AddField(
            model_name="qrsession",
            name="course",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="qr_sessions",
                to="academics.course",
            ),
        ),
        migrations.AddField(
            model_name="qrsession",
            name="semester",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="qrsession",
            name="subject",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="qr_sessions",
                to="academics.subject",
            ),
        ),
        migrations.AddField(
            model_name="attendance",
            name="is_legacy_lecture",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(backfill_legacy_data, migrations.RunPython.noop),
        migrations.AddIndex(
            model_name="qrsession",
            index=models.Index(
                fields=["course", "semester", "is_active", "expires_at"],
                name="qr_course_sem_active_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="attendance",
            index=models.Index(fields=["date"], name="att_date_idx"),
        ),
        migrations.AddIndex(
            model_name="attendance",
            index=models.Index(
                fields=["student", "date"], name="att_student_date_idx"
            ),
        ),
        migrations.AddConstraint(
            model_name="attendance",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_legacy_lecture", False)),
                fields=("student", "date"),
                name="unique_student_daily_attendance",
            ),
        ),
        # Placed last so rollback validates QRSession.subject before any drops or alters.
        migrations.RunPython(migrations.RunPython.noop, validate_rollback_safety),
    ]
