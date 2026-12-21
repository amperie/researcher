param([int]$Port=8091,[string]$BindAddress="127.0.0.1")
$ErrorActionPreference="Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$settings=Join-Path $HOME ".config/researcher/explorer/connections.dpapi"
Add-Type -AssemblyName System.Security
$bytes=[Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($settings),$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
$config=[Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json
$start=[Diagnostics.ProcessStartInfo]::new()
$start.FileName=(Resolve-Path .venv/Scripts/python.exe).Path
$start.WorkingDirectory=$PWD.Path
$start.UseShellExecute=$false
$start.Arguments="-m uvicorn web.app:app --host $([ipaddress]::Parse($BindAddress)) --port $Port"
foreach($prop in $config.PSObject.Properties){
    $start.EnvironmentVariables[$prop.Name]=[string]$prop.Value
}
$start.EnvironmentVariables["RESEARCHER_JOURNALS"]=""
$server=[Diagnostics.Process]::Start($start)
$server.WaitForExit()
exit $server.ExitCode
