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
    Tailscale 이 연결돼 있으면 폰 접속 릴레이도 자동으로 함께 뜬다
    (http://<Tailscale IP>:5173, docs/mobile-remote.md). 끄려면 -LocalOnly.

.EXAMPLE
    .\run.ps1 -LocalOnly
    Tailscale 이 있어도 폰 접속 릴레이 없이 이 머신 전용으로만 띄운다.

.EXAMPLE
    .\run.ps1 -Stop
    띄워둔 서버만 정리하고 끝낸다.

.EXAMPLE
    .\run.ps1 -Only backend
    백엔드만 띄운다. (frontend 도 가능)

.EXAMPLE
    .\run.ps1 -Install
    의존성을 강제로 다시 설치한 뒤 실행한다.

.EXAMPLE
    .\run.ps1 -Prod
    프로덕션 모드. 프론트를 빌드해서 백엔드(:8000) 하나가 화면까지 서빙한다.
    Vite dev 서버가 없으므로 단일 오리진 — http://localhost:8000 으로 접속.
    바인드는 기본 그대로 127.0.0.1(이 머신 전용).

.EXAMPLE
    .\run.ps1 -Prod -BindHost 0.0.0.0
    같은 네트워크의 다른 사람도 접속할 수 있게 연다. **명시적 opt-in**이다.
    이 앱은 HTTPS를 자체 종단하지 않으므로 리버스 프록시(nginx/Caddy) 뒤에 두세요.

.EXAMPLE
    .\run.ps1 -Tailscale
    모바일 원격 접속 모드 (docs/mobile-remote.md). -Prod 를 함의하고, 이 PC의
    Tailscale 주소(100.x.x.x)에만 바인드한다 — 내 Tailscale 계정 기기(폰 등)만
    접속할 수 있고, 인터넷은 물론 집 공유기 LAN 에도 열리지 않는다.
    터널 자체가 WireGuard 암호화라 리버스 프록시 없이 http 로 안전하다.
#>
[CmdletBinding()]
param(
    [switch] $Stop,
    [switch] $NoBrowser,
    [switch] $Install,
    [switch] $Prod,
    # 모바일 원격 접속 (docs/mobile-remote.md) — -Prod 함의 + Tailscale IP 바인드.
    [switch] $Tailscale,
    # 기본(개발) 실행은 Tailscale이 연결돼 있으면 폰 접속 릴레이를 자동으로
    # 함께 띄운다 — 이 스위치는 그 자동 활성만 끈다(이 머신 전용).
    [switch] $LocalOnly,
    [ValidateSet('all', 'backend', 'frontend')]
    [string] $Only = 'all',
    [int] $BackendPort = 8000,
    [int] $FrontendPort = 5173,
    # 바인드 주소. 기본은 로컬 전용 — 외부 노출은 이 값을 바꾸는 명시적 결정이다.
    # (`$Host` 는 PowerShell 자동 변수라 파라미터 이름으로 쓸 수 없다.)
    [string] $BindHost = '127.0.0.1'
)

$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $Root

# ---------------------------------------------------------------
# Tailscale 감지 — 이 PC 의 Tailscale IPv4(100.x). 미설치/미연결이면 $null.
# PS 5.1 은 네이티브 stderr 를 ErrorRecord 로 승격시키므로 cmd 로 감싼다
# (Invoke-TaskKill 과 같은 이유). 미로그인/데몬 정지면 stdout 이 비어 있다.
# ---------------------------------------------------------------
function Get-TailscaleIp {
    $tsExe = $null
    $tsCmd = Get-Command tailscale -ErrorAction SilentlyContinue
    if ($null -ne $tsCmd) { $tsExe = $tsCmd.Source }
    elseif (Test-Path -LiteralPath "$env:ProgramFiles\Tailscale\tailscale.exe") {
        $tsExe = "$env:ProgramFiles\Tailscale\tailscale.exe"
    }
    if ($null -eq $tsExe) { return $null }

    $tsIp = (cmd /c "`"$tsExe`" ip -4 2>nul" | Select-Object -First 1)
    if ($null -ne $tsIp) { $tsIp = $tsIp.Trim() }
    if ([string]::IsNullOrEmpty($tsIp) -or $tsIp -notmatch '^100\.') { return $null }
    return $tsIp
}

# ---------------------------------------------------------------
# Tailscale 모드 — 폰(내 Tailscale 계정 기기)에서 접속하는 원격 모드.
# 단일 오리진이어야 하므로 -Prod 를 함의하고, 바인드는 Tailscale IP **에만**
# 건다 — 0.0.0.0 과 달리 집 공유기 LAN 에도 열리지 않는다.
# ---------------------------------------------------------------
if ($Tailscale) {
    $Prod = $true

    $tsIp = Get-TailscaleIp
    if ($null -eq $tsIp) {
        Write-Host ''
        Write-Host '[중단] Tailscale 을 찾지 못했습니다 (미설치이거나 로그인/연결이 꺼져 있음).' -ForegroundColor Red
        Write-Host '       1) https://tailscale.com/download 에서 PC 용을 설치하고 로그인하세요.' -ForegroundColor Red
        Write-Host '       2) 폰에도 Tailscale 앱을 설치해 같은 계정으로 로그인하세요.' -ForegroundColor Red
        Write-Host '       이미 설치했다면 트레이 아이콘에서 연결 상태를 확인하세요 (tailscale status).' -ForegroundColor Red
        Write-Host '       자세한 순서: docs/mobile-remote.md' -ForegroundColor Red
        Write-Host ''
        exit 1
    }
    $BindHost = $tsIp
}

# 프로덕션 모드는 백엔드 한 프로세스가 전부다 — 프론트 dev 서버가 없다.
if ($Prod -and $Only -eq 'frontend') {
    Write-Host ''
    Write-Host '[중단] -Prod 는 백엔드 한 프로세스로 뜹니다. -Only frontend 와 함께 쓸 수 없습니다.' -ForegroundColor Red
    Write-Host ''
    exit 1
}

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
        'dev:frontend',
        'tailscale-dev-relay.mjs'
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
# 4-b. 프론트 빌드 (프로덕션 모드에서만)
# ---------------------------------------------------------------
# 프로덕션은 Vite dev 서버가 없다. 백엔드가 `frontend/dist` 를 그대로 서빙하므로
# 빌드가 없으면 화면이 404 안내로 뜬다 — 기동 전에 반드시 굽는다.
if ($Prod) {
    Write-Step '프론트 빌드 (vite build)'
    Push-Location (Join-Path $Root 'frontend')
    try {
        pnpm run build
        if ($LASTEXITCODE -ne 0) { Stop-WithError 'vite build 실패' }
    }
    finally { Pop-Location }
    Write-Ok 'frontend/dist — 생성됨'
}

# ---------------------------------------------------------------
# 5. 기동
# ---------------------------------------------------------------
if ($Prod) {
    # 단일 오리진 — 백엔드 하나가 API·WS·화면을 전부 낸다.
    $appPort = $BackendPort
}
else {
    $appPort = $FrontendPort
}
# 특정 IP 에만 바인드하면(예: -Tailscale 의 100.x) localhost 로는 연결되지
# 않는다 — PC 브라우저도 그 IP 로 접속해야 한다. 0.0.0.0 은 전부 듣는
# 것이라 localhost 가 그대로 통한다.
$connectHost = 'localhost'
if ($BindHost -notin @('127.0.0.1', 'localhost', '::1', '0.0.0.0')) {
    $connectHost = $BindHost
}
$appUrl = "http://${connectHost}:$appPort"

# ---------------------------------------------------------------
# 기본(개발) 실행의 폰 접속 자동 활성 (docs/mobile-remote.md)
# ---------------------------------------------------------------
# Tailscale 이 연결돼 있으면 릴레이(scripts/tailscale-dev-relay.mjs)를 함께
# 띄워 100.x:5173 → localhost:5173 으로 넘긴다. Vite 를 0.0.0.0 으로 여는
# 대신 릴레이를 쓰는 이유: 그러면 집 공유기 LAN 에도 노출되는데, LAN 노출은
# 이 저장소에서 명시적 opt-in(-BindHost)이다. 릴레이는 Tailscale 주소에만
# 듣는다 — 접속 가능한 것은 내 Tailscale 계정 기기뿐.
$devTailscaleIp = $null
$relayProc = $null
if (-not $Prod -and -not $LocalOnly -and $Only -eq 'all') {
    $devTailscaleIp = Get-TailscaleIp
}
if ($null -ne $devTailscaleIp) {
    # 백엔드 CSRF Origin 허용 — 폰에서 온 요청의 Origin(http://100.x:5173)은
    # 루프백도, 자기 자신(vite 프록시가 Host 를 localhost:8000 으로 바꾼다)도
    # 아니라서 명시로 허용해야 로그인·WS 가 403 나지 않는다. 셸 env 가 .env 를
    # 이기므로(load_dotenv override=False) 덮기 전에 .env 값을 읽어 병합한다.
    $originParts = @()
    if (-not [string]::IsNullOrEmpty($env:SWING_TRADER_ALLOWED_ORIGINS)) {
        $originParts += ($env:SWING_TRADER_ALLOWED_ORIGINS -split ',')
    }
    else {
        $envFile = Join-Path $Root 'backend\.env'
        if (Test-Path -LiteralPath $envFile) {
            $line = Select-String -LiteralPath $envFile -Pattern '^\s*SWING_TRADER_ALLOWED_ORIGINS\s*=\s*(.+)$' |
                Select-Object -First 1
            if ($null -ne $line) { $originParts += ($line.Matches[0].Groups[1].Value -split ',') }
        }
    }
    $originParts += "http://${devTailscaleIp}:$FrontendPort"
    $originParts = @($originParts | ForEach-Object { $_.Trim() } | Where-Object { $_ } | Select-Object -Unique)
    $env:SWING_TRADER_ALLOWED_ORIGINS = ($originParts -join ',')

    # 타깃은 127.0.0.1 이 아니라 localhost — Node 20 에서 Vite 는 localhost 를
    # ::1(IPv6)로 해석해 **v6 에만** 듣는다(실측: netstat [::1]:5173 뿐).
    # 릴레이의 net.connect 는 localhost 면 v6/v4 를 모두 시도한다.
    $relayProc = Start-Process node -ArgumentList @(
        (Join-Path $Root 'scripts\tailscale-dev-relay.mjs'),
        $devTailscaleIp, "$FrontendPort", 'localhost', "$FrontendPort"
    ) -WindowStyle Hidden -PassThru
}

Write-Step '서버 기동'
if ($Prod) {
    Write-Ok "프로덕션(단일 오리진) — $appUrl"
    Write-Ok "API 문서 — $appUrl/docs"
    Write-Ok '워커 1개 고정 — 저장소 락이 프로세스 안에 있어 늘리면 데이터가 깨집니다.'
    if ($Tailscale) {
        Write-Ok "바인드 $BindHost — 내 Tailscale 기기 전용 (LAN·인터넷 비공개)"
        Write-Note "폰에서 접속: $appUrl  (폰의 Tailscale 이 연결돼 있어야 합니다)"
        Write-Note '터널이 WireGuard 암호화라 http 그대로 안전합니다 (docs/mobile-remote.md).'
    }
    elseif ($BindHost -ne '127.0.0.1' -and $BindHost -ne 'localhost' -and $BindHost -ne '::1') {
        Write-Note "외부 노출 바인드($BindHost) — 이 앱은 HTTPS를 자체 종단하지 않습니다."
        Write-Note 'nginx/Caddy 같은 리버스 프록시 뒤에 두고 프록시에서 TLS를 끝내세요.'
        Write-Note 'https 로 서비스한다면 SWING_TRADER_COOKIE_SECURE=1 도 함께 켜세요.'
        Write-Note '프록시를 쓴다면 원래 Host 헤더를 보존하세요 (proxy_set_header Host $host).'
        Write-Note '  바꿔 넘기면 로그인 화면은 뜨는데 로그인만 403 이 됩니다 — 그때는'
        Write-Note '  SWING_TRADER_ALLOWED_ORIGINS 에 도메인을 명시하세요.'
    }
    else {
        Write-Ok "바인드 $BindHost — 이 머신에서만 접속 가능합니다."
    }
}
else {
    switch ($Only) {
        'backend'  { Write-Ok "백엔드만 — http://localhost:$BackendPort/docs" }
        'frontend' { Write-Ok "프론트만 — $appUrl" }
        default {
            Write-Ok "백엔드  http://localhost:$BackendPort/docs"
            Write-Ok "프론트  $appUrl"
            if ($null -ne $devTailscaleIp) {
                Write-Note "폰(Tailscale): http://${devTailscaleIp}:$FrontendPort — 폰의 Tailscale 이 켜져 있어야 합니다"
            }
            elseif (-not $LocalOnly) {
                Write-Ok '폰 접속: Tailscale 미감지 — 이 머신 전용 (설정법: docs/mobile-remote.md)'
            }
        }
    }
}
Write-Host ''
Write-Host '    Ctrl+C 로 종료합니다. 다시 띄우려면 이 스크립트를 그냥 다시 실행하세요.' -ForegroundColor DarkGray
Write-Host ''

# 화면을 내는 서버가 실제로 응답하면 브라우저를 연다 (백그라운드 잡).
$browserJob = $null
if ((-not $NoBrowser) -and ($Prod -or ($Only -ne 'backend'))) {
    $browserJob = Start-Job -ScriptBlock {
        param($ConnectHost, $Port, $Url)
        for ($attempt = 0; $attempt -lt 120; $attempt++) {
            try {
                $client = New-Object System.Net.Sockets.TcpClient
                # 특정 IP 바인드(-Tailscale 등)면 127.0.0.1 로는 열리지 않는다 —
                # 실제 접속 주소로 준비 여부를 본다.
                $client.Connect($ConnectHost, $Port)
                $client.Close()
                Start-Sleep -Milliseconds 500
                Start-Process $Url
                return
            }
            catch { Start-Sleep -Milliseconds 500 }
        }
    } -ArgumentList $connectHost, $appPort, $appUrl
}

try {
    if ($Prod) {
        # `.cache/` 는 cwd 상대 규약이라 backend/ 에서 띄워야 기존 데이터를 본다.
        # 워커 수는 진입점이 고정한다(`--workers` 를 주면 거부한다).
        Push-Location (Join-Path $Root 'backend')
        try {
            uv run python -m swing_trader.serve --host $BindHost --port $BackendPort
        }
        finally { Pop-Location }
    }
    else {
        switch ($Only) {
            'backend'  { pnpm run dev:backend }
            'frontend' { pnpm run dev:frontend }
            default    { pnpm dev }
        }
    }
}
finally {
    if ($null -ne $browserJob) {
        Stop-Job   -Job $browserJob -ErrorAction SilentlyContinue
        Remove-Job -Job $browserJob -Force -ErrorAction SilentlyContinue
    }
    if ($null -ne $relayProc) {
        # 폰 접속 릴레이도 서버와 함께 끝낸다 — 남으면 다음 실행의 포트 정리
        # (Stop-Port / Stop-StrayDevProcess)가 걷어내긴 하지만, 여기서 정상
        # 종료하는 것이 원칙이다.
        try { Stop-Process -Id $relayProc.Id -Force -ErrorAction Stop } catch { }
    }
    Write-Host ''
    Write-Host '서버가 종료되었습니다.' -ForegroundColor DarkGray
    Write-Host ''
}
