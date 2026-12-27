"""Run the VisionLine multi-condition industrial validation program (v1 vs v2)."""
from __future__ import annotations

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from visionline.validation_program import run_validation_program


class Command(BaseCommand):
    help = "Run multi-product, multi-condition industrial validation with strict split leakage checks."

    def add_arguments(self, parser):
        parser.add_argument("suite_dir", type=Path, help="Directory containing per-SKU train/calibration/validation/test splits.")
        parser.add_argument("--output", type=Path, default=None, help="Optional JSON report output path.")
        parser.add_argument(
            "--risk-profile",
            choices=["high_recall", "balanced", "low_fpr"],
            default="balanced",
            help="Operating risk profile for threshold selection.",
        )
        parser.add_argument(
            "--generate",
            action="store_true",
            help="Generate the MIT-licensed multi-condition industrial suite if not present.",
        )

    def handle(self, *args, **options):
        try:
            report = run_validation_program(
                options["suite_dir"],
                output_report=options["output"],
                risk_profile=options["risk_profile"],
                generate_if_missing=options["generate"],
            )
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from None

        summary = {
            "program": report["program"],
            "risk_profile": report["risk_profile"],
            "sku_count": report["sku_count"],
            "skus": [
                {
                    "sku": item["sku"],
                    "v2_vs_v1_test_delta": item["v2_vs_v1_test_delta"],
                    "v2_test_f1": item["protocols"]["roi-photometric-multiscale-grad/v2"]["test"]["f1"],
                    "v2_test_fpr": item["protocols"]["roi-photometric-multiscale-grad/v2"]["test"]["fpr"],
                    "v2_test_fnr": item["protocols"]["roi-photometric-multiscale-grad/v2"]["test"]["fnr"],
                }
                for item in report["skus"]
            ],
        }
        self.stdout.write(json.dumps(summary, indent=2))
