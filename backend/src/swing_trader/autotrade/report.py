"""무인 EOD 실행 결과 알림 (감사 P0 #6 — "조용한 실패"를 깬다).

전송 경로는 **기존 텔레그램 노드의 것을 그대로 재사용**한다
(`nodes/library/notify.send_telegram_message`, ``TELEGRAM_BOT_TOKEN``) —
새 알림 인프라 0. 토큰 미설정이면 그 함수가 경고 로깅 후 False를 돌려주고
호출자는 계속 간다(노드와 동일한 fault-tolerance).

**chat_id 출처 = 전역 SettingsStore(소유자 평면) 우선, env 폴백.**
- 활성 스펙에서 뽑지 않는다: 스펙은 *전략*이지 *운영 채널*이 아니고,
  telegram_notify 노드가 없는 스펙도 정상이며, 스펙을 갈아끼울 때마다
  운영 알림이 끊기는 것은 사고다.
- 전역 `.cache/settings.json`은 활성 스펙·트레이딩 중지가 이미 사는 곳이고
  거래 평면은 소유자 전용(이슈 15 D항)이라 소유권·수명이 정확히 맞는다.

**설정 UI가 정본, env는 부팅용 폴백** (이슈 D):
설정 모달 › 자동매매 알림에서 소유자가 chat_id를 넣는다(값이 비밀이 아니라
마스킹하지 않는다 — 봇 **토큰**만 여전히 env 전용이고 화면에 나오지 않는다).
``TELEGRAM_NOTIFY_CHAT_ID`` 환경변수는 화면 없이(헤드리스·최초 부팅) 알림을
켜야 할 때를 위한 **폴백**으로 남는다. 둘 다 있으면 **설정 키가 항상 이긴다**
— 사용자가 방금 화면에서 만진 값이 조용히 무시되는 것이 최악이기 때문이다.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date, timezone
from typing import Any

_logger = logging.getLogger(__name__)

SETTING_KEY_CHAT_ID = "autotrade_notify_chat_id"
ENV_CHAT_ID = "TELEGRAM_NOTIFY_CHAT_ID"

# 이 결과들은 무조건 알린다 — 실행했거나 실패했거나.
ALWAYS_NOTIFY = frozenset({"ran", "stopped_on_error", "tick_failed"})

# 상태 지속 경보 — **정규 실행(cron)에서만** 알린다. 중지 상태는 사용자
# 조치가 필요하니 하루 1회 상기시킬 값어치가 있지만, 기동 catch-up까지
# 울리면 재기동마다 같은 문구가 반복돼 정작 사고 알림이 묻힌다.
RECURRING_NOTIFY = frozenset({"stopped"})

# 나머지(no_active_spec·not_business_day·already_processed·before_eod)는
# **정상적인 무동작**이라 로그만 남긴다.

# 기동 catch-up 트리거 이름 — main.py가 넘기는 값과 한 벌.
TRIGGER_CRON = "cron"

# 발주 잡에서 무조건 알리는 결과. ``no_trade_client``가 여기 있는 것이
# 중요하다 — 의도는 매일 쌓이는데 계좌엔 아무것도 안 나가는 상태가 정확히
# 이 감사가 지적한 "가동 중인데 한 주도 못 사는" 실패다.
_EXEC_ALWAYS_NOTIFY = frozenset(
    {"ran", "tick_failed", "stopped_on_error", "no_trade_client"}
)

_RESULT_LABEL = {
    "ran": "실행함",
    "stopped_on_error": "실패 → 자동매매 중지",
    "tick_failed": "실패 (실행 자격 판정 단계)",
    "stopped": "무동작 — 자동매매가 중지 상태입니다 (재활성 필요)",
    "no_active_spec": "무동작 — 활성 스펙 없음",
    "not_business_day": "무동작 — 영업일 아님",
    "already_processed": "무동작 — 이미 처리한 거래일",
    "before_eod": "건너뜀 — EOD 시각 전",
}


@dataclass(frozen=True)
class EodOutcome:
    """무인 **발굴** 틱 1회의 결과 요약 — 로그·알림이 공유하는 값.

    발굴/발주가 갈린 뒤(ADR 0005 개정 2026-08-18) 이 잡은 주문을 내지 않는다
    — ``planned``(적재한 의도)·``expired``(청소한 묵은 의도)가 정상 지표이고,
    ``submitted``/``rejected``/``blocked``가 0이 아니면 **버그**다(발굴 잡이
    계좌에 손댔다는 뜻). 그래서 필드를 지우지 않고 남겨 감시한다.
    """

    trade_day: date
    result: str
    submitted: int = 0
    rejected: int = 0
    blocked: tuple[str, ...] = field(default_factory=tuple)
    error: str | None = None
    trigger: str = TRIGGER_CRON
    planned: int = 0
    expired: int = 0

    @property
    def order_attempts(self) -> int:
        return self.submitted + self.rejected


def should_notify(outcome: EodOutcome) -> bool:
    """알릴 가치가 있는가 — 실패·거부·차단은 언제나 알린다."""
    if outcome.result in ALWAYS_NOTIFY:
        return True
    if outcome.result in RECURRING_NOTIFY and outcome.trigger == TRIGGER_CRON:
        return True
    return outcome.rejected > 0 or bool(outcome.blocked)


def should_notify_execution(outcome: Any) -> bool:
    """발주 잡이 알릴 가치가 있는가.

    발굴과 기준이 다르다 — **아무 의도도 없던 날은 조용하다**. 매일 아침
    "집행할 것 없음"이 울리면 정작 사고 알림이 묻힌다. 반대로 의도를 하나라도
    건드렸으면(제출·거부·만료·건너뜀) 그건 계좌에 관한 사건이니 언제나 알린다.
    """
    if outcome.result in _EXEC_ALWAYS_NOTIFY:
        return True
    if outcome.result in RECURRING_NOTIFY and outcome.trigger == TRIGGER_CRON:
        return True
    return outcome.touched > 0


# 텔레그램 chat_id의 두 형태. 숫자(유저·그룹·채널 내부 ID, 그룹은 음수)이거나
# ``@publicchannel``. 이 밖의 값은 전송 시점에 400으로 튕기므로, 저장 시점에
# 막아 "설정은 했는데 조용히 아무것도 안 감"을 만들지 않는다.
_CHAT_ID_NUMERIC = re.compile(r"^-?\d{1,32}$")
_CHAT_ID_USERNAME = re.compile(r"^@[A-Za-z0-9_]{4,32}$")

CHAT_ID_FORMAT_HINT = (
    "chat_id는 숫자(예: 123456789, 그룹은 -1001234567890) 또는 "
    "@공개채널이름 형식이어야 합니다."
)


def normalize_chat_id(raw: str | None) -> str:
    """저장 전 정규화 — 앞뒤 공백 제거 + 형식 검증. 빈 값은 **알림 끄기**로 허용.

    형식이 틀리면 ``ValueError``. 경계(설정 API)가 422로 옮긴다.
    """
    value = (raw or "").strip()
    if not value:
        return ""
    if _CHAT_ID_NUMERIC.match(value) or _CHAT_ID_USERNAME.match(value):
        return value
    raise ValueError(CHAT_ID_FORMAT_HINT)


def env_chat_id() -> str:
    """``TELEGRAM_NOTIFY_CHAT_ID`` 폴백 값 — 없으면 빈 문자열. 비밀이 아니다."""
    return os.environ.get(ENV_CHAT_ID, "").strip()


def setting_chat_id(settings: Any) -> str:
    """전역 설정에 저장된 chat_id — 없거나 조회 실패면 빈 문자열."""
    raw = None
    if settings is not None:
        try:
            raw = settings.get(SETTING_KEY_CHAT_ID, None)
        except Exception:  # noqa: BLE001 — 알림이 트레이딩 틱을 깨선 안 된다
            _logger.exception("알림 chat_id 설정 조회 실패")
            raw = None
    return raw.strip() if isinstance(raw, str) else ""


def resolve_chat_id(settings: Any) -> str | None:
    """알림 대상 chat_id — **설정 UI가 정본**, ``TELEGRAM_NOTIFY_CHAT_ID`` 폴백."""
    return setting_chat_id(settings) or env_chat_id() or None


def active_spec_line(settings: Any) -> str | None:
    """알림에 실을 "지금 무슨 전략이 도는가" 한 줄 — 없으면 None.

    무인 운영에서 폰으로 받는 알림은 **어느 전략이 낸 주문인지**를 스스로
    말해야 한다. 이름을 여기 한 곳에서 붙이는 이유는 ``send_notification``이
    알림 6종(발굴·발주·아침·체결·마감·이상)의 유일한 문이기 때문이다 —
    문구마다 따로 붙이면 새 알림이 늘 때 빠뜨릴 자리가 하나씩 생긴다.

    **이름은 라벨이다.** 무엇이 도는지는 활성화 시점에 저장된 스펙 본문이
    정한다. 그래서 이름만 적지 않고 ``활성화`` 시각을 함께 적는다 - 활성화
    뒤 같은 이름의 캔버스를 고치면 이름은 그대로고 도는 것은 옛 사본이라,
    시각이 없으면 이름이 조용히 거짓말을 한다.

    이름이 없는 경우(이 필드가 생기기 전에 활성화됐거나 이름 없는 초안)는
    **지어내지 않고 그렇게 말한다**. cp949 밖 문자를 쓰지 않는다(daily.py 주석).
    """
    try:
        from .scheduler import AutotradeStore

        store = AutotradeStore(settings)
        if store.get_active_spec() is None:
            return None  # 활성 스펙이 없다 - 본문이 이미 그렇게 말한다
        label = store.get_active_spec_label()
    except Exception:  # noqa: BLE001 - 라벨 조회 실패가 알림을 막아선 안 된다
        _logger.exception("활성 스펙 라벨 조회 실패")
        return None
    if label is None:
        return "전략: 이름 없음 (활성화할 때 캔버스 이름이 기록되지 않았습니다)"
    at = _label_time(label.get("activated_at"))
    return f"전략: {label['key']}" + (f" ({at} 활성화 사본)" if at else "")


def _label_time(raw: Any) -> str | None:
    """활성화 시각을 KST ``YYYY-MM-DD HH:MM``으로. 못 읽으면 None(지어내지 않는다)."""
    if not isinstance(raw, str) or not raw:
        return None
    from datetime import datetime as _dt

    from .order_window import KST

    try:
        moment = _dt.fromisoformat(raw)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(KST).strftime("%Y-%m-%d %H:%M")


def with_active_spec_line(settings: Any, text: str) -> str:
    """문구 **둘째 줄**에 전략 이름을 끼운다 - 폰 미리보기에 걸리는 자리다.

    맨 끝에 붙이면 알림 목록에서 접혀 정작 급할 때 안 보이고, 첫 줄을 갈아
    끼우면 ``[아침 브리핑] 2026-08-19`` 같은 제목이 사라진다.
    """
    line = active_spec_line(settings)
    if not line:
        return text
    head, sep, rest = text.partition("\n")
    return f"{head}\n{line}" + (f"{sep}{rest}" if sep else "")


def send_notification(settings: Any, text: str, *, kind: str) -> bool:
    """알림 1건 전송 — **전송 경로도 생략 로그도 여기 한 곳뿐이다.**

    이 함수가 생긴 이유는 반복된 사고 하나다: "알림 함수는 있는데 chat_id가
    없어 전부 생략"이 오래 잡히지 않았다. 생략을 각 호출부가 각자 로깅하면
    새 알림 종류가 늘 때마다 그 로그를 빠뜨릴 자리가 하나씩 생긴다. 알림 4종
    (아침 브리핑·체결·마감·이상)이 전부 이 문을 지나므로, **조용한 생략은
    구조적으로 불가능하다** — chat_id가 없으면 반드시 WARNING이 남는다.

    봇 **토큰** 미설정도 마찬가지로 조용하지 않다: 전송 함수
    (``send_telegram_message``)가 자기 자리에서 경고를 남기고 False를 준다.
    토큰 값은 어느 경로로도 로그·예외에 실리지 않는다(``notify._redact``).

    **절대 raise하지 않는다.** 알림 실패가 무인 틱을 깨뜨리는 것은 본말전도다.
    """
    chat_id = resolve_chat_id(settings)
    if not chat_id:
        _logger.warning(
            "%s 알림 생략 - 대상 chat_id 미설정 (설정 키 %s 또는 환경변수 %s). "
            "설정 모달 > 자동매매 알림에서 채우세요.",
            kind,
            SETTING_KEY_CHAT_ID,
            ENV_CHAT_ID,
        )
        return False
    try:
        from ..nodes.library.notify import send_telegram_message

        # 전략 이름은 **보내기 직전**에 붙인다 - chat_id가 없어 생략되는
        # 경로에서 굳이 설정을 한 번 더 읽을 이유가 없다.
        sent = send_telegram_message(chat_id, with_active_spec_line(settings, text))
    except Exception:  # noqa: BLE001 — 알림 경로 어떤 실패도 틱을 깨지 않는다
        _logger.exception("%s 알림 전송 실패", kind)
        return False
    if not sent:
        _logger.warning("%s 알림이 전송되지 않았습니다 - 전송 경로 로그 참조", kind)
    return sent


def format_report(outcome: EodOutcome) -> str:
    label = _RESULT_LABEL.get(outcome.result, outcome.result)
    lines = [
        f"[자동매매·발굴] {outcome.trade_day.isoformat()} EOD — {label}",
    ]
    if outcome.result == "ran":
        lines.append(
            f"주문 의도 {outcome.planned}건 적재 — 다음 개장 직후 집행합니다."
        )
        if outcome.expired:
            lines.append(
                f"묵은 의도 {outcome.expired}건 만료 (집행되지 못한 채 "
                "다음 판정이 나왔습니다)"
            )
    if outcome.order_attempts:
        # 발굴 잡은 발주하지 않는다 — 0이 아니면 배선 버그다. 조용히 숫자로
        # 넘기지 않고 경고 문구를 붙여 눈에 걸리게 한다.
        lines.append(
            f"⚠️ 발굴 잡이 주문을 냈습니다 {outcome.order_attempts}건 "
            f"(제출 {outcome.submitted} · 거부 {outcome.rejected}) — "
            "발굴은 의도만 적어야 합니다."
        )
    if outcome.blocked:
        lines.append(
            f"⚠️ 장 시간 밖이라 발주 {len(outcome.blocked)}건을 차단했습니다 "
            "— 발굴 잡은 애초에 발주하지 않아야 합니다(배선 확인 필요)."
        )
        lines.extend(f"  · {b}" for b in outcome.blocked)
    if outcome.error:
        lines.append(f"사유: {outcome.error}")
    return "\n".join(lines)


_EXEC_RESULT_LABEL = {
    "ran": "집행함",
    "tick_failed": "실패 (발주 단계)",
    "stopped_on_error": "실패 → 자동매매 중지",
    "no_trade_client": "⚠️ 집행 불가 — KIS 주문 클라이언트 미설정",
    "stopped": "무동작 — 자동매매가 중지 상태입니다 (재활성 필요)",
    "no_active_spec": "무동작 — 활성 스펙 없음",
    "not_business_day": "무동작 — 주말",
    "outside_session": "건너뜀 — 발주 창(09:05~15:30 KST) 밖",
    "nothing_pending": "무동작 — 집행할 의도 없음",
}


def format_execution_report(outcome: Any) -> str:
    """발주 결과 문구 — 발굴 결과와 **다른 사건**이라 서식을 따로 둔다."""
    label = _EXEC_RESULT_LABEL.get(outcome.result, outcome.result)
    lines = [f"[자동매매·발주] {outcome.trade_day.isoformat()} — {label}"]
    if outcome.touched:
        lines.append(
            f"제출 {outcome.submitted} · 거부 {outcome.rejected} · "
            f"만료 {outcome.expired} · 건너뜀 {outcome.skipped}"
        )
        lines.extend(f"  · {d}" for d in outcome.details)
    if outcome.error:
        lines.append(f"사유: {outcome.error}")
    return "\n".join(lines)


def notify_eod(settings: Any, outcome: EodOutcome) -> bool:
    """결과를 텔레그램으로 1건 발송 — 전송했으면 True.

    **절대 raise하지 않는다.** 알림 실패가 자동매매 틱을 깨뜨리는 것은
    본말전도다. 미설정·실패는 로그에만 남긴다.
    """
    if not should_notify(outcome):
        return False
    return send_notification(
        settings, format_report(outcome), kind=f"발굴({outcome.result})"
    )


def notify_execution(settings: Any, outcome: Any) -> bool:
    """발주 결과를 텔레그램으로 1건 발송 — ``notify_eod``와 대칭·동일 정책.

    두 잡을 한 알림으로 합치지 않는 이유: 발굴은 어제 판정이고 발주는 오늘
    집행이라 **시각도 실패 원인도 다르다**. 합치면 "판정은 됐는데 집행이
    안 됐다"가 한 줄에 뭉개진다 — 그 구분이 이 분리의 전부다.
    """
    if not should_notify_execution(outcome):
        return False
    return send_notification(
        settings, format_execution_report(outcome), kind=f"발주({outcome.result})"
    )
