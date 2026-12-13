class MediaStorageError(Exception):
    """Safe error; never includes upstream URLs or response bodies."""


class InvalidMedia(MediaStorageError):
    pass


class MediaStorageConflict(MediaStorageError):
    pass


class MediaStorageUnavailable(MediaStorageError):
    pass
