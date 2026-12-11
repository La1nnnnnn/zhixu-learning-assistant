param([string]$PythonPath)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$python=& "$PSScriptRoot/find-python.ps1" -PythonPath $PythonPath
# Keep the interpreter selected for installation for later one-click start/stop.
Set-Content -LiteralPath (Join-Path $PSScriptRoot '.python-path') -Value $python -Encoding UTF8
$requirements=Join-Path $PSScriptRoot 'requirements-lock.txt'
if (!(Test-Path -LiteralPath $requirements)) {$requirements=Join-Path $PSScriptRoot 'requirements.txt'}
& $python -m pip install --index-url https://pypi.org/simple --target "$PSScriptRoot/runtime" -r $requirements --disable-pip-version-check
if ($LASTEXITCODE -ne 0) {throw 'Dependency installation failed.'}
if (!(Test-Path -LiteralPath "$PSScriptRoot/.env")) {Copy-Item -LiteralPath "$PSScriptRoot/.env.example" -Destination "$PSScriptRoot/.env"}
& $python "$PSScriptRoot/prepare_model.py"
if ($LASTEXITCODE -ne 0) {throw 'Model preparation failed.'}
& $python "$PSScriptRoot/prepare_reranker.py"
if ($LASTEXITCODE -ne 0) {throw 'Reranker preparation failed.'}
& $python "$PSScriptRoot/prepare_source_offer.py"
if ($LASTEXITCODE -ne 0) {throw 'Application source offer preparation failed.'}
Write-Output 'Setup complete. Add your API key in .env, then double-click start.bat. Search works without a key.'
