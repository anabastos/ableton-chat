# Remove o servico. Dados em %USERPROFILE%\.ableton-chat e o Remote Script ficam.
. "$PSScriptRoot\_common.ps1"
Stop-ScheduledTask -TaskName 'ableton-chat' -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName 'ableton-chat' -Confirm:$false -ErrorAction SilentlyContinue
Write-Host "servico removido. Dados em $AppHome ficaram (apague a mao se quiser)."
Write-Host "Remote Script do Live: apague Remote Scripts\AbletonMCP da User Library ($(Find-UserLibrary))."
