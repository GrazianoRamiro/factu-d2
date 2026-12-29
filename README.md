Facturador: Script para no tener que facturar manualmente

# FactuD2

## Introduction

Un script para facturarlos a todos. Un script para facilitarnos la vida, para quitarnos la fiaca y terminar con las manualidades.

## Backends

FactuD2 puede emitir facturas de dos formas, según `INVOICING_BACKEND` en `.env`:

- `ws` (por defecto): llama directo al web service de facturación de ARCA (WSFEv1). No depende de la UI del portal, no guarda tu clave fiscal y es gratis.
- `rpa`: la versión original con Selenium, que entra al portal con clave fiscal.

Por ahora el backend `ws` emite **Factura C** (monotributo), concepto Servicios, con el período del mes elegido.

## Setup del web service (una sola vez)

1. Instalá las dependencias: `pip install -r requirements.txt`
2. Generá la clave privada y el pedido de certificado:
   ```
   ./tools/generate_csr.sh <TU_CUIT>
   ```
   Crea `certs/arca.key` (secreta, no la compartas) y `certs/arca.csr`.
3. **Testing (homologación)**: en ARCA con clave fiscal, adherí el servicio "WSASS - Autogestión Certificados Homologación", creá un certificado pegando el contenido de `arca.csr`, guardalo como `certs/arca.crt` y autorizalo para el servicio `wsfe`.
4. Completá `.env` (ver `.env.example`) con `ARCA_ENV=homo`, tu CUIT y un punto de venta (en homologación cualquier número sirve, por ejemplo 1).
5. Verificá la conexión sin emitir nada:
   ```
   python3 check_ws.py
   ```
6. Probá `python3 main.py` en homologación. Las facturas de homologación no tienen validez fiscal.

### Pasar a producción

1. En ARCA, "Administración de Certificados Digitales": creá un alias, subí `certs/arca.csr` y descargá el certificado (guardalo como `certs/arca.crt`; si querés conservar el de homologación, usá otro nombre y apuntá `ARCA_CERT`).
2. "Administrador de Relaciones de Clave Fiscal": nueva relación, servicio "Facturación Electrónica" (`wsfe`), representante: el alias del certificado.
3. "Administración de puntos de venta y domicilios": creá un punto de venta nuevo del sistema "Factura Electrónica - Monotributo - Web Services". El punto de venta que usás en el portal no sirve para el web service.
4. En `.env`: `ARCA_ENV=prod` y `ARCA_SALES_POINT=<el punto de venta nuevo>`.
5. Corré `python3 check_ws.py` antes de facturar.

### Notas

- Cada factura emitida queda registrada en `invoices_log.csv` (número, monto, CAE, vencimiento del CAE).
- El token de ARCA dura unas 12 horas y se guarda en `.arca_cache/`. No borres esa carpeta: ARCA no da un token nuevo mientras el anterior siga vigente.
- Si ARCA rechaza una factura, el proceso se frena y muestra el motivo.
- Si se corta la conexión mientras se emite, FactuD2 le consulta a ARCA qué facturas salieron y las registra. Si no puede confirmarlas todas, avisa: no vuelvas a correr el comando hasta revisar con `python3 check_ws.py`.
- El web service no genera el PDF, solo devuelve el CAE. Las facturas aparecen en "Mis Comprobantes" de ARCA, pero si necesitás el PDF hay que generarlo aparte.

## Google Sheet sync (optional)

Every approved **production** invoice is copied from `invoices_log.csv` to the "Invoices" tab of a Google Sheet after each run. The local log is written first, so a Google outage never loses a record: re-run `python3 sync_sheet.py` and it fills in whatever is missing (invoices already in the sheet are skipped).

One-time setup:

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project (e.g. `factu-d2`).
2. Enable the **Google Sheets API** (APIs & Services > Library).
3. Create a service account (APIs & Services > Credentials > Create credentials > Service account). No roles needed.
4. In the service account, go to Keys > Add key > JSON, and save the file as `certs/google-service-account.json`.
5. Share the spreadsheet with the service account email (`...@<project>.iam.gserviceaccount.com`) as **Editor**.
6. In `.env`, set `GSHEET_ID` (the long ID in the sheet URL).
7. Test with your homologación invoices in a separate tab, so the real one stays clean:
   ```
   python3 sync_sheet.py --env homo --tab "Invoices test"
   ```
   The tab is created if it doesn't exist. Delete it afterwards.

## Requirements (backend RPA)

Para poder correr el script, necesitamos:

- Python 3
- Selenium
- PIP
- Realizar "pip install {dependencia}" de las dependencias del script que son:
  - selenium
  - webdriver-manager
  - pandas

- CSV con nombre "account" con usuario y contraseña en la misma carpeta que nuestro script, con el formato:
  CUIT       | PASSWORD
  {Nro CUIT} | {Password}
- CSV con nombre "clients" con clientes a facturar en la misma carpeta que nuestro script, con el formato:
  CUIT       | CONDICION
  {Nro CUIT} | {Nro Condicion}
  {Nro CUIT} | {Nro Condicion}
  {Nro CUIT} | {Nro Condicion}
### Los numeros de condicion para tener referencia son:
### Responsable Inscripto = 1
### Consumidor Final = 3
- CSV con nombre "company" con el nombre de la entidad para la cual generas las facturas con el formato:
  COMPANY
  {Nombre de la entidad}
### Si queremos hacer una factura a consumidor final sin especificar a quien, dejamos el Nro de CUIT vacio y Condicion = 3

# Installation

# Python
https://www.python.org/downloads/

# Selenium
https://www.geeksforgeeks.org/how-to-install-selenium-in-python/

# PIP
Mac -> https://www.geeksforgeeks.org/how-to-install-pip-in-macos/?ref=rp
Windows -> https://www.geeksforgeeks.org/how-to-install-pip-on-windows/?ref=rp
Linux -> https://www.geeksforgeeks.org/how-to-install-pip-in-linux/?ref=rp

## Usage

Con el venv activado, desde la carpeta del proyecto (o con la ruta completa a `main.py`):

```
python3 main.py                        # facturas anónimas, pide el total
python3 main.py 250000                 # facturas anónimas por un total de 250000
python3 main.py 250000 --last-month    # igual, con el mes pasado como período
python3 main.py --clients clients.csv  # una factura por fila del CSV
```

El total se divide en facturas de hasta `INVOICING_LIMIT` (en `.env`). Antes de emitir se muestra un resumen agrupado y se pide confirmación.
