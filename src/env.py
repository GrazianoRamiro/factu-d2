import os
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(ROOT, ".env"))


def _path(name, default):
    """Relative paths in .env are relative to the project folder."""
    return os.path.join(ROOT, os.path.expanduser(os.getenv(name, default)))

config = {
    # "ws" (ARCA web service, default) or "rpa" (browser automation)
    "INVOICING_BACKEND": os.getenv("INVOICING_BACKEND", "ws").lower(),
    "INVOICING_LIMIT": os.getenv("INVOICING_LIMIT"),
    # RPA backend
    "INVOICING_USERNAME": os.getenv("INVOICING_USERNAME"),
    "INVOICING_PASSWORD": os.getenv("INVOICING_PASSWORD"),
    "INVOICING_COMPANY": os.getenv("INVOICING_COMPANY"),
    "INVOICING_URL": os.getenv("INVOICING_URL"),
    # Web service backend
    "ARCA_ENV": os.getenv("ARCA_ENV", "homo").lower(),  # "homo" (testing) or "prod"
    "ARCA_CUIT": os.getenv("ARCA_CUIT"),
    "ARCA_CERT": _path("ARCA_CERT", "certs/arca.crt"),
    "ARCA_KEY": _path("ARCA_KEY", "certs/arca.key"),
    "ARCA_SALES_POINT": os.getenv("ARCA_SALES_POINT"),
    "ARCA_INVOICE_TYPE": os.getenv("ARCA_INVOICE_TYPE", "11"),  # 11 = Factura C
    "ARCA_CACHE_DIR": _path("ARCA_CACHE_DIR", ".arca_cache"),
    "INVOICES_LOG": _path("INVOICES_LOG", "invoices_log.csv"),
    # Google Sheet sync (optional: leave GSHEET_ID empty to disable)
    "GSHEET_ID": os.getenv("GSHEET_ID"),
    "GSHEET_TAB": os.getenv("GSHEET_TAB", "Invoices"),
    "GOOGLE_SERVICE_ACCOUNT": _path("GOOGLE_SERVICE_ACCOUNT", "certs/google-service-account.json"),
}

arca_urls = {
    "homo": {
        "wsaa": "https://wsaahomo.afip.gov.ar/ws/services/LoginCms?wsdl",
        "wsfe": "https://wswhomo.afip.gov.ar/wsfev1/service.asmx?WSDL",
    },
    "prod": {
        "wsaa": "https://wsaa.afip.gov.ar/ws/services/LoginCms?wsdl",
        "wsfe": "https://servicios1.afip.gov.ar/wsfev1/service.asmx?WSDL",
    },
}

constants = {
    "sales_point_index": "1",
    "concept_services_index": "2",
    "service_description": "Servicios Informaticos",
    "unit_of_measure_units_index": "7",
}
