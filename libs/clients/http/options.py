from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class HTTPOptions:
    base_url: str
    connect_timeout: float = 5.0
    read_timeout: float = 30.0
    write_timeout: float = 30.0
    pool_timeout: float = 5.0
    max_connections: int = 100
    max_keepalive_connections: int = 20
