"""WSFEv1: ARCA's electronic invoicing web service (domestic market)."""

from errors import InvoicingError
from soap import make_client


class WSFEError(InvoicingError):
    pass


def _errors(response):
    errors = getattr(response, "Errors", None)
    if not errors:
        return []
    return [f"{e.Code}: {e.Msg}" for e in (errors.Err or [])]


def _observations(detail):
    observations = getattr(detail, "Observaciones", None)
    if not observations:
        return []
    return [f"{o.Code}: {o.Msg}" for o in (observations.Obs or [])]


# ARCA's internal errors (application and database), as opposed to rejections
INTERNAL_ERRORS = ("500:", "501:", "502:")


class IncompleteResponse(Exception):
    """ARCA failed or answered nothing useful, so the invoices may exist."""


class WSFE:
    def __init__(self, wsdl, wsaa, cuit):
        self.client = make_client(wsdl)
        self.wsaa = wsaa
        self.cuit = int(cuit)

    def _auth(self):
        ticket = self.wsaa.get_ticket()
        return {"Token": ticket["token"], "Sign": ticket["sign"], "Cuit": self.cuit}

    def _check(self, response):
        errors = _errors(response)
        if errors:
            raise WSFEError("; ".join(errors))
        return response

    def dummy(self):
        """Server status. Needs no authentication."""
        r = self.client.service.FEDummy()
        return {"app": r.AppServer, "db": r.DbServer, "auth": r.AuthServer}

    def last_authorized(self, sales_point, invoice_type):
        r = self._check(
            self.client.service.FECompUltimoAutorizado(
                Auth=self._auth(), PtoVta=sales_point, CbteTipo=invoice_type
            )
        )
        return int(r.CbteNro)

    def max_per_request(self):
        r = self._check(self.client.service.FECompTotXRequest(Auth=self._auth()))
        return int(r.RegXReq)

    def get_invoice(self, sales_point, invoice_type, number):
        """Looks up an invoice ARCA already has. Same keys as request_cae's
        results, plus the data needed to check it's the one we sent."""
        r = self._check(
            self.client.service.FECompConsultar(
                Auth=self._auth(),
                FeCompConsReq={
                    "CbteTipo": invoice_type,
                    "CbteNro": number,
                    "PtoVta": sales_point,
                },
            )
        ).ResultGet
        return {
            "number": int(r.CbteDesde),
            "result": r.Resultado,
            "cae": r.CodAutorizacion or "",
            "cae_due": r.FchVto or "",
            "observations": _observations(r),
            "errors": [],
            "total": r.ImpTotal,
            "doc": r.DocNro,
            "issue_date": r.CbteFch,
        }

    def request_cae(self, sales_point, invoice_type, details):
        """Asks for a CAE for each detail. Returns one result dict per detail,
        in the same order, and raises if ARCA rejects the whole request."""
        r = self.client.service.FECAESolicitar(
            Auth=self._auth(),
            FeCAEReq={
                "FeCabReq": {
                    "CantReg": len(details),
                    "PtoVta": sales_point,
                    "CbteTipo": invoice_type,
                },
                "FeDetReq": {"FECAEDetRequest": details},
            },
        )

        responses = []
        if r.FeDetResp is not None:
            responses = r.FeDetResp.FECAEDetResponse or []

        if not responses:
            errors = _errors(r)
            if errors and not any(e.startswith(INTERNAL_ERRORS) for e in errors):
                raise WSFEError("; ".join(errors))
            raise IncompleteResponse("; ".join(errors) or "Empty response from WSFE")

        return [
            {
                "number": int(d.CbteDesde),
                "result": d.Resultado,  # "A" approved, "R" rejected
                "cae": d.CAE or "",
                "cae_due": d.CAEFchVto or "",
                "observations": _observations(d),
                "errors": _errors(r),
            }
            for d in responses
        ]
