# Instalador do ableton-chat para Windows: uv + Python, Remote Script do Live,
# config inicial, servico (Agendador de Tarefas, sobe no logon) e checagem de saude.
#
# Uso (PowerShell, na pasta do repo):
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
#   ... -ReplaceRemoteScript   substitui um Remote Script AbletonMCP de outro projeto
[CmdletBinding()]
param(
    [switch]$ReplaceRemoteScript,
    [int]$Port = 8790
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\scripts\_common.ps1"

$TaskName = 'ableton-chat'
New-Item -ItemType Directory -Force -Path (Join-Path $AppHome 'logs') | Out-Null

# 1) uv + Python ------------------------------------------------------------
Say 'Verificando uv (baixa o Python e roda o MCP server do Ableton)'
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    powershell -ExecutionPolicy ByPass -c 'irm https://astral.sh/uv/install.ps1 | iex'
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}
Ok "uv: $((Get-Command uv).Source)"

Say "Garantindo Python $PyVersion (gerenciado pelo uv)"
uv python install $PyVersion | Out-Null
$py  = Get-Python
$pyw = Get-PythonW
Ok "python: $py"

# 2) Remote Script do Live ----------------------------------------------------
$userLib = Find-UserLibrary
Say "Instalando o Remote Script AbletonMCP em $userLib\Remote Scripts"
New-Item -ItemType Directory -Force -Path (Join-Path $userLib 'Remote Scripts') | Out-Null
$installArgs = @($McpPkg, 'install', '--user-library', $userLib)
if ($ReplaceRemoteScript) { $installArgs += '--replace' }
& uvx @installArgs
if ($LASTEXITCODE -ne 0) {
    Warn 'o instalador do Remote Script falhou. Se ja existe um AbletonMCP de outro projeto,'
    Warn 'rode de novo com:  .\install.ps1 -ReplaceRemoteScript   (guarda uma copia do antigo)'
} else {
    Ok 'Remote Script pronto (Remote Scripts\AbletonMCP)'
}

# 3) Claude Code CLI ----------------------------------------------------------
if (Get-Command claude -ErrorAction SilentlyContinue) {
    Ok "Claude Code CLI: $((claude --version 2>$null) | Select-Object -First 1)"
} else {
    Warn "CLI 'claude' nao encontrado: o modo Claude precisa dele (o modo Hermes funciona sem)."
    Warn "  instale:  irm https://claude.ai/install.ps1 | iex   e depois rode 'claude' uma vez pra logar"
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Warn 'Git for Windows nao encontrado: o Claude Code no Windows precisa dele (winget install Git.Git).'
}

# 4) config inicial -----------------------------------------------------------
Say "Criando config em $AppHome"
Push-Location (Join-Path $RepoDir 'server')
try { & $py -c 'from ableton_chat.config import load_config; load_config()' } finally { Pop-Location }
$envFile = Join-Path $AppHome '.env'
if (-not (Test-Path $envFile)) {
    @(
        '# ableton-chat - segredos. Descomente e preencha o que for usar.',
        '#ANTHROPIC_API_KEY=sk-ant-...        # modo "anthropic" (API direta)',
        '#HERMES_API_KEY=...                  # modo "hermes" (api_server do Hermes)'
    ) | Set-Content -Path $envFile -Encoding UTF8
    # so o seu usuario le o arquivo
    icacls $envFile /inheritance:r /grant:r "$($env:USERNAME):(R,W)" | Out-Null
}
Ok 'config.json e .env prontos'

# 5) servico: tarefa agendada no logon ---------------------------------------
Say 'Registrando o servico (Agendador de Tarefas: sobe no logon, reinicia se cair)'
$action = New-ScheduledTaskAction -Execute $pyw -Argument '-m ableton_chat serve' `
          -WorkingDirectory (Join-Path $RepoDir 'server')
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description 'ableton-chat: janela de chat do Ableton (http://127.0.0.1:8790)' -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Ok "servico '$TaskName' registrado e iniciado"

# 6) espera o health ----------------------------------------------------------
$up = $false
foreach ($i in 1..30) {
    try { Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 2 | Out-Null; $up = $true; break }
    catch { Start-Sleep -Milliseconds 500 }
}
if ($up) { Ok "servidor no ar: http://127.0.0.1:$Port" }
else     { Warn "servidor ainda nao respondeu; veja $AppHome\logs\server.log" }

@"

------------------------------------------------------------
PROXIMO PASSO (uma vez so, dentro do Ableton Live 12):

  1. Feche e abra o Live de novo.
  2. Options > Settings > Link, Tempo & MIDI > Control Surface: escolha
     "AbletonMCP" numa linha vazia, Input e Output = None.
     (a barra de status mostra "AbletonMCP: Listening ... on port 9877")
  3. Abra a janela de chat:
     a) DENTRO do Live (Max for Live / Live Suite):
        abra device\AbletonChat.maxpat no Max e salve como Max for Live
        MIDI Effect (File > Save As... > .amxd); arraste pra qualquer track.
     b) FORA do Live:  .\scripts\open-browser.ps1   (janela de app do Edge/Chrome)

  Diagnostico:  .\scripts\doctor.ps1      Logs: $AppHome\logs\
------------------------------------------------------------
"@ | Write-Host
