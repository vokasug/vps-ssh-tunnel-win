param(
    [switch]$SkipTests,
    [switch]$SkipAudit
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path $PSScriptRoot).Path
$venv = Join-Path $root '.venv'
$python = Join-Path $venv 'Scripts\python.exe'

if (-not (Test-Path -LiteralPath $python)) {
    Write-Host 'Creating virtual environment...'
    python -m venv $venv
    & $python -m pip install --upgrade pip --quiet
    & $python -m pip install -r (Join-Path $root 'requirements-build.txt') -r (Join-Path $root 'requirements-test.txt') --quiet
    if ($LASTEXITCODE -ne 0) { throw 'Failed to install build dependencies' }
}

if (-not $SkipTests) {
    Write-Host 'Running tests...'
    & $python -m unittest discover -s (Join-Path $root 'tests')
    if ($LASTEXITCODE -ne 0) { throw 'Tests failed' }
}

& $python (Join-Path $root 'scripts\generate_icon.py')
if ($LASTEXITCODE -ne 0) { throw 'Icon generation failed' }

$mappedDrive = $null
$mappedRoot = $root
$existing = @(& subst.exe)
foreach ($letter in @('Q', 'R', 'S', 'T', 'U', 'V', 'W', 'X', 'Y', 'Z')) {
    if ($existing -match "^\s*$letter`:") { continue }
    & subst.exe "${letter}:" $root
    if ($LASTEXITCODE -eq 0) {
        $mappedDrive = "${letter}:"
        $mappedRoot = "${letter}:\"
        break
    }
}

try {
    Push-Location -LiteralPath $mappedRoot
    try {
        $buildDir = Join-Path $mappedRoot 'build\pyinstaller'
        $distDir = Join-Path $mappedRoot 'dist'
        $specDir = Join-Path $mappedRoot 'build'
        & $python -m PyInstaller `
            --noconfirm `
            --clean `
            --onefile `
            --windowed `
            --noupx `
            --name VpsSshTunnel `
            --icon (Join-Path $mappedRoot 'vps_ssh_tunnel\assets\app.ico') `
            --add-data (Join-Path $mappedRoot 'vps_ssh_tunnel\assets;vps_ssh_tunnel\assets') `
            --distpath $distDir `
            --workpath $buildDir `
            --specpath $specDir `
            'launcher.py'
        if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed' }
    }
    finally {
        Pop-Location
    }
}
finally {
    if ($mappedDrive) {
        & subst.exe $mappedDrive /D | Out-Null
    }
}

$exe = Join-Path $root 'dist\VpsSshTunnel.exe'
if (-not (Test-Path -LiteralPath $exe)) { throw 'Built executable is missing' }
Write-Host "Built: $exe ($([math]::Round((Get-Item -LiteralPath $exe).Length / 1MB, 1)) MB)"

if (-not $SkipAudit) {
    & $python (Join-Path $root 'scripts\audit_project.py') --include-dist
    if ($LASTEXITCODE -ne 0) { throw 'Publication audit failed' }
}
