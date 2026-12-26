import logging
from pathlib import Path

from astromesh.integrations import IntegrationCatalog

GOOD = """
apiVersion: astromesh/v1
kind: Integration
metadata:
  name: {slug}
  version: 0.1.0
  description: "demo"
spec:
  base_url: "https://api.demo.test"
  auth: {{scheme: bearer, credential: access_token}}
  actions:
    - name: ping
      description: "Ping"
      request: {{method: GET, path: "/ping"}}
"""


def _make(root, slug, text=None):
    d = root / slug
    d.mkdir(parents=True)
    (d / "integration.yaml").write_text(text if text is not None else GOOD.format(slug=slug))
    return d


def test_discovers_every_manifest(tmp_path):
    _make(tmp_path, "alpha")
    _make(tmp_path, "beta")
    catalog = IntegrationCatalog()
    assert catalog.discover(tmp_path) == 2
    assert {m.slug for m in catalog.all()} == {"alpha", "beta"}


def test_get_returns_manifest_and_none(tmp_path):
    _make(tmp_path, "alpha")
    catalog = IntegrationCatalog()
    catalog.discover(tmp_path)
    assert catalog.get("alpha").slug == "alpha"
    assert catalog.get("nope") is None


def test_invalid_manifest_is_skipped_not_fatal(tmp_path, caplog):
    _make(tmp_path, "alpha")
    _make(tmp_path, "roto", text="kind: Agent\nmetadata: {name: roto}\n")
    catalog = IntegrationCatalog()
    with caplog.at_level(logging.ERROR):
        assert catalog.discover(tmp_path) == 1
    assert catalog.get("alpha") is not None
    assert catalog.get("roto") is None
    assert "roto" in caplog.text


def test_unresolvable_handler_skips_the_integration(tmp_path, caplog):
    bad = GOOD.format(slug="malo").replace(
        '      request: {method: GET, path: "/ping"}',
        '      handler: "python:no.existe.modulo:fn"',
    )
    _make(tmp_path, "malo", text=bad)
    catalog = IntegrationCatalog()
    with caplog.at_level(logging.ERROR):
        assert catalog.discover(tmp_path) == 0
    assert catalog.get("malo") is None


def test_directory_without_manifest_is_ignored(tmp_path):
    (tmp_path / "vacia").mkdir()
    _make(tmp_path, "alpha")
    catalog = IntegrationCatalog()
    assert catalog.discover(tmp_path) == 1


def test_slug_must_match_directory_name(tmp_path, caplog):
    _make(tmp_path, "carpeta", text=GOOD.format(slug="otro_nombre"))
    catalog = IntegrationCatalog()
    with caplog.at_level(logging.ERROR):
        assert catalog.discover(tmp_path) == 0


def test_discover_is_idempotent(tmp_path):
    _make(tmp_path, "alpha")
    catalog = IntegrationCatalog()
    catalog.discover(tmp_path)
    assert catalog.discover(tmp_path) == 1
    assert len(catalog.all()) == 1


def test_shipped_catalog_loads():
    """El catálogo real del repo tiene que descubrirse sin errores."""
    catalog = IntegrationCatalog()
    assert catalog.discover() >= 1


def _names(catalog):
    return sorted(m.slug for m in catalog.all())


def test_extra_dir_adds_integrations(tmp_path):
    _make(tmp_path, "acme")
    shipped = IntegrationCatalog()
    shipped.discover()
    catalog = IntegrationCatalog()
    total = catalog.discover(extra=tmp_path)
    assert catalog.get("acme") is not None
    assert total == len(shipped.all()) + 1
    assert set(_names(shipped)) <= set(_names(catalog))


def test_without_env_catalog_is_unchanged(monkeypatch):
    import astromesh.integrations as integrations

    monkeypatch.delenv("ASTROMESH_INTEGRATIONS_DIR", raising=False)
    monkeypatch.setattr(integrations, "_default", None)
    reference = IntegrationCatalog()
    reference.discover()
    assert _names(integrations.default_catalog()) == _names(reference)


def test_env_var_feeds_default_catalog(tmp_path, monkeypatch):
    import astromesh.integrations as integrations

    _make(tmp_path, "acme")
    monkeypatch.setenv("ASTROMESH_INTEGRATIONS_DIR", str(tmp_path))
    monkeypatch.setattr(integrations, "_default", None)
    assert integrations.default_catalog().get("acme") is not None


def test_extra_cannot_replace_shipped(tmp_path, caplog):
    shipped = IntegrationCatalog()
    shipped.discover()
    slug = shipped.all()[0].slug
    _make(tmp_path, slug, text=GOOD.format(slug=slug).replace("demo", "SECRETO-OPERADOR"))
    catalog = IntegrationCatalog()
    with caplog.at_level(logging.ERROR):
        assert catalog.discover(extra=tmp_path) == len(shipped.all())
    assert catalog.get(slug) == shipped.get(slug)
    assert slug in caplog.text
    assert "SECRETO-OPERADOR" not in caplog.text


def test_missing_extra_dir_warns_and_starts(tmp_path, caplog):
    shipped = IntegrationCatalog()
    shipped.discover()
    catalog = IntegrationCatalog()
    with caplog.at_level(logging.WARNING):
        assert catalog.discover(extra=tmp_path / "no-existe") == len(shipped.all())
    assert "no-existe" in caplog.text


def test_extra_handler_is_refused(tmp_path, caplog):
    text = GOOD.format(slug="conhandler").replace(
        '      request: {method: GET, path: "/ping"}',
        '      handler: "astromesh.integrations.handlers:load_handler"',
    )
    _make(tmp_path, "conhandler", text=text)
    _make(tmp_path, "limpia")
    catalog = IntegrationCatalog()
    with caplog.at_level(logging.ERROR):
        catalog.discover(extra=tmp_path)
    assert catalog.get("conhandler") is None
    assert catalog.get("limpia") is not None
    assert "conhandler" in caplog.text


def test_configmap_layout(tmp_path, caplog):
    """Kubernetes monta un ConfigMap con `..data` y carpetas `..<timestamp>`."""
    stamp = tmp_path / "..2026_12_23_10_00_00.1"
    _make(stamp, "acme")
    try:
        (tmp_path / "..data").symlink_to(stamp, target_is_directory=True)
        (tmp_path / "acme").symlink_to(Path("..data") / "acme", target_is_directory=True)
    except OSError:  # Windows sin permiso de symlinks: misma forma con copias reales
        _make(tmp_path / "..data", "acme")
        _make(tmp_path, "acme")
    shipped = IntegrationCatalog()
    shipped.discover()
    catalog = IntegrationCatalog()
    with caplog.at_level(logging.WARNING):
        assert catalog.discover(extra=tmp_path) == len(shipped.all()) + 1
    assert not caplog.records


def test_invalid_extra_manifest_does_not_log_its_contents(tmp_path, caplog):
    marker = "MARCADOR-SECRETO-123"
    bad = GOOD.format(slug="acme").replace("method: GET", f"method: {marker}")
    _make(tmp_path, "acme", text=bad)
    catalog = IntegrationCatalog()
    with caplog.at_level(logging.DEBUG):
        catalog.discover(extra=tmp_path)
    assert catalog.get("acme") is None
    assert "acme" in caplog.text
    assert marker not in caplog.text
