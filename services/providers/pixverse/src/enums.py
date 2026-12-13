from enum import IntEnum


class PixverseTaskStatus(IntEnum):
    """Only status codes explicitly observed in the supplied old client.

    A completed code alone is not proof of an available result. Other codes
    must not be assumed terminal without an authorized vendor contract.
    """

    COMPLETED = 1
    GENERATING = 10
