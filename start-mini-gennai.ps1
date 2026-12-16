# ミニ源内：起動（Docker Desktop を入れて再起動したあと）
# このフォルダーで、普通の PowerShell から実行します:
#   powershell -ExecutionPolicy Bypass -File .\start-mini-gennai.ps1
# 中身を直したあとに作り直すときも、これを実行します。

# docker は進行状況を標準エラーに書くので、Windows PowerShell 5.1 で止まらないよう Continue にする
$ErrorActionPreference = 'Continue'
Set-Location -Path $PSScriptRoot

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host 'docker が見つかりません。先に setup-windows.ps1 を実行し、再起動してください。' -ForegroundColor Red
    exit 1
}
if (-not (Test-Path .env)) {
    Write-Host '.env がありません。.env.example をコピーして作ってください。' -ForegroundColor Red
    exit 1
}
function Get-EnvValue($name, $default) {
    $line = Get-Content .env | Where-Object { $_ -match "^\s*$name\s*=" } | Select-Object -First 1
    if ($line) { $v = ($line -split '=', 2)[1].Trim(); if ($v) { return $v } }
    return $default
}
if (-not (Get-EnvValue 'SAMPLE_APP_API_KEY' '')) {
    Write-Host '.env の SAMPLE_APP_API_KEY が空です。長いランダムな文字列を書いてください。' -ForegroundColor Red
    exit 1
}
# ウェブ検索（SearXNG）の秘密鍵。空なら作って .env に書く（ほかの人に教える必要はない値）
if (-not (Get-EnvValue 'SEARXNG_SECRET' '')) {
    $bytes = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $secret = -join ($bytes | ForEach-Object { $_.ToString('x2') })
    $envPath = Join-Path $PSScriptRoot '.env'
    $lines = @(Get-Content $envPath -Encoding UTF8 | Where-Object { $_ -notmatch '^\s*SEARXNG_SECRET\s*=' })
    $lines += "SEARXNG_SECRET=$secret"
    [IO.File]::WriteAllText($envPath, (($lines -join "`n") + "`n"), (New-Object Text.UTF8Encoding $false))
    Write-Host '.env に SEARXNG_SECRET を作りました。'
}
$portalPort = Get-EnvValue 'PORTAL_PORT' '8300'
$samplePort = Get-EnvValue 'SAMPLE_APP_PORT' '8301'

Write-Host 'Docker の起動を待っています（最大3分）…'
$ready = $false
for ($i = 0; $i -lt 36; $i++) {
    docker info *> $null
    if ($LASTEXITCODE -eq 0) { $ready = $true; break }
    if ($i -eq 0) {
        $exe = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
        if (Test-Path $exe) { Start-Process $exe }
    }
    Start-Sleep -Seconds 5
}
if (-not $ready) {
    Write-Host 'Docker が起動しません。Docker Desktop を開いて、エラーや確認が出ていないか見てください。' -ForegroundColor Red
    Write-Host 'Docker Desktop が動いているのにこう出るときは、docker-users グループに入っていないことが多いです。' -ForegroundColor Yellow
    Write-Host '管理者の PowerShell で次を実行し、サインアウトしてからサインインし直してください:' -ForegroundColor Yellow
    Write-Host "  net localgroup docker-users $env:USERNAME /add"
    exit 1
}

Write-Host 'ミニ源内を作って起動します（初回は数分かかります）…'
docker compose up -d --build
if ($LASTEXITCODE -ne 0) {
    Write-Host 'docker compose が失敗しました。上のエラーを確かめてください。' -ForegroundColor Red
    exit 1
}

Write-Host '起動を確かめています…'
$ok = $false
for ($i = 0; $i -lt 20; $i++) {
    try {
        $info = Invoke-RestMethod -Uri "http://localhost:$portalPort/api/llm" -TimeoutSec 3 -ErrorAction Stop
        $health = Invoke-RestMethod -Uri "http://localhost:$samplePort/health" -TimeoutSec 3 -ErrorAction Stop
        $ok = $true
        break
    } catch { Start-Sleep -Seconds 2 }
}
if (-not $ok) {
    Write-Host '応答がありません。docker compose logs で中身を確かめてください。' -ForegroundColor Red
    exit 1
}

Write-Host ''
Write-Host ("OK：ポータル（生成AI: {0}）、サンプルAIアプリ（{1} / {2}）" -f $info.provider, $health.provider, $health.model) -ForegroundColor Green
Write-Host "この PC では http://localhost:$portalPort を開いてください。"
$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.PrefixOrigin -in 'Dhcp', 'Manual' -and $_.IPAddress -notlike '169.254.*' -and $_.InterfaceAlias -notlike '*WSL*' } |
    Select-Object -ExpandProperty IPAddress
foreach ($ip in $ips) { Write-Host "LAN の他の PC からは http://${ip}:$portalPort （候補）" }
Write-Host 'この PC では開けるのに他の PC から開けないときは、Docker の通信を「ブロック」する規則が'
Write-Host 'Windows ファイアウォールにできていないか確かめてください（ブロックの規則は許可より優先されます）。'
Write-Host 'サンプルAIアプリは、最初の起動のときにポータルへ自動で登録されます。'
