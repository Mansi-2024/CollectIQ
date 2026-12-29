# Invoke in its own PowerShell process. Only uses a separate local test cluster.
$ErrorActionPreference = 'Stop'
Push-Location "$PSScriptRoot\.."
try {
$env:COLLECTIQ_DATA_ROOT="$pwd\local-data\phase1-qa"
$env:POSTGRES_PORT='55441'
$env:POSTGRES_HOST='127.0.0.1'
$env:POSTGRES_DB='collectiq_test_phase1'
$env:COLLECTIQ_TEST_POSTGRES='1'
$env:APP_ENV='test'
$env:DATABASE_URL=''
$env:REDIS_URL='redis://127.0.0.1:56389/0'
$env:CELERY_BROKER_URL='memory://'
$env:CELERY_RESULT_BACKEND='cache+memory://'
& "$PSScriptRoot\dev-services.ps1" start -PostgresOnly
try {
    Set-Location backend
    $python = '.\.venv\Scripts\python.exe'
    & $python -c "from app.core.config import get_settings;from sqlalchemy.engine import make_url;u=make_url(get_settings().resolved_database_url);assert (u.host,u.port,u.database)==('127.0.0.1',55441,'collectiq_test_phase1')"
    if ($LASTEXITCODE) { throw 'Unexpected test database URL. Check DATABASE_URL override.' }
    & $python -m alembic upgrade head
    if ($LASTEXITCODE) { throw 'Migration failed' }
    & $python -m alembic check
    if ($LASTEXITCODE) { throw 'Schema drift found' }
    & $python -m pytest -q --tb=short
    if ($LASTEXITCODE) { throw 'Tests failed' }
} finally {
    & "$PSScriptRoot\dev-services.ps1" stop -PostgresOnly
}
} finally { Pop-Location }
