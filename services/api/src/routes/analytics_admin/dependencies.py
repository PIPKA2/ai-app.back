from typing import Annotated

from fastapi import Depends

from ...dependencies.resources import ResourcesDep
from ...dependencies.security import AdminDep
from ...services.analytics import AnalyticsService


def get_analytics_service(resources: ResourcesDep) -> AnalyticsService:
    return AnalyticsService(reader=resources.analytics_reader)


AnalyticsDep = Annotated[AnalyticsService, Depends(get_analytics_service)]

__all__ = ["AdminDep", "AnalyticsDep"]
