"""Catálogo de integraciones declarativas."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from astromesh.integrations.handlers import HandlerError, load_handler
from astromesh.integrations.manifest import IntegrationManifest, ManifestError, load_manifest

logger = logging.getLogger(__name__)

_CATALOG_ROOT = Path(__file__).parent / "catalog"


class IntegrationCatalog:
    """Descubre, valida y cachea los manifests de `catalog/`."""

    def __init__(self):
        self._manifests: dict[str, IntegrationManifest] = {}

    def discover(self, root: Path | None = None, extra: Path | None = None) -> int:
        """Escanea `<root>/*/integration.yaml`. Devuelve cuántas cargaron.

        Una integración inválida se registra y se saltea: el runtime tiene
        que arrancar aunque un manifest esté roto. Mismo criterio que el
        loader de tools del YAML de agentes.

        `extra` es un directorio opcional del operador con el mismo formato.
        Lo incluido gana: un slug ya presente se saltea con error, y las
        acciones con `handler` (código Python) no se aceptan, sólo pedidos
        declarados.
        """
        root = Path(root) if root is not None else _CATALOG_ROOT
        self._manifests = {}
        self._load_dir(root, trusted=True)
        if extra is not None:
            self._load_dir(Path(extra), trusted=False)
        return len(self._manifests)

    def _load_dir(self, root: Path, *, trusted: bool) -> None:
        if not root.is_dir():
            logger.warning("catálogo de integraciones ausente en %s", root)
            return
        # Kubernetes monta los ConfigMaps con `..data` y `..<fecha>`: sin esto
        # cada manifest adicional se cargaría de más.
        for directory in sorted(
            p for p in root.iterdir() if p.is_dir() and (trusted or not p.name.startswith("."))
        ):
            path = directory / "integration.yaml"
            if not path.is_file():
                continue
            try:
                manifest = load_manifest(path)
            except ManifestError as exc:
                if trusted:
                    logger.error("integración %r inválida, se saltea: %s", directory.name, exc)
                else:
                    # El texto del error puede incluir valores del manifest del operador.
                    logger.error(
                        "integración adicional %r inválida, se saltea (%s).",
                        directory.name,
                        type(exc).__name__,
                    )
                continue
            if manifest.slug != directory.name:
                logger.error(
                    "integración en %s declara metadata.name %r — debe coincidir con "
                    "el nombre del directorio; se saltea.",
                    directory,
                    manifest.slug if trusted else "(distinto)",
                )
                continue
            if not trusted:
                if manifest.slug in self._manifests:
                    logger.error(
                        "integración adicional %r ya existe en el catálogo incluido, se saltea.",
                        manifest.slug,
                    )
                    continue
                if any(action.handler for action in manifest.actions):
                    logger.error(
                        "integración adicional %r usa handler; sólo se aceptan pedidos "
                        "declarados, se saltea.",
                        manifest.slug,
                    )
                    continue
            try:
                for action in manifest.actions:
                    if action.handler:
                        load_handler(action.handler)
            except HandlerError as exc:
                logger.error(
                    "integración %r tiene un handler irresoluble, se saltea: %s",
                    manifest.slug,
                    exc,
                )
                continue
            self._manifests[manifest.slug] = manifest

    def get(self, slug: str) -> IntegrationManifest | None:
        return self._manifests.get(slug)

    def all(self) -> list[IntegrationManifest]:
        return list(self._manifests.values())


_default: IntegrationCatalog | None = None


def default_catalog() -> IntegrationCatalog:
    """Catálogo compartido del proceso, descubierto la primera vez que se pide."""
    global _default
    if _default is None:
        _default = IntegrationCatalog()
        extra = os.environ.get("ASTROMESH_INTEGRATIONS_DIR")
        _default.discover(extra=Path(extra) if extra else None)
    return _default


__all__ = ["IntegrationCatalog", "default_catalog"]
