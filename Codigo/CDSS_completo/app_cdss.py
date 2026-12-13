"""
app_cdss.py — Interfaz web local del CDSS (ingreso de pacientes, riesgo e indicaciones)
=====================================================================================
Levanta un servidor SOLO en tu computador (http://localhost:8000) y abre el navegador.
No necesita instalar nada extra: usa la librería estándar de Python.

    python app_cdss.py            -> abre la interfaz conectada a cdss_ecnt.db (puede GUARDAR pacientes)
    python app_cdss.py --demo     -> crea "cdss_demo.html": funciona con doble clic, sin servidor ni base de datos
                                     (calcula en el navegador; sirve para mostrar o probar, NO guarda)

Rutas del servidor:
    GET  /                 la página (interfaz_cdss.html)
    GET  /api/config       modelos, reglas y tipos de indicación
    POST /api/evaluar      calcula riesgo + indicaciones (no guarda)
    POST /api/guardar      guarda paciente + EMP + riesgo + indicaciones en cdss_ecnt.db
    GET  /api/historial    últimos pacientes ingresados a mano
    POST /api/importar     sube un Excel del EMP (cuerpo = el archivo) -> calcula riesgo e indicaciones de todos
    GET  /api/exportar     descarga el Excel de salida (?carga=N para una carga)
    GET  /api/buscar       lista de pacientes (?q=ID&desde=&hasta=&categoria=&varios=1)
    GET  /api/paciente     ficha de un paciente (?id=PAC-15095): EMP en orden, riesgo, indicaciones (queda registrada)
    GET  /api/visualizados pacientes vistos un día (?fecha=AAAA-MM-DD); /api/visualizados/exportar = el Excel
    GET  /api/visualizados/dias  días con fichas abiertas en los últimos 3 meses (calendario de auditoría)
    POST /api/reporte_impreso  marca que se imprimió el reporte del paciente (?id=)
    POST /api/plan         guarda el plan acordado con la persona (no borra los anteriores)
Detener: Ctrl + C en la terminal.
"""

import json
import sys
import traceback
from urllib.parse import parse_qs, unquote, urlparse
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from motor_reglas import cargar_contexto, cargar_reglas, cargar_tipos
from importar_emp import (buscar, dashboard, sugerir, exportar_excel, exportar_visualizados, ficha_paciente, importar,
                          registrar_visualizacion, visualizados, dias_visualizados)
from servicio_cdss import (BD, ESTABLECIMIENTOS_MODELO, evaluar, guardar_plan, historial, ingresar_paciente,
                           sincronizar_matriz)

from rutas import CARPETA, DATOS  # noqa: E402  (carpeta del programa y carpeta de datos)
PUERTO = 8000


def configuracion():
    modelos = {n: json.loads((CARPETA / f"modelo_ecnt_{n}.json").read_text(encoding="utf-8"))
               for n in ("nucleo_social", "sin_territorio")}
    return {"modelos": modelos, "reglas": cargar_reglas(), "tipos": cargar_tipos(), "contexto": cargar_contexto(),
            "establecimientos": ESTABLECIMIENTOS_MODELO, "bd": BD.exists()}


class Manejador(BaseHTTPRequestHandler):
    def _json(self, obj, codigo=200):
        cuerpo = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path in ("/", "/index.html"):
                cuerpo = (CARPETA / "interfaz_cdss.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(cuerpo)
            elif url.path == "/api/config":
                self._json(configuracion())
            elif url.path == "/api/historial":
                self._json(historial() if BD.exists() else [])
            elif url.path == "/api/buscar":
                self._json(buscar(q.get("q", ""), q.get("desde"), q.get("hasta"), q.get("categoria"),
                                  q.get("varios") == "1") if BD.exists() else [])
            elif url.path == "/api/paciente":
                ficha = ficha_paciente(q.get("id", "")) if BD.exists() else None
                if ficha:
                    registrar_visualizacion(ficha["paciente"]["id_paciente"], "ficha")
                self._json(ficha if ficha else {"error": f"No encontré el paciente {q.get('id', '')}"}, 200 if ficha else 404)
            elif url.path == "/api/sugerir":
                self._json(sugerir(q.get("q", "")) if BD.exists() else [])
            elif url.path == "/api/dashboard":
                self._json(dashboard(q.get("desde"), q.get("hasta"), q.get("categoria"), q.get("sexo"), q.get("establecimiento")) if BD.exists()
                           else {"error": "Aún no hay base cargada"}, 200 if BD.exists() else 404)
            elif url.path == "/api/visualizados/dias":
                self._json(dias_visualizados() if BD.exists() else {"desde": None, "hasta": None, "dias": []})
            elif url.path == "/api/visualizados":
                self._json(visualizados(q.get("fecha", "")) if BD.exists() else [])
            elif url.path == "/api/visualizados/exportar":
                dia = q.get("fecha", "")
                contenido = exportar_visualizados(dia)
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.send_header("Content-Disposition", f'attachment; filename="pacientes_visualizados_{dia}.xlsx"')
                self.send_header("Content-Length", str(len(contenido)))
                self.end_headers()
                self.wfile.write(contenido)
            elif url.path == "/api/exportar":
                contenido, n = exportar_excel(int(q["carga"]) if q.get("carga") else None)
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.send_header("Content-Disposition", 'attachment; filename="resultados_cdss.xlsx"')
                self.send_header("Content-Length", str(len(contenido)))
                self.end_headers()
                self.wfile.write(contenido)
            else:
                self._json({"error": "ruta no encontrada"}, 404)
        except Exception as e:                                   # noqa: BLE001
            traceback.print_exc()
            self._json({"error": str(e)}, 500)

    def do_POST(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        largo = int(self.headers.get("Content-Length", 0))
        cuerpo = self.rfile.read(largo)
        try:
            if url.path == "/api/importar":
                nombre = unquote(self.headers.get("X-Nombre", "archivo.xlsx"))
                print(f"Importando {nombre} ({len(cuerpo) / 1e6:.1f} MB)…")
                self._json(importar(cuerpo, nombre, reemplazar=q.get("modo") == "reemplazar"))
                return
            if url.path == "/api/plan":
                self._json(guardar_plan(json.loads(cuerpo or b"{}")))
                return
            if url.path == "/api/reporte_impreso":
                registrar_visualizacion(q.get("id", ""), "reporte")
                self._json({"ok": True})
                return
            datos = json.loads(cuerpo or b"{}")
            if url.path == "/api/evaluar":
                self._json(evaluar(datos))
            elif url.path == "/api/guardar":
                if not BD.exists():
                    raise ValueError("No existe cdss_ecnt.db: carga primero una base Excel")
                self._json(ingresar_paciente(datos))
            else:
                self._json({"error": "ruta no encontrada"}, 404)
        except ValueError as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:                                   # noqa: BLE001
            traceback.print_exc()
            self._json({"error": f"Error inesperado: {e}"}, 500)

    def log_message(self, *args):                     # silencia el registro de cada petición
        pass


def exportar_demo():
    html = (CARPETA / "interfaz_cdss.html").read_text(encoding="utf-8")
    cfg = json.dumps(configuracion(), ensure_ascii=False)
    html = html.replace("const CONFIG_EMBEBIDA = null;", f"const CONFIG_EMBEBIDA = {cfg};")
    (CARPETA / "cdss_demo.html").write_text(html, encoding="utf-8")
    print(f"Creado: {CARPETA / 'cdss_demo.html'} (ábrelo con doble clic)")


if __name__ == "__main__":
    if "--demo" in sys.argv:
        exportar_demo()
        sys.exit()
    sincronizar_matriz()                 # la base toma los textos vigentes de los CSV de la matriz
    url = f"http://localhost:{PUERTO}"
    try:
        servidor = ThreadingHTTPServer(("127.0.0.1", PUERTO), Manejador)
    except OSError:                      # el programa ya estaba abierto: solo se abre otra pestaña del navegador
        print(f"El CDSS ya está funcionando. Abriendo {url} …")
        webbrowser.open(url)
        sys.exit()
    print("=" * 70)
    print(" Sistema de Apoyo a la Decisión Clínica en Atención Primaria")
    print("=" * 70)
    print(f" Abierto en el navegador: {url}")
    print(f" Base de datos: {BD}  ({'con datos' if BD.exists() else 'vacía: cargue el Excel del EMP'})")
    print(" NO cierre esta ventana mientras usa el programa. Para salir, ciérrela (o Ctrl + C).")
    threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
