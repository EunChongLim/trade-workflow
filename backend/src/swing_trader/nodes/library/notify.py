"""Notify 카테고리 — 발굴 결과를 외부 채널로 알림. 현재 텔레그램 봇.

토큰은 ``TELEGRAM_BOT_TOKEN`` 환경변수(KRX 인증과 동일하게 .env + python-dotenv),
대상 채널 ``chat_id``는 노드 파라미터. 메시지는 컬럼 선택 + 고정 포맷. 전송 실패
(네트워크/HTTP)는 경고 로깅 후 입력 passthrough — 외부 API 장애가 발굴 결과를
버리지 않도록.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass

import httpx
import pandas as pd
from pydantic import Field

from ..base import ALL_TIMEFRAMES, ExecutionContext, OutputNode, ParamsBase
from ..errors import NodeContractError

_logger = logging.getLogger(__name__)
_TELEGRAM_TOKEN_ENV = "TELEGRAM_BOT_TOKEN"
_SEND_TIMEOUT_SECONDS = 10.0

# 봇 토큰의 생김새(``<bot_id>:<secret>``). 예외 문자열·응답 본문에 URL이 통째로
# 실려 오는 경우(httpx의 HTTPStatusError가 대표적)를 대비한 2차 방어선이다 —
# 1차는 실제 토큰 값 치환이고, 이 정규식은 "혹시 다른 형태로 새면"을 막는다.
_TOKEN_SHAPE = re.compile(r"bot\d+:[A-Za-z0-9_\-]+")

# 사람이 읽는 실패 사유 코드. UI가 문구를 그대로 보여주고, 코드는 분기·테스트용.
REASON_SENT = "sent"
REASON_NO_TOKEN = "no_token"
REASON_NO_CHAT_ID = "no_chat_id"
REASON_INVALID_TOKEN = "invalid_token"
REASON_BAD_CHAT_ID = "bad_chat_id"
REASON_RATE_LIMITED = "rate_limited"
REASON_NETWORK = "network"
REASON_TELEGRAM_ERROR = "telegram_error"


def bot_token_is_set() -> bool:
    """봇 토큰이 설정돼 있는가 — **값은 절대 돌려주지 않는다**.

    설정 화면이 "토큰이 없어서 알림이 안 간다"를 말하려면 존재 여부만 있으면
    된다. 값을 API 응답에 싣지 않겠다는 규약을 함수 시그니처로 못 박는다.
    """
    return bool(os.environ.get(_TELEGRAM_TOKEN_ENV, "").strip())


@dataclass(frozen=True)
class TelegramSendResult:
    """전송 1건의 결과 — bool 하나로는 "왜 안 갔는지"를 말할 수 없다.

    ``detail``은 **화면에 그대로 띄우는 한국어 한 줄**이며, 어떤 경로로도
    봇 토큰을 담지 않는다(``_redact``가 강제).
    """

    ok: bool
    reason: str
    detail: str


def _redact(text: str, token: str | None) -> str:
    """토큰이 섞일 수 있는 문자열을 지운다 — 로그·API 응답 공용.

    httpx의 ``HTTPStatusError``는 메시지에 **요청 URL을 그대로 넣는다**.
    텔레그램 URL은 ``…/bot<TOKEN>/sendMessage`` 꼴이라, 예외를 그냥 로깅하면
    봇 토큰이 로그 파일에 평문으로 남는다. 그래서 전송 경로의 모든 문자열은
    이 함수를 통과한 뒤에만 밖으로 나간다.
    """
    if token:
        text = text.replace(token, "***")
    return _TOKEN_SHAPE.sub("bot***", text)


def _describe_error(resp: httpx.Response, token: str | None) -> str:
    """텔레그램이 돌려준 사유 한 줄 (``description`` 필드) — 없으면 본문 앞부분.

    사유를 못 읽는 것은 사유가 아니다 — 어떤 실패에도 raise하지 않고 ""를 준다.
    """
    raw = ""
    try:
        payload = resp.json()
        if isinstance(payload, dict):
            raw = str(payload.get("description") or "")
    except Exception:  # noqa: BLE001 — 본문이 JSON이 아닐 수도 있다
        raw = ""
    if not raw:
        try:
            raw = resp.text[:200]
        except Exception:  # noqa: BLE001 — 본문을 못 읽어도 상태 코드는 말할 수 있다
            raw = ""
    return _redact(raw.strip(), token)


def send_telegram_message_detailed(chat_id: str, text: str) -> TelegramSendResult:
    """텔레그램 봇 1건 전송 — **왜 실패했는지까지** 돌려준다.

    ``send_telegram_message``(bool)의 속살. 설정 화면의 [테스트 전송]이
    "토큰 미설정 / chat_id 거부 / 네트워크"를 구분해 보여주려면 bool로는
    부족해서 갈랐다. 전송 경로 자체는 하나뿐이다 — bool 판은 이 함수의
    ``ok``를 꺼내 쓴다.

    **절대 raise하지 않는다.** 무인 틱이 알림 때문에 죽는 것은 본말전도다.
    """
    token = os.environ.get(_TELEGRAM_TOKEN_ENV)
    if not token:
        _logger.warning(
            "텔레그램 전송 생략 — %s 미설정 (chat_id=%s)",
            _TELEGRAM_TOKEN_ENV,
            chat_id,
        )
        return TelegramSendResult(
            False,
            REASON_NO_TOKEN,
            "봇 토큰이 없습니다 — backend/.env의 TELEGRAM_BOT_TOKEN을 채우고 "
            "백엔드를 재시작하세요. (토큰은 화면에 노출되지 않습니다)",
        )
    if not str(chat_id).strip():
        return TelegramSendResult(
            False, REASON_NO_CHAT_ID, "보낼 대상 chat_id가 비어 있습니다."
        )
    try:
        resp = httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=_SEND_TIMEOUT_SECONDS,
        )
    except Exception as e:  # noqa: BLE001 — 외부 API 장애가 호출자를 막지 않는다
        detail = _redact(f"{type(e).__name__}: {e}", token)
        _logger.warning("텔레그램 전송 실패(네트워크): chat_id=%s err=%s", chat_id, detail)
        return TelegramSendResult(
            False,
            REASON_NETWORK,
            f"텔레그램 서버에 닿지 못했습니다 — 네트워크·방화벽·프록시를 확인하세요. ({detail})",
        )
    status = getattr(resp, "status_code", 200)
    if status == 200:
        return TelegramSendResult(True, REASON_SENT, "전송했습니다.")

    why = _describe_error(resp, token)
    # ⚠️ ``raise_for_status()``를 쓰지 않는 이유가 여기 있다 — 그 예외 메시지에
    # 토큰이 박힌 URL이 들어간다. 상태 코드를 직접 보고 우리 문구를 만든다.
    if status == 401:
        reason, detail = (
            REASON_INVALID_TOKEN,
            "봇 토큰이 유효하지 않습니다 (401) — @BotFather에서 발급한 토큰이 "
            "맞는지, 재발급 후 .env를 갱신했는지 확인하세요.",
        )
    elif status in (400, 403):
        reason, detail = (
            REASON_BAD_CHAT_ID,
            f"텔레그램이 이 chat_id를 거부했습니다 (HTTP {status}"
            f"{': ' + why if why else ''}) — 봇에게 먼저 /start를 한 번 보냈는지, "
            "채널·그룹이면 봇이 멤버로 들어가 있는지 확인하세요.",
        )
    elif status == 429:
        reason, detail = (
            REASON_RATE_LIMITED,
            "요청이 너무 잦아 텔레그램이 잠시 막았습니다 (429) — 조금 뒤 다시 시도하세요.",
        )
    else:
        reason, detail = (
            REASON_TELEGRAM_ERROR,
            f"텔레그램이 HTTP {status}로 거부했습니다"
            f"{' — ' + why if why else ''}.",
        )
    _logger.warning(
        "텔레그램 전송 실패: chat_id=%s status=%s reason=%s why=%s",
        chat_id,
        status,
        reason,
        why,
    )
    return TelegramSendResult(False, reason, detail)


def send_telegram_message(chat_id: str, text: str) -> bool:
    """텔레그램 봇 1건 전송 — 성공 True / 실패·토큰미설정 False.

    **절대 raise하지 않는다.** 이 노드의 fault-tolerance 규약(전송 실패는
    경고 로깅 후 흐름 통과)을 함수로 뽑아, 파이프라인 밖(무인 EOD 실행
    결과 알림)에서도 **같은 전송 경로를 재사용**하게 한다 — 알림 인프라를
    새로 만들지 않는다. 토큰은 로그에 남기지 않는다.
    """
    return send_telegram_message_detailed(chat_id, text).ok


class TelegramNotifyParams(ParamsBase):
    chat_id: str = Field(
        min_length=1,
        description="전송 대상 텔레그램 chat_id (채널/그룹/유저). 비밀 아님.",
    )
    include_columns: list[str] | None = Field(
        default=None,
        description="메시지에 포함할 컬럼. None이면 ticker/name만.",
    )
    top_n: int | None = Field(
        default=None,
        ge=1,
        description="상위 N행만 메시지에 표시. None이면 전체 (건수는 항상 총합).",
    )


class TelegramNotifyOutputNode(OutputNode):
    """발굴 결과를 텔레그램 봇 메시지로 전송하는 Output (Notify).

    봇 토큰은 ``TELEGRAM_BOT_TOKEN`` 환경변수(.env)로만 받는다 — PipelineSpec에
    토큰이 평문 잔존하지 않도록. 미설정 시 명시적 에러. 전송 실패(네트워크/HTTP)
    는 경고 로깅 후 입력 passthrough — 외부 API 장애가 발굴 결과를 버리지 않게
    한다. 입력은 그대로 통과하여 후속 Output 노드로 연결 가능.
    """

    type_name = "telegram_notify"
    display_name = "텔레그램 알림"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "none"
    Params = TelegramNotifyParams

    def _emit(self, df: pd.DataFrame, context: ExecutionContext) -> None:
        params: TelegramNotifyParams = self.params  # type: ignore[assignment]

        token = os.environ.get(_TELEGRAM_TOKEN_ENV)
        if not token:
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    "텔레그램 알림은 "
                    f"{_TELEGRAM_TOKEN_ENV} 환경변수가 필요합니다 — "
                    "backend/.env에 토큰을 설정하고 백엔드를 재시작하세요."
                ),
            )

        if params.include_columns:
            missing = [c for c in params.include_columns if c not in df.columns]
            if missing:
                raise NodeContractError(
                    type_name=self.type_name,
                    message=f"include_columns missing from input: {missing}",
                )

        message = _format_message(df, params.include_columns, params.top_n)
        # 전송 실패는 경고 로깅 후 passthrough — 외부 API 장애가 발굴 결과를
        # 버리지 않게 한다 (send_telegram_message가 raise하지 않는다).
        send_telegram_message(params.chat_id, message)


def _format_message(
    df: pd.DataFrame,
    include_columns: list[str] | None,
    top_n: int | None,
) -> str:
    lines = [f"발굴 {len(df)}건"]
    shown = df.head(top_n) if top_n is not None else df
    has_name = "name" in df.columns
    for _, row in shown.iterrows():
        ticker = row["ticker"]
        label = f"{row['name']}({ticker})" if has_name else str(ticker)
        if include_columns:
            extras = " · ".join(f"{c}={row[c]}" for c in include_columns)
            lines.append(f"{label} · {extras}")
        else:
            lines.append(label)
    return "\n".join(lines)
