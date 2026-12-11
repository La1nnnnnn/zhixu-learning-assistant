param([string]$PythonPath,[string]$OutputPath,[string]$DataPath,[switch]$NonInteractive)
$ErrorActionPreference='Stop'
try {
    $python=& "$PSScriptRoot/find-python.ps1" -PythonPath $PythonPath
    if (!$OutputPath) {
        $backupDir=Join-Path (Split-Path -Parent $PSScriptRoot) 'backups'
        $OutputPath=Join-Path $backupDir ('zhixu-data-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'.zip')
    }
    Write-Output 'Offline backup: stop ALL learning-assistant services first. Existing archives are never replaced.'
    $backupArgs=@("$PSScriptRoot/data_backup.py",'backup','--output',$OutputPath)
    if ($DataPath) {$backupArgs+=@('--data',$DataPath)}
    & $python @backupArgs
    if ($LASTEXITCODE -ne 0) {throw 'Backup failed. No completed archive was published. Stop the application and retry.'}
    Write-Output ('Backup saved: '+$OutputPath)
    if (!$NonInteractive) {Read-Host 'Press Enter to close'}
} catch {Write-Output $_.Exception.Message;if (!$NonInteractive) {Read-Host 'Press Enter to close'};exit 1}
