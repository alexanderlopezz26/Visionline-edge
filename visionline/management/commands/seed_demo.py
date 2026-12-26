"""Idempotent web/container demo asset and plant recipe seeder."""
from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand

from visionline import cluster, plant_ops


class Command(BaseCommand):
    help = "Ensure demo replay assets and default plant recipe exist idempotently."

    def handle(self, *args, **options):
        replay_dir, model_path = cluster.ensure_demo_assets(settings.BASE_DIR)
        plant, recipe = plant_ops.ensure_default_plant_and_recipe()
        self.stdout.write(
            self.style.SUCCESS(
                f"VisionLine demo ready: plant={plant.plant_name}, recipe={recipe.name}, "
                f"replay={replay_dir}, model={model_path}"
            )
        )
