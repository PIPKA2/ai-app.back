from uuid import UUID

from ai_types.dtos.v1.registry import InstanceHeartbeat, InstanceLease, RegisterInstance
from ai_types.interfaces import BModel


class UnregisterRequest(BModel):
    instance_id: UUID


__all__ = ["InstanceHeartbeat", "InstanceLease", "RegisterInstance", "UnregisterRequest"]
