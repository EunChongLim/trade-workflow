// Tailscale 개발 릴레이 — run.ps1(기본 개발 모드)이 띄우는 초소형 TCP 포워더.
//
// 왜 필요한가: Vite dev 서버는 localhost 한 곳에만 듣는데, 폰(Tailscale)도
// 접속하려면 100.x 주소에서도 들려야 한다. 0.0.0.0 으로 열면 집 공유기 LAN
// 에까지 노출된다(이 저장소의 명시적 opt-in 원칙 위반). 그래서 Tailscale
// 주소에만 듣는 릴레이를 하나 세워 localhost 의 Vite 로 그대로 넘긴다 —
// 원시 TCP 라 HTTP/WebSocket/HMR 전부 투명하게 통과한다.
//
// 사용: node tailscale-dev-relay.mjs <bindHost> <bindPort> <targetHost> <targetPort>
// 수명: run.ps1 이 기동/종료를 관리한다(고아는 Stop-StrayDevProcess 가 정리).
import net from "node:net";

const [bindHost, bindPort, targetHost, targetPort] = process.argv.slice(2);
if (!bindHost || !bindPort || !targetHost || !targetPort) {
  console.error("usage: node tailscale-dev-relay.mjs <bindHost> <bindPort> <targetHost> <targetPort>");
  process.exit(2);
}

const server = net.createServer((client) => {
  const upstream = net.connect({ host: targetHost, port: Number(targetPort) });
  client.pipe(upstream);
  upstream.pipe(client);
  // 상대편이 죽으면 둘 다 정리 — 에러를 삼키지 않으면 프로세스가 통째로 죽는다
  // (예: Vite 가 아직 안 떴을 때의 ECONNREFUSED 는 그 연결 하나의 실패다).
  const drop = () => {
    client.destroy();
    upstream.destroy();
  };
  client.on("error", drop);
  upstream.on("error", drop);
  client.on("close", drop);
  upstream.on("close", drop);
});

server.on("error", (e) => {
  // EADDRINUSE(이전 릴레이 잔존 등)면 명확히 알리고 끝낸다 — run.ps1 의
  // 포트 정리가 다음 실행에서 잔존을 걷어낸다.
  console.error(`relay listen 실패: ${e.message}`);
  process.exit(1);
});

server.listen(Number(bindPort), bindHost, () => {
  console.log(`relay ${bindHost}:${bindPort} -> ${targetHost}:${targetPort}`);
});
