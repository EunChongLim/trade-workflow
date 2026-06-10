# feat: RSI 다이버전스 필터 노드 (rsi_divergence_filter)

Status: needs-triage
Source: 앱 내 AI 패널 (ADR 0010)

## 요청 배경
사용자가 RSI 다이버전스를 진입 타점 조건으로 사용하길 원함.
기존 `rsi_range_filter`는 단순 RSI 값 범위 필터라 다이버전스 감지 불가.

## 개념 정의
**RSI 다이버전스**: 가격과 RSI의 방향이 엇갈리는 현상
- **강세 다이버전스 (bullish)**: 가격은 저점을 낮추는데 RSI는 저점을 높임 → 반등 신호
- **약세 다이버전스 (bearish)**: 가격은 고점을 높이는데 RSI는 고점을 낮춤 → 하락 신호

## 제안 스펙

### 노드 타입
`rsi_divergence_filter` (category: filter)

### 파라미터
| 파라미터 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `rsi_period` | int | 14 | RSI 계산 기간 (영업일) |
| `lookback_days` | int | 20 | 다이버전스 탐지 윈도우 (영업일) |
| `direction` | enum | `bullish` | `bullish`=강세(반등) / `bearish`=약세(하락) |
| `min_pivot_gap` | int | 5 | 두 피벗 포인트 간 최소 거리 (영업일) |

### 동작
1. 기준일 포함 직전 `lookback_days` 구간에서 가격 피벗 저점(또는 고점) 2개 탐지
2. `bullish`: 가격 저점2 < 저점1 이고 RSI 저점2 > RSI 저점1 → 통과
3. `bearish`: 가격 고점2 > 고점1 이고 RSI 고점2 < RSI 고점1 → 통과
4. 데이터 부족 또는 피벗 미탐지 종목은 탈락

### 사용 예시
```
watchlist_source → rsi_divergence_filter(direction=bullish) → trade(타점)
```

## 우선순위
중 — 타점 다양화 수요 있음

