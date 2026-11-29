import json
import os
import platform
import time
import uuid
from pathlib import Path

import numpy as np
from django.core.management.base import BaseCommand, CommandError
from django.test import Client
from PIL import __version__ as pillow_version

from visionline.dataset import write_json
from visionline.station import files

COMMANDS = "/api/v1/station/commands/"
INSPECTIONS = "/api/v1/inspections/"


class Command(BaseCommand):
    help = "Measure local Django request, inference, persistence, and simulator performance."

    def add_arguments(self, parser):
        parser.add_argument("report", type=Path)
        parser.add_argument("--samples", type=int, default=100)
        parser.add_argument("--warmup", type=int, default=10)

    def handle(self, *args, **options):
        client = Client(HTTP_HOST="localhost", enforce_csrf_checks=True)
        response = client.get("/")
        csrf = response.cookies["csrftoken"].value

        def post(url, payload):
            response = client.post(url, payload, content_type="application/json", HTTP_X_CSRFTOKEN=csrf)
            if response.status_code >= 300:
                raise CommandError(f"{url} returned {response.status_code}")
            return response.json()

        def set_mode(mode):
            post(COMMANDS, {"action": "mode", "mode": mode})

        def submit(index):
            name = inputs[index % len(inputs)]
            return post(INSPECTIONS, {"id": str(uuid.uuid4()), "part_id": f"benchmark-{index:04}", "image": name})

        state = client.get("/api/v1/station/status/").json()
        if state["clock"] == "worker":
            raise CommandError("Stop runstation and wait for the browser clock before benchmarking.")
        if state["state"] == "running" or state["pending"]:
            raise CommandError("Finish the current replay and pending deliveries before benchmarking.")
        inputs = files()
        samples, warmup = options["samples"], options["warmup"]
        if not inputs or not (1 <= samples <= 1000 and 0 <= warmup <= 100):
            raise CommandError("Provide replay inputs and valid sample and warmup counts.")
        if options["report"].exists():
            raise CommandError("Choose a new report path.")
        rows, elapsed, scenarios = [], [], {}
        try:
            set_mode("normal")
            for index in range(warmup):
                submit(index)
            start = time.perf_counter()
            for index in range(samples):
                request_start = time.perf_counter()
                rows.append(submit(index))
                elapsed.append((time.perf_counter() - request_start) * 1000)
            duration = time.perf_counter() - start
            for mode in ("delayed", "timeout", "disconnected", "duplicate"):
                set_mode(mode)
                start = time.perf_counter()
                row = submit(0)
                while row["delivery"]["status"] == "pending" and time.perf_counter() - start < 5:
                    time.sleep(0.1)
                    post(COMMANDS, {"action": "tick"})
                    row = client.get(f"{INSPECTIONS}{row['id']}/").json()
                scenarios[mode] = {
                    "status": row["delivery"]["status"], "attempts": row["delivery"]["attempts"],
                    "duplicates": row["delivery"]["duplicates"],
                    "wall_ms": (time.perf_counter() - start) * 1000,
                }
        finally:
            set_mode(state["mode"])

        def percentiles(values):
            return dict(zip(("p50", "p95"), np.percentile(values, [50, 95]).tolist())) if values else None

        report = {
            "samples": samples, "warmup": warmup, "source_files": len(inputs),
            "model_versions": sorted({row["model_version"] for row in rows if row["model_version"]}),
            "inference_ms": percentiles([row["inference_ms"] for row in rows if row["inference_ms"] is not None]),
            "persisted_inspection_ms": percentiles([row["latency_ms"] for row in rows]),
            "api_round_trip_ms": percentiles(elapsed), "throughput_per_second": samples / duration,
            "errors": sum(row["decision"] == "ERROR" for row in rows),
            "normal_acknowledged": sum(row["delivery"]["status"] == "acknowledged" for row in rows),
            "scenarios": scenarios, "environment": {
                "cpu": os.environ.get("VISIONLINE_BENCH_CPU", platform.processor()),
                "available_ram_bytes": os.environ.get("VISIONLINE_BENCH_RAM"),
                "os": platform.platform(), "python": platform.python_version(),
                "numpy": np.__version__, "pillow": pillow_version,
            },
        }
        write_json(options["report"], report)
        self.stdout.write(json.dumps(report, indent=2))
