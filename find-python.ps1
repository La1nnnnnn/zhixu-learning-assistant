param([string]$PythonPath)
$ErrorActionPreference='Stop'
$candidates=@()
if ($PythonPath -and (Test-Path -LiteralPath $PythonPath)) {$candidates+=$PythonPath}
$savedPath=Join-Path $PSScriptRoot '.python-path'
if (Test-Path -LiteralPath $savedPath) {$candidates+=(Get-Content -LiteralPath $savedPath -Raw).Trim()}
$launcher=Get-Command py -ErrorAction SilentlyContinue
if ($launcher) {
    $previousPreference=$ErrorActionPreference
    try {$ErrorActionPreference='Continue';$found=& $launcher.Source -3.12 -c 'import sys;print(sys.executable)' 2>$null;if($LASTEXITCODE -eq 0) {$candidates+= $found}}
    finally {$ErrorActionPreference=$previousPreference}
}
$python=Get-Command python -ErrorAction SilentlyContinue
if ($python -and $python.Source -notlike '*Microsoft\WindowsApps*') {$candidates+= $python.Source}
$bundles=Get-ChildItem -LiteralPath 'C:/Program Files/WindowsApps' -Directory -Filter 'OpenAI.CodexPrimaryRuntime*' -ErrorAction SilentlyContinue
foreach($bundle in $bundles) {$candidates+=Join-Path $bundle.FullName 'dependencies/python/python.exe'}
foreach($candidate in $candidates) {if(Test-Path -LiteralPath $candidate) {
    $version=& $candidate -c 'import sys;print(str(sys.version_info.major)+chr(46)+str(sys.version_info.minor))'
    if ($version -eq '3.12') {return $candidate}
}}
throw 'Compatible Python 3.12 not found. Install Python 3.12 or pass -PythonPath with its full path.'
