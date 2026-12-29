# Roda o servidor em primeiro plano (debug: logs no terminal).
# Pare o servico antes, senao a porta 8790 ja esta ocupada:
#   Stop-ScheduledTask ableton-chat
. "$PSScriptRoot\_common.ps1"
Push-Location (Join-Path $RepoDir 'server')
try { & (Get-Python) -m ableton_chat serve @args } finally { Pop-Location }
