param(
    [ValidateSet('Initialize', 'Start', 'Stop')]
    [string]$Action = 'Initialize',
    [string]$Bin = 'C:\Program Files\PostgreSQL\18\bin',
    [ValidateRange(1024,65535)]
    [int]$Port = 56387
)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$cluster = Join-Path $project '.pgdata'
$log = Join-Path $project '.pglog'
$dotenv = Join-Path $project '.env'
$privateDir = Join-Path $project '.scratch'
$bootstrapFile = Join-Path $privateDir 'pg-password'

function Invoke-Postgres {
    param([string]$Executable, [string[]]$Arguments)
    & (Join-Path $Bin $Executable) @Arguments
    if ($LASTEXITCODE) {
        throw "$Executable exited with code $LASTEXITCODE."
    }
}

if ($Action -eq 'Stop') {
    Invoke-Postgres 'pg_ctl.exe' @('-D', $cluster, '-m', 'fast', '-w', 'stop')
    exit
}

if ($Action -eq 'Initialize') {
    if ((Test-Path -LiteralPath $cluster) -or (Test-Path -LiteralPath $dotenv)) {
        throw 'The local cluster or .env already exists. Use Start for an initialized cluster.'
    }
    [IO.Directory]::CreateDirectory($privateDir) | Out-Null
    [IO.File]::WriteAllText($bootstrapFile, [guid]::NewGuid().ToString('N'))
    Invoke-Postgres 'initdb.exe' @(
        '-D', $cluster, '-U', 'vl_bootstrap', '-A', 'scram-sha-256',
        "--pwfile=$bootstrapFile", '--no-locale', '-E', 'UTF8'
    )
}

Invoke-Postgres 'pg_ctl.exe' @('-D', $cluster, '-l', $log, '-o', "-h 127.0.0.1 -p $Port", '-w', 'start')

if ($Action -eq 'Initialize') {
    $rolePassword = [guid]::NewGuid().ToString('N')
    $env:PGPASSWORD = [IO.File]::ReadAllText($bootstrapFile)
    $env:VISIONLINE_BOOTSTRAP_ROLE_PASSWORD = $rolePassword
    try {
        @'
\getenv role_password VISIONLINE_BOOTSTRAP_ROLE_PASSWORD
CREATE ROLE visionline LOGIN PASSWORD :'role_password';
CREATE DATABASE visionline OWNER visionline;
CREATE DATABASE test_visionline OWNER visionline;
'@ | & (Join-Path $Bin 'psql.exe') -h 127.0.0.1 -p $Port -U vl_bootstrap -d postgres -v ON_ERROR_STOP=1
        if ($LASTEXITCODE) { throw 'Could not create the VisionLine role and databases.' }
        [IO.File]::WriteAllLines($dotenv, @(
            "VISIONLINE_DB_PORT=$Port",
            "VISIONLINE_DB_PASSWORD=$rolePassword",
            "VISIONLINE_SECRET=$([guid]::NewGuid().ToString('N'))"
        ))
    } finally {
        Remove-Item Env:PGPASSWORD,Env:VISIONLINE_BOOTSTRAP_ROLE_PASSWORD -ErrorAction SilentlyContinue
    }
}
