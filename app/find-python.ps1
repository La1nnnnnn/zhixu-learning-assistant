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
$candidates+=Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
$candidates+=Join-Path $env:USERPROFILE 'AppData\Local\Programs\Python\Python312\python.exe'
$candidates+=Join-Path $env:ProgramFiles 'Python312\python.exe'
foreach($candidate in $candidates) {if(Test-Path -LiteralPath $candidate) {
    $version=& $candidate -I -c 'import sys;print(sys.version_info[:2] == (3,12) and sys.maxsize > 2**32)'
    if ($version -eq 'True') {return $candidate}
}}
throw 'Compatible Python 3.12 x64 not found. Install Python 3.12 x64 or pass -PythonPath with its full path.'
