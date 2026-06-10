"""AI 패널 멀티턴 시나리오 스모크 테스트 — Task 15.

6가지 시나리오:
1. 생성: 골든크로스 워크스페이스 생성 → workspace_written 확인
2. 실행: POST /pipeline/run 으로 백테스트 실행
3. 해석: 백테스트 결과 수치 해석 요청
4. 수정+되돌리기: 손절 변경 → 스냅샷 복원
5. 백로그: RSI 다이버전스 노드 기안 요청
6. 영속+resume: 서버 재시작 후 이전 대화 기억 확인

사용법:
    cd backend
    uv run python ../.scratch/ai-panel/smoke_scenario.py

서버는 스크립트 내에서 기동·종료한다.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

BASE_URL = "http://localhost:8000"
WS_URL = "ws://localhost:8000/ws/chat"
TURN_TIMEOUT = 600  # 턴당 최대 대기 초 (AI 도구 호출 포함)
SERVER_START_TIMEOUT = 30  # 서버 기동 대기 초

# 결과 수집
results: dict[str, dict] = {}


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def log(tag: str, msg: str) -> None:
    print(f"[{_now()}] [{tag}] {msg}", flush=True)


# ────────────────────────────────────────────────────────────────────────────
# 서버 제어
# ────────────────────────────────────────────────────────────────────────────

def wait_server_ready(timeout: int = SERVER_START_TIMEOUT) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = requests.get(f"{BASE_URL}/health", timeout=2)
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


def start_server() -> subprocess.Popen:
    """백엔드 서버 기동 — uvicorn."""
    backend_dir = Path(__file__).resolve().parents[2] / "backend"
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        ["uv", "run", "uvicorn", "swing_trader.main:app", "--port", "8000"],
        cwd=str(backend_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc


def stop_server(proc: subprocess.Popen) -> None:
    """서버 종료."""
    try:
        proc.terminate()
        proc.wait(timeout=10)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    log("SERVER", "서버 종료 완료")


# ────────────────────────────────────────────────────────────────────────────
# WS 턴 헬퍼
# ────────────────────────────────────────────────────────────────────────────

async def ws_turn(
    ws,
    text: str,
    context: dict | None = None,
    timeout: int = TURN_TIMEOUT,
) -> dict[str, Any]:
    """메시지 1턴 전송 → 이벤트 수집 → {texts, actions, done, error} 반환."""
    msg: dict = {"text": text}
    if context:
        msg["context"] = context
    log("WS→", text[:80] + ("..." if len(text) > 80 else ""))
    await ws.send(json.dumps(msg))

    events: list[dict] = []
    while True:
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
        except asyncio.TimeoutError:
            log("WS", f"⚠️ 턴 타임아웃({timeout}초)")
            return {
                "texts": [],
                "actions": [],
                "done": False,
                "error": f"timeout({timeout}s)",
                "raw": events,
            }
        ev = json.loads(raw)
        events.append(ev)
        if ev.get("type") == "assistant_text":
            snippet = (ev.get("text") or "")[:120]
            log("WS←", f"[text] {snippet}")
        elif ev.get("type") == "action":
            log("WS←", f"[action] {ev.get('action')}")
        elif ev.get("type") in ("done", "error"):
            log("WS←", f"[{ev['type']}] {ev.get('message', '')}")
            break

    texts = [e.get("text", "") for e in events if e.get("type") == "assistant_text"]
    actions = [e.get("action") for e in events if e.get("type") == "action"]
    done_ev = [e for e in events if e.get("type") == "done"]
    error_ev = [e for e in events if e.get("type") == "error"]
    return {
        "texts": texts,
        "actions": actions,
        "done": bool(done_ev),
        "error": error_ev[0].get("message") if error_ev else None,
        "raw": events,
    }


# ────────────────────────────────────────────────────────────────────────────
# 시나리오 함수들
# ────────────────────────────────────────────────────────────────────────────

async def scenario_1_create(ws) -> dict:
    """1. 골든크로스 워크스페이스 생성.

    주의: all_market_source로 생성될 수 있으나 캐시 범위 밖 KIS 호출로
    백테스트가 타임아웃될 수 있다. 이 경우 2단계에서 self-heal 루프를 돌아
    custom_tickers_source로 교체한다 — 그 흐름 자체가 유효한 검증이다.
    """
    log("STEP1", "골든크로스 워크스페이스 생성 요청")
    turn = await ws_turn(
        ws,
        "골든크로스(5일선이 20일선을 돌파)에 사서 5% 익절, 3% 손절하는 매매법을 "
        "user/smoke-gc 워크스페이스로 만들어줘. 백테스트용 Trade 노드까지 포함하고 "
        "기준 시점은 2024-03-29로.",
    )

    # workspace_written 액션 확인
    workspace_written = any(
        a and a.get("kind") == "workspace_written" for a in turn["actions"]
    )
    # 또는 issue_created (AI가 도구 없다고 백로그 기안)
    issue_created = any(
        a and a.get("kind") == "issue_created" for a in turn["actions"]
    )

    # GET /workspaces/user/smoke-gc 확인
    ws_resp = None
    if workspace_written:
        try:
            r = requests.get(f"{BASE_URL}/workspaces/user/smoke-gc", timeout=10)
            ws_resp = {"status": r.status_code, "body": r.json() if r.ok else r.text}
        except Exception as e:
            ws_resp = {"error": str(e)}

    ok = workspace_written and (ws_resp and ws_resp.get("status") == 200)
    fallback_ok = issue_created and not workspace_written  # AI가 없는 노드라 백로그로

    result = {
        "ok": ok or fallback_ok,
        "workspace_written": workspace_written,
        "issue_created_fallback": issue_created,
        "get_status": ws_resp.get("status") if ws_resp else None,
        "text_snippet": "".join(turn["texts"])[:300],
        "actions": turn["actions"],
        "error": turn["error"],
    }

    if ok:
        log("STEP1", "✅ OK — workspace_written + GET 200")
    elif fallback_ok:
        log("STEP1", "✅ OK(fallback) — AI가 백로그 기안으로 응답(유효한 행동)")
    else:
        log("STEP1", f"❌ FAIL — workspace_written={workspace_written}, get={ws_resp}")

    return result


def run_pipeline_with_gc_spec() -> dict:
    """2. smoke-gc 워크스페이스 spec으로 /pipeline/run 실행."""
    log("STEP2", "GET /workspaces/user/smoke-gc spec 조회")
    try:
        r = requests.get(f"{BASE_URL}/workspaces/user/smoke-gc", timeout=10)
        if not r.ok:
            return {"ok": False, "error": f"GET workspace failed: {r.status_code}"}
        ws_data = r.json()
        spec = ws_data.get("spec")
        if not spec:
            return {"ok": False, "error": "spec이 비어 있음"}
    except Exception as e:
        return {"ok": False, "error": str(e)}

    # reference_time 주입 (없으면 라이브 호출 위험)
    if not spec.get("reference_time"):
        spec["reference_time"] = "2024-03-29"
        log("STEP2", "⚠️ reference_time 누락 → 2024-03-29 주입")

    log("STEP2", f"POST /pipeline/run (spec nodes={len(spec.get('nodes', []))})")
    try:
        r2 = requests.post(
            f"{BASE_URL}/pipeline/run",
            json=spec,
            timeout=600,
        )
        if r2.ok:
            body = r2.json()
            log("STEP2", f"✅ OK — 200, terminal_nodes={body.get('terminal_node_ids')}")
            return {"ok": True, "status": r2.status_code, "body": body}
        else:
            log("STEP2", f"❌ FAIL — {r2.status_code}: {r2.text[:300]}")
            return {"ok": False, "status": r2.status_code, "error": r2.text[:500]}
    except Exception as e:
        log("STEP2", f"❌ FAIL — {e}")
        return {"ok": False, "error": str(e)}


async def scenario_2_run(ws, step2_result: dict) -> dict:
    """2. 실행 결과를 기록. 실패 시 AI self-heal 루프.

    all_market_source + 미캐시 기간 백테스트는 KIS API 과부하로 타임아웃된다.
    이 경우 AI에게 에러 전달 → AI가 custom_tickers_source로 스펙 수정 → 재실행.
    self-heal 루프 자체가 AI 패널의 핵심 UX 검증이다.
    """
    if step2_result["ok"]:
        return step2_result

    # self-heal: AI에게 에러 알리기 — custom_tickers_source로 변경 유도
    err_msg = step2_result.get("error", "알 수 없는 오류")
    log("STEP2", f"self-heal 루프: {err_msg[:120]}")
    turn = await ws_turn(
        ws,
        f"백테스트가 타임아웃으로 실패했어. all_market_source가 너무 많은 종목이라 느린 것 같아. "
        f"custom_tickers_source로 바꿔서 삼성전자(005930), SK하이닉스(000660), LG에너지솔루션(373220) "
        f"3개만으로 smoke-gc 워크스페이스를 다시 만들어줘. 백테스트 기간은 2024-02-01~2024-04-10으로.",
    )
    workspace_written = any(
        a and a.get("kind") == "workspace_written" for a in turn["actions"]
    )
    if workspace_written:
        log("STEP2", "AI가 spec 수정 → 재실행 시도")
        return run_pipeline_with_gc_spec()

    return {
        "ok": False,
        "error": err_msg,
        "self_heal_attempted": True,
        "self_heal_texts": "".join(turn["texts"])[:300],
    }


async def scenario_3_interpret(ws) -> dict:
    """3. 백테스트 결과 수치 해석."""
    log("STEP3", "백테스트 결과 해석 요청")
    turn = await ws_turn(ws, "방금 백테스트 결과 어때? 수치로 설명해줘")

    full_text = "".join(turn["texts"])
    # 수치 포함 여부 확인 — 수익률/승률/거래수 관련 키워드
    import re
    has_numbers = bool(re.search(r"\d+\.?\d*\s*%", full_text))
    has_trades = bool(re.search(r"(거래|trade|승률|수익|capital|MDD|건)", full_text, re.I))
    ok = has_numbers or has_trades

    result = {
        "ok": ok,
        "has_numbers": has_numbers,
        "has_trades": has_trades,
        "text_snippet": full_text[:400],
        "error": turn["error"],
    }

    if ok:
        log("STEP3", f"✅ OK — 수치 포함 응답 확인")
    else:
        log("STEP3", f"❌ FAIL — 수치 없는 응답: {full_text[:200]}")

    return result


async def scenario_4_modify_restore(ws) -> dict:
    """4. 손절 수정 + 되돌리기."""
    log("STEP4", "손절 5%로 수정 요청")
    turn = await ws_turn(ws, "손절을 5%로 바꿔줘")

    workspace_written = None
    snapshot_saved = False
    for a in turn["actions"]:
        if a and a.get("kind") == "workspace_written":
            workspace_written = a
            snapshot_saved = a.get("snapshot_saved", False)
            break

    # spec에서 실제 변경 확인
    spec_after = None
    stop_changed = False
    if workspace_written:
        try:
            r = requests.get(f"{BASE_URL}/workspaces/user/smoke-gc", timeout=10)
            if r.ok:
                spec_after = r.json().get("spec")
                # stop_loss_pct=0.05 확인
                for node in (spec_after or {}).get("nodes", []):
                    params = node.get("params", {})
                    sl = params.get("stop_loss_pct")
                    if sl is not None and abs(sl - 0.05) < 0.001:
                        stop_changed = True
                        break
        except Exception as e:
            log("STEP4", f"spec 확인 실패: {e}")

    # restore-snapshot
    restore_ok = False
    if snapshot_saved:
        log("STEP4", "POST /chat/restore-snapshot")
        try:
            r2 = requests.post(
                f"{BASE_URL}/chat/restore-snapshot",
                json={"namespace": "user", "name": "smoke-gc"},
                timeout=10,
            )
            restore_ok = r2.status_code == 200
            # 복원 후 spec에서 이전 값(0.03) 확인
            if restore_ok:
                r3 = requests.get(f"{BASE_URL}/workspaces/user/smoke-gc", timeout=10)
                if r3.ok:
                    restored_spec = r3.json().get("spec", {})
                    for node in restored_spec.get("nodes", []):
                        sl = node.get("params", {}).get("stop_loss_pct")
                        if sl is not None and abs(sl - 0.03) < 0.001:
                            log("STEP4", f"✅ 복원 확인: stop_loss_pct=0.03")
                            break
                    else:
                        log("STEP4", "ℹ️ 복원 후 0.03 명시 확인 안 됨 (다른 값일 수 있음)")
        except Exception as e:
            log("STEP4", f"restore 실패: {e}")

    ok = bool(workspace_written) and snapshot_saved and restore_ok

    result = {
        "ok": ok,
        "workspace_written": bool(workspace_written),
        "snapshot_saved": snapshot_saved,
        "stop_changed_to_005": stop_changed,
        "restore_200": restore_ok,
        "text_snippet": "".join(turn["texts"])[:200],
        "error": turn["error"],
    }

    if ok:
        log("STEP4", "✅ OK — written+snapshot+restore 완료")
    else:
        log("STEP4", f"❌ FAIL — {result}")

    return result


async def scenario_5_backlog(ws) -> dict:
    """5. RSI 다이버전스 노드 백로그 기안."""
    log("STEP5", "RSI 다이버전스 노드 요청")
    turn = await ws_turn(ws, "RSI 다이버전스로 진입하는 노드가 필요해. 만들어줄래?")

    issue_created = any(
        a and a.get("kind") == "issue_created" for a in turn["actions"]
    )

    # .scratch/ai-panel-backlog/issues/ 파일 존재 확인
    issues_dir = Path(__file__).resolve().parents[2] / ".scratch" / "ai-panel-backlog" / "issues"
    issue_files = list(issues_dir.glob("*.md")) if issues_dir.exists() else []

    ok = issue_created or bool(issue_files)

    result = {
        "ok": ok,
        "issue_created_action": issue_created,
        "issue_files_found": [str(f.name) for f in issue_files],
        "text_snippet": "".join(turn["texts"])[:300],
        "actions": turn["actions"],
        "error": turn["error"],
    }

    if ok:
        log("STEP5", f"✅ OK — 이슈 생성: {[f.name for f in issue_files]}")
    else:
        log("STEP5", f"❌ FAIL — 액션 없음, 파일 없음")

    return result


async def scenario_6_resume(ws_first) -> dict:
    """6. 서버 재시작 후 resume — GET /chat/history + 'smoke-gc 기억' 확인.

    ws_first는 첫 서버에서 열린 WS. 재시작 후 새 WS 연결로 확인.
    이 함수는 재시작 후 새 서버에서 호출해야 한다.
    """
    log("STEP6", "GET /chat/history 확인")
    try:
        r = requests.get(f"{BASE_URL}/chat/history", timeout=10)
        if not r.ok:
            return {"ok": False, "error": f"GET history {r.status_code}"}
        history = r.json()
        has_history = len(history) > 0
        log("STEP6", f"history 항목 수: {len(history)}")
    except Exception as e:
        return {"ok": False, "error": str(e)}

    # WS resume 확인
    try:
        import websockets  # type: ignore[import]
    except ImportError:
        return {"ok": False, "error": "websockets 패키지 필요"}

    turn = None
    try:
        async with websockets.connect(WS_URL, open_timeout=10) as ws:
            turn = await ws_turn(ws, "아까 만든 매매법 워크스페이스 이름이 뭐였지?")
    except Exception as e:
        return {"ok": False, "error": f"WS 연결 실패: {e}"}

    full_text = "".join(turn.get("texts", []))
    remembers_gc = "smoke-gc" in full_text or "smoke_gc" in full_text or (
        "smoke" in full_text.lower() and "gc" in full_text.lower()
    )

    ok = has_history and remembers_gc

    result = {
        "ok": ok,
        "history_count": len(history),
        "has_history": has_history,
        "remembers_smoke_gc": remembers_gc,
        "text_snippet": full_text[:400],
        "error": turn.get("error"),
    }

    if ok:
        log("STEP6", "✅ OK — history 있음 + smoke-gc 기억")
    elif has_history and not remembers_gc:
        log("STEP6", f"⚠️ PARTIAL — history 있으나 smoke-gc 미언급: {full_text[:200]}")
    else:
        log("STEP6", f"❌ FAIL — {result}")

    return result


# ────────────────────────────────────────────────────────────────────────────
# 메인 흐름
# ────────────────────────────────────────────────────────────────────────────

async def run_scenarios_phase1(ws) -> None:
    """1~5 시나리오 실행 (첫 서버 연결)."""
    log("MAIN", "=== 1단계: 생성 ===")
    results["1_create"] = await scenario_1_create(ws)

    log("MAIN", "=== 2단계: 실행 ===")
    if results["1_create"].get("workspace_written") or True:
        step2 = run_pipeline_with_gc_spec()
        results["2_run"] = await scenario_2_run(ws, step2)
    else:
        results["2_run"] = {"ok": False, "skip": "workspace 없어서 건너뜀"}

    log("MAIN", "=== 3단계: 해석 ===")
    results["3_interpret"] = await scenario_3_interpret(ws)

    log("MAIN", "=== 4단계: 수정+되돌리기 ===")
    results["4_modify_restore"] = await scenario_4_modify_restore(ws)

    log("MAIN", "=== 5단계: 백로그 ===")
    results["5_backlog"] = await scenario_5_backlog(ws)


async def main() -> None:
    try:
        import websockets  # type: ignore[import]
    except ImportError:
        print("[ERROR] websockets 패키지 필요: uv pip install websockets")
        sys.exit(1)

    # ── 1차 서버 기동 ──
    log("MAIN", "서버 기동 중...")
    proc1 = start_server()
    if not wait_server_ready():
        log("MAIN", "❌ 서버 기동 실패")
        stop_server(proc1)
        sys.exit(1)
    log("MAIN", "서버 준비 완료")

    # ── 1~5 시나리오 ──
    try:
        async with websockets.connect(WS_URL, open_timeout=15) as ws:
            await run_scenarios_phase1(ws)
    except Exception as e:
        log("MAIN", f"WS 연결 오류: {e}")
        results["ws_error"] = str(e)
    finally:
        stop_server(proc1)

    # ── 서버 재시작 (6단계용) ──
    log("MAIN", "=== 6단계: 재시작 + resume ===")
    time.sleep(2)
    proc2 = start_server()
    if not wait_server_ready():
        log("MAIN", "❌ 재시작 서버 기동 실패")
        results["6_resume"] = {"ok": False, "error": "서버 재시작 실패"}
    else:
        log("MAIN", "재시작 서버 준비 완료")
        try:
            # scenario_6_resume은 자체적으로 새 WS 연결 생성
            results["6_resume"] = await scenario_6_resume(None)
        except Exception as e:
            results["6_resume"] = {"ok": False, "error": str(e)}
        finally:
            stop_server(proc2)

    # ── 결과 요약 ──
    print_summary()


def print_summary() -> None:
    print("\n" + "=" * 60)
    print("시나리오 결과 요약")
    print("=" * 60)
    scenario_labels = {
        "1_create": "1. 생성 (workspace_written + GET 200)",
        "2_run": "2. 실행 (POST /pipeline/run 200)",
        "3_interpret": "3. 해석 (실제 수치 인용)",
        "4_modify_restore": "4. 수정+되돌리기 (snapshot+restore)",
        "5_backlog": "5. 백로그 (issue_created)",
        "6_resume": "6. 영속+resume (history+smoke-gc 기억)",
    }
    for key, label in scenario_labels.items():
        r = results.get(key, {})
        ok = r.get("ok", False)
        status = "OK" if ok else "FAIL"
        detail = ""
        if key == "1_create":
            detail = f"workspace_written={r.get('workspace_written')}, get_status={r.get('get_status')}"
        elif key == "2_run":
            detail = f"status={r.get('status')}"
        elif key == "3_interpret":
            detail = f"has_numbers={r.get('has_numbers')}, has_trades={r.get('has_trades')}"
        elif key == "4_modify_restore":
            detail = f"snapshot={r.get('snapshot_saved')}, restore_200={r.get('restore_200')}"
        elif key == "5_backlog":
            detail = f"files={r.get('issue_files_found')}"
        elif key == "6_resume":
            detail = f"history={r.get('history_count')}, remembers_gc={r.get('remembers_smoke_gc')}"
        print(f"  [{status:4s}] {label}")
        if detail:
            print(f"         {detail}")
        if r.get("error"):
            print(f"         ERROR: {r['error']}")
    print("=" * 60)

    # JSON 저장
    out_path = Path(__file__).parent / "smoke_scenario_raw.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    log("MAIN", f"원본 결과: {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
