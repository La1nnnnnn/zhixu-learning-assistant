param([string]$PythonPath)
$ErrorActionPreference='Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $python=& "$PSScriptRoot/app/find-python.ps1" -PythonPath $PythonPath
    & $python -I -B -X utf8 desktop/bootstrap.py
    if ($LASTEXITCODE) {throw 'Desktop setup failed. Check the error above before retrying.'}
    & "$PSScriptRoot/desktop/build.ps1"
    Write-Output 'Desktop setup complete. Open the EXE in this folder.'
} finally {Pop-Location}
