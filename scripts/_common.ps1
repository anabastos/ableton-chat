# Funcoes e caminhos compartilhados pelos scripts do ableton-chat (Windows).
$RepoDir   = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$AppHome   = if ($env:ABLETON_CHAT_HOME) { $env:ABLETON_CHAT_HOME } else { Join-Path $env:USERPROFILE '.ableton-chat' }
$McpPkg    = 'mcp-server-ableton-live@2.0.1'
$PyVersion = '3.13'

function Say($m)  { Write-Host "> $m" -ForegroundColor Yellow }
function Ok($m)   { Write-Host "ok $m" -ForegroundColor Green }
function Warn($m) { Write-Host "!  $m" -ForegroundColor Magenta }

function Get-Python {
    $p = (uv python find $PyVersion 2>$null | Select-Object -First 1)
    if (-not $p) { throw "Python $PyVersion nao encontrado. Rode .\install.ps1 (ele instala via uv)." }
    return $p.Trim()
}

function Get-PythonW {
    $w = Join-Path (Split-Path (Get-Python)) 'pythonw.exe'
    if (Test-Path $w) { return $w }
    return Get-Python
}

# User Library do Live: a do Library.cfg (se voce mudou de lugar) ou a padrao em Documentos.
function Find-UserLibrary {
    $cfgs = Get-ChildItem "$env:APPDATA\Ableton\Live *\Preferences\Library.cfg" -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending
    foreach ($cfg in $cfgs) {
        $xml = Get-Content $cfg.FullName -Raw
        if ($xml -match '<UserLibrary>[\s\S]*?<ProjectPath Value="([^"]+)"[\s\S]*?<ProjectName Value="([^"]+)"') {
            $candidate = Join-Path $Matches[1] $Matches[2]
            if (Test-Path $candidate) { return $candidate }
        }
    }
    return Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Ableton\User Library'
}
