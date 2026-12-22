"""WSAA: ARCA's authentication service.

Signs a login request (TRA) with your certificate and private key, and gets
back a token + sign pair valid for ~12 hours. The pair is cached on disk,
because WSAA refuses to issue a new one while the previous is still valid.
"""

import base64
import datetime
import json
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization import pkcs7

from errors import InvoicingError
from soap import make_client

# Renew a bit before the real expiration to avoid using a ticket mid-batch
EXPIRATION_MARGIN = datetime.timedelta(minutes=10)


class WSAAError(InvoicingError):
    pass


class WSAA:
    def __init__(self, cert_path, key_path, wsdl, cache_dir, cache_key, service="wsfe"):
        self.cert_path = Path(cert_path).expanduser()
        self.key_path = Path(key_path).expanduser()
        self.wsdl = wsdl
        self.service = service
        self.cache_file = Path(cache_dir) / f"ta_{service}_{cache_key}.json"

    def get_ticket(self):
        ticket = self._read_cache()
        if ticket:
            return ticket

        ticket = self._login()
        self._write_cache(ticket)
        return ticket

    # --- login -----------------------------------------------------------

    def _build_tra(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        generation = (now - datetime.timedelta(minutes=10)).isoformat(timespec="seconds")
        expiration = (now + datetime.timedelta(minutes=10)).isoformat(timespec="seconds")

        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<loginTicketRequest version="1.0">'
            "<header>"
            f"<uniqueId>{int(time.time())}</uniqueId>"
            f"<generationTime>{generation}</generationTime>"
            f"<expirationTime>{expiration}</expirationTime>"
            "</header>"
            f"<service>{self.service}</service>"
            "</loginTicketRequest>"
        )

    def _sign(self, tra):
        cert = x509.load_pem_x509_certificate(self.cert_path.read_bytes())
        key = serialization.load_pem_private_key(self.key_path.read_bytes(), password=None)

        cms = (
            pkcs7.PKCS7SignatureBuilder()
            .set_data(tra.encode("utf-8"))
            .add_signer(cert, key, hashes.SHA256())
            .sign(serialization.Encoding.DER, [])
        )
        return base64.b64encode(cms).decode("ascii")

    def _login(self):
        cms = self._sign(self._build_tra())
        client = make_client(self.wsdl)

        try:
            response = client.service.loginCms(in0=cms)
        except Exception as e:
            message = str(e)
            if "ya posee un TA valido" in message:
                raise WSAAError(
                    "ARCA says a valid ticket already exists for this certificate, "
                    f"but there is none cached in {self.cache_file}. Wait until it "
                    "expires (up to 12 hours) or use a different certificate."
                ) from e
            raise WSAAError(f"WSAA login failed: {message}") from e

        return self._parse_response(response)

    @staticmethod
    def _parse_response(xml_text):
        root = ET.fromstring(xml_text.encode("utf-8"))
        token = root.findtext("credentials/token")
        sign = root.findtext("credentials/sign")
        expiration = root.findtext("header/expirationTime")

        if not (token and sign and expiration):
            raise WSAAError(f"Unexpected WSAA response: {xml_text[:300]}")

        return {"token": token, "sign": sign, "expiration": expiration}

    # --- cache -----------------------------------------------------------

    def _read_cache(self):
        if not self.cache_file.exists():
            return None
        try:
            ticket = json.loads(self.cache_file.read_text())
            expiration = datetime.datetime.fromisoformat(ticket["expiration"])
        except (ValueError, KeyError):
            return None

        if expiration - EXPIRATION_MARGIN > datetime.datetime.now(datetime.timezone.utc):
            return ticket
        return None

    def _write_cache(self, ticket):
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        self.cache_file.write_text(json.dumps(ticket))
        self.cache_file.chmod(0o600)
