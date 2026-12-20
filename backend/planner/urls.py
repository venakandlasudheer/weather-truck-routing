from django.urls import path

from . import views

urlpatterns = [
    path("health/", views.health),
    path("health/weather/", views.weather_health),
    path("geocode/", views.GeocodeView.as_view()),
    path("analyze/", views.AnalyzeView.as_view()),
    path("heatmap/", views.HeatmapView.as_view()),
]
