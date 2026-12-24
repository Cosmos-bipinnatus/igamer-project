param(
    [ValidateSet('quick', 'full', 'e2e')]
    [string]$Level = 'quick'
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepoRoot

$env:DATABASE_URL = 'sqlite:///:memory:'
$env:DJANGO_SETTINGS_MODULE = 'config.settings_test'
$Python = Join-Path $RepoRoot '.venv\Scripts\python.exe'
$JsFiles = @(
    'static/main.js',
    'static/tracker.js',
    'static/feedback.js',
    'static/admin_shell.js',
    'static/dashboard.js'
)

function Invoke-Step {
    param(
        [string]$Name,
        [scriptblock]$Action
    )
    Write-Host "==> [$Level] $Name" -ForegroundColor Cyan
    & $Action
    if ($LASTEXITCODE -ne 0) {
        Write-Host "FAILED step: $Name (exit $LASTEXITCODE)" -ForegroundColor Red
        Pop-Location
        exit 1
    }
}

try {
    if ($Level -eq 'quick') {
        Invoke-Step 'Ruff lint' { & $Python -m ruff check . }
        Invoke-Step 'JS syntax check (node --check)' {
            foreach ($f in $JsFiles) {
                node --check $f
                if ($LASTEXITCODE -ne 0) { break }
            }
        }
        Invoke-Step 'Pytest (fast backend + static guards)' { & $Python -m pytest -m 'not e2e and not slow' -q }
        Invoke-Step 'Frontend JS unit tests (node:test + jsdom)' { npm run test:js }
    }
    elseif ($Level -eq 'full') {
        Invoke-Step 'Ruff lint' { & $Python -m ruff check . }
        Invoke-Step 'JS syntax check (node --check)' {
            foreach ($f in $JsFiles) {
                node --check $f
                if ($LASTEXITCODE -ne 0) { break }
            }
        }
        Invoke-Step 'Django system check' { & $Python manage.py check }
        Invoke-Step 'Game catalog & HTML5 contract validation (--strict)' { & $Python manage.py validate_games --strict }
        Invoke-Step 'Pytest (full backend + static guards + coverage)' {
            & $Python -m pytest -m 'not e2e' --cov=games --cov-config=.coveragerc --cov-report=term-missing --cov-report=html
        }
        Invoke-Step 'Security-critical modules coverage >= 90%' {
            & $Python -m coverage report --include='games/views.py,games/agent_policy.py,games/game_proposals.py,games/catalog.py' --fail-under=90
        }
        Invoke-Step 'Frontend JS unit tests (node:test + jsdom)' { npm run test:js }
    }
    elseif ($Level -eq 'e2e') {
        Invoke-Step 'Playwright E2E & HTML5 game runtime checks' { & $Python -m pytest -m e2e -q }
    }

    Write-Host "ALL CHECKS PASSED ($Level)" -ForegroundColor Green
}
finally {
    Pop-Location
}
