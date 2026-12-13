from typing import NewType
from uuid import UUID

UserId = NewType("UserId", UUID)
GenerationId = NewType("GenerationId", UUID)
AccountId = NewType("AccountId", UUID)
AttemptId = NewType("AttemptId", UUID)
