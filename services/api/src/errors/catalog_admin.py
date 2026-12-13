class CatalogAdminError(Exception):
    pass


class InvalidCatalogOperation(CatalogAdminError):
    pass


class CatalogConflict(CatalogAdminError):
    pass


class CatalogUnavailable(CatalogAdminError):
    pass
