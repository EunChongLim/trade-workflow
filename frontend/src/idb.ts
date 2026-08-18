/** IndexedDB 단일-store key/value wrapper — 외부 의존성 0.
 *
 * 용도: Trade Monitor 캔버스별 슬롯(partialTrades·dailyNodeCounts·lastRunAt,
 * nodeProgress는 비영속) 새로고침/탭 닫기 후 복원. sessionStorage(휘발)·localStorage(5MB) 한도를
 * 넘는 큰 백테스트(10년+ 수천 trades)도 저장 가능. ADR 0005 §sizing 라이브
 * 피드의 영속 계층.
 *
 * 비동기 API라 첫 렌더 시 빈 state로 시작 → load 완료 후 update (flash 1회).
 */

const DB_NAME = "swing-trader";
const DB_VERSION = 1;
const STORE = "kv";

let _dbPromise: Promise<IDBDatabase> | null = null;

function openDb(): Promise<IDBDatabase> {
  if (_dbPromise !== null) return _dbPromise;
  _dbPromise = new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE)) {
        db.createObjectStore(STORE);
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => {
      _dbPromise = null;
      reject(req.error);
    };
  });
  return _dbPromise;
}

export async function idbGet<T>(key: string): Promise<T | null> {
  try {
    const db = await openDb();
    return await new Promise<T | null>((resolve, reject) => {
      const tx = db.transaction(STORE, "readonly");
      const req = tx.objectStore(STORE).get(key);
      req.onsuccess = () => resolve((req.result as T) ?? null);
      req.onerror = () => reject(req.error);
    });
  } catch {
    return null;
  }
}

export async function idbPut(key: string, value: unknown): Promise<void> {
  try {
    const db = await openDb();
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(STORE, "readwrite");
      tx.objectStore(STORE).put(value, key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    });
  } catch {
    // 영속 실패는 silent — 사용자 흐름 방해 0 (메모리 state는 살아 있음).
  }
}

/** 저장된 키 전체 — 로그아웃 시 그 사용자 몫만 골라 지우기 위해 (이슈 14 E항). */
export async function idbKeys(): Promise<string[]> {
  try {
    const db = await openDb();
    return await new Promise<string[]>((resolve, reject) => {
      const tx = db.transaction(STORE, "readonly");
      const req = tx.objectStore(STORE).getAllKeys();
      req.onsuccess = () => resolve((req.result as IDBValidKey[]).map(String));
      req.onerror = () => reject(req.error);
    });
  } catch {
    return [];
  }
}

export async function idbDelete(key: string): Promise<void> {
  try {
    const db = await openDb();
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(STORE, "readwrite");
      tx.objectStore(STORE).delete(key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    });
  } catch {
    // silent
  }
}
