class SupportAdminError(Exception):
    pass


class SupportReadUnavailable(SupportAdminError):
    pass


class ManualReconciliationConflict(SupportAdminError):
    pass
