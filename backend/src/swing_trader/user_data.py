"""사용자별 저장소 해석 + 전역 데이터 이관 (이슈 14 A·B항).

## 무엇을 가르고 무엇을 공유하는가

가른다(분석 평면) — `.cache/users/<user_id>/` 아래:
  `workspaces/` · `run_history.jsonl` · `chat/` · `workspace_snapshots/` ·
  `settings.json`(개인 취향) · `swing-trader.db`(발굴 기록) · `outputs/`(파일 출력)

공유한다 — `.cache/` 루트에 그대로:
  OHLCV/investor/index Parquet·KIS 마스터·영업일·DART 매핑·LLM 판단 캐시
  (**시장 데이터는 만인 공통**이고 사용자별로 쪼개면 KIS 호출이 N배가 되어
  레이트 한도를 때린다), KIS/자동매매/원장(소유자 전용 — 이슈 15),
  `chat/oauth_token.json`(소유자 Claude 구독 공유 — PRD 명시 비목표),
  `settings.json`의 공유 자원 정책 키(`max_inflight`).

## 스토어 인스턴스 수명 — 사용자별 캐시(매 요청 생성 아님)

스토어들이 전부 `threading.Lock`을 들고 있다. 같은 사용자에 대해 인스턴스가
둘이면 **락이 갈라져** 원자적 쓰기 보장이 사라진다. `RunHistory`는 그 위에
in-memory ring buffer까지 들고 있어 인스턴스가 갈리면 목록 자체가 갈린다
(게다가 생성자가 JSONL을 rewrite하므로 매 요청 생성은 I/O 폭탄이다).

그래서 `UserStoreRegistry`가 **사용자당 정확히 1묶음**을 만들어 캐시한다.
캐시 자체의 경쟁(같은 사용자의 동시 첫 요청 2건)은 레지스트리의 `threading.Lock`
+ double-checked 조회로 막는다 — 그 락이 "인스턴스는 하나"의 유일한 보증점이다.

레지스트리는 lifespan이 아니라 **import 시점**에 조립한다(`main.py`의 계정
저장소와 같은 이유): 격리는 lifespan 실행 여부에 기대면 안 되고, 실제 스토어는
사용자별로 **지연 생성**이라 조립 비용이 0이다.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# `.cache/users/<user_id>/` — 사용자 디렉토리들의 부모.
USERS_DIRNAME = "users"

# 이관 완료 마커. 이 파일이 있으면 이관은 다시 돌지 않는다(멱등).
MIGRATION_MARKER = ".migrated-from-global.json"

# 이슈 13이 확정한 id 계약 그대로 — `[a-z0-9_-]`, 3~32자. 경로에 그대로 쓰는
# 값이라 **여기서 한 번 더** 막는다(계약이 깨져도 파일시스템은 뚫리지 않게).
USER_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{2,31}$")

# 개인 설정 키 — 자기 실행에만 영향을 준다(이슈 14 C항).
PERSONAL_SETTING_KEYS = ("chat_model", "chat_turn_timeout_sec")

# 이력 ring buffer 길이 — 기존 lifespan 배선(30)을 그대로 사용자별로 옮긴다.
RUN_HISTORY_MAXLEN = 30
# 워크스페이스 스냅샷 보존 수 — 기존 배선(50) 유지.
SNAPSHOT_KEEP = 50


class MigrationError(RuntimeError):
    """이관 검증 실패 — 원본은 그대로 남는다."""


def validate_user_id(user_id: str) -> str:
    if not USER_ID_PATTERN.fullmatch(user_id or ""):
        raise ValueError(
            f"사용자 id {user_id!r}는 경로로 쓸 수 없습니다 — [a-z0-9_-] 3~32자여야 합니다."
        )
    return user_id


def user_root(cache_dir: Path, user_id: str) -> Path:
    return Path(cache_dir) / USERS_DIRNAME / validate_user_id(user_id)


# ── 개수 세기 (이관 검증의 단일 원천) ────────────────────────────────────────


def count_json_files(path: Path) -> int:
    """디렉토리 트리 아래 `*.json` 개수 — 워크스페이스·스냅샷의 개수 정의."""
    p = Path(path)
    return sum(1 for f in p.rglob("*.json") if f.is_file()) if p.exists() else 0


def count_jsonl_lines(path: Path) -> int:
    """JSONL의 **파싱 가능한** 라인 수 — 런 개수의 정의."""
    p = Path(path)
    if not p.is_file():
        return 0
    n = 0
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            json.loads(line)
        except ValueError:
            continue
        n += 1
    return n


def count_conversations(path: Path) -> int:
    """`{캔버스}/conversations/{id}/` 디렉토리 수 — 대화 개수의 정의."""
    p = Path(path)
    if not p.exists():
        return 0
    return sum(1 for d in p.glob("*/conversations/*") if d.is_dir())


# ── 이관 ─────────────────────────────────────────────────────────────────────


def _copy_tree_except(src: Path, dst: Path, skip: frozenset[str]) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for entry in src.iterdir():
        if entry.name in skip:
            continue
        target = dst / entry.name
        if entry.is_dir():
            shutil.copytree(entry, target, dirs_exist_ok=False)
        else:
            shutil.copy2(entry, target)


def _remove_tree_except(src: Path, skip: frozenset[str]) -> None:
    for entry in src.iterdir():
        if entry.name in skip:
            continue
        if entry.is_dir():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            entry.unlink(missing_ok=True)
    # 남은 것이 없으면 디렉토리도 정리 — 있으면(oauth_token.json) 그대로 둔다.
    try:
        next(src.iterdir())
    except StopIteration:
        src.rmdir()
    except OSError:  # pragma: no cover - 방어
        pass


def _migrate_tree(
    src: Path, dst: Path, counter, *, skip: frozenset[str] = frozenset()
) -> int | None:
    """복사 → 개수 검증 → 원본 제거. 이관 안 함이면 None.

    **순서가 계약이다**: 원본을 지우는 것은 목적지 개수가 원본과 같다는 것을
    확인한 뒤다. 검증에 실패하면 부분 복사본을 걷어내고 원본을 남긴 채
    `MigrationError`로 시끄럽게 실패한다 — 조용한 유실보다 낫다.
    """
    if not src.exists():
        return None
    if dst.exists():
        # 이미 사용자 데이터가 있다 — 덮어쓰면 그쪽이 유실된다. 원본도 남긴다.
        logger.warning("이관 건너뜀(목적지 존재): %s → %s", src, dst)
        return None
    expected = counter(src)
    _copy_tree_except(src, dst, skip)
    actual = counter(dst)
    if actual != expected:
        shutil.rmtree(dst, ignore_errors=True)
        raise MigrationError(
            f"이관 검증 실패: {src} → {dst} (원본 {expected}건, 사본 {actual}건). "
            "원본은 그대로 두었습니다."
        )
    _remove_tree_except(src, skip)
    return expected


def _migrate_file(src: Path, dst: Path, counter) -> int | None:
    if not src.is_file():
        return None
    if dst.exists():
        logger.warning("이관 건너뜀(목적지 존재): %s → %s", src, dst)
        return None
    expected = counter(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    actual = counter(dst)
    if actual != expected:
        dst.unlink(missing_ok=True)
        raise MigrationError(
            f"이관 검증 실패: {src} → {dst} (원본 {expected}건, 사본 {actual}건). "
            "원본은 그대로 두었습니다."
        )
    src.unlink()
    return expected


# ── 원장 사본 정리 (이슈 15 D항) ────────────────────────────────────────────


def _table_exists(conn, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _row_count(conn, table: str) -> int:
    # 테이블명은 LEDGER_TABLES 상수 — 사용자 입력이 아니다(SQL 조립 안전).
    return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def prune_ledger_tables(user_db: Path, global_db: Path) -> dict[str, int]:
    """사용자 DB 사본에서 **원장 테이블만** 걷어낸다 — 전역 한 벌이 진실이다.

    이슈 14가 발굴 기록 DB를 사용자별로 가를 때 `.cache/swing-trader.db`를
    통째로 복사했다(그 파일에 원장이 동거해서 옮기면 유실됐다). 그 결과 원장이
    두 벌 남았는데, 읽는 쪽은 `main.py`가 전역 경로로 만든 `PaperLedger`
    하나뿐이다 — 사본은 **아무도 읽지 않는 유령 진실**이라 지운다.

    **개수 검증이 지우기의 전제다**(스펙: "어느 쪽이 진실인지 확인하고, 지우기
    전에 개수를 검증하라"). 전역 쪽 행 수가 사본보다 적으면 사본에만 있는
    기록이 존재한다는 뜻이므로 **아무것도 지우지 않고** 시끄럽게 로그를
    남긴다. 사본은 전역의 스냅샷이라 정상적으로는 전역 ⊇ 사본이다.

    반환: 지운 테이블 → 지운 행 수. 지울 것이 없으면 빈 dict.
    """
    from .autotrade.ledger import LEDGER_TABLES

    user_db, global_db = Path(user_db), Path(global_db)
    if not user_db.is_file():
        return {}

    try:
        return _prune_verified(user_db, global_db, LEDGER_TABLES)
    except sqlite3.Error:
        # SQLite가 아닌 파일(옛 잔재·손상)일 수 있다. 정리는 부수적 작업이라
        # 여기서 이관 전체를 넘어뜨리면 안 된다 — 사본은 그대로 남는다.
        #
        # ``DatabaseError``가 아니라 **``sqlite3.Error`` 전체**를 잡는다: 이관
        # 호출부(`migrate_global_to_owner`)의 바깥은 ``(MigrationError, OSError)``만
        # 흡수하므로, ``InterfaceError``·``ProgrammingError`` 계열이 새면 부수
        # 작업 하나 때문에 **이관 전체가 500으로 샌다** (이슈 17 리뷰 N-3).
        logger.warning("원장 사본 정리 건너뜀(DB로 열 수 없음): %s", user_db)
        return {}


def _prune_verified(
    user_db: Path, global_db: Path, ledger_tables: tuple[str, ...]
) -> dict[str, int]:
    """`prune_ledger_tables`의 알맹이 — 검증 → DROP. 예외는 호출자가 흡수한다."""
    dropped: dict[str, int] = {}
    # ``closing`` + ``with con`` 두 겹인 이유: ``with sqlite3.connect(...)``는
    # **트랜잭션** 컨텍스트일 뿐 커넥션을 닫지 않는다. Windows에서는 닫히지 않은
    # 핸들이 GC까지 파일을 붙들어 이후 복사·삭제가 실패한다 (이슈 17 리뷰 N-3).
    with closing(sqlite3.connect(user_db)) as ucon:
        present = [t for t in ledger_tables if _table_exists(ucon, t)]
        if not present:
            return {}
        counts = {t: _row_count(ucon, t) for t in present}
        if not global_db.is_file():
            # 전역 원장이 없다 = 대조할 진실이 없다. 사본이 유일본일 수 있으므로
            # 손대지 않는다(조용한 유실보다 중복이 낫다).
            logger.warning(
                "원장 사본 정리 보류 — 전역 원장 없음: %s (사본 %s)", global_db, counts
            )
            return {}
        with closing(sqlite3.connect(global_db)) as gcon:
            for table, n in counts.items():
                if not _table_exists(gcon, table) or _row_count(gcon, table) < n:
                    logger.error(
                        "원장 사본 정리 보류 — 전역(%s)이 사본(%s %d행)보다 적다: %s",
                        global_db, user_db, n, table,
                    )
                    return {}
        with ucon:  # DROP을 한 트랜잭션으로 커밋
            for table in present:
                ucon.execute(f"DROP TABLE {table}")
                dropped[table] = counts[table]
    if dropped:
        logger.info("원장 사본 정리 완료: %s → %s", user_db, dropped)
    return dropped


def _split_settings(cache_dir: Path, dest: Path) -> dict[str, Any]:
    """전역 `settings.json`에서 **개인 키만** 사용자 쪽으로 옮긴다.

    남는 것은 공유 자원 정책(`max_inflight`)과 거래 평면 키(자동매매 활성 스펙 —
    이슈 15). 개인 키를 전역에서 지우는 이유는 진실이 두 곳에 있으면 어느 쪽이
    적용됐는지 아무도 모르게 되기 때문이다.
    """
    src = cache_dir / "settings.json"
    dst = dest / "settings.json"
    if not src.is_file() or dst.exists():
        return {}
    try:
        data = json.loads(src.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    personal = {k: data[k] for k in PERSONAL_SETTING_KEYS if k in data}
    if not personal:
        return {}
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(personal, ensure_ascii=False, indent=2), encoding="utf-8")
    for k in personal:
        data.pop(k, None)
    tmp = src.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(src)
    return personal


def migrate_global_to_owner(cache_dir: Path, owner_id: str) -> dict[str, Any]:
    """전역 `.cache/` 분석 평면을 소유자 디렉토리로 이관한다. 멱등.

    이미 이관 마커가 있으면 아무것도 하지 않는다(`{"migrated": False}`).
    """
    cache_dir = Path(cache_dir)
    dest = user_root(cache_dir, owner_id)
    marker = dest / MIGRATION_MARKER
    if marker.exists():
        return {"migrated": False, "reason": "already-migrated"}

    counts: dict[str, int | None] = {}
    counts["workspaces"] = _migrate_tree(
        cache_dir / "workspaces", dest / "workspaces", count_json_files
    )
    counts["runs"] = _migrate_file(
        cache_dir / "run_history.jsonl", dest / "run_history.jsonl", count_jsonl_lines
    )
    # `chat/`은 통째로 옮기면 소유자의 Claude 토큰까지 사용자 디렉토리로 들어간다.
    # 그 파일은 전역 자원이라 제자리에 남긴다.
    counts["conversations"] = _migrate_tree(
        cache_dir / "chat",
        dest / "chat",
        count_conversations,
        skip=frozenset({"oauth_token.json"}),
    )
    counts["snapshots"] = _migrate_tree(
        cache_dir / "workspace_snapshots",
        dest / "workspace_snapshots",
        count_json_files,
    )

    # 발굴 DB는 **복사**한다 — 같은 파일에 원장(거래 평면, 소유자 전용)이 함께
    # 들어 있어 옮기면 그쪽이 사라진다. 복사로 유실을 0으로 만든 뒤,
    # 사본 쪽 원장 테이블은 곧바로 걷어낸다(이슈 15 D항) — 원장은 전역 한 벌.
    db_src = cache_dir / "swing-trader.db"
    db_dst = dest / "swing-trader.db"
    if db_src.is_file() and not db_dst.exists():
        db_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(db_src, db_dst)
        counts["discovery_db_copied"] = 1
        prune_ledger_tables(db_dst, db_src)

    personal = _split_settings(cache_dir, dest)

    dest.mkdir(parents=True, exist_ok=True)
    report = {
        "migrated": True,
        "owner_id": owner_id,
        "counts": {k: (0 if v is None else v) for k, v in counts.items()},
        "personal_settings": sorted(personal),
    }
    marker.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


# ── 사용자별 스토어 묶음 ─────────────────────────────────────────────────────


class _Unset:
    """지연 생성 sentinel — "아직 안 만들었다"와 "명시적으로 None"을 가른다."""


_UNSET = _Unset()


class UserStores:
    """한 사용자의 분석 평면 저장소 묶음. 사용자당 정확히 1개(레지스트리가 보증)."""

    def __init__(
        self,
        user_id: str,
        root: Path,
        *,
        scratch_root: Path,
        data_source: Any | None = None,
        node_builds: Any | None = None,
        llm_adapters: dict[str, Any] | None = None,
    ) -> None:
        from .chat.background_runs import ActiveRunRegistry
        from .chat.snapshots import WorkspaceSnapshotStore
        from .run_history import RunHistory
        from .settings import SettingsStore
        from .workspaces import WorkspaceBroker, WorkspaceStore

        self.user_id = user_id
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._scratch_root = Path(scratch_root)
        # AI 패널의 run_backtest가 쓸 실행기 재료 — 옵션인 이유는 기존 테스트
        # 다수가 data_source 없이 UserStores를 조립하기 때문(brief 배선 노트).
        # 없으면 chat_manager가 배선 없는 서비스를 만들고, run_backtest 호출
        # 시점에 ChatToolService가 명확히 거부한다(크래시가 아니라).
        self._data_source = data_source
        # 노드 빌드 레지스트리(ADR 0015) — 저장소가 하나라 **프로세스 전역 1개**를
        # 그대로 받는다(scratch_root와 같은 이유 — 개발 산출물이지 사용자 데이터가
        # 아니다). 없으면 request_node_build가 명확히 거부한다.
        self._node_builds = node_builds
        # LLM 노드 어댑터 — AI 실행기(BacktestRunner)가 사용자 실행과 같은
        # 어댑터를 쓰기 위한 재료 (UserStoreRegistry.set_llm_adapters 경유).
        self._llm_adapters = dict(llm_adapters or {})

        # 개인 설정 — chat_model·턴 타임아웃(자기 실행에만 영향).
        self.settings = SettingsStore(self.root / "settings.json")
        # broker도 사용자별 — 그래야 `/ws/workspaces` 구독이 남의 upsert를 받지
        # 않는다(감사 §1.3 "모든 접속자가 모든 upsert 이벤트를 받는다"의 해소).
        self.broker = WorkspaceBroker()
        self.workspaces = WorkspaceStore(self.root / "workspaces", broker=self.broker)
        self.run_history = RunHistory(
            maxlen=RUN_HISTORY_MAXLEN, path=self.root / "run_history.jsonl"
        )
        self.snapshots = WorkspaceSnapshotStore(
            self.root / "workspace_snapshots", keep=SNAPSHOT_KEEP
        )
        # 백그라운드 백테스트 상태 — run_history와 나란히 사용자당 1개(Task C1).
        # chat_manager처럼 지연 생성하지 않는다: HTTP 라우트(GET /runs/active)가
        # AI 패널을 한 번도 안 켠 사용자에게도 "돈 적 없다"를 답해야 하는데,
        # chat_manager 지연 생성에 얹으면 그 접근 전엔 속성 자체가 없다.
        self.active_runs = ActiveRunRegistry()
        self._chat_manager: Any = _UNSET

    # ── 파일 출력 경계 (이슈 14 D항) ──

    @property
    def outputs_dir(self) -> Path:
        """노드 파일 출력의 루트. 이 밖으로는 쓸 수 없다."""
        return self.root / "outputs"

    @property
    def discovery_db_path(self) -> Path:
        """발굴 기록 DB — 사용자별. 원장(소유자 전용)과는 다른 파일이다."""
        return self.root / "swing-trader.db"

    # ── AI 패널 (지연 생성) ──

    @property
    def chat_manager(self):
        """채팅 매니저 — 첫 접근 시 조립.

        지연 생성인 이유가 둘 있다: (1) `claude_agent_sdk` import가 무겁고
        AI 패널을 안 쓰는 사용자에겐 필요 없다. (2) 어댑터 생성자가
        `ANTHROPIC_API_KEY`를 프로세스에서 제거하는 부작용(ADR 0010 ①)을 갖고
        있어, 앱 import 시점에 전원분 돌리는 것은 과하다.

        턴 직렬화 락이 매니저 안에 있으므로 **락도 사용자별로 갈린다** — 한
        사용자의 긴 턴이 다른 사용자를 막지 않는다(감사 §2.3의 부작용 해소).
        """
        if isinstance(self._chat_manager, _Unset):
            self._chat_manager = self._build_chat_manager()
        return self._chat_manager

    @chat_manager.setter
    def chat_manager(self, value) -> None:
        self._chat_manager = value

    def _build_chat_manager(self):
        from .chat.agent import ClaudeAgentAdapter
        from .chat.backtest_runner import BacktestRunner
        from .chat.findings import FindingsReader
        from .chat.session import ChatSessionManager
        from .chat.tools import ChatToolService

        chat_dir = self.root / "chat"
        # data_source가 없는 조립(구 테스트 다수)에서는 실행기 없이 서비스만
        # 만든다 — run_backtest 호출 시 ChatToolService가 명확히 거부한다.
        runner = (
            BacktestRunner(
                data_source=self._data_source,
                run_history=self.run_history,
                user_data_root=self.root,
                **self._llm_adapters,
            )
            if self._data_source is not None
            else None
        )
        # ADR·CONTEXT.md도 개발 이슈 백로그와 같은 이유로 **저장소의 것**이라
        # 공유한다 — scratch_root(<repo>/.scratch)의 형제 경로가 <repo>/docs,
        # <repo>/CONTEXT.md다 (main.py가 scratch_root를 parents[3]로 넘기는
        # 것과 동일한 깊이 관계).
        repo_root = self._scratch_root.parent
        findings = FindingsReader(
            docs_root=repo_root / "docs", context_file=repo_root / "CONTEXT.md"
        )
        tools = ChatToolService(
            workspaces=self.workspaces,
            snapshots=self.snapshots,
            run_history=self.run_history,
            # 개발 이슈 백로그는 **저장소의 것**이라 공유한다 — 사용자별로 쪼개면
            # 저장소에 남지 않는 이슈가 생긴다(제품 데이터가 아니라 개발 산출물).
            scratch_root=self._scratch_root,
            backtest_runner=runner,
            active_runs=self.active_runs,
            findings=findings,
            node_builds=self._node_builds,
        )
        adapter = ClaudeAgentAdapter(
            tools, settings=self.settings, state_dir=chat_dir
        )
        return ChatSessionManager(adapter, log_dir=chat_dir)


class UserStoreRegistry:
    """user_id → UserStores. 사용자당 1묶음을 캐시한다(수명 근거는 모듈 docstring)."""

    def __init__(
        self,
        cache_dir: Path,
        *,
        scratch_root: Path,
        data_source: Any | None = None,
        node_builds: Any | None = None,
    ) -> None:
        self._cache_dir = Path(cache_dir)
        self._scratch_root = Path(scratch_root)
        self._node_builds = node_builds
        # UserStores로 그대로 흘려보낼 재료 — 여기 없으면(레지스트리 생성이
        # data_source 조립보다 먼저인 조합) 사용자 스토어도 None을 받는다.
        self._data_source = data_source
        self._llm_adapters: dict[str, Any] = {}
        self._lock = threading.Lock()
        self._stores: dict[str, UserStores] = {}
        self._migrated_owners: set[str] = set()

    def set_llm_adapters(self, **adapters: Any) -> None:
        """LLM 노드 어댑터(공시·이슈·뉴스) 늦은 배선 — set_data_source와 같은 이유.

        lifespan이 조립한 전역 어댑터를 흘려보내면, 이후 만들어지는 사용자
        스토어의 BacktestRunner(AI 실행기)가 사용자 실행(api/pipeline)과 같은
        어댑터로 ExecutionContext를 채운다.
        """
        self._llm_adapters = dict(adapters)

    def set_data_source(self, data_source: Any) -> None:
        """레지스트리 생성 **뒤에** 확정되는 data_source를 늦게 채운다.

        레지스트리 자체는 import 시점에 만들어야 하지만(위 클래스독스트링·
        이슈 14 A항), `app.state.data_source`는 lifespan 안에서만 채워진다 —
        생성자 인자로만 배선하면 프로덕션에서도 항상 None으로 굳는다. lifespan이
        `app.state.data_source`를 채운 직후 이걸 불러 실제 값을 흘려보낸다.
        아직 만들어지지 않은 사용자 스토어에만 영향 — 요청 처리는 startup
        이벤트가 끝난 뒤에만 들어오므로 레이스는 없다.
        """
        self._data_source = data_source

    @property
    def cache_dir(self) -> Path:
        return self._cache_dir

    def root_for(self, user_id: str) -> Path:
        return user_root(self._cache_dir, user_id)

    def for_user(self, user_id: str, *, is_owner: bool = False) -> UserStores:
        validate_user_id(user_id)
        with self._lock:
            stores = self._stores.get(user_id)
            if stores is not None:
                return stores
            # 이관은 **스토어를 만들기 전에** — `RunHistory`가 생성자에서
            # JSONL을 읽고 compact rewrite까지 하므로, 뒤늦게 파일을 갖다 놓으면
            # 그 사용자는 재시작 전까지 빈 이력을 보게 된다.
            if is_owner and user_id not in self._migrated_owners:
                try:
                    migrate_global_to_owner(self._cache_dir, user_id)
                except (MigrationError, OSError):
                    # 이관 실패로 앱을 못 쓰게 만들지 않는다 — 원본은 그대로이고
                    # 다음 기동에서 재시도된다(로그로 시끄럽게 남긴다).
                    logger.exception("전역 데이터 이관 실패 — 원본 보존")
                self._migrated_owners.add(user_id)
            # 이슈 15 D항 — 이미 이관을 마친 설치본(마커가 있어 위 이관이 돌지
            # 않는다)에도 원장 사본이 남아 있다. 정리는 **여기서** 한 번 더
            # 돈다: 이관 안쪽에만 두면 기존 사용자는 영원히 두 벌을 갖는다.
            # 사용자당 1회(스토어 캐시)이고 파일이 없으면 즉시 반환한다.
            try:
                prune_ledger_tables(
                    self.root_for(user_id) / "swing-trader.db",
                    self._cache_dir / "swing-trader.db",
                )
            except (sqlite3.Error, OSError):
                logger.exception("원장 사본 정리 실패 — 사본 보존")
            stores = UserStores(
                user_id,
                self.root_for(user_id),
                scratch_root=self._scratch_root,
                data_source=self._data_source,
                node_builds=self._node_builds,
                llm_adapters=self._llm_adapters,
            )
            self._stores[user_id] = stores
            return stores


__all__ = [
    "MIGRATION_MARKER",
    "MigrationError",
    "PERSONAL_SETTING_KEYS",
    "USERS_DIRNAME",
    "UserStoreRegistry",
    "UserStores",
    "count_conversations",
    "count_json_files",
    "count_jsonl_lines",
    "migrate_global_to_owner",
    "prune_ledger_tables",
    "user_root",
    "validate_user_id",
]
