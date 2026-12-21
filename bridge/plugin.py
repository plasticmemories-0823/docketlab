"""Load this file via clawarena --plugin with DocketLab on PYTHONPATH."""

from clawarena.adapters.base import FrameworkAdapter
from clawarena.adapters.registry import register_adapter

from bridge.adapter import DocketEngine, NativeData


def adapter() -> FrameworkAdapter:
    return FrameworkAdapter(
        name="docket", engine=DocketEngine(), data_handler=NativeData()
    )


register_adapter("docket", adapter)
