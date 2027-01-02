[CmdletBinding()]
param(
    [string]$OutputDirectory = (Join-Path $PSScriptRoot "..\artifacts\portable"),
    [string]$PythonPath = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$pythonVersion = "3.14.11"
$embedUrl = "https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip"
$embedSha256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
$pipVersion = "26.3"

$webview2Url = "https://www.nuget.org/api/v2/package/Microsoft.Web.WebView2/1.0.2903.40"
$webview2Sha256 = "ef128016dd1e51c59178c827ed5b8aa3322c57afa8675d930f8109505542ad74"

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$ArgumentList,
        [Parameter(Mandatory = $true)][string]$Description
    )
    & $FilePath @ArgumentList
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        throw ("{0} exited with code {1}." -f $Description, $code)
    }
}

function Invoke-DownloadFile {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$Destination
    )
    $curl = Get-Command "curl.exe" -ErrorAction SilentlyContinue
    if ($curl) {
        & $curl.Source -fSL --retry 5 --retry-all-errors --retry-delay 2 --speed-limit 10000 --speed-time 30 -o $Destination $Url
        if ($LASTEXITCODE -eq 0) { return }
    }
    Invoke-WebRequest -Uri $Url -OutFile $Destination -UseBasicParsing
}

function Get-VerifiedDownload {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$Destination,
        [Parameter(Mandatory = $true)][string]$ExpectedSha256
    )
    Write-Host ("Downloading and verifying {0}..." -f [IO.Path]::GetFileName($Destination)) -ForegroundColor Cyan
    Invoke-DownloadFile -Url $Url -Destination $Destination
    $actual = (Get-FileHash -LiteralPath $Destination -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $ExpectedSha256) {
        Remove-Item -LiteralPath $Destination -Force -ErrorAction SilentlyContinue
        throw ("SHA-256 verification failed for {0} (got {1})." -f $Url, $actual)
    }
}

$repositoryRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$git = Get-Command "git.exe" -ErrorAction SilentlyContinue
if (-not $git) { $git = Get-Command "git" -ErrorAction SilentlyContinue }
if (-not $git) { throw "Git is required to build the portable package from tracked sources." }

& $git.Source -C $repositoryRoot rev-parse --is-inside-work-tree | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Target directory is not a Git repository." }
$commit = (& $git.Source -C $repositoryRoot rev-parse --short=12 HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($commit)) {
    throw "Could not determine Git HEAD commit."
}

$treeLines = & $git.Source -C $repositoryRoot ls-tree -r HEAD
if ($LASTEXITCODE -ne 0) { throw "Could not inspect Git tree." }
foreach ($line in $treeLines) {
    if ($line -match '^120000 blob ') {
        throw "Portable distribution does not allow symlinks in Git tree."
    }
    $tab = $line.IndexOf([char]9)
    if ($tab -lt 0) { continue }
    $trackedPath = $line.Substring($tab + 1).Replace("\", "/")
    if ($trackedPath -match '(?i)(^|/)(\.venv[^/]*|\.pgdata|\.scratch|dist|staticfiles)(/|$)' -or
        ($trackedPath -match '(^|/)\.env($|\.)' -and $trackedPath -ne ".env.example") -or
        $trackedPath -match '(?i)(^|/)[^/]+\.(dpapi|secret|pem|key|p12|pfx)$') {
        throw ("Blocked tracked local or sensitive path: {0}" -f $trackedPath)
    }
}

if (-not [string]::IsNullOrWhiteSpace($PythonPath)) {
    $buildPython = $PythonPath
} else {
    $venvPython = Join-Path $repositoryRoot ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $venvPython -PathType Leaf) {
        $buildPython = $venvPython
    } else {
        $candidates = @(Get-Command "python.exe" -All -ErrorAction SilentlyContinue |
            Where-Object { $_.Source -notlike "*\WindowsApps\*" })
        if ($candidates.Count -eq 0) { throw "Python 3.10+ x64 with pip is required on the build machine." }
        $buildPython = $candidates[0].Source
    }
}
Invoke-Checked -FilePath $buildPython -ArgumentList @("-m", "pip", "--version") -Description "pip availability check"

$cscPath = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path -LiteralPath $cscPath -PathType Leaf)) {
    throw "Built-in Windows .NET Framework csc.exe was not found at $cscPath."
}

$outputRoot = if ([IO.Path]::IsPathRooted($OutputDirectory)) {
    [IO.Path]::GetFullPath($OutputDirectory)
} else {
    [IO.Path]::GetFullPath((Join-Path (Get-Location).Path $OutputDirectory))
}
New-Item -ItemType Directory -Path $outputRoot -Force | Out-Null
$packageName = "VisionLine-Portable-Windows-x64"
$zipPath = Join-Path $outputRoot ($packageName + ".zip")
$checksumPath = $zipPath + ".sha256"

$stage = Join-Path ([IO.Path]::GetTempPath()) ("visionline-portable-" + [guid]::NewGuid().ToString("N"))
$sourceArchive = Join-Path $stage "source.zip"
$sourceRoot = Join-Path $stage "source"
$packageRoot = Join-Path $stage $packageName
$appRoot = Join-Path $packageRoot "app"
$runtimeRoot = Join-Path $packageRoot "runtime"
$toolsRoot = Join-Path $packageRoot "tools"
$wheelhouse = Join-Path $stage "wheelhouse"
$sitePackages = Join-Path $runtimeRoot "Lib\site-packages"
$embedPackage = Join-Path $stage "python-3.14.11-embed-amd64.zip"
$webview2Package = Join-Path $stage "webview2.zip"
$webview2Stage = Join-Path $stage "webview2"
$stagedZip = Join-Path $stage ($packageName + ".zip")

try {
    New-Item -ItemType Directory -Path $sourceRoot, $appRoot, $toolsRoot, $wheelhouse, $sitePackages, $webview2Stage -Force | Out-Null

    Write-Host ("Exporting tracked sources from commit {0}..." -f $commit) -ForegroundColor Cyan
    & $git.Source -C $repositoryRoot archive --format=zip "--prefix=VisionLine/" "--output=$sourceArchive" HEAD
    if ($LASTEXITCODE -ne 0) { throw "git archive failed." }
    Expand-Archive -LiteralPath $sourceArchive -DestinationPath $sourceRoot -Force
    $archiveRoot = Join-Path $sourceRoot "VisionLine"
    if (-not (Test-Path -LiteralPath $archiveRoot -PathType Container)) {
        throw "Source archive is missing VisionLine/ root folder."
    }

    foreach ($entry in Get-ChildItem -LiteralPath $archiveRoot -Force) {
        Copy-Item -LiteralPath $entry.FullName -Destination $appRoot -Recurse -Force
    }

    foreach ($relative in @(
        ".github", ".gitignore", ".gitattributes", "tests", "launcher", "dist",
        "scripts\build_portable_windows.ps1", "AGENTS.md", "DESIGN.md",
        "PORTFOLIO_GUIDE.md", "PROJECT_PLAN.md", "TASKS.md"
    )) {
        $path = Join-Path $appRoot $relative
        if (Test-Path -LiteralPath $path) {
            Remove-Item -LiteralPath $path -Recurse -Force
        }
    }

    foreach ($forbidden in @("AGENTS.md", "DESIGN.md", "PORTFOLIO_GUIDE.md", "PROJECT_PLAN.md", "TASKS.md", ".github")) {
        if (Test-Path -LiteralPath (Join-Path $appRoot $forbidden)) {
            throw ("Forbidden internal development artifact found in portable payload: {0}" -f $forbidden)
        }
    }

    foreach ($required in @("manage.py", "visionline_server.py", "requirements-portable.txt", "visionline")) {
        if (-not (Test-Path -LiteralPath (Join-Path $appRoot $required))) {
            throw ("Missing required application payload: {0}" -f $required)
        }
    }

    Get-VerifiedDownload -Url $embedUrl -Destination $embedPackage -ExpectedSha256 $embedSha256
    Expand-Archive -LiteralPath $embedPackage -DestinationPath $runtimeRoot -Force

    $pthFile = Get-ChildItem -LiteralPath $runtimeRoot -Filter "python*._pth" -File | Select-Object -First 1
    if (-not $pthFile) { throw "Embeddable Python archive is missing its ._pth file." }
    $pthLines = @(
        "python314.zip",
        ".",
        "Lib\site-packages",
        "..\app",
        "import site"
    )
    [IO.File]::WriteAllLines($pthFile.FullName, $pthLines, [Text.Encoding]::ASCII)

    Write-Host "Downloading Windows x64 wheels for embedded CPython 3.14.11..." -ForegroundColor Cyan
    $targetArgs = @(
        "--only-binary=:all:",
        "--platform", "win_amd64",
        "--python-version", $pythonVersion,
        "--implementation", "cp",
        "--abi", "cp314",
        "--disable-pip-version-check"
    )
    $downloadArgs = @("-m", "pip", "download") + $targetArgs + @(
        "--dest", $wheelhouse,
        "-r", (Join-Path $appRoot "requirements-portable.txt"),
        ("pip==" + $pipVersion)
    )
    Invoke-Checked -FilePath $buildPython -ArgumentList $downloadArgs -Description "Wheel download"

    Write-Host "Installing dependencies into isolated portable runtime..." -ForegroundColor Cyan
    $installArgs = @("-m", "pip", "install", "--no-index", "--find-links", $wheelhouse,
        "--only-binary=:all:", "--no-compile",
        "--platform", "win_amd64", "--python-version", $pythonVersion, "--implementation", "cp", "--abi", "cp314",
        "--target", $sitePackages,
        "-r", (Join-Path $appRoot "requirements-portable.txt")
    )
    Invoke-Checked -FilePath $buildPython -ArgumentList $installArgs -Description "Portable wheel installation"

    # Prune caches and test/header bloat to stay well below Windows MAX_PATH
    Get-ChildItem -LiteralPath $sitePackages -Recurse -Directory -Force | Where-Object {
        $_.Name -in @("__pycache__", "tests", "testing", "include")
    } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -LiteralPath $appRoot -Recurse -Directory -Force | Where-Object {
        $_.Name -eq "__pycache__"
    } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

    Write-Host "Collecting static assets using bundled portable Python..." -ForegroundColor Cyan
    $portablePython = Join-Path $runtimeRoot "python.exe"
    $prevSecret = $env:VISIONLINE_SECRET
    $env:VISIONLINE_SECRET = "build-time-collectstatic-placeholder-secret-0123456789"
    try {
        Invoke-Checked -FilePath $portablePython -ArgumentList @(
            (Join-Path $appRoot "manage.py"), "collectstatic", "--noinput", "--clear"
        ) -Description "Django collectstatic"
    } finally {
        if ($null -eq $prevSecret) { Remove-Item Env:VISIONLINE_SECRET -ErrorAction SilentlyContinue }
        else { $env:VISIONLINE_SECRET = $prevSecret }
    }

    Get-VerifiedDownload -Url $webview2Url -Destination $webview2Package -ExpectedSha256 $webview2Sha256
    Expand-Archive -LiteralPath $webview2Package -DestinationPath $webview2Stage -Force

    $wvCore = Join-Path $webview2Stage "lib\net462\Microsoft.Web.WebView2.Core.dll"
    $wvWinForms = Join-Path $webview2Stage "lib\net462\Microsoft.Web.WebView2.WinForms.dll"
    $wvLoader = Join-Path $webview2Stage "runtimes\win-x64\native\WebView2Loader.dll"
    foreach ($dll in @($wvCore, $wvWinForms, $wvLoader)) {
        if (-not (Test-Path -LiteralPath $dll -PathType Leaf)) {
            throw ("Missing WebView2 assembly in NuGet package: {0}" -f $dll)
        }
        Copy-Item -LiteralPath $dll -Destination $packageRoot -Force
    }

    Write-Host "Compiling native VisionLine.exe desktop launcher (WebView2 + Windows 11 tray)..." -ForegroundColor Cyan
    $launcherSource = Join-Path $archiveRoot "launcher\Program.cs"
    $launcherManifest = Join-Path $archiveRoot "launcher\app.manifest"
    $launcherExe = Join-Path $packageRoot "VisionLine.exe"
    $wvCoreRef = Join-Path $packageRoot "Microsoft.Web.WebView2.Core.dll"
    $wvWinFormsRef = Join-Path $packageRoot "Microsoft.Web.WebView2.WinForms.dll"
    $launcherIcon = Join-Path $archiveRoot "launcher\VisionLine.ico"
    $cscArgs = @(
        "/nologo",
        "/target:winexe",
        "/platform:x64",
        "/optimize+",
        "/win32manifest:$launcherManifest",
        "/out:$launcherExe",
        "/r:System.dll",
        "/r:System.Core.dll",
        "/r:System.Drawing.dll",
        "/r:System.Windows.Forms.dll",
        "/r:System.Web.Extensions.dll",
        "/r:$wvCoreRef",
        "/r:$wvWinFormsRef"
    )
    if (Test-Path -LiteralPath $launcherIcon -PathType Leaf) {
        $cscArgs += "/win32icon:$launcherIcon"
    }
    $cscArgs += $launcherSource
    Invoke-Checked -FilePath $cscPath -ArgumentList $cscArgs -Description "VisionLine.exe compilation"

    $readmeLines = @(
        "VisionLine Edge QA - Portable Windows x64 Distribution",
        "======================================================",
        "Commit: $commit",
        "Bundled Runtime: CPython $pythonVersion (win_amd64) + Waitress + WhiteNoise + WebView2",
        "",
        "How to run:",
        "  1. Extract the entire ZIP archive to any folder of your choice.",
        "  2. Verify the SHA-256 checksum against the published .sha256 release asset.",
        "  3. Double-click VisionLine.exe.",
        "  4. VisionLine opens in its own desktop window and places an icon in the Windows system tray.",
        "",
        "Windows SmartScreen & Integrity Note:",
        "  VisionLine.exe is compiled from tracked source in GitHub Actions without a commercial EV Authenticode",
        "  certificate. Windows SmartScreen may show an 'Unknown publisher' prompt on first run; verify the",
        "  ZIP SHA-256 and GitHub Actions build provenance attestation before running.",
        "",
        "Data separation:",
        "  Configuration, DPAPI-encrypted PostgreSQL profiles, managed cluster data, synthetic demo assets,",
        "  and server logs are stored outside this folder in %LOCALAPPDATA%\VisionLineEdgeQA (or --data-dir).",
        "  Updating VisionLine simply replaces this portable folder without touching your data.",
        "",
        "PostgreSQL cluster:",
        "  If PostgreSQL 18 (or 16+) is installed locally, VisionLine automatically provisions an isolated,",
        "  SCRAM-SHA-256 local cluster on loopback with a least-privilege role. You can also connect to an",
        "  existing PostgreSQL instance via the tray menu -> PostgreSQL Cluster & Profiles.",
        "",
        "Optional remote access (Cloudflare Quick Tunnel):",
        "  Disabled by default (loopback-only). Place signed cloudflared.exe in tools\ or install cloudflared,",
        "  then use tray menu -> Remote Access (Cloudflare) to start an HTTPS Quick Tunnel protected by a",
        "  VisionLine-generated 256-bit cryptographic credential."
    )
    [IO.File]::WriteAllLines((Join-Path $packageRoot "README-PORTABLE.txt"), $readmeLines, [Text.Encoding]::UTF8)

    # Enforce Windows MAX_PATH safety (<= 155 relative characters)
    $maxRel = 0
    $worstPath = ""
    foreach ($item in Get-ChildItem -LiteralPath $packageRoot -Recurse -Force) {
        $rel = $item.FullName.Substring($packageRoot.Length + 1)
        if ($rel.Length -gt $maxRel) {
            $maxRel = $rel.Length
            $worstPath = $rel
        }
    }
    Write-Host ("Max relative path length in portable bundle: {0} chars" -f $maxRel) -ForegroundColor Cyan
    if ($maxRel -gt 155) {
        throw ("Portable bundle contains a relative path longer than 155 chars ({0}): {1}" -f $maxRel, $worstPath)
    }

    Write-Host ("Creating portable archive {0}..." -f $zipPath) -ForegroundColor Cyan
    Compress-Archive -Path $packageRoot -DestinationPath $stagedZip -CompressionLevel Optimal -Force
    Move-Item -LiteralPath $stagedZip -Destination $zipPath -Force

    $zipHash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText($checksumPath, ("{0}  {1}`n" -f $zipHash, [IO.Path]::GetFileName($zipPath)), [Text.Encoding]::ASCII)

    $metadata = [ordered]@{
        product = "VisionLine Edge QA"
        commit = $commit
        built_at_utc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
        embedded_python = $pythonVersion
        zip_file = [IO.Path]::GetFileName($zipPath)
        sha256 = $zipHash
        size_bytes = (Get-Item -LiteralPath $zipPath).Length
        max_relative_path_length = $maxRel
    }
    [IO.File]::WriteAllText((Join-Path $outputRoot "build-metadata.json"), ($metadata | ConvertTo-Json -Depth 4) + [Environment]::NewLine, (New-Object System.Text.UTF8Encoding($false)))

    Write-Host ("Portable ZIP built successfully: {0}" -f $zipPath) -ForegroundColor Green
    Write-Host ("SHA-256: {0}" -f $zipHash) -ForegroundColor Green
} finally {
    if (Test-Path -LiteralPath $stage) {
        Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
    }
}
