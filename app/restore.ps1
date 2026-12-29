param([string]$PythonPath,[string]$ArchivePath,[string]$TargetDataDir,[switch]$NonInteractive)
$ErrorActionPreference='Stop'
try {
    $python=& "$PSScriptRoot/find-python.ps1" -PythonPath $PythonPath
    if (!$ArchivePath) {
        if ($NonInteractive) {throw 'ArchivePath is required.'}
        $ArchivePath=(Read-Host 'Full path to backup ZIP').Trim('"')
    }
    if (!$TargetDataDir) {
        if ($NonInteractive) {throw 'TargetDataDir is required.'}
        $TargetDataDir=(Read-Host 'New data directory (must not exist)').Trim('"')
    }
    & $python "$PSScriptRoot/data_backup.py" restore --archive $ArchivePath --destination $TargetDataDir
    if ($LASTEXITCODE -ne 0) {throw 'Restore failed. Existing data and configuration were not changed.'}
    Write-Output ('Restored data: '+$TargetDataDir)
    Write-Output 'Your active data directory was NOT changed. See backup/restore guide before switching.'
    if (!$NonInteractive) {Read-Host 'Press Enter to close'}
} catch {Write-Output $_.Exception.Message;if (!$NonInteractive) {Read-Host 'Press Enter to close'};exit 1}
