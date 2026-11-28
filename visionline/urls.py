from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard),
    path("api/v1/inspections/", views.inspections),
    path("api/v1/inspections/<uuid:key>/", views.detail),
    path("api/v1/inspections/<uuid:key>/image/", views.preview),
    path("api/v1/station/status/", views.status),
    path("api/v1/station/commands/", views.commands),
    path("api/v1/metrics/", views.metrics),
]
