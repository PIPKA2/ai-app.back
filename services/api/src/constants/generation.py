from ..types.enums.generation import GenerationStatus


TERMINAL_STATES = frozenset({
    GenerationStatus.COMPLETED, GenerationStatus.FAILED,
    GenerationStatus.CANCELLED, GenerationStatus.EXPIRED,
})
