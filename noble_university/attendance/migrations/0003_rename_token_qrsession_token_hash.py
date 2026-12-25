import hashlib
import re

from django.db import migrations, models


def hash_existing_tokens(apps, schema_editor):
    QRSession = apps.get_model("attendance", "QRSession")
    hex64_pattern = re.compile(r"^[0-9a-f]{64}$")
    for session in QRSession.objects.all():
        if not hex64_pattern.match(session.token_hash or ""):
            session.token_hash = hashlib.sha256(
                session.token_hash.encode("utf-8")
            ).hexdigest()
            session.save(update_fields=["token_hash"])


class Migration(migrations.Migration):

    dependencies = [
        ("attendance", "0002_attendance_subject_qrsession_attendance_session_and_more"),
    ]

    operations = [
        migrations.RenameField(
            model_name="qrsession",
            old_name="token",
            new_name="token_hash",
        ),
        migrations.RunPython(hash_existing_tokens, migrations.RunPython.noop),
    ]
