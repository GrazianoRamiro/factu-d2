import ssl

import certifi
import requests
from requests.adapters import HTTPAdapter
from zeep import Client, Settings
from zeep.transports import Transport


class _ArcaTLSAdapter(HTTPAdapter):
    """ARCA's web service servers still use small DH keys, which recent
    OpenSSL builds reject ("dh key too small"). Lower the security level
    for these hosts only, while still verifying certificates."""

    def init_poolmanager(self, *args, **kwargs):
        context = ssl.create_default_context(cafile=certifi.where())
        try:
            context.set_ciphers("DEFAULT@SECLEVEL=1")
        except ssl.SSLError:
            # LibreSSL (macOS system Python) has no security levels and
            # doesn't reject ARCA's DH keys, so the defaults are fine there.
            pass
        kwargs["ssl_context"] = context
        return super().init_poolmanager(*args, **kwargs)


def make_client(wsdl, timeout=60):
    session = requests.Session()
    session.mount("https://", _ArcaTLSAdapter())
    transport = Transport(session=session, timeout=timeout, operation_timeout=timeout)
    settings = Settings(strict=False, xml_huge_tree=True)
    return Client(wsdl, transport=transport, settings=settings)
