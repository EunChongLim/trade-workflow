from fastapi import APIRouter

from ..nodes.registry import list_nodes

router = APIRouter()


@router.get("/nodes")
def get_nodes() -> list[dict]:
    """등록된 노드 라이브러리 메타 정보. 프론트 라이브러리 패널이 소비한다."""
    return list_nodes()
