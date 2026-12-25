from django.db import OperationalError, connection
from django.shortcuts import render


def home(request):
    db_connected = False
    db_error = ""
    try:
        connection.ensure_connection()
        db_connected = True
    except OperationalError as exc:
        db_error = str(exc)

    return render(
        request,
        "home.html",
        {
            "db_connected": db_connected,
            "db_error": db_error,
        },
    )
