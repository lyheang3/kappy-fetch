class CatalogRouter:
    def db_for_read(self, model, **hints):
        return "catalog" if model._meta.app_label == "catalog" else None

    db_for_write = db_for_read

    def allow_migrate(self, db, app_label, **hints):
        return (db == "catalog") == (app_label == "catalog")
