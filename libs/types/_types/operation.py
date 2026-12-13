from typing import Annotated

from pydantic import StringConstraints


# A versioned operation identifier, not a closed list of vendor features.
OperationName = Annotated[
    str,
    StringConstraints(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$"),
]
