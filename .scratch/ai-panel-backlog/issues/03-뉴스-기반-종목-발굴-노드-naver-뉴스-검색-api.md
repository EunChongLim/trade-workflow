# 뉴스 기반 종목 발굴 노드 — Naver 뉴스 검색 API

Status: resolved
Source: 앱 내 AI 패널 (ADR 0010)

# 뉴스 기반 종목 발굴 노드

## 배경
사용자가 "전일 저녁 뉴스 ~ 당일 뉴스를 살펴서 단타 종목 발굴" 워크플로우를 요청.  
현재 `issue_score` 노드는 **DART 공시(규제 신고서)** 기반이라 실시간 뉴스 기사를 다루지 못함.

## 요구사항
- **Naver 뉴스 검색 API** (또는 동등 소스)로 종목 관련 최근 N시간 뉴스 기사 수집
- LLM(Claude)이 뉴스 감성(호재/악재/중립)을 판단해 `score_news` 컬럼 산출 (0~100)
- 기준: `lookback_hours` (예: 18시간 = 전일 장마감 후 ~ 당일 장 시작 전)
- 캐싱 필수 — 같은 종목·같은 시간대 재실행 시 LLM 재호출 금지 (issue_score와 동일 패턴)
- `timeframes: ["D", "15m"]` — 일봉·분봉 양쪽에서 사용 가능

## 관련
- ADR 0009 (LLM 이슈 노드 설계) 패턴 계승
- 6b 슬라이스 설계는 기존 존재 (`specs/` 참고)
- `issue_score` (DART 공시) 와 OR/AND 조합 가능하도록 독립 노드로

## 우선순위
뉴스 기반 단타 전략의 핵심 발굴 수단 — 현재 노드 부재로 전략 구성 불가.


---

**Resolved (2026-08-27)**: ADR 0015 노드 빌드 파이프라인 라이브 E2E로 구현 완료 — 빌드 잡이 `news_score` 노드 + `naver_news` 어댑터를 worktree에서 구현, 게이트(pytest 1967·ruff·diff 경계) 통과 후 master 머지 (`a530c10`).
