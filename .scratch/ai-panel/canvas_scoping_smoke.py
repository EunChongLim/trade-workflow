"""캔버스 스코프화 라이브 수용 스모크 — 스펙 2026-06-12 §7 (5건).

전제: 새 코드 백엔드가 localhost:8000에 떠 있다 (스크립트가 서버를 띄우지 않음).

시나리오:
  ① 런 바인딩+해석 — POST /pipeline/run?workspace=user/smoke-gc → /ws/chat
     (context.workspace=user/smoke-gc) 해석 요청 → backtest_result_read 액션의
     workspace 일치 + 해석문 출처(캔버스/시각) 언급
  ② 스레드 독립 — GET /chat/history?workspace=user/smoke-gc vs draft 상호 독립
  ③ fallback — context.workspace=user/nonexistent-canvas → "기록 없음 + 전역 최신
     안내", read 액션 미발행
  ④ 턴 중단 — 첫 이벤트 후 {"type":"cancel"} → cancelled 수신 → 다음 턴 정상
  ⑤ 미캐시 경고 API — POST /pipeline/cache-coverage (999999, 2020년) →
     {"checkable":true,"missing":1}

사용법:
    cd backend
    uv run python ../.scratch/ai-panel/canvas_scoping_smoke.py
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

BASE_URL = "http://localhost:8000"
WS_URL = "ws://localhost:8000/ws/chat"
TURN_TIMEOUT = 300  # 턴당 최대 대기 초

results: dict[str, dict] = {}


def log(tag: str, msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] [{tag}] {msg}", flush=True)


async def ws_turn(
    ws,
    text: str,
    workspace: str,
    timeout: int = TURN_TIMEOUT,
    cancel_after_first_event: bool = False,
) -> dict[str, Any]:
    """1턴 전송 → 이벤트 수집. context.workspace 필수(스펙 §2 WS 프로토콜).

    cancel_after_first_event=True면 첫 이벤트 수신 직후 {"type":"cancel"} 송신.
    종료 이벤트: done | error | cancelled.
    """
    msg = {"text": text, "context": {"workspace": workspace}}
    log("WS→", f"[{workspace}] {text[:70]}")
    await ws.send(json.dumps(msg))

    events: list[dict] = []
    cancel_sent = False
    while True:
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
        except asyncio.TimeoutError:
            log("WS", f"턴 타임아웃({timeout}초)")
            return {"events": events, "terminal": None, "error": f"timeout({timeout}s)"}
        ev = json.loads(raw)
        events.append(ev)
        et = ev.get("type")
        if et == "assistant_text":
            log("WS←", f"[text] {(ev.get('text') or '')[:100]}")
        elif et == "action":
            log("WS←", f"[action] {json.dumps(ev.get('action'), ensure_ascii=False)[:160]}")
        else:
            log("WS←", f"[{et}] {ev.get('message', '')}")
        if cancel_after_first_event and not cancel_sent:
            log("WS→", '{"type":"cancel"} 송신 (첫 이벤트 직후)')
            await ws.send(json.dumps({"type": "cancel"}))
            cancel_sent = True
        if et in ("done", "error", "cancelled"):
            break

    texts = [e.get("text", "") for e in events if e.get("type") == "assistant_text"]
    actions = [e.get("action") for e in events if e.get("type") == "action"]
    return {
        "events": events,
        "texts": texts,
        "full_text": "".join(texts),
        "actions": actions,
        "terminal": events[-1].get("type") if events else None,
        "workspaces_echoed": sorted({e.get("workspace") for e in events if e.get("workspace")}),
        "error": next(
            (e.get("message") for e in events if e.get("type") == "error"), None
        ),
    }


# ──────────────────────────────────────────────────────────────────────────────
# ① 런 바인딩 + 해석
# ──────────────────────────────────────────────────────────────────────────────

def run_backtest_bound_to_canvas() -> dict:
    r = requests.get(f"{BASE_URL}/workspaces/user/smoke-gc", timeout=10)
    if not r.ok:
        return {"ok": False, "error": f"GET workspace {r.status_code}"}
    spec = r.json().get("spec") or {}
    if not spec.get("reference_time"):
        spec["reference_time"] = "2024-03-29"
        log("S1", "reference_time 누락 → 2024-03-29 주입")
    log("S1", "POST /pipeline/run?workspace=user/smoke-gc")
    r2 = requests.post(
        f"{BASE_URL}/pipeline/run",
        params={"workspace": "user/smoke-gc"},
        json=spec,
        timeout=300,
    )
    if not r2.ok:
        return {"ok": False, "error": f"POST run {r2.status_code}: {r2.text[:300]}"}
    body = r2.json()
    trade_rows = len((body.get("node_results") or {}).get("trade", []))
    log("S1", f"run 200 — trade rows={trade_rows}")
    return {"ok": True, "trade_rows": trade_rows}


async def scenario_1(ws) -> dict:
    run = run_backtest_bound_to_canvas()
    if not run["ok"]:
        return {"ok": False, "stage": "run", **run}

    turn = await ws_turn(ws, "방금 백테스트 결과 해석해줘", "user/smoke-gc")
    read_actions = [
        a for a in turn["actions"] if a and a.get("kind") == "backtest_result_read"
    ]
    action_ws_ok = any(a.get("workspace") == "user/smoke-gc" for a in read_actions)
    full = turn["full_text"]
    mentions_canvas = "smoke-gc" in full
    mentions_time = bool(
        re.search(r"\d{1,2}:\d{2}|\d{4}-\d{2}-\d{2}|시각|실행한|방금 실행", full)
    )
    ok = action_ws_ok and (mentions_canvas or mentions_time) and turn["terminal"] == "done"
    return {
        "ok": ok,
        "run": run,
        "read_actions": read_actions,
        "action_workspace_ok": action_ws_ok,
        "mentions_canvas": mentions_canvas,
        "mentions_time": mentions_time,
        "terminal": turn["terminal"],
        "text_snippet": full[:600],
        "error": turn["error"],
    }


# ──────────────────────────────────────────────────────────────────────────────
# ③ fallback (기록 없는 캔버스)
# ──────────────────────────────────────────────────────────────────────────────

async def scenario_3(ws) -> dict:
    turn = await ws_turn(ws, "백테스트 결과 알려줘", "user/nonexistent-canvas")
    read_actions = [
        a for a in turn["actions"] if a and a.get("kind") == "backtest_result_read"
    ]
    full = turn["full_text"]
    no_read_action = len(read_actions) == 0
    mentions_no_record = bool(re.search(r"없|기록이 없", full))
    mentions_global = "smoke-gc" in full
    ok = no_read_action and mentions_no_record and mentions_global and turn["terminal"] == "done"
    return {
        "ok": ok,
        "no_read_action": no_read_action,
        "read_actions": read_actions,
        "mentions_no_record": mentions_no_record,
        "mentions_global_latest_smoke_gc": mentions_global,
        "terminal": turn["terminal"],
        "text_snippet": full[:600],
        "error": turn["error"],
    }


# ──────────────────────────────────────────────────────────────────────────────
# ④ 턴 중단 + 다음 턴 정상
# ──────────────────────────────────────────────────────────────────────────────

async def scenario_4(ws) -> dict:
    turn_c = await ws_turn(
        ws,
        "read_node_catalog 도구로 노드 카탈로그를 전부 읽고, 모든 노드를 하나하나 "
        "파라미터까지 아주 자세히 설명해줘.",
        "draft",
        timeout=120,
        cancel_after_first_event=True,
    )
    cancelled_ok = turn_c["terminal"] == "cancelled"

    turn_n = await ws_turn(ws, "안녕! 한 줄로만 인사해줘.", "draft")
    next_ok = turn_n["terminal"] == "done" and bool(turn_n["full_text"].strip())
    return {
        "ok": cancelled_ok and next_ok,
        "cancelled_event_received": cancelled_ok,
        "cancel_turn_terminal": turn_c["terminal"],
        "cancel_turn_events": [e.get("type") for e in turn_c["events"]],
        "next_turn_terminal": turn_n["terminal"],
        "next_turn_text": turn_n["full_text"][:200],
        "error": turn_c["error"] or turn_n["error"],
    }


# ──────────────────────────────────────────────────────────────────────────────
# ② 스레드 독립 (①의 smoke-gc 턴 vs ④의 draft 턴 이후 비교)
# ──────────────────────────────────────────────────────────────────────────────

def scenario_2() -> dict:
    r_gc = requests.get(
        f"{BASE_URL}/chat/history", params={"workspace": "user/smoke-gc"}, timeout=10
    )
    r_draft = requests.get(
        f"{BASE_URL}/chat/history", params={"workspace": "draft"}, timeout=10
    )
    if not (r_gc.ok and r_draft.ok):
        return {"ok": False, "error": f"gc={r_gc.status_code} draft={r_draft.status_code}"}
    gc, draft = r_gc.json(), r_draft.json()

    def texts(h: list) -> str:
        return json.dumps(h, ensure_ascii=False)

    gc_has_interpret = "방금 백테스트 결과 해석해줘" in texts(gc)
    draft_has_greeting = "한 줄로만 인사해줘" in texts(draft)
    cross_clean = (
        "한 줄로만 인사해줘" not in texts(gc)
        and "방금 백테스트 결과 해석해줘" not in texts(draft)
    )
    ok = gc_has_interpret and draft_has_greeting and cross_clean
    return {
        "ok": ok,
        "gc_count": len(gc),
        "draft_count": len(draft),
        "gc_has_interpret_turn": gc_has_interpret,
        "draft_has_greeting_turn": draft_has_greeting,
        "cross_contamination_absent": cross_clean,
    }


# ──────────────────────────────────────────────────────────────────────────────
# ⑤ 미캐시 경고 API
# ──────────────────────────────────────────────────────────────────────────────

def scenario_5() -> dict:
    spec = {
        "nodes": [
            {"id": "src", "type": "custom_tickers_source", "params": {"tickers": ["999999"]}},
            {
                "id": "trade",
                "type": "trade",
                "params": {
                    "mode": "백테스트",
                    "start_date": "2020-01-01",
                    "end_date": "2020-12-31",
                },
            },
        ],
        "edges": [{"source": "src", "target": "trade"}],
        "reference_time": "2020-12-31",
    }
    r = requests.post(f"{BASE_URL}/pipeline/cache-coverage", json=spec, timeout=30)
    if not r.ok:
        return {"ok": False, "error": f"{r.status_code}: {r.text[:300]}"}
    body = r.json()
    ok = body.get("checkable") is True and body.get("missing") == 1
    return {"ok": ok, "response": body}


# ──────────────────────────────────────────────────────────────────────────────

async def main() -> None:
    try:
        import websockets  # type: ignore[import]
    except ImportError:
        print("[ERROR] websockets 패키지 필요")
        sys.exit(1)

    r = requests.get(f"{BASE_URL}/health", timeout=5)
    if not r.ok:
        print("[ERROR] 서버가 8000에 없음")
        sys.exit(1)

    async with websockets.connect(WS_URL, open_timeout=15) as ws:
        log("MAIN", "=== ① 런 바인딩+해석 ===")
        results["1_run_binding"] = await scenario_1(ws)
        log("MAIN", "=== ③ fallback ===")
        results["3_fallback"] = await scenario_3(ws)
        log("MAIN", "=== ④ 턴 중단 ===")
        results["4_cancel"] = await scenario_4(ws)

    log("MAIN", "=== ② 스레드 독립 ===")
    results["2_thread_isolation"] = scenario_2()
    log("MAIN", "=== ⑤ 미캐시 경고 API ===")
    results["5_cache_coverage"] = scenario_5()

    print("\n" + "=" * 64)
    labels = {
        "1_run_binding": "① 런 바인딩+해석 (backtest_result_read ws + 출처 언급)",
        "2_thread_isolation": "② 스레드 독립 (smoke-gc vs draft history)",
        "3_fallback": "③ fallback (기록 없음 + 전역 최신 안내, read 미발행)",
        "4_cancel": "④ 턴 중단 (cancelled 수신 + 다음 턴 정상)",
        "5_cache_coverage": "⑤ 미캐시 경고 API (checkable=true, missing=1)",
    }
    for key in ("1_run_binding", "2_thread_isolation", "3_fallback", "4_cancel", "5_cache_coverage"):
        ok = results.get(key, {}).get("ok", False)
        print(f"  [{'PASS' if ok else 'FAIL'}] {labels[key]}")
    print("=" * 64)

    out = Path(__file__).parent / "canvas_scoping_smoke_raw.json"
    out.write_text(
        json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    log("MAIN", f"원본 결과: {out}")
    if not all(results.get(k, {}).get("ok") for k in labels):
        sys.exit(2)


if __name__ == "__main__":
    asyncio.run(main())
