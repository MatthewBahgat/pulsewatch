$ErrorActionPreference = 'Stop'
$databaseName = 'pulsewatch_e2e'
$containerName = 'pulsewatch-e2e-api'
$viteProcess = $null
$previousApiTarget = $env:VITE_API_TARGET

$envLine = Get-Content (Join-Path $PSScriptRoot '..\.env') | Where-Object { $_ -match '^DATABASE_URL=' } | Select-Object -First 1
if (-not $envLine) { throw 'DATABASE_URL is missing from the project .env file.' }
$databaseUrl = $envLine.Substring('DATABASE_URL='.Length)
$e2eDatabaseUrl = [regex]::Replace($databaseUrl, '/[^/?]+(?=\?|$)', "/$databaseName")
if ($e2eDatabaseUrl -eq $databaseUrl) { throw 'Could not safely derive the isolated E2E database URL.' }

try {
    docker rm -f $containerName 2>$null | Out-Null
    docker compose exec -T postgres dropdb -U pulsewatch --if-exists $databaseName
    docker compose exec -T postgres createdb -U pulsewatch $databaseName
    docker compose run -d --no-deps --name $containerName -p 127.0.0.1:8001:8000 `
        -e "DATABASE_URL=$e2eDatabaseUrl" `
        -e 'REDIS_URL=redis://redis:6379/1' `
        -e 'REFRESH_COOKIE_SECURE=false' `
        -e 'CORS_ORIGINS=["http://127.0.0.1:5174"]' api | Out-Null

    docker exec -d $containerName celery -A app.tasks.celery_app:celery_app worker --loglevel=WARNING --queues=uptime --concurrency=1 --hostname=pw-e2e-uptime@%h
    docker exec -d $containerName celery -A app.tasks.celery_app:celery_app worker --loglevel=WARNING --queues=performance --concurrency=1 --hostname=pw-e2e-performance@%h
    docker exec -d $containerName celery -A app.tasks.celery_app:celery_app worker --loglevel=WARNING --queues=notifications --concurrency=1 --hostname=pw-e2e-notifications@%h

    $ready = $false
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        try {
            $health = Invoke-RestMethod 'http://127.0.0.1:8001/health/ready' -TimeoutSec 10
            if ($health.status -eq 'ok') { $ready = $true; break }
        } catch { }
        Start-Sleep -Seconds 2
    }
    if (-not $ready) { throw 'The isolated E2E API and queue workers did not become ready.' }

    $env:VITE_API_TARGET = 'http://127.0.0.1:8001'
    $viteProcess = Start-Process -FilePath 'node.exe' `
        -ArgumentList @('node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '5174') `
        -WorkingDirectory (Join-Path $PSScriptRoot '..\frontend') `
        -WindowStyle Hidden -PassThru
    $uiReady = $false
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        try {
            $null = Invoke-WebRequest 'http://127.0.0.1:5174/' -TimeoutSec 5
            $uiReady = $true
            break
        } catch { Start-Sleep -Seconds 1 }
    }
    if (-not $uiReady) { throw 'The isolated Vite dashboard did not start.' }

    npm --prefix frontend run test:e2e
    if ($LASTEXITCODE -ne 0) { throw 'Playwright E2E failed.' }
} finally {
    if ($viteProcess -and -not $viteProcess.HasExited) { Stop-Process -Id $viteProcess.Id -Force }
    if ($null -eq $previousApiTarget) { Remove-Item Env:VITE_API_TARGET -ErrorAction SilentlyContinue }
    else { $env:VITE_API_TARGET = $previousApiTarget }
    docker rm -f $containerName 2>$null | Out-Null
    docker compose exec -T postgres dropdb -U pulsewatch --if-exists $databaseName
    docker compose exec -T redis redis-cli -n 1 FLUSHDB | Out-Null
}
