param(
    [Parameter(Position = 0)]
    [ValidateSet("init", "start", "stop", "status")]
    [string]$Action = "status",
    [switch]$PostgresOnly
)

$ErrorActionPreference = "Stop"

$ToolsRoot = Join-Path $env:LOCALAPPDATA "CollectIQ\tools"
if (!(Test-Path "$ToolsRoot\pgsql\bin\pg_ctl.exe")) { $ToolsRoot = Join-Path $HOME 'AppData\Local\CollectIQ\tools' }
$DataRoot = if ($env:COLLECTIQ_DATA_ROOT) { $env:COLLECTIQ_DATA_ROOT } else { Join-Path $env:LOCALAPPDATA "CollectIQ\data" }

$PgBin   = Join-Path $ToolsRoot "pgsql\bin"
$PgData  = Join-Path $DataRoot "postgres"
$PgLog   = Join-Path $DataRoot "postgres.log"
$PgPort  = if ($env:POSTGRES_PORT) { $env:POSTGRES_PORT } else { "5432" }
$PgUser  = if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { "collectiq_dev" }
$PgDb    = if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { "collectiq_dev" }
$PgPass = $env:POSTGRES_PASSWORD
if ($Action -in 'init','start') {
    $config = & "$PSScriptRoot\..\backend\.venv\Scripts\python.exe" -c "from dotenv import dotenv_values;import sys,json;print(json.dumps({k:v for k,v in dotenv_values(sys.argv[1]).items() if k.startswith('POSTGRES_')}))" "$PSScriptRoot\..\.env" | ConvertFrom-Json
    if (!$PgPass) { $PgPass = $config.POSTGRES_PASSWORD }
    if (!$PgPass) { throw 'Set POSTGRES_PASSWORD before starting.' }
    if (!$env:POSTGRES_USER -and $config.POSTGRES_USER) { $PgUser=$config.POSTGRES_USER }
    if (!$env:POSTGRES_DB -and $config.POSTGRES_DB) { $PgDb=$config.POSTGRES_DB }
    if (!$env:POSTGRES_PORT -and $config.POSTGRES_PORT) { $PgPort=$config.POSTGRES_PORT }
    if ($PgDb -notmatch '^[a-zA-Z_][a-zA-Z_0-9]*$') { throw 'Invalid local database name.' }
}

$RedisDir  = Join-Path $ToolsRoot "redis"
$RedisData = Join-Path $DataRoot "redis"
$RedisLog  = Join-Path $DataRoot "redis.log"
$RedisPort = if ($env:REDIS_PORT) { $env:REDIS_PORT } else { "6379" }

New-Item -ItemType Directory -Force -Path $DataRoot, $RedisData | Out-Null

function Initialize-Services {
    if (-not (Test-Path (Join-Path $PgBin "initdb.exe"))) {
        throw "Portable PostgreSQL binaries not found at $PgBin"
    }
    if (-not (Test-Path (Join-Path $PgData "PG_VERSION"))) {
        Write-Host "Initializing PostgreSQL cluster at $PgData ..."
        $pwFile = Join-Path $DataRoot ".pg_init_pw"
        Set-Content -Path $pwFile -Value $PgPass -NoNewline -Encoding ASCII
        try {
            & (Join-Path $PgBin "initdb.exe") -D $PgData -U $PgUser --pwfile=$pwFile --encoding=UTF8 --locale=C --auth=scram-sha-256 | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "initdb failed with exit code $LASTEXITCODE" }
        } finally {
            if (Test-Path $pwFile) { Remove-Item $pwFile -Force }
        }
        $pgConf = Join-Path $PgData "postgresql.conf"
        Add-Content -Path $pgConf -Value "`nlisten_addresses = '127.0.0.1'`nport = $PgPort`ntimezone = 'Asia/Kolkata'`n"
        Write-Host "PostgreSQL cluster initialized."
    } else {
        Write-Host "PostgreSQL cluster already initialized."
    }

    $redisConf = Join-Path $RedisData "redis.conf"
    if (-not (Test-Path $redisConf)) {
        $dirUnix = ($RedisData -replace "\\", "/")
        @"
bind 127.0.0.1
protected-mode yes
port $RedisPort
dir .
appendonly yes
logfile redis.log
"@ | Set-Content -Path $redisConf -Encoding ASCII
        Write-Host "Redis config created at $redisConf"
    }
}

function Test-RedisPing {
    param([string]$RedisCli, [string]$Port)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $out = & $RedisCli -h 127.0.0.1 -p $Port PING 2>$null
        return ($out -eq "PONG")
    } catch {
        return $false
    } finally {
        $ErrorActionPreference = $prev
    }
}

function Start-Services {
    Initialize-Services

    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & (Join-Path $PgBin "pg_isready.exe") -h 127.0.0.1 -p $PgPort -U $PgUser 2>$null | Out-Null
    $pgReady = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = $prev
    if (-not $pgReady) {
        Write-Host "Starting PostgreSQL on 127.0.0.1:$PgPort ..."
        # Use Start-Process so child postgres.exe does not inherit PowerShell stdout/stderr pipes
        Start-Process -FilePath (Join-Path $PgBin "pg_ctl.exe") `
            -ArgumentList @("-D", "`"$PgData`"", "-l", "`"$PgLog`"", "start") `
            -WindowStyle Hidden | Out-Null
        for ($i = 0; $i -lt 20; $i++) {
            Start-Sleep -Milliseconds 500
            $prev = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            & (Join-Path $PgBin "pg_isready.exe") -h 127.0.0.1 -p $PgPort -U $PgUser 2>$null | Out-Null
            $pgReady = ($LASTEXITCODE -eq 0)
            $ErrorActionPreference = $prev
            if ($pgReady) { break }
        }
        if (-not $pgReady) { throw "PostgreSQL failed to become ready. Check $PgLog" }
    } else {
        Write-Host "PostgreSQL already running on 127.0.0.1:$PgPort."
    }

    # Ensure database collectiq_dev exists
    $savedPassword=$env:PGPASSWORD
    $env:PGPASSWORD = $PgPass
    try {
        $exists = & (Join-Path $PgBin "psql.exe") -h 127.0.0.1 -p $PgPort -U $PgUser -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$PgDb'"
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL connection failed. Check credentials and port." }
        if (("$exists").Trim() -ne "1") {
            Write-Host "Creating database $PgDb ..."
            & (Join-Path $PgBin "createdb.exe") -h 127.0.0.1 -p $PgPort -U $PgUser $PgDb
            if ($LASTEXITCODE -ne 0) { throw "createdb failed for $PgDb" }
        } else {
            Write-Host "Database $PgDb already exists."
        }
    } finally {
        $env:PGPASSWORD=$savedPassword
    }

    if ($PostgresOnly) { return }
    $redisCli = Join-Path $RedisDir "redis-cli.exe"
    $redisServer = Join-Path $RedisDir "redis-server.exe"
    if (Test-Path $redisServer) {
        if (-not (Test-RedisPing -RedisCli $redisCli -Port $RedisPort)) {
            Write-Host "Starting Redis on 127.0.0.1:$RedisPort ..."
            Start-Process -FilePath $redisServer -ArgumentList "./redis.conf" -WorkingDirectory $RedisData -WindowStyle Hidden
            $ready = $false
            for ($i = 0; $i -lt 20; $i++) {
                Start-Sleep -Milliseconds 300
                if (Test-RedisPing -RedisCli $redisCli -Port $RedisPort) {
                    $ready = $true
                    break
                }
            }
            if (-not $ready) { throw "Redis failed on 127.0.0.1:$RedisPort. Check $RedisData/redis.log and MSYS process permissions. PostgreSQL startup succeeded." }
        } else {
            Write-Host "Redis already running on 127.0.0.1:$RedisPort."
        }
    } else {
        Write-Warning "Portable Redis binary not found at $redisServer"
    }

    Show-Status
}

function Stop-Services {
    if (Test-Path (Join-Path $PgData "PG_VERSION")) {
        Write-Host "Stopping PostgreSQL ..."
        $prev = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        & (Join-Path $PgBin "pg_ctl.exe") -D $PgData stop -m fast 2>$null | Out-Null
        $ErrorActionPreference = $prev
    }
    if ($PostgresOnly) { return }
    $redisCli = Join-Path $RedisDir "redis-cli.exe"
    if ((Test-Path $redisCli) -and (Test-RedisPing -RedisCli $redisCli -Port $RedisPort)) {
        Write-Host "Stopping Redis ..."
        $prev = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        & $redisCli -h 127.0.0.1 -p $RedisPort SHUTDOWN SAVE 2>$null | Out-Null
        $ErrorActionPreference = $prev
    }
    Show-Status
}

function Show-Status {
    Write-Host "=== CollectIQ Local Dev Services ==="
    if (Test-Path (Join-Path $PgBin "pg_isready.exe")) {
        $prev = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        & (Join-Path $PgBin "pg_isready.exe") -h 127.0.0.1 -p $PgPort -U $PgUser
        $ErrorActionPreference = $prev
    } else {
        Write-Host "PostgreSQL: NOT INSTALLED"
    }
    $redisCli = Join-Path $RedisDir "redis-cli.exe"
    if (Test-Path $redisCli) {
        if (Test-RedisPing -RedisCli $redisCli -Port $RedisPort) {
            Write-Host "127.0.0.1:${RedisPort} - redis accepting connections (PONG)"
        } else {
            Write-Host "127.0.0.1:${RedisPort} - redis no response"
        }
    } else {
        Write-Host "Redis: NOT INSTALLED"
    }
}

switch ($Action) {
    "init"   { Initialize-Services }
    "start"  { Start-Services }
    "stop"   { Stop-Services }
    "status" { Show-Status }
}
