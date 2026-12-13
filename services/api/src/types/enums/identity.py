from enum import StrEnum


class UserScope(StrEnum):
    PROFILE_READ = "profile:read"
    BILLING_READ = "billing:read"
    GENERATION_READ = "generation:read"
    GENERATION_WRITE = "generation:write"
