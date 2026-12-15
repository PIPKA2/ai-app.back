class AnalyticsError(Exception):
    pass


class AnalyticsUnavailable(AnalyticsError):
    pass


class AnalyticsReportTooLarge(AnalyticsError):
    pass
