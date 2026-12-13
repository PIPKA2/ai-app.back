from uuid import UUID

from ai_types.interfaces import BModel
from ai_types.dtos.v1.registry import InstanceHeartbeat, InstanceLease, RegisterInstance


class UnregisterRequest(BModel):
    instance_id: UUID


__all__ = ['InstanceHeartbeat', 'InstanceLease', 'RegisterInstance', 'UnregisterRequest']
