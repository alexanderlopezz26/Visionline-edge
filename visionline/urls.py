from django.urls import path

from . import plant_views, remote_auth_views, replays, reviews, views

urlpatterns = [
    path("", views.dashboard),
    path("plant/", plant_views.studio, name="plant-studio"),
    path("healthz/", remote_auth_views.healthz, name="healthz"),
    path("api/v1/ui-preferences/", remote_auth_views.ui_preferences, name="api-ui-preferences"),
    path("remote-auth/", remote_auth_views.remote_auth, name="remote-auth"),
    path("remote-auth/logout/", remote_auth_views.remote_logout, name="remote-logout"),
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
    path("api/v1/plant/overview/", plant_views.overview, name="api-plant-overview"),
    path("api/v1/plant/profiles/", plant_views.profiles, name="api-plant-profiles"),
    path("api/v1/plant/recipes/", plant_views.recipes, name="api-plant-recipes"),
    path("api/v1/plant/recipes/<uuid:key>/activate/", plant_views.recipe_activate, name="api-recipe-activate"),
    path("api/v1/plant/recipes/<uuid:key>/duplicate/", plant_views.recipe_duplicate, name="api-recipe-duplicate"),
    path("api/v1/plant/recipes/<uuid:key>/zones/", plant_views.recipe_zones, name="api-recipe-zones"),
    path("api/v1/plant/recipes/<uuid:key>/train/", plant_views.recipe_train, name="api-recipe-train"),
    path("api/v1/plant/models/<uuid:key>/deploy/", plant_views.model_deploy, name="api-model-deploy"),
    path("api/v1/plant/recipes/<uuid:key>/rollback/", plant_views.recipe_rollback, name="api-recipe-rollback"),
    path("api/v1/plant/reference-image/", plant_views.reference_image, name="api-plant-reference-image"),
    path("api/v1/plant/drift/", plant_views.drift_report, name="api-plant-drift"),
]
