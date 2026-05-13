import { useEffect, useState } from "react";

type HealthStatus = "loading" | "ok" | "error";

export default function App() {
  const [status, setStatus] = useState<HealthStatus>("loading");
  const [detail, setDetail] = useState<string>("");

  useEffect(() => {
    fetch("/api/health")
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      })
      .then((data) => {
        setStatus("ok");
        setDetail(JSON.stringify(data));
      })
      .catch((err) => {
        setStatus("error");
        setDetail(String(err));
      });
  }, []);

  return (
    <main style={{ fontFamily: "sans-serif", padding: 24 }}>
      <h1>swing-trader</h1>
      <p>
        백엔드 헬스체크: <strong>{status}</strong>
      </p>
      <pre>{detail}</pre>
    </main>
  );
}
