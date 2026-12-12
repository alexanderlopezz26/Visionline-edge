[CmdletBinding()]
param(
    [ValidateRange(1024, 65535)]
    [int]$AppPort = 8000,
    [string]$PostgresBin = 'C:\Program Files\PostgreSQL\18\bin',
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$repoRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repoRoot '.venv\Scripts\python.exe'
$dotenv = Join-Path $repoRoot '.env'
$localCluster = Join-Path $repoRoot '.pgdata'
$databaseScript = Join-Path $PSScriptRoot 'local-db.ps1'
$serverProcess = $null
$url = "http://127.0.0.1:$AppPort/"

function Get-ProjectSetting {
    param([string]$Name)

    $environmentValue = [Environment]::GetEnvironmentVariable($Name, 'Process')
    if (-not [string]::IsNullOrWhiteSpace($environmentValue)) {
        return $environmentValue
    }

    if (Test-Path -LiteralPath $dotenv -PathType Leaf) {
        $pattern = '^\s*' + [regex]::Escape($Name) + '\s*=(.*)$'
        foreach ($line in [IO.File]::ReadAllLines($dotenv)) {
            if ($line -match $pattern) {
                return $Matches[1].Trim()
            }
        }
    }

    return $null
}

function Invoke-ProjectPython {
    param([string[]]$Arguments)
    & $python @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Python command failed: $($Arguments -join ' ')"
    }
}

Push-Location $repoRoot
try {
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw 'The project virtual environment is missing. Create .venv with Python 3.15 and install requirements-dev.txt first.'
    }

    & $python -c 'import django, numpy, PIL, psycopg'
    if ($LASTEXITCODE -ne 0) {
        throw 'Project dependencies are incomplete. Run .venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dev.txt.'
    }

    $portInUse = Test-NetConnection -ComputerName '127.0.0.1' -Port $AppPort -InformationLevel Quiet -WarningAction SilentlyContinue
    if ($portInUse) {
        $alreadyRunning = $false
        try {
            $existing = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 3
            $alreadyRunning = ($existing.StatusCode -eq 200 -and $existing.Content -match '<title>VisionLine Edge QA')
        } catch {
            $alreadyRunning = $false
        }

        if ($alreadyRunning) {
            Write-Host "VisionLine is already running at $url"
            if (-not $NoBrowser) {
                Start-Process -FilePath $url
            }
            return
        }

        throw "Port $AppPort is already occupied by another process. No process was stopped."
    }

    $databasePassword = Get-ProjectSetting 'VISIONLINE_DB_PASSWORD'
    $databasePortValue = Get-ProjectSetting 'VISIONLINE_DB_PORT'
    $secret = Get-ProjectSetting 'VISIONLINE_SECRET'
    $hasDatabaseConfiguration = (
        -not [string]::IsNullOrWhiteSpace($databasePassword) -or
        -not [string]::IsNullOrWhiteSpace($databasePortValue)
    )
    $hasLocalCluster = Test-Path -LiteralPath $localCluster -PathType Container
    $hasDotEnv = Test-Path -LiteralPath $dotenv -PathType Leaf

    if (-not $hasLocalCluster -and -not $hasDotEnv -and -not $hasDatabaseConfiguration) {
        foreach ($executable in @('initdb.exe', 'pg_ctl.exe', 'pg_isready.exe')) {
            if (-not (Test-Path -LiteralPath (Join-Path $PostgresBin $executable) -PathType Leaf)) {
                throw "PostgreSQL 18 binary $executable was not found under $PostgresBin. Set -PostgresBin or configure an existing PostgreSQL service."
            }
        }

        & $databaseScript -Action Initialize -Bin $PostgresBin -Port 56387
        if ($LASTEXITCODE -ne 0) {
            throw 'Local PostgreSQL initialization failed.'
        }

        $hasLocalCluster = $true
        $databasePassword = Get-ProjectSetting 'VISIONLINE_DB_PASSWORD'
        $databasePortValue = Get-ProjectSetting 'VISIONLINE_DB_PORT'
        $secret = Get-ProjectSetting 'VISIONLINE_SECRET'
    } elseif (-not $hasDatabaseConfiguration -or [string]::IsNullOrWhiteSpace($databasePassword)) {
        throw 'Database configuration is incomplete. Supply VISIONLINE_DB_PASSWORD and, when needed, VISIONLINE_DB_PORT; or remove only an unused partial .env after reviewing it.'
    }

    if ([string]::IsNullOrWhiteSpace($secret)) {
        throw 'VISIONLINE_SECRET is missing. Add it to the ignored .env or the current PowerShell environment.'
    }

    if ([string]::IsNullOrWhiteSpace($databasePortValue)) {
        if ($hasLocalCluster) {
            $databasePort = 56387
        } else {
            $databasePort = 5432
        }
    } else {
        $databasePort = 0
        if (-not [int]::TryParse($databasePortValue, [ref]$databasePort) -or $databasePort -lt 1024 -or $databasePort -gt 65535) {
            throw 'VISIONLINE_DB_PORT must be a valid TCP port from 1024 to 65535.'
        }
    }

    if ($hasLocalCluster) {
        if (-not (Test-Path -LiteralPath $databaseScript -PathType Leaf)) {
            throw 'scripts/local-db.ps1 is missing.'
        }
        & $databaseScript -Action Start -Bin $PostgresBin -Port $databasePort
        if ($LASTEXITCODE -ne 0) {
            throw 'The project-local PostgreSQL cluster could not be started.'
        }
    }

    $pgIsReady = Join-Path $PostgresBin 'pg_isready.exe'
    if (-not (Test-Path -LiteralPath $pgIsReady -PathType Leaf)) {
        throw "pg_isready.exe was not found under $PostgresBin. Install PostgreSQL 18 command-line tools or correct -PostgresBin."
    }

    $databaseReady = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        & $pgIsReady -h '127.0.0.1' -p $databasePort -q
        if ($LASTEXITCODE -eq 0) {
            $databaseReady = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (-not $databaseReady) {
        throw "PostgreSQL did not become ready on 127.0.0.1:$databasePort. Check the local PostgreSQL service and its log; no remote host was contacted."
    }

    Invoke-ProjectPython -Arguments @('manage.py', 'check')
    Invoke-ProjectPython -Arguments @('manage.py', 'migrate', '--noinput')

    $replayOverride = Get-ProjectSetting 'VISIONLINE_REPLAY_DIR'
    $modelOverride = Get-ProjectSetting 'VISIONLINE_MODEL'
    $customDataPaths = (
        -not [string]::IsNullOrWhiteSpace($replayOverride) -or
        -not [string]::IsNullOrWhiteSpace($modelOverride)
    )

    if (-not $customDataPaths) {
        $demoDirectory = Join-Path $repoRoot 'data\demo'
        $modelFile = Join-Path $repoRoot 'artifacts\demo.json'
        $demoExists = Test-Path -LiteralPath $demoDirectory -PathType Container
        $modelExists = Test-Path -LiteralPath $modelFile -PathType Leaf

        if (-not $demoExists -and -not $modelExists) {
            Invoke-ProjectPython -Arguments @('-m', 'visionline.dataset', 'demo', 'data/demo')
            Invoke-ProjectPython -Arguments @('-m', 'visionline.dataset', 'freeze', 'data/demo', 'artifacts/demo.json', '--kind', 'synthetic')
        } elseif ($demoExists -and -not $modelExists) {
            if (-not (Test-Path -LiteralPath (Join-Path $demoDirectory 'train\good') -PathType Container) -or
                -not (Test-Path -LiteralPath (Join-Path $demoDirectory 'replay') -PathType Container)) {
                throw 'The existing data/demo directory is incomplete. The launcher will not regenerate or overwrite local images.'
            }
            Invoke-ProjectPython -Arguments @('-m', 'visionline.dataset', 'freeze', 'data/demo', 'artifacts/demo.json', '--kind', 'synthetic')
        } elseif (-not $demoExists -and $modelExists) {
            throw 'The frozen demo model exists but data/demo is missing. Restore the matching local replay data or configure both VISIONLINE_REPLAY_DIR and VISIONLINE_MODEL.'
        }
    }

    Invoke-ProjectPython -Arguments @('-c', 'from visionline.settings import MODEL_PATH, REPLAY_ROOT; from visionline.vision import Detector; files = [p for p in REPLAY_ROOT.iterdir() if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg"}]; assert files, "No PNG or JPEG replay images found"; Detector.load(MODEL_PATH)')

    Write-Host ''
    Write-Host "Opening VisionLine at $url"
    Write-Host 'The application is bound to loopback only. Keep this window open; press Ctrl+C here to stop Django.'
    Write-Host 'The local PostgreSQL service remains running until you explicitly stop it.'
    Write-Host ''

    $serverProcess = Start-Process -FilePath $python -ArgumentList @(
        'manage.py', 'runserver', '--insecure', '--noreload', "127.0.0.1:$AppPort"
    ) -WorkingDirectory $repoRoot -NoNewWindow -PassThru

    $serverReady = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        $serverProcess.Refresh()
        if ($serverProcess.HasExited) {
            throw "Django exited during startup with code $($serverProcess.ExitCode). Review the error above."
        }

        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 2
            if ($response.StatusCode -eq 200 -and $response.Content -match '<title>VisionLine Edge QA') {
                $serverReady = $true
                break
            }
        } catch {
            # The server may need another moment to bind its loopback port.
        }
        Start-Sleep -Seconds 1
    }

    if (-not $serverReady) {
        throw "VisionLine did not become healthy at $url within 30 seconds."
    }

    if (-not $NoBrowser) {
        Start-Process -FilePath $url
    }

    Wait-Process -Id $serverProcess.Id
} finally {
    if ($null -ne $serverProcess) {
        $serverProcess.Refresh()
        if (-not $serverProcess.HasExited) {
            Stop-Process -Id $serverProcess.Id -Force -ErrorAction SilentlyContinue
        }
    }
    Pop-Location
}
