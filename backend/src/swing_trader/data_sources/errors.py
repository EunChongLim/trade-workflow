class DataSourceError(Exception):
    """데이터 소스 호출 실패. 종목 없음, 데이터 없음, 외부 API 오류 등을 통합."""

    def __init__(
        self,
        source: str,
        query: str,
        cause: Exception | None = None,
    ):
        self.source = source
        self.query = query
        self.cause = cause
        suffix = f": {cause}" if cause is not None else ""
        super().__init__(f"DataSource {source} failed on {query}{suffix}")
