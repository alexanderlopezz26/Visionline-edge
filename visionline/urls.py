from django.urls import path

from . import replays, reviews, views

urlpatterns = [
    path("", views.dashboard),
    path("replays/", replays.history, name="replay-list"),
    path("replays/<uuid:key>/", replays.detail, name="replay-detail"),
    path("review/", reviews.queue, name="review-queue"),
    path("review/<uuid:key>/", reviews.detail, name="review-detail"),
    path("api/v1/inspections/", views.inspections),
    path("api/v1/inspections/<uuid:key>/", views.detail),
    path("api/v1/inspections/<uuid:key>/image/", views.preview, name="inspection-preview"),
    path("api/v1/station/status/", views.status),
    path("api/v1/station/inputs/", views.inputs),
    path("api/v1/station/commands/", views.commands),
    path("api/v1/metrics/", views.metrics),
]
