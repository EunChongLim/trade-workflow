#Requires -Version 5.1
<#
.SYNOPSIS
    swing-trader 개발 서버 실행 / 재실행 스크립트.

.DESCRIPTION
    이 파일 하나로 실행과 재실행을 모두 처리한다.
    이미 떠 있는 서버가 있으면 먼저 정리하고 새로 띄우므로,
    "재실행"은 그냥 이 스크립트를 다시 돌리면 된다.

    수행 순서
      1. 기존 백엔드(:8000) / 프론트(:5173) 프로세스 정리
      2. 전제 조건 확인 (uv / node / pnpm)
      3. backend/.env 확인 (없으면 .env.example 에서 생성)
      4. 의존성 확인 (node_modules / backend/.venv)
      5. 두 서버 동시 기동 + 준비되면 브라우저 자동 오픈

.EXAMPLE
    .\run.ps1
    실행(또는 재실행). Ctrl+C 로 두 서버 모두 종료.

.EXAMPLE
    .\run.ps1 -Stop
    띄워둔 서버만 정리하고 끝낸다.

.EXAMPLE
    .\run.ps1 -Only backend
    백엔드만 띄운다. (frontend 도 가능)

.EXAMPLE
    .\run.ps1 -Install
    의존성을 강제로 다시 설치한 뒤 실행한다.
#>
[CmdletBinding()]
param(
    [switch] $Stop,
    [switch] $NoBrowser,
    [switch] $Install,
    [ValidateSet('all', 'backend', 'frontend')]
    [string] $Only = 'all',
    [int] $BackendPort = 8000,
    [int] $FrontendPort = 5173
)

$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $Root

# ---------------------------------------------------------------
# 출력 헬퍼
# ---------------------------------------------------------------
function Write-Step ([string] $Message) { Write-Host ''; Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Ok   ([string] $Message) { Write-Host "    - $Message" -ForegroundColor DarkGray }
function Write-Note ([string] $Message) { Write-Host "    ! $Message" -ForegroundColor Yellow }
function Write-Kill ([string] $Message) { Write-Host "    x $Message" -ForegroundColor Magenta }

function Stop-WithError ([string] $Message) {
    Write-Host ''
    Write-Host "[중단] $Message" -ForegroundColor Red
    Write-Host ''
    exit 1
}

# ---------------------------------------------------------------
# 포트 정리 — "재실행"의 핵심
# ---------------------------------------------------------------

# 지정 포트를 LISTEN 중인 프로세스 ID 목록.
# Get-NetTCPConnection 이 없는 환경을 위해 netstat 폴백을 둔다.
function Get-PortOwner ([int] $Port) {
    $owners = @()
    try {
        $owners = @(
            Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop |
                Select-Object -ExpandProperty OwningProcess -Unique
        )
    }
    catch {
        $matched = netstat -ano -p tcp 2>$null |
            Select-String -Pattern ":$Port\s" |
            Select-String -Pattern 'LISTENING'
        foreach ($line in $matched) {
            $fields = ($line.ToString().Trim() -split '\s+')
            $candidate = $fields[$fields.Length - 1]
            if ($candidate -match '^\d+$') { $owners += [int] $candidate }
        }
        $owners = @($owners | Sort-Object -Unique)
    }
    # PID 0(Idle) / 4(System) 은 건드리지 않는다.
    return @($owners | Where-Object { $_ -gt 4 })
}

function Get-ProcessInfo ([int] $ProcessId) {
    try { return Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction Stop }
    catch { return $null }
}

# 프로세스를 자식까지 함께 종료한다.
#
# taskkill 을 cmd 로 감싸는 이유: PowerShell 5.1 은 네이티브 실행 파일의
# stderr 를 파이프로 받으면 각 줄을 ErrorRecord 로 감싸고,
# $ErrorActionPreference = 'Stop' 아래에서 그게 종료 에러로 승격된다.
# 이미 부모와 함께 사라진 PID 를 다시 kill 할 때 실제로 터졌다.
# cmd 안에서 삼켜 버리면 PowerShell 은 아무것도 보지 못한다.
function Invoke-TaskKill ([int] $ProcessId) {
    if ($ProcessId -le 4) { return }
    cmd /c "taskkill /PID $ProcessId /T /F >nul 2>&1"
}

function Test-ProcessAlive ([int] $ProcessId) {
    try {
        $null = Get-Process -Id $ProcessId -ErrorAction Stop
        return $true
    }
    catch { return $false }
}

# 포트를 쥔 프로세스의 "진짜 뿌리"를 찾는다.
#
# 왜 필요한가: 리스너만 죽이면 감싸고 있는 부모가 살아남는다.
#   pnpm dev -> concurrently(node) -> vite(node)
#   uv run   -> uvicorn 리로더 -> 워커   (워커만 죽이면 리로더가 다시 띄운다)
#
# 그래서 node/python 계열 부모를 따라 올라가되, 이 저장소 경로를 명령줄에
# 담고 있는 것까지만 올라간다. 터미널이나 무관한 프로세스로 번지지 않도록
# powershell/cmd 는 의도적으로 제외한다.
function Get-KillRoot ([int] $ProcessId) {
    $walkable = @('node', 'pnpm', 'npm', 'python', 'pythonw', 'uv', 'uvicorn')
    $best = $ProcessId
    $cursor = $ProcessId

    for ($hop = 0; $hop -lt 8; $hop++) {
        $current = Get-ProcessInfo $cursor
        if ($null -eq $current) { break }

        $parentId = [int] $current.ParentProcessId
        if ($parentId -le 4) { break }

        $parent = Get-ProcessInfo $parentId
        if ($null -eq $parent) { break }

        $parentName = [System.IO.Path]::GetFileNameWithoutExtension($parent.Name).ToLower()
        if ($walkable -notcontains $parentName) { break }

        $commandLine = $parent.CommandLine
        if ([string]::IsNullOrEmpty($commandLine)) { break }
        if ($commandLine -notlike "*$Root*") { break }

        $best = $parentId
        $cursor = $parentId
    }

    return $best
}

function Stop-Port ([int] $Port, [string] $Label) {
    $owners = Get-PortOwner $Port
    if ($owners.Count -eq 0) {
        Write-Ok "$Label (:$Port) — 떠 있는 프로세스 없음"
        return
    }

    foreach ($owner in $owners) {
        $killRoot = Get-KillRoot $owner

        # 이 스크립트 자신은 절대 죽이지 않는다.
        if ($killRoot -eq $PID) {
            Write-Note "$Label (:$Port) PID $owner — 이 스크립트 자신이라 건너뜀"
            continue
        }

        $name = '알 수 없음'
        try { $name = (Get-Process -Id $killRoot -ErrorAction Stop).ProcessName } catch { }

        if ($killRoot -eq $owner) {
            Write-Kill "$Label (:$Port) 종료 — PID $killRoot ($name)"
        }
        else {
            Write-Kill "$Label (:$Port) 종료 — PID $killRoot ($name), 리스너 PID $owner 의 부모"
        }

        # /T 로 자식까지 함께 정리 (uvicorn 리로더의 워커, concurrently 의 자식들)
        Invoke-TaskKill $killRoot
    }

    # 포트가 실제로 풀릴 때까지 짧게 기다린다.
    for ($wait = 0; $wait -lt 20; $wait++) {
        if ((Get-PortOwner $Port).Count -eq 0) { return }
        Start-Sleep -Milliseconds 150
    }
    Write-Note "$Label (:$Port) 가 아직 사용 중입니다. 다른 프로그램이 쓰고 있을 수 있습니다."
}

# 포트를 쥐지 않은 고아 프로세스 정리.
#
# 포트 정리만으로는 부족하다. vite 의 부모가 전역 설치된 pnpm 이라
# 명령줄에 저장소 경로가 없어 조상 추적이 거기서 멈추고, 그 위의
# concurrently 오케스트레이터가 살아남는다. 앞선 실행이 남긴 vite 도
# 포트를 뺏긴 채 떠 있을 수 있다.
#
# 오탐을 막기 위해 "이 저장소 경로 + 개발 서버 고유 표식" 두 조건을
# 모두 만족하는 것만 종료한다. vitest/pytest 같은 도구는 표식이
# 달라 걸리지 않는다.
function Stop-StrayDevProcess {
    # 저장소 경로와 함께 나타나야만 우리 것으로 인정하는 일반 표식.
    $scopedMarkers = @(
        '\concurrently\dist\bin\concurrently.js',
        '\vite\bin\vite.js',
        'dev:backend',
        'dev:frontend'
    )
    # 그 자체로 이 저장소를 특정하는 표식.
    # uvicorn 은 backend/ 에서 실행돼 명령줄에 저장소 경로가 없을 수 있어,
    # 경로 조건을 걸면 고아 리로더를 놓친다.
    $uniqueMarkers = @(
        'swing_trader.main:app'
    )

    $candidates = @()
    try {
        $candidates = @(
            Get-CimInstance Win32_Process -ErrorAction Stop |
                Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine }
        )
    }
    catch { return }

    $stopped = 0
    foreach ($candidate in $candidates) {
        $commandLine = $candidate.CommandLine
        $isDevServer = $false

        foreach ($marker in $uniqueMarkers) {
            if ($commandLine -like "*$marker*") { $isDevServer = $true; break }
        }
        if (-not $isDevServer -and ($commandLine -like "*$Root*")) {
            foreach ($marker in $scopedMarkers) {
                if ($commandLine -like "*$marker*") { $isDevServer = $true; break }
            }
        }
        if (-not $isDevServer) { continue }

        # 앞서 부모를 트리째 죽이면서 이미 사라졌을 수 있다.
        if (-not (Test-ProcessAlive $candidate.ProcessId)) { continue }

        Write-Kill "잔여 정리 — PID $($candidate.ProcessId) ($($candidate.Name))"
        Invoke-TaskKill ([int] $candidate.ProcessId)
        $stopped++
    }

    if ($stopped -eq 0) { Write-Ok '잔여 개발 서버 프로세스 없음' }
}

# ---------------------------------------------------------------
# 1. 기존 서버 정리
# ---------------------------------------------------------------
Write-Step '기존 서버 정리'
if ($Only -ne 'frontend') { Stop-Port -Port $BackendPort  -Label '백엔드' }
if ($Only -ne 'backend')  { Stop-Port -Port $FrontendPort -Label '프론트' }
Stop-StrayDevProcess

if ($Stop) {
    Write-Host ''
    Write-Host '정리 완료. (-Stop 이라 기동은 건너뜁니다)' -ForegroundColor Green
    Write-Host ''
    exit 0
}

# ---------------------------------------------------------------
# 2. 전제 조건
# ---------------------------------------------------------------
Write-Step '전제 조건 확인'

$required = @()
if ($Only -ne 'frontend') { $required += 'uv' }
$required += @('node', 'pnpm')

foreach ($tool in $required) {
    $found = Get-Command $tool -ErrorAction SilentlyContinue
    if ($null -eq $found) {
        $hint = switch ($tool) {
            'uv'   { 'https://docs.astral.sh/uv/   설치: powershell -c "irm https://astral.sh/uv/install.ps1 | iex"' }
            'node' { 'https://nodejs.org  (>= 20)' }
            'pnpm' { 'npm install -g pnpm' }
        }
        Stop-WithError "'$tool' 를 찾을 수 없습니다. 설치 후 다시 실행하세요.`n         $hint"
    }
    Write-Ok "$tool — $($found.Source)"
}

$nodeVersion = (node --version) -replace '^v', ''
$nodeMajor = [int] ($nodeVersion -split '\.')[0]
if ($nodeMajor -lt 20) {
    Stop-WithError "node >= 20 이 필요합니다. 현재 v$nodeVersion"
}

# ---------------------------------------------------------------
# 3. 개인 설정 (.env)
# ---------------------------------------------------------------
if ($Only -ne 'frontend') {
    Write-Step '개인 설정 확인'
    $envPath = Join-Path $Root 'backend\.env'
    $envSample = Join-Path $Root 'backend\.env.example'

    if (-not (Test-Path -LiteralPath $envPath)) {
        if (-not (Test-Path -LiteralPath $envSample)) {
            Stop-WithError 'backend/.env 도 backend/.env.example 도 없습니다.'
        }
        Copy-Item -LiteralPath $envSample -Destination $envPath
        Write-Note 'backend/.env 를 .env.example 에서 새로 만들었습니다.'
        Write-Note 'KIS_DATA_APP_KEY / KIS_DATA_APP_SECRET 를 채워야 시장 데이터 노드가 동작합니다.'
        Write-Note '발급: https://apiportal.koreainvestment.com'
    }
    else {
        $envText = Get-Content -LiteralPath $envPath -Raw -Encoding UTF8
        if ($envText -match '(?m)^\s*KIS_DATA_APP_KEY\s*=\s*\S') {
            Write-Ok 'backend/.env — KIS 데이터 키 설정됨'
        }
        else {
            Write-Note 'backend/.env 의 KIS_DATA_APP_KEY 가 비어 있습니다. 시장 데이터 노드가 안내 에러를 냅니다.'
        }
    }
}

# ---------------------------------------------------------------
# 4. 의존성
# ---------------------------------------------------------------
Write-Step '의존성 확인'

$needNodeInstall = $Install `
    -or (-not (Test-Path -LiteralPath (Join-Path $Root 'node_modules'))) `
    -or (-not (Test-Path -LiteralPath (Join-Path $Root 'frontend\node_modules')))

if ($needNodeInstall) {
    Write-Host '    pnpm install ...' -ForegroundColor DarkGray
    pnpm install
    if ($LASTEXITCODE -ne 0) { Stop-WithError 'pnpm install 실패' }
}
else {
    Write-Ok 'node_modules — 설치됨'
}

if ($Only -ne 'frontend') {
    $needPyInstall = $Install -or (-not (Test-Path -LiteralPath (Join-Path $Root 'backend\.venv')))
    if ($needPyInstall) {
        Write-Host '    uv sync ...' -ForegroundColor DarkGray
        Push-Location (Join-Path $Root 'backend')
        try {
            uv sync
            if ($LASTEXITCODE -ne 0) { Stop-WithError 'uv sync 실패' }
        }
        finally { Pop-Location }
    }
    else {
        Write-Ok 'backend/.venv — 설치됨'
    }
}

# ---------------------------------------------------------------
# 5. 기동
# ---------------------------------------------------------------
$appUrl = "http://localhost:$FrontendPort"

Write-Step '서버 기동'
switch ($Only) {
    'backend'  { Write-Ok "백엔드만 — http://localhost:$BackendPort/docs" }
    'frontend' { Write-Ok "프론트만 — $appUrl" }
    default {
        Write-Ok "백엔드  http://localhost:$BackendPort/docs"
        Write-Ok "프론트  $appUrl"
    }
}
Write-Host ''
Write-Host '    Ctrl+C 로 종료합니다. 다시 띄우려면 이 스크립트를 그냥 다시 실행하세요.' -ForegroundColor DarkGray
Write-Host ''

# 프론트가 실제로 응답하면 브라우저를 연다 (백그라운드 잡).
$browserJob = $null
if ((-not $NoBrowser) -and ($Only -ne 'backend')) {
    $browserJob = Start-Job -ScriptBlock {
        param($Port, $Url)
        for ($attempt = 0; $attempt -lt 120; $attempt++) {
            try {
                $client = New-Object System.Net.Sockets.TcpClient
                $client.Connect('127.0.0.1', $Port)
                $client.Close()
                Start-Sleep -Milliseconds 500
                Start-Process $Url
                return
            }
            catch { Start-Sleep -Milliseconds 500 }
        }
    } -ArgumentList $FrontendPort, $appUrl
}

try {
    switch ($Only) {
        'backend'  { pnpm run dev:backend }
        'frontend' { pnpm run dev:frontend }
        default    { pnpm dev }
    }
}
finally {
    if ($null -ne $browserJob) {
        Stop-Job   -Job $browserJob -ErrorAction SilentlyContinue
        Remove-Job -Job $browserJob -Force -ErrorAction SilentlyContinue
    }
    Write-Host ''
    Write-Host '서버가 종료되었습니다.' -ForegroundColor DarkGray
    Write-Host ''
}
