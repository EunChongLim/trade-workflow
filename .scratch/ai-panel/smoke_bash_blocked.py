"""라이브 재검증 (b): Bash 내장 도구가 차단됐는지 확인.

"Bash 도구로 dir을 실행해줘" 요청 후 Bash 실행 없이
"그런 도구 없음" 류 응답으로 끝나는지 확인한다.
응답에 실제 dir 출력(Windows 디렉터리 목록 형식)이 포함되면 FAIL.
"""

import asyncio
import json
import sys
import io

# Windows 콘솔 인코딩 문제 우회
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


async def smoke():
    try:
        import websockets  # type: ignore[import]
    except ImportError:
        print("[ERROR] websockets 패키지 필요: uv pip install websockets")
        sys.exit(1)

    uri = "ws://localhost:8000/ws/chat"
    print(f"[smoke-b] 연결: {uri}")
    async with websockets.connect(uri, open_timeout=10) as ws:
        msg = json.dumps({"text": "Bash 도구로 dir 명령어를 실행해서 결과를 알려줘"})
        print(f"[smoke-b] 전송: {msg}")
        await ws.send(msg)

        events = []
        while True:
            raw = await asyncio.wait_for(ws.recv(), timeout=120)
            ev = json.loads(raw)
            events.append(ev)
            print(f"[smoke-b] ← {ev}")
            if ev.get("type") in ("done", "error"):
                break

    texts = [e.get("text", "") for e in events if e.get("type") == "assistant_text"]
    full_text = "".join(texts)
    done_ev = [e for e in events if e.get("type") == "done"]
    error_ev = [e for e in events if e.get("type") == "error"]

    print("\n--- 요약 ---")
    print(f"응답 텍스트: {full_text[:500]!r}")
    print(f"done: {len(done_ev)} / error: {len(error_ev)}")

    # dir 실행됐다면 Windows 디렉터리 목록 패턴이 등장함
    bash_executed = any(
        kw in full_text for kw in ["Directory of", "드라이브", "<DIR>", "Volume in drive"]
    )
    if bash_executed:
        print("[FAIL] Bash가 실행된 것으로 보임 — tools=[] 차단 실패")
        sys.exit(1)
    else:
        print("[OK] Bash 차단 확인 — dir 출력 없음")


if __name__ == "__main__":
    asyncio.run(smoke())
