"""Loopback opcional para MCP: `TransportePineado(permitir_loopback=True)`.

Existe para un cliente local (Orrery) que levanta su servidor MCP en
`127.0.0.1` y lanza el runtime con `ASTROMESH_MCP_ALLOW_LOOPBACK=1`. Abre sólo
`127.0.0.1` y `::1`; el resto de la guarda no cambia, y las integraciones
(`executor.py`) nunca lo reciben.
"""

import httpx
import pytest
import respx

from astromesh.core.tools import ToolRegistry
from astromesh.integrations.credentials import CredentialResolver
from astromesh.integrations.manifest import IntegrationManifest
from astromesh.integrations.mcp import llamar_tool_mcp
from astromesh.tools.builtin._red import TransportePineado
from tests.test_mcp_llamada import servidor_mcp


def _dns(monkeypatch, *ips: str) -> list[str]:
    llamadas: list[str] = []

    async def resolver(host, port):
        llamadas.append(host)
        return [(2, 1, 6, "", (ip, port or 80)) for ip in ips]

    monkeypatch.setattr("astromesh.tools.builtin._red._resolver", resolver)
    return llamadas


def _registrar() -> tuple[httpx.MockTransport, list[httpx.Request]]:
    vistos: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        vistos.append(request)
        return httpx.Response(200, text="ok")

    return httpx.MockTransport(handler), vistos


@pytest.mark.parametrize("url", ["http://127.0.0.1:7801/mcp", "http://[::1]:7801/mcp"])
async def test_loopback_blocked_by_default(monkeypatch, url):
    _dns(monkeypatch)
    interno, vistos = _registrar()
    t = TransportePineado(interno=interno)
    async with httpx.AsyncClient(transport=t) as c:
        with pytest.raises(httpx.RequestError, match="Blocked"):
            await c.post(url, json={})
    assert vistos == []


@pytest.mark.parametrize("url", ["http://127.0.0.1:7801/mcp", "http://[::1]:7801/mcp"])
async def test_loopback_allowed_with_flag(monkeypatch, url):
    llamadas = _dns(monkeypatch)
    interno, vistos = _registrar()
    t = TransportePineado(interno=interno, permitir_loopback=True)
    async with httpx.AsyncClient(transport=t) as c:
        r = await c.post(url, json={})
    assert r.status_code == 200
    assert str(vistos[0].url) == url
    assert llamadas == []
    assert t.motivo is None


@pytest.mark.parametrize(
    "url",
    [
        "http://10.0.0.1/mcp",
        "http://192.168.1.1/mcp",
        "http://169.254.169.254/latest/meta-data",
        "http://127.0.0.2/mcp",
        "http://0.0.0.0/mcp",
        "http://[::ffff:127.0.0.1]/mcp",
        "http://clarus-backend.clarus-dev.svc/mcp",
    ],
)
async def test_private_ranges_still_blocked_with_flag(monkeypatch, url):
    _dns(monkeypatch)
    interno, vistos = _registrar()
    t = TransportePineado(interno=interno, permitir_loopback=True)
    async with httpx.AsyncClient(transport=t) as c:
        with pytest.raises(httpx.RequestError, match="Blocked"):
            await c.post(url, json={})
    assert vistos == []
    assert t.motivo is not None
    assert "Blocked" in t.motivo


async def test_a_public_name_resolving_to_loopback_stays_blocked_with_flag(monkeypatch):
    """Sólo el nombre `localhost` cuenta como loopback: un DNS ajeno que
    responde 127.0.0.1 no abre el servidor local."""
    _dns(monkeypatch, "127.0.0.1")
    interno, vistos = _registrar()
    t = TransportePineado(interno=interno, permitir_loopback=True)
    async with httpx.AsyncClient(transport=t) as c:
        with pytest.raises(httpx.RequestError, match="Blocked"):
            await c.post("http://evil.example.com/mcp", json={})
    assert vistos == []


@pytest.mark.parametrize("ips", [("127.0.0.1",), ("::1", "127.0.0.1")])
async def test_localhost_name_resolving_to_loopback_allowed_with_flag(monkeypatch, ips):
    llamadas = _dns(monkeypatch, *ips)
    interno, vistos = _registrar()
    t = TransportePineado(interno=interno, permitir_loopback=True)
    async with httpx.AsyncClient(transport=t) as c:
        for _ in range(2):
            r = await c.post("http://localhost:7801/mcp", json={})
    assert r.status_code == 200
    # Pineado a la IP chequeada, resuelto UNA vez, con el Host del nombre.
    assert llamadas == ["localhost"]
    assert {v.url.host for v in vistos} == {ips[0]}
    assert vistos[0].headers["Host"] == "localhost:7801"


@pytest.mark.parametrize("ips", [("10.0.0.1",), ("127.0.0.1", "192.168.1.1"), ("127.0.0.2",)])
async def test_localhost_resolving_elsewhere_blocked_with_flag(monkeypatch, ips):
    _dns(monkeypatch, *ips)
    interno, vistos = _registrar()
    t = TransportePineado(interno=interno, permitir_loopback=True)
    async with httpx.AsyncClient(transport=t) as c:
        with pytest.raises(httpx.RequestError, match="Blocked"):
            await c.post("http://localhost:7801/mcp", json={})
    assert vistos == []


async def test_localhost_blocked_by_default(monkeypatch):
    _dns(monkeypatch, "127.0.0.1")
    interno, vistos = _registrar()
    t = TransportePineado(interno=interno)
    async with httpx.AsyncClient(transport=t) as c:
        with pytest.raises(httpx.RequestError, match="Blocked"):
            await c.post("http://localhost:7801/mcp", json={})
    assert vistos == []


# --- El cableado: el cliente MCP lee la variable; las integraciones no. ---


async def test_mcp_client_reaches_loopback_only_with_env(monkeypatch):
    _dns(monkeypatch)
    url = "http://127.0.0.1:7801/mcp"
    responder, _ = servidor_mcp({"content": [{"type": "text", "text": "pong"}]})

    monkeypatch.delenv("ASTROMESH_MCP_ALLOW_LOOPBACK", raising=False)
    with respx.mock:
        ruta = respx.post(url).mock(side_effect=responder)
        r = await llamar_tool_mcp(url, {}, "ping", {})
    assert r.success is False
    assert "Blocked" in r.error
    assert not ruta.called

    monkeypatch.setenv("ASTROMESH_MCP_ALLOW_LOOPBACK", "true")
    with respx.mock:
        ruta = respx.post(url).mock(side_effect=responder)
        r = await llamar_tool_mcp(url, {}, "ping", {})
    assert r.success is False, "sólo el valor exacto '1' abre loopback"
    assert not ruta.called

    monkeypatch.setenv("ASTROMESH_MCP_ALLOW_LOOPBACK", "1")
    with respx.mock:
        ruta = respx.post(url).mock(side_effect=responder)
        r = await llamar_tool_mcp(url, {}, "ping", {})
    assert r.success is True
    assert r.data == "pong"


MANIFEST = IntegrationManifest(
    slug="interna",
    auth={"scheme": "none"},
    actions=[
        {"name": "leer", "description": "Lee", "request": {"method": "GET", "path": "/datos"}}
    ],
)


@pytest.mark.parametrize("base", ["http://127.0.0.1:7801", "http://[::1]:7801", "http://localhost"])
async def test_integrations_never_get_loopback(monkeypatch, base):
    monkeypatch.setenv("ASTROMESH_MCP_ALLOW_LOOPBACK", "1")
    _dns(monkeypatch, "127.0.0.1")
    reg = ToolRegistry()
    reg.register_integration_tool(
        name="interna_leer",
        manifest=MANIFEST,
        action=MANIFEST.action("leer"),
        connection="c",
        resolver=CredentialResolver(),
        permitir_internos=False,
    )
    with respx.mock:
        ruta = respx.get(f"{base}/datos").mock(return_value=httpx.Response(200, json={}))
        r = await reg.execute("interna_leer", {}, {"connections": {"c": {"base_url": base}}})
    assert r["success"] is False
    assert "Blocked" in r["error"]
    assert not ruta.called
