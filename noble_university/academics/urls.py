from django.urls import path

from . import views

app_name = "academics"

urlpatterns = [
    path("timetable/", views.timetable_view, name="timetable"),
    path("course/", views.course_view, name="course"),
    path("contact/", views.contact_view, name="contact"),
    path("about/", views.about_view, name="about"),
]
