from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import ServiceCatalog, SystemSetting


class CatalogLimitReachedError(ValueError):
    pass


class CatalogService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.settings = get_settings()

    def get_or_create_system_settings(self) -> SystemSetting:
        setting = self.db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
        if setting is None:
            setting = SystemSetting(
                id=1,
                organization_name="Mi Empresa",
                language_mode=self.settings.default_language_mode,
                default_language=self.settings.default_language,
                max_catalogs=self.settings.max_service_catalogs,
                setup_completed=False,
            )
            self.db.add(setting)
            self.db.flush()
        return setting

    def list_catalogs(self) -> list[ServiceCatalog]:
        return list(
            self.db.scalars(select(ServiceCatalog).order_by(ServiceCatalog.created_at.asc()))
        )

    def create_catalog(
        self,
        *,
        slug: str,
        name: str,
        department_code: str,
        description: str | None = None,
        config: dict | None = None,
    ) -> ServiceCatalog:
        sys_settings = self.get_or_create_system_settings()
        current_count = self.db.scalar(select(func.count()).select_from(ServiceCatalog)) or 0
        if current_count >= sys_settings.max_catalogs:
            raise CatalogLimitReachedError(
                f"Se alcanzó el límite máximo de {sys_settings.max_catalogs} catálogos de servicio"
            )

        catalog = ServiceCatalog(
            slug=slug,
            name=name,
            department_code=department_code,
            description=description,
            config=config or {},
        )
        self.db.add(catalog)
        self.db.flush()
        return catalog
