"""AI 패널 WS 스모크 테스트 — Task 10 라이브 확인.

사용법:
    python .scratch/ai-panel/smoke_ws.py

서버가 localhost:8000에 실행 중이어야 한다.
"""

import asyncio
import json
import sys


async def smoke():
    try:
        import websockets  # type: ignore[import]
    except ImportError:
        print("[ERROR] websockets 패키지 필요: uv pip install websockets")
        sys.exit(1)

    uri = "ws://localhost:8000/ws/chat"
    print(f"[smoke] 연결: {uri}")
    try:
        async with websockets.connect(uri, open_timeout=10) as ws:
            msg = json.dumps({"text": "안녕, read_node_catalog 도구로 노드 개수만 알려줘"})
            print(f"[smoke] 전송: {msg}")
            await ws.send(msg)

            events = []
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout=120)
                ev = json.loads(raw)
                events.append(ev)
                print(f"[smoke] ← {ev}")
                if ev.get("type") in ("done", "error"):
                    break

            # 결과 요약
            texts = [e.get("text", "") for e in events if e.get("type") == "assistant_text"]
            actions = [e for e in events if e.get("type") == "action"]
            done_ev = [e for e in events if e.get("type") == "done"]
            error_ev = [e for e in events if e.get("type") == "error"]

            print("\n--- 요약 ---")
            print(f"assistant_text 이벤트: {len(texts)}개")
            print(f"action 이벤트: {len(actions)}개")
            print(f"done: {len(done_ev)}개 / error: {len(error_ev)}개")
            if texts:
                print(f"응답 텍스트(합산): {''.join(texts)[:300]}")
            if error_ev:
                print(f"[ERROR] {error_ev[0].get('message')}")
                sys.exit(1)
            if done_ev:
                print("[OK] 스모크 통과")

    except OSError as e:
        print(f"[ERROR] 연결 실패 — 서버가 실행 중인지 확인: {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(smoke())
