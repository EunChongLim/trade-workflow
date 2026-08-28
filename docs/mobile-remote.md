# 폰에서 swing-trader 쓰기 — Tailscale 원격 접속 런북

어디에 있든(LTE/5G 포함) 폰 브라우저로 PC의 swing-trader에 접속해 AI에게
요청하고 결과를 확인한다. 설계 배경: [2026-08-28 스펙](superpowers/specs/2026-08-28-mobile-remote-access-design.md).

## 원리 한 줄

Tailscale은 내 계정으로 로그인한 기기들끼리만 통하는 **암호화 사설망**(WireGuard)을
인터넷 위에 만든다. 폰이 어느 네트워크에 있든 PC의 `100.x.x.x` 주소로 접속되고,
그 주소는 인터넷·집 공유기 LAN 어디에도 공개되지 않는다. 포트포워딩·도메인·HTTPS
인증서 전부 불필요 — 터널 자체가 암호화라 http 그대로 안전하다.

## 최초 1회 설정

1. **PC**: https://tailscale.com/download 에서 Windows용 설치 → 로그인
   (Google 등 소셜 로그인, 무료 플랜이면 충분)
2. **폰**: 앱스토어에서 Tailscale 설치 → **같은 계정** 로그인 → VPN 연결 허용
3. PC에서 확인:

```bash
tailscale ip -4
```

`100.`으로 시작하는 주소가 나오면 준비 끝.

## 매번 쓰는 법

**그냥 평소처럼 실행하면 된다:**

```bash
powershell -File run.ps1
```

Tailscale이 연결돼 있으면 폰 접속 릴레이가 자동으로 함께 뜨고, 기동 로그에
`폰(Tailscale): http://100.x.x.x:5173` 주소가 찍힌다. 폰 브라우저에서 그 주소로
접속 → 평소 로그인 화면 → 사용. (폰의 Tailscale 스위치가 켜져 있어야 한다)
폰 홈 화면에 바로가기로 추가해 두면 앱처럼 열 수 있다.

- 릴레이는 Tailscale 주소에만 듣는다 — Vite를 0.0.0.0으로 여는 것과 달리 집
  공유기 LAN에는 열리지 않는다 (`scripts/tailscale-dev-relay.mjs`).
- 끄고 싶으면 `-LocalOnly`.

**프로덕션 단일 오리진(빌드된 화면, :8000)으로 열고 싶으면:**

```bash
powershell -File run.ps1 -Tailscale
```

프론트를 빌드하고 백엔드 하나가 화면까지 서빙(-Prod 함의), Tailscale 주소에만
바인드한다. 폰 주소는 `http://<100.x 주소>:8000`.

전제: **PC가 켜져 있고 이 서버가 떠 있어야 한다.** PC 절전 모드에 들어가면 접속이
끊기므로, 외출 중 쓰려면 전원 옵션에서 절전을 꺼 두거나 "덮개 닫아도 계속" 설정.

## 트러블슈팅

| 증상 | 확인 |
|---|---|
| 폰에서 접속 자체가 안 됨 | ① 폰 Tailscale이 연결 상태인가(앱에서 PC가 online으로 보이는가) ② PC에서 서버가 떠 있는가 ③ 주소를 `http://`로 쳤는가(https 아님) ④ 포트가 맞는가(평소 실행=5173, `-Tailscale` 프로덕션=8000) |
| 기동 로그에 폰 주소가 안 찍힘 | PC Tailscale 미연결이거나 `-LocalOnly`/`-Only backend`로 실행 — `tailscale ip -4`가 100.x를 내는지 확인 |
| `tailscale ip -4`가 빈 값 | PC Tailscale 미로그인/일시정지 — 트레이 아이콘에서 로그인·연결 |
| 로그인 화면은 뜨는데 로그인만 403 | Host 헤더 문제 — `backend/.env`에 `SWING_TRADER_ALLOWED_ORIGINS=http://<100.x 주소>:8000` 추가 후 재기동 |
| 처음 접속에 "프론트 빌드 없음" 안내 | `-Tailscale`이 빌드를 포함하므로 정상적으론 안 뜸 — 수동 기동했다면 `pnpm --dir frontend build` |
| PC 화면이 좁은 폰에서 불편 | 조종석·연구실(AI 채팅·실험 결과)은 모바일 대응됨. 캔버스 편집은 데스크톱 전용 |

## 보안 메모

- 인터넷 공개 주소가 생기지 않는다 — 접속 가능한 것은 내 Tailscale 계정 기기뿐.
- 그 위에 기존 앱 로그인(세션 쿠키)이 한 겹 더 있다.
- 폰을 잃어버리면 Tailscale 관리 콘솔(https://login.tailscale.com)에서 그 기기를
  제거하면 즉시 차단된다.
