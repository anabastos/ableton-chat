# Diagnostico: dependencias, ponte do Live, chaves e (se o Live estiver aberto) o MCP.
#   .\scripts\doctor.ps1          .\scripts\doctor.ps1 --mcp
. "$PSScriptRoot\_common.ps1"
Push-Location (Join-Path $RepoDir 'server')
try { & (Get-Python) -m ableton_chat doctor @args } finally { Pop-Location }
