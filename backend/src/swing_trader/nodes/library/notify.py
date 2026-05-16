"""Notify 카테고리 — 발굴 결과를 외부 채널로 알림. 현재 텔레그램 봇.

토큰은 ``TELEGRAM_BOT_TOKEN`` 환경변수(KRX 인증과 동일하게 .env + python-dotenv),
대상 채널 ``chat_id``는 노드 파라미터. 메시지는 컬럼 선택 + 고정 포맷. 전송 실패
(네트워크/HTTP)는 경고 로깅 후 입력 passthrough — 외부 API 장애가 발굴 결과를
버리지 않도록.
"""

from __future__ import annotations

import logging
import os

import httpx
import pandas as pd
from pydantic import Field

from ..base import ExecutionContext, OutputNode, ParamsBase
from ..errors import NodeContractError

_logger = logging.getLogger(__name__)
_TELEGRAM_TOKEN_ENV = "TELEGRAM_BOT_TOKEN"
_SEND_TIMEOUT_SECONDS = 10.0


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
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        try:
            resp = httpx.post(
                url,
                json={"chat_id": params.chat_id, "text": message},
                timeout=_SEND_TIMEOUT_SECONDS,
            )
            resp.raise_for_status()
        except Exception as e:  # noqa: BLE001 — 외부 API 장애는 결과를 버리지 않고 경고만
            _logger.warning(
                "텔레그램 전송 실패 (passthrough): chat_id=%s err=%s",
                params.chat_id,
                e,
            )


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
