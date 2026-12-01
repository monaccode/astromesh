"""A dónde puede ir una tool de red que maneja el modelo.

El modelo elige la URL (o el endpoint) de `http_request`, `graphql_query`,
`web_scrape` y `send_webhook`, y un documento que el agente lee puede decirle
cuál elegir. Sin este cierre, esas tools alcanzaban los servicios internos del
cluster —Nexus, Redis, la base— y la metadata de la nube.

La regla: sólo `http`/`https`, y el host tiene que ser PÚBLICO. Se rechaza un
nombre interno (sin punto, `localhost`, `*.local`, `*.internal`, `*.svc`,
`*.cluster.local`) sin resolver nada, y un nombre que resuelve a una IP no
global (privada, loopback, link-local, reservada). El chequeo corre en CADA
request del cliente —redirects incluidos— con `cliente_seguro()`.

ponytail: la IP se resuelve para chequear y httpx vuelve a resolver para
conectar, así que un DNS que cambia entre las dos (rebinding) todavía pasa
en `cliente_seguro()` — `http_request`, `graphql_query`, `web_scrape`,
`send_webhook` (`astromesh/tools/builtin/utilities.py`). El camino
`permitir_internos=False` del ejecutor de integraciones (tools `api`,
`astromesh/integrations/executor.py::_run_request`) SÍ está pineado:
`pin_a_ip_publica()` resuelve una vez y fija la conexión a esa IP, así que
ahí no queda ventana de rebinding. Hasta que `cliente_seguro()` pinee
también, la NetworkPolicy del pod es la otra mitad del cierre para esas
cuatro tools.

La excepción: `TransportePineado(permitir_loopback=True)`, que el cliente MCP
usa con `ASTROMESH_MCP_ALLOW_LOOPBACK=1`, abre `127.0.0.1`/`::1` en CUALQUIER
puerto y para TODO el proceso. Es para un runtime local de un solo usuario
(Orrery). En un runtime compartido (un pool de Nexus, multi-tenant) dejaría
que la tool `type: mcp` de cualquier agente le haga POST a los servicios
locales —la API del core, Ollama—: ahí nunca se prende.
"""

import asyncio
import ipaddress
from urllib.parse import urlparse

import httpx

_SUFIJOS_INTERNOS = (".local", ".internal", ".svc", ".cluster.local", ".localhost")


async def _resolver(host: str, port: int | None) -> list:
    loop = asyncio.get_running_loop()
    return await loop.getaddrinfo(host, port)


#: NAT64 well-known prefix (RFC 6052): `is_global` lo da por global, pero en un
#: cluster con NAT64 `64:ff9b::a00:5` ES `10.0.0.5`. Se juzga la IPv4 de adentro
#: y no el prefijo entero: con DNS64 todo host público sólo-IPv4 resuelve a
#: `64:ff9b::<v4>`, y bloquear el prefijo los cortaría a todos. El local-use
#: `64:ff9b:1::/48` (RFC 8215) Python ya lo da por no global.
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _ip_no_global(texto: str) -> bool:
    try:
        ip = ipaddress.ip_address(texto.split("%")[0])
    except ValueError:
        return False
    if ip in _NAT64:
        ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return not ip.is_global


async def destino_bloqueado(url: str) -> str | None:
    """Por qué `url` no se puede pedir, o None si se puede."""
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        return f"Blocked: scheme {p.scheme or '(none)'!r} is not allowed"
    host = (p.hostname or "").rstrip(".").lower()
    if not host:
        return "Blocked: URL without a host"

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        return f"Blocked: {host} is not a public address" if _ip_no_global(host) else None

    if host == "localhost" or "." not in host or host.endswith(_SUFIJOS_INTERNOS):
        return f"Blocked: {host} is an internal host"

    try:
        infos = await _resolver(host, p.port)
    except OSError:
        # No resuelve: el request va a fallar solo. No hay a dónde llegar.
        return None
    for info in infos:
        if _ip_no_global(str(info[4][0])):
            return f"Blocked: {host} resolves to a non-public address"
    return None


async def _chequear(request: httpx.Request) -> None:
    motivo = await destino_bloqueado(str(request.url))
    if motivo:
        raise httpx.RequestError(motivo, request=request)


async def pin_a_ip_publica(url: str) -> tuple[str, str, str] | None:
    """Resuelve el host de `url` UNA sola vez y devuelve la URL con ese host
    reemplazado por la IP pública que se chequeó, para que quien conecte
    (httpcore) no vuelva a resolver el nombre — cerrando la ventana de DNS
    rebinding que describe el comentario de arriba del módulo.

    Devuelve `(url_pineada, sni_hostname, host_header)`, o `None` si no hay
    nombre que fijar: la URL ya usa una IP literal, o el host cae en un caso
    que `destino_bloqueado` bloquea sin resolver (`.svc`, `localhost`, sin
    punto) — ésos quedan para el chequeo de siempre, que ya los rechaza sin
    tocar la red. Levanta `httpx.RequestError` si el nombre no resuelve a
    (sólo) direcciones públicas: si UNA sola dirección no es global, se
    bloquea la resolución entera — no hay "usar la pública y descartar la
    otra", porque cuál devuelve el resolver primero no lo elige quien pregunta.
    Y si el resolver FALLA (en vez de responder "no existe"), también se
    bloquea: devolver `None` ahí mandaría el request sin pinear, por hostname
    — el camino guardado NUNCA manda por hostname, porque eso reabre la
    ventana de rebinding que esta función existe para cerrar (`_chequear`
    resolvería nombre por su cuenta, y httpcore una tercera vez al conectar).

    `httpx.URL` hace el trabajo fino: `.raw_host` es el host ya IDNA-encodeado
    (lo mismo que httpx manda a conectar — un `Host`/SNI armado a mano con el
    `hostname` unicode de `urlparse` revienta con `UnicodeEncodeError` en un
    header), y `.copy_with(host=ip)` deja el resto de la URL —puerto, path,
    userinfo, query, fragment— byte a byte, con el corchete de un IPv6 puesto
    solo. El userinfo de una URL con credenciales (`https://u:pw@host`) no lo
    toca esta función a propósito: acá la auth la resuelve `apply_auth` sobre
    `resolved.material`, nunca el userinfo de la URL (`executor.py::execute`).
    """
    u = httpx.URL(url)
    host = u.raw_host.decode("ascii") if u.raw_host else ""
    if not host:
        return None
    try:
        ipaddress.ip_address(host)
        return None
    except ValueError:
        pass
    if host == "localhost" or "." not in host or host.endswith(_SUFIJOS_INTERNOS):
        return None
    try:
        infos = await _resolver(host, u.port)
    except OSError as exc:
        # `destino_bloqueado` deja pasar este mismo caso ("va a fallar solo",
        # sin pin no hay a dónde llegar) porque ahí el request sigue sin
        # resolver — nunca llega a la red. Acá SÍ hay un camino sin pin: el
        # request seguiría por hostname, y un resolver que falla la primera
        # vez y responde distinto la segunda (rebinding con una respuesta
        # negativa) volvería a resolver dos veces más sin ningún chequeo de
        # por medio. Por eso este caso se bloquea en vez de degradar a `None`.
        raise httpx.RequestError(f"Blocked: {host} does not resolve") from exc
    direcciones = [str(info[4][0]) for info in infos]
    if not direcciones or any(_ip_no_global(ip) for ip in direcciones):
        raise httpx.RequestError(f"Blocked: {host} resolves to a non-public address")

    return _pin(u, host, direcciones[0])


def _pin(u: httpx.URL, host: str, ip: str) -> tuple[str, str, str]:
    """`(url_pineada, sni_hostname, host_header)` de `u` fijada a `ip`."""
    url_pineada = str(u.copy_with(host=ip))
    default_port = 443 if u.scheme == "https" else 80
    host_header = host if not u.port or u.port == default_port else f"{host}:{u.port}"
    return url_pineada, host, host_header


#: Lo ÚNICO que abre `permitir_loopback`: estas dos direcciones exactas. No
#: `127.0.0.0/8` entero, ni `::ffff:127.0.0.1`, ni `0.0.0.0`.
_LOOPBACK = frozenset({ipaddress.ip_address("127.0.0.1"), ipaddress.ip_address("::1")})


def _es_loopback(texto: str) -> bool:
    try:
        # El `%` corta el zone ID de un IPv6 (`::1%lo0`): sigue siendo loopback.
        return ipaddress.ip_address(texto.split("%")[0]) in _LOOPBACK
    except ValueError:
        return False


async def _destino_loopback(url: httpx.URL) -> tuple[bool, tuple[str, str, str] | None]:
    """Si `url` va a loopback permitido: `(True, pin)`, con `pin=None` para una
    IP literal (no hay nombre que fijar). Si no: `(False, None)` y decide la
    guarda de siempre.

    Un nombre cuenta sólo si es `localhost` y TODAS sus direcciones son
    `127.0.0.1`/`::1`; se pinea a la primera, como `pin_a_ip_publica`. Un nombre
    cualquiera que resuelve a 127.0.0.1 NO cuenta: el servidor local no se abre
    a un DNS ajeno. Si `localhost` no resuelve, cae a la guarda, que lo bloquea.
    """
    host = url.raw_host.decode("ascii") if url.raw_host else ""
    if _es_loopback(host):
        return True, None
    if host.rstrip(".").lower() != "localhost":
        return False, None
    try:
        infos = await _resolver(host, url.port)
    except OSError:
        return False, None
    direcciones = [str(info[4][0]) for info in infos]
    if not direcciones or not all(_es_loopback(ip) for ip in direcciones):
        return False, None
    return True, _pin(url, host, direcciones[0])


def cliente_seguro(permitir_internos: bool = False, **kwargs) -> httpx.AsyncClient:
    """Un AsyncClient que chequea el destino de cada request (redirects
    incluidos). `permitir_internos` es sólo para un despliegue que lo configure
    a propósito (la config `allow_localhost` de `http_request`)."""
    if permitir_internos:
        return httpx.AsyncClient(**kwargs)
    return httpx.AsyncClient(event_hooks={"request": [_chequear]}, **kwargs)


#: Tope del cuerpo de una respuesta en `TransportePineado`: el mismo de las
#: tools `api` (`integrations/executor.py::_TOPE_TEXTO`).
TOPE_CUERPO = 5 * 1024 * 1024


class _CuerpoAcotado(httpx.AsyncByteStream):
    """El stream de la respuesta, cortado apenas pasa el tope: nunca se
    bufferea entero para medirlo después."""

    def __init__(self, stream, tope: int, transporte: "TransportePineado"):
        self._stream = stream
        self._tope = tope
        self._transporte = transporte

    async def __aiter__(self):
        total = 0
        async for chunk in self._stream:
            total += len(chunk)
            if total > self._tope:
                self._transporte.anotar(f"la respuesta pasa los {self._tope // (1024 * 1024)} MB")
                raise httpx.ReadError(self._transporte.motivo or "")
            yield chunk

    async def aclose(self) -> None:
        await self._stream.aclose()


class TransportePineado(httpx.AsyncBaseTransport):
    """La guarda de `pin_a_ip_publica` como transporte de httpx, para un
    cliente que no arma sus requests (el SDK de MCP, `integrations/mcp.py`).

    Resuelve cada host UNA vez por transporte —una sesión— y exige que TODAS
    sus IPs sean globales; conecta a la IP chequeada con el `Host` y el SNI
    originales; falla cerrado si el nombre no resuelve (`pin_a_ip_publica`);
    corta el cuerpo en `tope` bytes DECODIFICADOS: pide `Accept-Encoding:
    identity` y rechaza una respuesta con otro `content-encoding`, así lo que
    se cuenta es lo que el cliente lee (una bomba gzip no pasa). No sigue
    redirects: eso lo decide el cliente (`follow_redirects=False`), y un 3xx
    queda anotado en `motivo`.

    Un transporte sirve a UN host: el pool de httpcore reusa la conexión por
    (esquema, IP, puerto) sin mirar el SNI, así que dos nombres pineados a la
    misma IP compartirían un TLS verificado para el primero. Un segundo host
    distinto se rechaza; el camino de MCP usa un cliente por llamada.

    `permitir_loopback` abre `127.0.0.1`, `::1` y el nombre `localhost` que
    resuelve SÓLO a ellas (`_destino_loopback`); todo otro destino no global
    sigue bloqueado. Es para un cliente local —Orrery levanta su servidor MCP en
    `127.0.0.1` y lanza el runtime con `ASTROMESH_MCP_ALLOW_LOOPBACK=1`—, y sólo
    lo pasa el cliente MCP (`integrations/mcp.py`); las integraciones
    (`executor.py`) no usan este transporte y nunca lo reciben. Vale para TODO
    el proceso y CUALQUIER puerto de loopback: en un runtime compartido (un pool
    de Nexus) cualquier agente con una tool `type: mcp` alcanzaría los servicios
    locales (la API del core, Ollama). Sólo para un runtime local de un usuario.

    `motivo` guarda la PRIMERA falla de la GUARDA (bloqueo, DNS, redirect,
    encoding, tope, timeout), nunca un 4xx/5xx común: el SDK de MCP recibe
    405 por diseño en el GET de SSE y el DELETE, y tapar con eso la falla
    real sería mentir. `motivo` guarda la primera que vio: el SDK de MCP se traga algunas
    (`mcp/client/streamable_http.py:393-395` y `:429-430`) y la llamada sólo
    termina por timeout; quien llama la lee para decir qué pasó de verdad.
    """

    def __init__(
        self,
        tope: int | None = None,
        interno: httpx.AsyncBaseTransport | None = None,
        permitir_loopback: bool = False,
    ):
        self._interno = interno or httpx.AsyncHTTPTransport()
        self._permitir_loopback = permitir_loopback
        self._tope = tope if tope is not None else TOPE_CUERPO
        self._pines: dict[tuple, tuple[str, str, str] | None] = {}
        self.motivo: str | None = None

    def anotar(self, motivo: str) -> None:
        if self.motivo is None:
            self.motivo = motivo

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        clave = (request.url.scheme, request.url.raw_host, request.url.port)
        if self._pines and clave not in self._pines:
            self.anotar(f"Blocked: this transport serves only one host, not {request.url.host}")
            raise httpx.RequestError(self.motivo or "", request=request)
        if clave not in self._pines:
            try:
                es_loopback, pin = (
                    await _destino_loopback(request.url)
                    if self._permitir_loopback
                    else (False, None)
                )
                if not es_loopback:
                    # `pin_a_ip_publica` primero: es la ÚNICA resolución. Si no
                    # hay nombre que fijar (IP literal, o un nombre interno)
                    # devuelve None, y `destino_bloqueado` decide sin resolver.
                    pin = await pin_a_ip_publica(str(request.url))
                    if pin is None:
                        bloqueo = await destino_bloqueado(str(request.url))
                        if bloqueo:
                            raise httpx.RequestError(bloqueo, request=request)
                self._pines[clave] = pin
            except httpx.RequestError as exc:
                self.anotar(str(exc))
                raise
        pin = self._pines[clave]
        if pin is not None:
            url_pineada, sni, host_header = pin
            request.url = request.url.copy_with(host=httpx.URL(url_pineada).host)
            request.headers["Host"] = host_header
            if request.url.scheme == "https":
                request.extensions = {**request.extensions, "sni_hostname": sni}
        request.headers["Accept-Encoding"] = "identity"
        try:
            response = await self._interno.handle_async_request(request)
        except httpx.TimeoutException as exc:
            self.anotar(f"timeout: {exc}")
            raise
        encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if encoding != "identity":
            await response.aclose()
            self.anotar(f"Blocked: la respuesta viene con content-encoding {encoding}")
            raise httpx.RequestError(self.motivo or "", request=request)
        if 300 <= response.status_code < 400:
            self.anotar(f"el servidor contestó {response.status_code}")
        return httpx.Response(
            response.status_code,
            headers=response.headers,
            stream=_CuerpoAcotado(response.stream, self._tope, self),
            extensions=response.extensions,
            request=request,
        )

    async def aclose(self) -> None:
        await self._interno.aclose()
