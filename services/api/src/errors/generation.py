class GenerationError(Exception):
    pass


class InvalidGeneration(GenerationError):
    pass


class GenerationConflict(GenerationError):
    pass


class GenerationUnavailable(GenerationError):
    pass


class GenerationLimitReached(GenerationError):
    pass


class QuoteChanged(GenerationConflict):
    pass
