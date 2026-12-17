from django.urls import path

from . import views

app_name = "routing"
urlpatterns = [
    path("", views.planner, name="planner"),
    path("optimize/", views.optimize_trip, name="optimize"),
]
