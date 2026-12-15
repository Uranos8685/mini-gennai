# ミニ源内：Windows の下準備（Docker Desktop を入れる前に1回だけ実行）
# 管理者の PowerShell で、このフォルダーに移動してから実行します:
#   powershell -ExecutionPolicy Bypass -File .\setup-windows.ps1
# 別の PC の Ollama を使うときは、その URL を付けます:
#   powershell -ExecutionPolicy Bypass -File .\setup-windows.ps1 -OllamaUrl http://192.168.1.20:11434

param(
    [string]$OllamaUrl = 'http://localhost:11434',
    [string]$WslMemory = '4GB'
)

$ErrorActionPreference = 'Stop'
Set-Location -Path $PSScriptRoot

function Write-Step($text) { Write-Host ''; Write-Host "=== $text" -ForegroundColor Cyan }

function Get-EnvValue($name, $default) {
    foreach ($file in '.env', '.env.example') {
        if (Test-Path $file) {
            $line = Get-Content $file | Where-Object { $_ -match "^\s*$name\s*=" } | Select-Object -First 1
            if ($line) { $v = ($line -split '=', 2)[1].Trim(); if ($v) { return $v } }
        }
    }
    return $default
}

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host '管理者の PowerShell で実行してください（スタートを右クリック → ターミナル（管理者））。' -ForegroundColor Red
    exit 1
}

# 1. Hyper-V の仮想マシンが、再起動のあと自動で起動するか
#    Docker Desktop を入れると再起動が要ります。止まると困る仮想マシンがあれば、ここで確かめます。
Write-Step '1/5 Hyper-V の仮想マシンの自動開始'
if (Get-Command Get-VM -ErrorAction SilentlyContinue) {
    $vms = @(Get-VM)
    if ($vms.Count -eq 0) { Write-Host '仮想マシンはありません。' }
    foreach ($vm in $vms) {
        $autoOk = ($vm.AutomaticStartAction -eq 'Start') -or ($vm.AutomaticStartAction -eq 'StartIfRunning' -and $vm.State -eq 'Running')
        Write-Host ("{0}: 状態 {1}、自動開始 {2}" -f $vm.Name, $vm.State, $vm.AutomaticStartAction)
        if (-not $autoOk -and $vm.State -eq 'Running') {
            $ans = Read-Host "  再起動のあと $($vm.Name) が自動で起動しない設定です。「常に自動的に起動する」に変えますか？ (y/n)"
            if ($ans -eq 'y') { Set-VM -VM $vm -AutomaticStartAction Start; Write-Host '  変更しました。' -ForegroundColor Green }
        }
    }
} else {
    Write-Host 'Hyper-V は使われていません。'
}

# 2. Ollama に届くか
Write-Step "2/5 Ollama（$OllamaUrl）に届くか"
try {
    $tags = Invoke-RestMethod -Uri ($OllamaUrl.TrimEnd('/') + '/api/tags') -TimeoutSec 5
    Write-Host ("OK：モデル {0} 個" -f @($tags.models).Count) -ForegroundColor Green
} catch {
    Write-Host 'Ollama に届きません。Ollama の起動と、相手の PC のファイアウォールを確かめてください（Gemini だけでも動きます）。' -ForegroundColor Yellow
}

# 3. LAN の他の PC からポータルを開けるようにする（同じサブネットからだけ）
$ports = @([int](Get-EnvValue 'PORTAL_PORT' 8300), [int](Get-EnvValue 'SAMPLE_APP_PORT' 8301))
Write-Step ("3/5 ファイアウォール（{0} 番を同じ LAN からだけ許可）" -f ($ports -join '、'))
if (Get-NetFirewallRule -DisplayName 'mini-gennai' -ErrorAction SilentlyContinue) {
    Write-Host 'すでにあります。' -ForegroundColor Green
} else {
    New-NetFirewallRule -DisplayName 'mini-gennai' -Direction Inbound -Protocol TCP -LocalPort $ports -RemoteAddress LocalSubnet -Action Allow | Out-Null
    Write-Host '追加しました。' -ForegroundColor Green
}

# 4. Docker（WSL2）が使うメモリの上限
Write-Step '4/5 WSL2 のメモリ上限'
$wslconfig = Join-Path $env:USERPROFILE '.wslconfig'
if (Test-Path $wslconfig) {
    Write-Host "$wslconfig がすでにあるので、変えません。中身:"
    Get-Content $wslconfig | ForEach-Object { Write-Host "  $_" }
} else {
    Set-Content -Path $wslconfig -Value "[wsl2]`r`nmemory=$WslMemory`r`n" -Encoding ASCII
    Write-Host "$wslconfig を作り、Docker（WSL2）が使うメモリを $WslMemory までにしました。" -ForegroundColor Green
}

# 5. Docker Desktop
Write-Step '5/5 Docker Desktop'
if (Get-Command docker -ErrorAction SilentlyContinue) {
    Write-Host 'すでに入っています。' -ForegroundColor Green
    $needReboot = $false
} else {
    Write-Host 'winget で Docker Desktop を入れます。利用条件の確認が出たら、内容を読んで同意してください。'
    $ErrorActionPreference = 'Continue'
    winget install --exact --id Docker.DockerDesktop
    if ($LASTEXITCODE -ne 0) {
        Write-Host "winget が失敗しました（終了コード $LASTEXITCODE）。https://www.docker.com/products/docker-desktop/ から入れてください。" -ForegroundColor Red
        exit 1
    }
    $needReboot = $true
}

Write-Host ''
Write-Host '---------------------------------------------' -ForegroundColor Cyan
if ($needReboot) {
    Write-Host '次にやること:' -ForegroundColor Cyan
    Write-Host '  1. PC を再起動します（Hyper-V の仮想マシンも止まります）。'
    Write-Host '  2. サインインしたら Docker Desktop を起動し、利用条件を確認します。WSL の更新を求められたら従います。'
    Write-Host '  3. Docker Desktop の Settings → General で「Start Docker Desktop when you sign in to your computer」をオンにします。'
    Write-Host '  4. このフォルダーで、普通の PowerShell から次を実行します:'
    Write-Host '       powershell -ExecutionPolicy Bypass -File .\start-mini-gennai.ps1'
} else {
    Write-Host '次は、普通の PowerShell から次を実行します:' -ForegroundColor Cyan
    Write-Host '  powershell -ExecutionPolicy Bypass -File .\start-mini-gennai.ps1'
}
