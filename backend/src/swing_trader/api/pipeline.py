from fastapi import APIRouter, Depends

from ..data_sources import DataSource
from ..dependencies import get_data_source
from ..nodes import ExecutionContext, Pipeline, PipelineResult, PipelineSpec

router = APIRouter()


@router.post("/pipeline/run", response_model=PipelineResult)
def run_pipeline(
    spec: PipelineSpec,
    data_source: DataSource = Depends(get_data_source),
) -> PipelineResult:
    context = ExecutionContext(
        data_source=data_source, reference_time=spec.reference_time
    )
    return Pipeline(spec).run(context)
