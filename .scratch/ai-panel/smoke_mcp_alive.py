"""라이브 재검증 (a): MCP 도구가 tools=[] 이후에도 동작하는지 확인.

기존 스모크와 동일 — read_node_catalog 호출해 노드 개수 응답 확인.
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
    print(f"[smoke-a] 연결: {uri}")
    async with websockets.connect(uri, open_timeout=10) as ws:
        msg = json.dumps({"text": "read_node_catalog 도구를 호출해서 노드 개수만 알려줘"})
        print(f"[smoke-a] 전송: {msg}")
        await ws.send(msg)

        events = []
        while True:
            raw = await asyncio.wait_for(ws.recv(), timeout=120)
            ev = json.loads(raw)
            events.append(ev)
            print(f"[smoke-a] ← {ev}")
            if ev.get("type") in ("done", "error"):
                break

    texts = [e.get("text", "") for e in events if e.get("type") == "assistant_text"]
    actions = [e for e in events if e.get("type") == "action"]
    done_ev = [e for e in events if e.get("type") == "done"]
    error_ev = [e for e in events if e.get("type") == "error"]

    print("\n--- 요약 ---")
    print(f"assistant_text: {len(texts)}개")
    print(f"action: {len(actions)}개")
    print(f"done: {len(done_ev)} / error: {len(error_ev)}")
    if texts:
        print(f"응답(앞 300자): {''.join(texts)[:300]}")
    if error_ev:
        print(f"[FAIL] error: {error_ev[0].get('message')}")
        sys.exit(1)
    if done_ev:
        print("[OK] MCP 도구 동작 확인")


if __name__ == "__main__":
    asyncio.run(smoke())
