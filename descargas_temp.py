"""
descargas_temp.py — Descargas temporales por link secreto (La Santaniana)

Para pasar un archivo a los celulares con un QR sin abrir el sistema: cada
archivo tiene un link con una parte secreta y una fecha de vencimiento. Pasada
esa fecha el link deja de andar (404) aunque el archivo siga en el repo.
No aparece en ningún menú.

Para sacar una descarga: borrar su línea de DESCARGAS y el archivo de descargas/.
"""
import os
from datetime import date
from flask import Blueprint, send_file, abort

bp_descargas = Blueprint("descargas_temp", __name__)

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "descargas")

# clave secreta del link -> (archivo en descargas/, nombre al bajar, vence)
DESCARGAS = {
    # App Removido de Delta, temporal (pedido de Marcos, 06/12/2026)
    "6HJse5q8Ml1m": ("Removido-1.0.22.apk", "Removido-1.0.22.apk", "2026-12-21"),
}


def es_descarga(path):
    return path.startswith("/d/")


@bp_descargas.route("/d/<clave>", methods=["GET"])
@bp_descargas.route("/d/<clave>/<path:_nombre>", methods=["GET"])
def bajar(clave, _nombre=None):
    d = DESCARGAS.get(clave)
    if not d:
        abort(404)
    archivo, nombre, vence = d
    try:
        from hora_local import hoy
        hoy_ = hoy()
    except Exception:
        hoy_ = date.today().isoformat()
    if hoy_ > vence:
        abort(404)
    ruta = os.path.join(_DIR, archivo)
    if not os.path.isfile(ruta):
        abort(404)
    tipo = "application/vnd.android.package-archive" if archivo.endswith(".apk") else None
    return send_file(ruta, mimetype=tipo, as_attachment=True, download_name=nombre, max_age=0)
