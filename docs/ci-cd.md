# Continuous integration and delivery

## Continuous integration

The `.github/workflows/ci.yml` workflow runs on pull requests targeting `main`, pushes to `main`, and manual dispatch. It uses an Ubuntu GitHub-hosted runner and a disposable PostgreSQL 18 service for the full database-backed test suite.

The workflow performs:

1. Checkout with read-only repository permission and no persisted checkout credentials.
2. Install the exact Python requirements from `requirements-dev.txt` using binary wheels.
3. Run `pip check`, Django system checks, migration-drift validation and Python compilation.
4. Install Playwright-managed Chromium on the runner.
5. Run the complete pytest suite with the real browser tests enabled. Local Windows runs continue to use Microsoft Edge.

The pipeline is deterministic around synthetic fixtures. It does not download MVTec AD, create evaluation artifacts, train a model, or connect to a developer workstation. CI PostgreSQL credentials are disposable values defined only in the workflow; they must never be reused outside that service. No application secret, production credential or GitHub write permission is provided to the test job.

## Local reproduction

From the repository root, after the project virtual environment and local PostgreSQL service are ready:

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install --only-binary=:all: -r requirements-dev.txt
& $python -m pip check
& $python manage.py check
& $python manage.py makemigrations --check --dry-run
& $python -m pytest -q
```

To include the Microsoft Edge browser journeys:

```powershell
$env:VISIONLINE_BROWSER = '1'
$env:VISIONLINE_BROWSER_CHANNEL = 'msedge'
& $python -m pytest -q
Remove-Item Env:VISIONLINE_BROWSER
Remove-Item Env:VISIONLINE_BROWSER_CHANNEL
```

CI sets `VISIONLINE_BROWSER_CHANNEL=bundled` and uses the Chromium build installed by Playwright. Both paths run the same browser assertions.

## Pull-request and integration process

1. Create a short-lived feature or fix branch from the current `main`.
2. Keep the PR scoped and explain model/data impact, operational assumptions and UI behavior.
3. Require a successful CI run for the exact PR head. Review the test output, not only the workflow badge.
4. Merge only after the job succeeds and the PR is mergeable.
5. Delete the merged feature branch after confirming the integration commit is on `main`.

The repository is private. Workflow permissions are read-only. The workflow does not upload artifacts or datasets.

## Continuous delivery: intentionally not enabled

There is no deployment workflow. VisionLine currently binds to loopback and assumes a trusted local operator, a dedicated local PostgreSQL database, local replay images and a locally frozen model artifact. There is no approved production host, external service topology, deployment identity, secret-management boundary, or tested operational process for database backup, restore, monitoring and rollback.

CI passing proves that the tested code and simulated workstation flow work in the defined test environment. It does not authorize exposing the application to a LAN or the internet, running it as a multi-user service, or connecting a physical PLC or machine. Those would be separate product/security changes, not a normal CD step.

Before considering CD, separately approve and design a deployment target, threat model, data retention and access controls, secret rotation, database backup/restore, artifact provenance, health checks, upgrade/rollback procedure and a safe isolation boundary. Do not place production credentials in pull-request workflows.

## Source releases

When a version is ready, update the changelog and evaluation notes, confirm that the exact `main` commit has a green CI run, create the version tag from that commit, then publish a GitHub source release with the corresponding notes. Verify the tag resolves to the reviewed commit. A source release is not a deployment.
