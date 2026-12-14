# ==============================================================================
# 🧠 APP.PY - EL CEREBRO PRINCIPAL DEL SISTEMA PANCHO
# Coordina las ventas, el inventario, los clientes y la generación de tickets.
# ==============================================================================

# 1. HERRAMIENTAS Y LIBRERÍAS DE PYTHON
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler # Servidor web multihilo para atender varios celulares
import urllib.parse  # Analiza y limpia las direcciones web (URLs)
import threading     # Permite atender múltiples pedidos al mismo tiempo sin congelarse
import mimetypes     # Reconoce tipos de archivos (.html, .png, .css, etc.)
import socket        # Conexión de red (detecta la dirección IP de tu Wi-Fi)
import json          # Lee y escribe en la base de datos (archivos .json)
import os            # Habla con el sistema operativo Windows (carpetas y rutas)
import re            # Limpieza de textos y caracteres especiales
from datetime import datetime, timezone, timedelta # Reloj del sistema (fechas, horas y comprobantes)

# Zona horaria oficial de Colombia (UTC-5) para evitar desfases en servidores en la nube
TZ_COLOMBIA = timezone(timedelta(hours=-5))

def ahora_colombia():
    """Retorna siempre la fecha y hora exacta de Colombia (UTC-5)."""
    return datetime.now(TZ_COLOMBIA)

# Traemos el pintor de tickets y la agrupación inteligente desde generador_ticket.py
from generador_ticket import generar_ticket_cobro, agrupar_consumos_por_categoria, obtener_abonos_activos

# 2. RUTAS DE LAS CARPETAS DEL PROYECTO
BASE_DIR = os.path.dirname(os.path.abspath(__file__)) # Carpeta principal C:\REDONDEADO
DATOS_DIR = os.path.join(BASE_DIR, "datos")           # Carpeta donde vive la base de datos
TICKETS_DIR = os.path.join(BASE_DIR, "tickets")       # Carpeta donde se guardan las imágenes PNG
STATIC_DIR = os.path.join(BASE_DIR, "static")         # Carpeta donde está el archivo web index.html

# Si las carpetas no existen en tu computador, las crea automáticamente:
os.makedirs(DATOS_DIR, exist_ok=True)
os.makedirs(TICKETS_DIR, exist_ok=True)
os.makedirs(STATIC_DIR, exist_ok=True)

# Rutas exactas a los archivos de la base de datos:
RUTA_INVENTARIO = os.path.join(DATOS_DIR, "inventario.json")       # Catálogo de cervezas, precios y stock
RUTA_CLIENTES = os.path.join(DATOS_DIR, "clientes.json")           # Lista de clientes y saldos pendientes
RUTA_HISTORIAL = os.path.join(DATOS_DIR, "historial_semanas.json") # Archivo histórico de todos los cobros
RUTA_ENTRADAS = os.path.join(DATOS_DIR, "historial_entradas.json") # Soporte histórico de llegadas / compras de mercancía

# Cerrojo de seguridad: evita que dos pedidos choquen si se tocan botones al mismo tiempo
data_lock = threading.Lock()

# 3. DETECTAR LA DIRECCIÓN IP DEL WI-FI DE TU CASA/LOCAL
def get_local_ip():
    """Obtiene la IP local de tu computador (ej: 192.168.1.15) para que entres desde el celular."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except:
        return "127.0.0.1"

# 4. LEER DATOS CON COPIA DE SEGURIDAD AUTOMÁTICA
def leer_json(ruta, default_val):
    """Abre un archivo .json y lo convierte en datos de Python. Si falla, se recupera del backup."""
    if not os.path.exists(ruta):
        guardar_json(ruta, default_val)
        return default_val
    try:
        with open(ruta, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception as e:
        print(f"[!] Error leyendo {ruta}: {e}")
        bak = ruta + ".bak"
        if os.path.exists(bak):
            try:
                with open(bak, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    print(f"[*] Recuperado exitosamente desde backup: {bak}")
                    return data
            except Exception:
                pass
        return default_val

# 5. GUARDAR DATOS DE FORMA SEGURA (Crea backup .bak antes de escribir)
def guardar_json(ruta, data):
    """Guarda los datos actualizados en el archivo .json sin riesgo de pérdida."""
    if os.path.exists(ruta):
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                old_data = f.read()
            with open(ruta + ".bak", "w", encoding="utf-8") as f:
                f.write(old_data)
        except Exception:
            pass
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

# 5.1 CORRECCIÓN AUTOMÁTICA DE REGISTROS Y DESCUENTO INTELIGENTE DE PRODUCTOS EN ABONOS
RUTA_FIX_OCT18 = os.path.join(DATOS_DIR, ".fix_utc_oct18_done")

def descontar_consumos_por_abono(consumos_semana, monto_abono):
    """
    Descuenta de la lista de consumos los productos o unidades que alcanzan
    a cubrirse con el valor del abono (priorizando los más antiguos).
    Retorna: (consumos_pagados, consumos_restantes)
    """
    if not consumos_semana or monto_abono <= 0:
        return [], list(consumos_semana or [])

    unidades = []
    for item in consumos_semana:
        cant = max(1, int(item.get("cantidad", 1)))
        sub_total = int(item.get("subtotal", 0))
        precio_u = int(item.get("precio_unitario") or (sub_total // cant))
        for i in range(cant):
            val_u = precio_u if i < cant - 1 else (sub_total - precio_u * (cant - 1))
            u = dict(item)
            u["cantidad"] = 1
            u["precio_unitario"] = val_u
            u["subtotal"] = val_u
            unidades.append(u)

    dp = {0: []}
    for idx, u in enumerate(unidades):
        val = u["subtotal"]
        if val <= 0:
            continue
        nuevos = {}
        for s, idxs in dp.items():
            ns = s + val
            if ns <= monto_abono and ns not in dp and ns not in nuevos:
                nuevos[ns] = idxs + [idx]
        dp.update(nuevos)

    mejor_suma = max(dp.keys())
    pagados_set = set(dp[mejor_suma])
    resto = monto_abono - mejor_suma

    unidades_pagadas = []
    unidades_restantes = []

    for idx, u in enumerate(unidades):
        if idx in pagados_set:
            unidades_pagadas.append(u)
        else:
            unidades_restantes.append(u)

    if resto > 0 and unidades_restantes:
        for u in unidades_restantes:
            aplicar = min(resto, u["subtotal"])
            if aplicar > 0:
                u_pag = dict(u)
                u_pag["precio_unitario"] = aplicar
                u_pag["subtotal"] = aplicar
                unidades_pagadas.append(u_pag)
                u["subtotal"] -= aplicar
                u["precio_unitario"] = u["subtotal"]
                resto -= aplicar
            if resto <= 0:
                break
        unidades_restantes = [u for u in unidades_restantes if u["subtotal"] > 0]

    def compactar(lista_u):
        res = []
        for u in lista_u:
            encontrado = False
            for r in res:
                if (r.get("producto_id") == u.get("producto_id") and
                    r.get("nombre") == u.get("nombre") and
                    r.get("fecha") == u.get("fecha") and
                    r.get("precio_unitario") == u.get("precio_unitario") and
                    r.get("precio_costo") == u.get("precio_costo")):
                    r["cantidad"] += 1
                    r["subtotal"] += u["subtotal"]
                    encontrado = True
                    break
            if not encontrado:
                res.append(dict(u))
        return res

    return compactar(unidades_pagadas), compactar(unidades_restantes)

def corregir_fechas_utc_oct18():
    """Corrige automáticamente las ventas registradas el 18 de octubre que quedaron con fecha 19 de octubre por el reloj UTC del servidor."""
    if not os.path.exists(RUTA_FIX_OCT18):
        try:
            clientes = leer_json(RUTA_CLIENTES, [])
            historial = leer_json(RUTA_HISTORIAL, [])
            mod_cli = False
            mod_hist = False

            for c in clientes:
                if str(c.get("fecha_inicio_semana", "")).startswith("2026-10-19"):
                    c["fecha_inicio_semana"] = "2026-10-18"
                    mod_cli = True
                for item in c.get("consumos_semana", []):
                    f_it = str(item.get("fecha", ""))
                    if f_it.startswith("2026-10-19"):
                        item["fecha"] = "2026-10-18" + f_it[10:]
                        mod_cli = True
                    elif f_it.startswith("19/10/2026"):
                        item["fecha"] = "18/10/2026" + f_it[10:]
                        mod_cli = True
                ut = c.get("ultimo_ticket")
                if isinstance(ut, dict) and str(ut.get("fecha", "")).startswith("19/10/2026"):
                    ut["fecha"] = "18/10/2026" + str(ut["fecha"])[10:]
                    mod_cli = True
                ua = c.get("ultimo_abono")
                if isinstance(ua, dict) and str(ua.get("fecha", "")).startswith("19/10/2026"):
                    ua["fecha"] = "18/10/2026" + str(ua["fecha"])[10:]
                    mod_cli = True
                for ab in c.get("abonos", []):
                    f_ab = str(ab.get("fecha", ""))
                    if f_ab.startswith("19/10/2026"):
                        ab["fecha"] = "18/10/2026" + f_ab[10:]
                        mod_cli = True

            for h in historial:
                f_h = str(h.get("fecha", ""))
                if f_h.startswith("19/10/2026"):
                    h["fecha"] = "18/10/2026" + f_h[10:]
                    mod_hist = True
                elif f_h.startswith("2026-10-19"):
                    h["fecha"] = "2026-10-18" + f_h[10:]
                    mod_hist = True
                for item in h.get("consumos", []):
                    f_it = str(item.get("fecha", ""))
                    if f_it.startswith("2026-10-19"):
                        item["fecha"] = "2026-10-18" + f_it[10:]
                        mod_hist = True
                    elif f_it.startswith("19/10/2026"):
                        item["fecha"] = "18/10/2026" + f_it[10:]
                        mod_hist = True

            if mod_cli:
                guardar_json(RUTA_CLIENTES, clientes)
            if mod_hist:
                guardar_json(RUTA_HISTORIAL, historial)

            with open(RUTA_FIX_OCT18, "w", encoding="utf-8") as f:
                f.write("ok")
        except Exception as e:
            print(f"[!] Aviso en corrección automática de fechas: {e}")

    # 5.2 CORRECCIÓN DE VENTAS DEL 10 DE NOVIEMBRE GUARDADAS CON FECHA 07/11 POR PESTAÑA ABIERTA
    ruta_fix_nov10 = os.path.join(DATOS_DIR, ".fix_nov07_to_nov10_done")
    if not os.path.exists(ruta_fix_nov10):
        try:
            clientes = leer_json(RUTA_CLIENTES, [])
            historial = leer_json(RUTA_HISTORIAL, [])
            mod_c = False
            mod_h = False

            for c in clientes:
                for item in c.get("consumos_semana", []):
                    f_it = str(item.get("fecha", ""))
                    if f_it.startswith("2026-11-07 20:"):
                        item["fecha"] = "2026-11-10" + f_it[10:]
                        mod_c = True

            for h in historial:
                f_h = str(h.get("fecha", ""))
                if f_h.startswith("07/11/2026 20:"):
                    h["fecha"] = "10/11/2026" + f_h[10:]
                    mod_h = True
                for item in h.get("consumos", []):
                    f_it = str(item.get("fecha", ""))
                    if f_it.startswith("2026-11-07 20:"):
                        item["fecha"] = "2026-11-10" + f_it[10:]
                        mod_h = True

            if mod_c:
                guardar_json(RUTA_CLIENTES, clientes)
            if mod_h:
                guardar_json(RUTA_HISTORIAL, historial)

            with open(ruta_fix_nov10, "w", encoding="utf-8") as f:
                f.write("ok")
        except Exception as e:
            print(f"[!] Aviso en corrección nov10: {e}")

    # 5.3 SINCRONIZACIÓN DE PRODUCTOS YA ABONADOS EN CUENTAS ACTIVAS
    ruta_fix_abonos = os.path.join(DATOS_DIR, ".fix_abonos_consumos_sync_done")
    if not os.path.exists(ruta_fix_abonos):
        try:
            clientes = leer_json(RUTA_CLIENTES, [])
            historial = leer_json(RUTA_HISTORIAL, [])
            mod_ca = False
            mod_ha = False

            for c in clientes:
                consumos_act = c.get("consumos_semana", [])
                suma_items = sum(int(i.get("subtotal", 0)) for i in consumos_act)
                saldo_act = int(c.get("saldo_actual", 0))
                if suma_items > saldo_act:
                    diferencia = suma_items - saldo_act
                    abonos_cli = c.get("abonos", [])
                    # Intentar asignar por cada abono registrado del cliente
                    restante_por_descontar = diferencia
                    for ab in abonos_cli:
                        if restante_por_descontar <= 0:
                            break
                        monto_ab = min(int(ab.get("monto", 0)), restante_por_descontar)
                        if monto_ab <= 0:
                            continue
                        pagados_ab, consumos_act = descontar_consumos_por_abono(consumos_act, monto_ab)
                        restante_por_descontar -= sum(int(x.get("subtotal", 0)) for x in pagados_ab)
                        # Buscar el registro correspondiente en historial para adjuntarle los productos pagados
                        for h in reversed(historial):
                            if (h.get("cliente", "").strip().upper() == c.get("nombre", "").strip().upper() and
                                h.get("tipo") == "ABONO" and
                                int(h.get("total", 0)) == int(ab.get("monto", 0)) and
                                not h.get("consumos")):
                                h["consumos"] = pagados_ab
                                mod_ha = True
                                break
                    if restante_por_descontar > 0:
                        _, consumos_act = descontar_consumos_por_abono(consumos_act, restante_por_descontar)
                    c["consumos_semana"] = consumos_act
                    mod_ca = True

            if mod_ca:
                guardar_json(RUTA_CLIENTES, clientes)
            if mod_ha:
                guardar_json(RUTA_HISTORIAL, historial)

            with open(ruta_fix_abonos, "w", encoding="utf-8") as f:
                f.write("ok")
        except Exception as e:
            print(f"[!] Aviso en sincronización de abonos: {e}")

with data_lock:
    corregir_fechas_utc_oct18()

def descontar_stock_peps(inventario, item):
    """
    Descuenta stock usando el método PEPS (FIFO: Primeras en entrar, primeras en salir).
    Soporta bebidas normales, recetas y bebidas derivadas.
    Retorna una lista de consumos desglosados por lote con su costo unitario real.
    """
    prod = next((p for p in inventario if p["id"] == item["id"]), None)
    if not prod:
        return [{
            "producto_id": item["id"],
            "nombre": item["nombre"],
            "cantidad": item["cantidad"],
            "precio_unitario": item["precio_unitario"],
            "precio_costo": 0,
            "subtotal": item.get("subtotal", item["precio_unitario"] * item["cantidad"])
        }]

    id_base = prod.get("descuenta_de_id") or prod["id"]
    prod_base = next((p for p in inventario if p["id"] == id_base), prod)

    # Si es producto preparado sin stock
    if "stock" not in prod_base or prod_base.get("stock") is None:
        costo_u = prod.get("precio_costo", 0)
        return [{
            "producto_id": item["id"],
            "nombre": item["nombre"],
            "cantidad": item["cantidad"],
            "precio_unitario": item["precio_unitario"],
            "precio_costo": costo_u,
            "subtotal": item.get("subtotal", item["precio_unitario"] * item["cantidad"])
        }]

    cant_pedida = item["cantidad"]
    # Descontar del total de stock
    prod_base["stock"] = max(0, prod_base.get("stock", 0) - cant_pedida)

    # Si no tiene lista de lotes, inicializarla
    if "lotes" not in prod_base or not prod_base["lotes"]:
        prod_base["lotes"] = [{
            "cantidad": prod_base["stock"] + cant_pedida,
            "costo": prod_base.get("precio_costo", 0),
            "fecha": "Inicial"
        }]

    partes = []
    restante = cant_pedida
    lotes = prod_base["lotes"]

    while restante > 0 and len(lotes) > 0:
        lote_actual = lotes[0]
        cant_lote = lote_actual.get("cantidad", 0)
        costo_lote = lote_actual.get("costo", prod_base.get("precio_costo", 0))

        if cant_lote <= restante:
            usar = cant_lote
            lotes.pop(0) # Se agota este lote viejo
        else:
            usar = restante
            lote_actual["cantidad"] -= usar

        if usar > 0:
            partes.append({
                "producto_id": item["id"],
                "nombre": item["nombre"],
                "cantidad": usar,
                "precio_unitario": item["precio_unitario"],
                "precio_costo": costo_lote,
                "subtotal": item["precio_unitario"] * usar
            })
            restante -= usar

    # Si el pedido superó los lotes registrados, el resto usa el costo actual del producto
    if restante > 0:
        costo_resto = prod_base.get("precio_costo", 0)
        partes.append({
            "producto_id": item["id"],
            "nombre": item["nombre"],
            "cantidad": restante,
            "precio_unitario": item["precio_unitario"],
            "precio_costo": costo_resto,
            "subtotal": item["precio_unitario"] * restante
        })

    # Actualizar precio_costo visible del producto al costo del lote que quedó al frente
    if lotes:
        prod_base["precio_costo"] = lotes[0].get("costo", prod_base.get("precio_costo", 0))

    return partes

class PanchoHandler(SimpleHTTPRequestHandler):
    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        # 1. API: ESTADO GENERAL
        if path == "/api/estado":
            self.send_json({
                "ok": True,
                "ip_local": get_local_ip(),
                "port": int(os.environ.get("PORT", 5000)),
                "hora": ahora_colombia().strftime("%Y-%m-%d %H:%M:%S")
            })
            return

        # 2. API: INVENTARIO
        elif path == "/api/inventario":
            with data_lock:
                inv = leer_json(RUTA_INVENTARIO, [])
            self.send_json(inv)
            return

        # 3. API: CLIENTES
        elif path == "/api/clientes":
            with data_lock:
                corregir_fechas_utc_oct18()
                cli = leer_json(RUTA_CLIENTES, [])
            self.send_json(cli)
            return

        # 4. API: HISTORIAL
        elif path == "/api/historial":
            with data_lock:
                corregir_fechas_utc_oct18()
                hist = leer_json(RUTA_HISTORIAL, [])
            self.send_json(hist)
            return

        # 4.1 API: HISTORIAL DE ENTRADAS / COMPRAS DE INVENTARIO
        elif path == "/api/inventario/entradas":
            with data_lock:
                entradas = leer_json(RUTA_ENTRADAS, [])
            self.send_json(entradas)
            return

        # 5. SERVIR TICKETS GENERADOS
        elif path.startswith("/tickets/"):
            filename = os.path.basename(path)
            ticket_path = os.path.join(TICKETS_DIR, filename)
            if os.path.exists(ticket_path) and os.path.isfile(ticket_path):
                self.serve_file(ticket_path, "image/png")
                return
            else:
                self.send_error(404, "Ticket no encontrado")
                return

        # 6. LOGO DE LA MARCA
        elif path == "/logo.png":
            logo_path = os.path.join(BASE_DIR, "logo.png")
            if os.path.exists(logo_path):
                self.serve_file(logo_path, "image/png")
                return
            else:
                self.send_error(404, "Logo no encontrado")
                return

        # 6.1 MANIFEST PARA INSTALACIÓN EN CELULAR (PWA)
        elif path == "/manifest.json":
            self.send_json({
                "name": "PANCHO Bebidas",
                "short_name": "PANCHO",
                "start_url": "/",
                "display": "standalone",
                "background_color": "#121214",
                "theme_color": "#FFAA00",
                "icons": [
                    {
                        "src": "/logo.png",
                        "sizes": "192x192 512x512",
                        "type": "image/png"
                    }
                ]
            })
            return

        # 7. SERVIR FRONTEND PRINCIPAL (SPA)
        elif path in ["/", "/index.html"]:
            index_path = os.path.join(STATIC_DIR, "index.html")
            if os.path.exists(index_path):
                self.serve_file(index_path, "text/html; charset=utf-8")
                return

        # 8. CUALQUIER ARCHIVO ESTÁTICO
        static_file = os.path.join(STATIC_DIR, path.lstrip("/"))
        if os.path.exists(static_file) and os.path.isfile(static_file):
            mime_type, _ = mimetypes.guess_type(static_file)
            self.serve_file(static_file, mime_type or "application/octet-stream")
            return

        self.send_error(404, "Ruta no encontrada")

    def serve_file(self, full_path, content_type):
        try:
            with open(full_path, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
            self.end_headers()
            self.wfile.write(content)
        except Exception as e:
            self.send_error(500, f"Error leyendo archivo: {e}")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        try:
            body = json.loads(raw_body)
        except:
            body = {}

        # 1. API: CREAR CLIENTE
        if path == "/api/clientes/crear":
            nombre = body.get("nombre", "").strip().upper()
            if not nombre:
                self.send_json({"ok": False, "error": "Nombre requerido"}, status=400)
                return
            slug = re.sub(r'[^a-zA-Z0-9_\-]', '', nombre.replace(' ', '-').lower())
            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                # Verificar si ya existe
                existente = next((c for c in clientes if c["nombre"] == nombre), None)
                if existente:
                    self.send_json(existente)
                    return
                nuevo_cli = {
                    "id": slug + f"-{len(clientes)+1}",
                    "nombre": nombre,
                    "saldo_actual": 0,
                    "consumos_semana": [],
                    "fecha_inicio_semana": ahora_colombia().strftime("%Y-%m-%d")
                }
                clientes.append(nuevo_cli)
                guardar_json(RUTA_CLIENTES, clientes)
            self.send_json(nuevo_cli)
            return

        # 1.1 API: ELIMINAR CLIENTE ESPECÍFICO
        elif path == "/api/clientes/eliminar":
            cliente_id = body.get("cliente_id")
            if not cliente_id:
                self.send_json({"ok": False, "error": "ID de cliente requerido"}, status=400)
                return
            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                clientes = [c for c in clientes if c["id"] != cliente_id]
                guardar_json(RUTA_CLIENTES, clientes)
            self.send_json({"ok": True, "clientes": clientes})
            return

        # 1.2 API: REINICIAR CUENTA DE CLIENTE A $0
        elif path == "/api/clientes/reiniciar-cuenta":
            cliente_id = body.get("cliente_id")
            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                cli = next((c for c in clientes if c["id"] == cliente_id), None)
                if cli:
                    cli["saldo_actual"] = 0
                    cli["consumos_semana"] = []
                    guardar_json(RUTA_CLIENTES, clientes)
            self.send_json({"ok": True, "clientes": clientes})
            return

        # 1.3 API: BORRAR TODOS LOS CLIENTES (LIMPIEZA TOTAL)
        elif path == "/api/clientes/borrar-todos":
            with data_lock:
                guardar_json(RUTA_CLIENTES, [])
            self.send_json({"ok": True, "clientes": []})
            return

        # 1.4 API: ELIMINAR O RESTAR CONSUMO DE CUENTA (DEVUELVE STOCK AL INVENTARIO)
        elif path == "/api/clientes/eliminar-consumo":
            cliente_id = body.get("cliente_id")
            item_index = body.get("item_index")
            cant_quitar = body.get("cantidad")

            if not cliente_id or item_index is None:
                self.send_json({"ok": False, "error": "Faltan datos requeridos"}, status=400)
                return

            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                inventario = leer_json(RUTA_INVENTARIO, [])

                cliente = next((c for c in clientes if c["id"] == cliente_id), None)
                if not cliente:
                    self.send_json({"ok": False, "error": "Cliente no encontrado"}, status=404)
                    return

                consumos = cliente.get("consumos_semana", [])
                try:
                    idx = int(item_index)
                    if idx < 0 or idx >= len(consumos):
                        self.send_json({"ok": False, "error": "Consumo no encontrado"}, status=404)
                        return
                except:
                    self.send_json({"ok": False, "error": "Índice de consumo inválido"}, status=400)
                    return

                item = consumos[idx]
                cant_total_item = item.get("cantidad", 1)
                precio_u = item.get("precio_unitario") or item.get("precio") or (item.get("subtotal", 0) // max(1, cant_total_item))

                if cant_quitar is not None and int(cant_quitar) > 0 and int(cant_quitar) < cant_total_item:
                    cant_a_devolver = int(cant_quitar)
                    item["cantidad"] -= cant_a_devolver
                    monto_a_restar = cant_a_devolver * precio_u
                    item["subtotal"] = max(0, item.get("subtotal", 0) - monto_a_restar)
                else:
                    cant_a_devolver = cant_total_item
                    monto_a_restar = item.get("subtotal", precio_u * cant_total_item)
                    consumos.pop(idx)

                # Restar valor de la deuda actual del cliente
                cliente["saldo_actual"] = max(0, cliente.get("saldo_actual", 0) - monto_a_restar)

                # DEVOLVER STOCK A LA BODEGA / INVENTARIO
                prod_id = item.get("producto_id") or item.get("id")
                prod = next((p for p in inventario if prod_id and p["id"] == prod_id), None)
                if not prod:
                    nom_item = item.get("nombre", "").strip().upper()
                    prod = next((p for p in inventario if p["nombre"].strip().upper() == nom_item), None)
                    if not prod:
                        prod = next((p for p in inventario if nom_item in p["nombre"].strip().upper() or p["nombre"].strip().upper() in nom_item), None)

                if prod:
                    id_base = prod.get("descuenta_de_id") or prod["id"]
                    prod_base = next((p for p in inventario if p["id"] == id_base), prod)
                    if "stock" in prod_base and prod_base.get("stock") is not None:
                        prod_base["stock"] += cant_a_devolver

                guardar_json(RUTA_INVENTARIO, inventario)
                guardar_json(RUTA_CLIENTES, clientes)

            self.send_json({
                "ok": True,
                "cliente": cliente,
                "clientes": clientes,
                "inventario": inventario
            })
            return

        # 2. API: REGISTRAR CONSUMO DIARIO (DESCUENTA INVENTARIO Y SUMA A LA SEMANA)
        elif path == "/api/clientes/consumo":
            cliente_id = body.get("cliente_id")
            items = body.get("items", []) # [{id, nombre, cantidad, precio_unitario, subtotal}]
            fecha_personalizada = body.get("fecha") # Opcional: "YYYY-MM-DD" para retroactivos

            if not cliente_id or not items:
                self.send_json({"ok": False, "error": "Faltan datos de cliente o productos"}, status=400)
                return

            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                inventario = leer_json(RUTA_INVENTARIO, [])

                cliente = next((c for c in clientes if c["id"] == cliente_id), None)
                if not cliente:
                    self.send_json({"ok": False, "error": "Cliente no encontrado"}, status=404)
                    return

                # Determinar fecha a estampar
                ahora_dt = ahora_colombia()
                if fecha_personalizada and str(fecha_personalizada).strip():
                    f_limpia = str(fecha_personalizada).strip().split(" ")[0]
                    hora_str = ahora_dt.strftime("%H:%M")
                    ahora_str = f"{f_limpia} {hora_str}"
                else:
                    ahora_str = ahora_dt.strftime("%Y-%m-%d %H:%M")

                subtotal_pedido = 0
                for item in items:
                    partes_peps = descontar_stock_peps(inventario, item)
                    for parte in partes_peps:
                        sub = parte["subtotal"]
                        subtotal_pedido += sub
                        cliente["consumos_semana"].append({
                            "fecha": ahora_str,
                            "producto_id": parte["producto_id"],
                            "nombre": parte["nombre"],
                            "cantidad": parte["cantidad"],
                            "precio_unitario": parte["precio_unitario"],
                            "precio_costo": parte["precio_costo"],
                            "subtotal": sub
                        })

                cliente["saldo_actual"] += subtotal_pedido

                # Guardar ambos
                guardar_json(RUTA_INVENTARIO, inventario)
                guardar_json(RUTA_CLIENTES, clientes)

            self.send_json({
                "ok": True,
                "cliente": cliente,
                "inventario": inventario
            })
            return

        # 2.1 API: REGISTRAR VENTA DE CONTADO (PAGO INMEDIATO)
        elif path == "/api/clientes/pago-contado":
            cliente_id = body.get("cliente_id")
            items = body.get("items", [])
            nombre_custom = body.get("nombre_cliente", "").strip().upper()
            fecha_personalizada = body.get("fecha") # Opcional: "YYYY-MM-DD" para retroactivos

            if not items:
                self.send_json({"ok": False, "error": "No hay productos en el pedido"}, status=400)
                return

            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                inventario = leer_json(RUTA_INVENTARIO, [])
                historial = leer_json(RUTA_HISTORIAL, [])

                cliente = next((c for c in clientes if c["id"] == cliente_id), None)
                nombre_cliente = cliente["nombre"] if cliente else (nombre_custom or "CLIENTE DE CONTADO")

                # 1. Descontar stock con método PEPS y calcular consumos detallados
                ahora_dt = ahora_colombia()
                if fecha_personalizada and str(fecha_personalizada).strip():
                    f_limpia = str(fecha_personalizada).strip().split(" ")[0]
                    hora_str = ahora_dt.strftime("%H:%M")
                    ahora_str = f"{f_limpia} {hora_str}"
                    partes_f = f_limpia.split("-")
                    if len(partes_f) == 3:
                        fecha_historial_str = f"{partes_f[2]}/{partes_f[1]}/{partes_f[0]} {hora_str}"
                    else:
                        fecha_historial_str = ahora_dt.strftime("%d/%m/%Y %H:%M")
                else:
                    ahora_str = ahora_dt.strftime("%Y-%m-%d %H:%M")
                    fecha_historial_str = ahora_dt.strftime("%d/%m/%Y %H:%M")

                subtotal_pedido = 0
                consumos_detallados = []
                for item in items:
                    partes_peps = descontar_stock_peps(inventario, item)
                    for parte in partes_peps:
                        sub = parte["subtotal"]
                        subtotal_pedido += sub
                        consumos_detallados.append({
                            "fecha": ahora_str,
                            "producto_id": parte["producto_id"],
                            "nombre": parte["nombre"],
                            "cantidad": parte["cantidad"],
                            "precio_unitario": parte["precio_unitario"],
                            "precio_costo": parte["precio_costo"],
                            "subtotal": sub
                        })

                # 3. Armar texto del concepto agrupado por categoría (ej: 10 CERVEZAS)
                partes_concepto = agrupar_consumos_por_categoria(consumos_detallados)
                concepto_texto = " · ".join(partes_concepto)

                # 4. Generar el ticket oficial remodelado
                try:
                    ruta_img, filename, comprobante = generar_ticket_cobro(
                        cliente=nombre_cliente,
                        concepto=partes_concepto,
                        monto_val=subtotal_pedido
                    )
                except Exception as err:
                    print(f"[!] Error generando ticket contado: {err}")
                    self.send_json({"ok": False, "error": f"Error generando ticket: {err}"}, status=500)
                    return

                # 5. Registrar en historial de cobros (PAGADO - no suma deuda)
                registro_historial = {
                    "fecha": fecha_historial_str,
                    "cliente": nombre_cliente,
                    "total": subtotal_pedido,
                    "comprobante": comprobante,
                    "concepto": concepto_texto,
                    "consumos": consumos_detallados,
                    "ticket_url": f"/tickets/{filename}",
                    "metodo": "CONTADO"
                }
                historial.append(registro_historial)

                # 6. Si se proporcionó cliente_id, eliminar la tarjeta del cliente porque pagó de contado de una vez
                if cliente_id:
                    clientes = [c for c in clientes if c["id"] != cliente_id]
                    guardar_json(RUTA_CLIENTES, clientes)

                guardar_json(RUTA_INVENTARIO, inventario)
                guardar_json(RUTA_HISTORIAL, historial)

            self.send_json({
                "ok": True,
                "ticket_url": f"/tickets/{filename}",
                "cliente_nombre": nombre_cliente,
                "total": subtotal_pedido,
                "comprobante": comprobante,
                "concepto": concepto_texto,
                "clientes": clientes,
                "inventario": inventario,
                "historial": historial
            })
            return

        # 3. API: CERRAR SEMANA Y GENERAR TICKET OFICIAL PANCHO
        elif path == "/api/clientes/cerrar-semana":
            cliente_id = body.get("cliente_id")
            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                cliente = next((c for c in clientes if c["id"] == cliente_id), None)
                if not cliente:
                    self.send_json({"ok": False, "error": "Cliente no encontrado"}, status=404)
                    return

                total_saldo = cliente["saldo_actual"]
                if total_saldo <= 0:
                    self.send_json({"ok": False, "error": "El cliente no tiene saldo pendiente"}, status=400)
                    return

                # Agrupar productos consumidos por categoría para un concepto limpio (ej: 10 CERVEZAS)
                partes_concepto = agrupar_consumos_por_categoria(cliente.get("consumos_semana", []))
                concepto_texto = " · ".join(partes_concepto)

                try:
                    # Generar el ticket usando Pillow oficial remodelado
                    abonos_activos = obtener_abonos_activos(cliente)
                    ruta_img, filename, comprobante = generar_ticket_cobro(
                        cliente=cliente["nombre"],
                        concepto=partes_concepto,
                        monto_val=total_saldo,
                        abonos=abonos_activos
                    )
                except Exception as err:
                    print(f"[!] Error generando ticket: {err}")
                    self.send_json({"ok": False, "error": f"Error generando imagen de ticket: {err}"}, status=500)
                    return

                # Guardar referencia del ticket sin borrar la deuda ni los consumos (No suma a caja hasta que abone)
                cliente["ultimo_ticket"] = {
                    "fecha": ahora_colombia().strftime("%d/%m/%Y %H:%M"),
                    "comprobante": comprobante,
                    "ticket_url": f"/tickets/{filename}"
                }
                guardar_json(RUTA_CLIENTES, clientes)

            self.send_json({
                "ok": True,
                "ticket_url": f"/tickets/{filename}",
                "cliente_nombre": cliente["nombre"],
                "total": total_saldo,
                "comprobante": comprobante,
                "concepto": concepto_texto
            })
        # 3.1 API: REGISTRAR ABONO O PAGO A CUENTA DE CLIENTE
        elif path == "/api/clientes/abonar":
            cliente_id = body.get("cliente_id")
            monto_abono = int(body.get("monto", 0))
            metodo = body.get("metodo", "NEQUI").strip().upper()
            nota = body.get("nota", "").strip()

            if not cliente_id or monto_abono <= 0:
                self.send_json({"ok": False, "error": "Datos de abono inválidos"}, status=400)
                return

            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                historial = leer_json(RUTA_HISTORIAL, [])
                cliente = next((c for c in clientes if c["id"] == cliente_id), None)
                if not cliente:
                    self.send_json({"ok": False, "error": "Cliente no encontrado"}, status=404)
                    return

                saldo_anterior = cliente.get("saldo_actual", 0)
                if saldo_anterior <= 0:
                    self.send_json({"ok": False, "error": "El cliente no tiene saldo pendiente"}, status=400)
                    return

                monto_real = min(monto_abono, saldo_anterior)
                nuevo_saldo = saldo_anterior - monto_real
                cliente["saldo_actual"] = nuevo_saldo

                ahora_dt = ahora_colombia()
                fecha_str = ahora_dt.strftime("%d/%m/%Y %H:%M")
                detalle_abono = {
                    "fecha": fecha_str,
                    "monto": monto_real,
                    "metodo": metodo,
                    "saldo_restante": nuevo_saldo,
                    "nota": nota
                }
                if "abonos" not in cliente:
                    cliente["abonos"] = []
                cliente["abonos"].append(detalle_abono)
                cliente["ultimo_abono"] = detalle_abono

                consumos_saldados = []
                if nuevo_saldo == 0:
                    consumos_saldados = list(cliente.get("consumos_semana", []))
                    cliente["consumos_semana"] = []
                    cliente["fecha_inicio_semana"] = ahora_dt.strftime("%Y-%m-%d")
                else:
                    consumos_saldados, consumos_restantes = descontar_consumos_por_abono(
                        cliente.get("consumos_semana", []), monto_real
                    )
                    cliente["consumos_semana"] = consumos_restantes

                comp_abono = f"ABONO-{ahora_dt.strftime('%Y%m%d%H%M%S')}"
                concepto_abono = f"ABONO · {metodo} (DEUDA: ${saldo_anterior:,} · RESTA: ${nuevo_saldo:,})".replace(",", ".")
                registro_h = {
                    "fecha": fecha_str,
                    "cliente": cliente["nombre"],
                    "total": monto_real,
                    "comprobante": comp_abono,
                    "concepto": concepto_abono,
                    "consumos": consumos_saldados,
                    "metodo": metodo,
                    "tipo": "ABONO"
                }
                historial.append(registro_h)

                guardar_json(RUTA_CLIENTES, clientes)
                guardar_json(RUTA_HISTORIAL, historial)

            self.send_json({
                "ok": True,
                "cliente": cliente,
                "saldo_anterior": saldo_anterior,
                "nuevo_saldo": nuevo_saldo,
                "monto_abonado": monto_real,
                "historial": historial
            })
            return

        # 3.15 API: REGISTRAR PAGO TOTAL Y ELIMINAR CLIENTE DEFINITIVAMENTE DEL SISTEMA
        elif path == "/api/clientes/pago-total":
            cliente_id = body.get("cliente_id")
            metodo = body.get("metodo", "EFECTIVO").strip().upper()
            if metodo not in ["EFECTIVO", "NEQUI"]:
                metodo = "EFECTIVO"
            nota = body.get("nota", "").strip()

            if not cliente_id:
                self.send_json({"ok": False, "error": "ID de cliente requerido"}, status=400)
                return

            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                historial = leer_json(RUTA_HISTORIAL, [])

                cliente = next((c for c in clientes if c["id"] == cliente_id), None)
                if not cliente:
                    self.send_json({"ok": False, "error": "Cliente no encontrado"}, status=404)
                    return

                total_pagado = cliente.get("saldo_actual", 0)
                nombre_cliente = cliente.get("nombre", "")
                consumos_cliente = cliente.get("consumos_semana", [])
                ahora_dt = ahora_colombia()
                fecha_str = ahora_dt.strftime("%d/%m/%Y %H:%M")

                if total_pagado > 0 or consumos_cliente:
                    comp_pago = f"TOTAL-{ahora_dt.strftime('%Y%m%d%H%M%S')}"
                    partes_c = agrupar_consumos_por_categoria(consumos_cliente) if consumos_cliente else []
                    desc_consumos = " · ".join(partes_c) if partes_c else "CUENTA SALDADA"
                    concepto_pago = f"PAGO TOTAL · {metodo} · {desc_consumos}"
                    if nota:
                        concepto_pago += f" ({nota})"

                    registro_h = {
                        "fecha": fecha_str,
                        "cliente": nombre_cliente,
                        "total": total_pagado,
                        "comprobante": comp_pago,
                        "concepto": concepto_pago,
                        "consumos": consumos_cliente,
                        "metodo": metodo,
                        "tipo": "PAGO_TOTAL"
                    }
                    historial.append(registro_h)
                    guardar_json(RUTA_HISTORIAL, historial)

                # Eliminar definitivamente al cliente del sistema
                clientes = [c for c in clientes if c["id"] != cliente_id]
                guardar_json(RUTA_CLIENTES, clientes)

            self.send_json({
                "ok": True,
                "cliente_nombre": nombre_cliente,
                "total_pagado": total_pagado,
                "metodo": metodo,
                "clientes": clientes,
                "historial": historial
            })
            return

        # 3.2 API: BORRAR TODO EL HISTORIAL DE COBROS
        elif path == "/api/historial/borrar-todos":
            with data_lock:
                guardar_json(RUTA_HISTORIAL, [])
                try:
                    with open(os.path.join(BASE_DIR, "contador.txt"), "w", encoding="utf-8") as f:
                        f.write("1")
                except Exception:
                    pass
            self.send_json({"ok": True, "historial": []})
            return

        # 3.25 API: ELIMINAR UN REGISTRO ESPECÍFICO DEL HISTORIAL Y RESTAURAR STOCK
        elif path == "/api/historial/eliminar":
            comprobante = body.get("comprobante", "").strip()
            restaurar_stock = body.get("restaurar_stock", True)
            if not comprobante:
                self.send_json({"ok": False, "error": "Comprobante requerido"}, status=400)
                return

            with data_lock:
                historial = leer_json(RUTA_HISTORIAL, [])
                inventario = leer_json(RUTA_INVENTARIO, [])

                registro = next((h for h in historial if str(h.get("comprobante", "")).strip() == comprobante), None)
                if not registro:
                    self.send_json({"ok": False, "error": "Registro no encontrado en historial"}, status=404)
                    return

                # Restaurar stock de los productos consumidos en este comprobante
                if restaurar_stock and "consumos" in registro and isinstance(registro["consumos"], list):
                    for item in registro["consumos"]:
                        pid = item.get("producto_id")
                        cant = int(item.get("cantidad", 0))
                        costo = int(item.get("precio_costo", 0))
                        if pid and cant > 0:
                            prod = next((p for p in inventario if p.get("id") == pid), None)
                            if prod:
                                prod["stock"] = prod.get("stock", 0) + cant
                                if "lotes" in prod and isinstance(prod["lotes"], list) and len(prod["lotes"]) > 0:
                                    prod["lotes"][0]["cantidad"] = prod["lotes"][0].get("cantidad", 0) + cant
                                else:
                                    prod["lotes"] = [{"cantidad": cant, "costo": costo or prod.get("precio_costo", 0), "fecha": "Devolución"}]

                # Eliminar del historial
                historial = [h for h in historial if str(h.get("comprobante", "")).strip() != comprobante]

                guardar_json(RUTA_HISTORIAL, historial)
                if restaurar_stock:
                    guardar_json(RUTA_INVENTARIO, inventario)

            self.send_json({
                "ok": True,
                "mensaje": f"Pago {comprobante} eliminado y stock restaurado",
                "historial": historial,
                "inventario": inventario
            })
            return

        # 4. API: REPONER STOCK EN INVENTARIO (CON REGISTRO DE SOPORTE Y LOTES PEPS)
        elif path == "/api/inventario/reponer":
            producto_id = body.get("producto_id")
            cantidad = int(body.get("cantidad", 0))
            costo_compra = body.get("costo") # Opcional: costo unitario de esta compra
            nota = body.get("nota", "").strip()
            if not producto_id or cantidad <= 0:
                self.send_json({"ok": False, "error": "Datos inválidos"}, status=400)
                return

            with data_lock:
                inventario = leer_json(RUTA_INVENTARIO, [])
                prod = next((p for p in inventario if p["id"] == producto_id), None)
                if not prod:
                    self.send_json({"ok": False, "error": "Producto no encontrado"}, status=404)
                    return
                stock_anterior = prod.get("stock", 0)
                prod["stock"] = stock_anterior + cantidad

                ahora_dt = ahora_colombia()
                costo_u = int(costo_compra) if costo_compra is not None and int(costo_compra) > 0 else prod.get("precio_costo", 0)

                # Registrar nuevo lote al final de la cola (PEPS)
                if "lotes" not in prod:
                    prod["lotes"] = []
                    if stock_anterior > 0:
                        prod["lotes"].append({
                            "cantidad": stock_anterior,
                            "costo": prod.get("precio_costo", 0),
                            "fecha": "Anterior"
                        })

                prod["lotes"].append({
                    "cantidad": cantidad,
                    "costo": costo_u,
                    "fecha": ahora_dt.strftime("%d/%m/%Y %H:%M")
                })

                # Si el stock viejo estaba en 0, el precio_costo actual asume el nuevo costo
                if stock_anterior == 0 or not prod.get("precio_costo"):
                    prod["precio_costo"] = costo_u

                guardar_json(RUTA_INVENTARIO, inventario)

                # Registrar soporte de entrada con fecha oficial Colombia (UTC-5)
                total_inversion = costo_u * cantidad
                registro_entrada = {
                    "id": f"ENT-{ahora_dt.strftime('%Y%m%d%H%M%S')}",
                    "fecha": ahora_dt.strftime("%d/%m/%Y %H:%M"),
                    "producto_id": prod["id"],
                    "producto_nombre": prod["nombre"],
                    "categoria": prod.get("categoria", ""),
                    "cantidad": cantidad,
                    "stock_anterior": stock_anterior,
                    "stock_nuevo": prod["stock"],
                    "costo_unitario": costo_u,
                    "total_costo": total_inversion,
                    "nota": nota
                }
                entradas = leer_json(RUTA_ENTRADAS, [])
                entradas.append(registro_entrada)
                guardar_json(RUTA_ENTRADAS, entradas)

            self.send_json({
                "ok": True,
                "inventario": inventario,
                "entrada": registro_entrada,
                "entradas": entradas
            })
            return

        # 4.01 API: ELIMINAR / ANULAR ENTRADA DE INVENTARIO (DEVUELVE EL STOCK)
        elif path == "/api/inventario/eliminar-entrada":
            entrada_id = body.get("entrada_id")
            if not entrada_id:
                self.send_json({"ok": False, "error": "ID de entrada requerido"}, status=400)
                return

            with data_lock:
                entradas = leer_json(RUTA_ENTRADAS, [])
                entrada = next((e for e in entradas if e["id"] == entrada_id), None)
                if not entrada:
                    self.send_json({"ok": False, "error": "Entrada no encontrada"}, status=404)
                    return

                # Revertir stock en inventario
                inventario = leer_json(RUTA_INVENTARIO, [])
                prod = next((p for p in inventario if p["id"] == entrada.get("producto_id")), None)
                if prod:
                    prod["stock"] = max(0, prod.get("stock", 0) - entrada.get("cantidad", 0))
                    guardar_json(RUTA_INVENTARIO, inventario)

                entradas = [e for e in entradas if e["id"] != entrada_id]
                guardar_json(RUTA_ENTRADAS, entradas)

            self.send_json({"ok": True, "entradas": entradas, "inventario": inventario})
            return

        # 4.02 API: VACIAR HISTORIAL DE ENTRADAS
        elif path == "/api/inventario/borrar-entradas":
            with data_lock:
                guardar_json(RUTA_ENTRADAS, [])
            self.send_json({"ok": True, "entradas": []})
            return

        # 4.1 API: AJUSTAR STOCK EXACTO DIRECTO
        elif path == "/api/inventario/ajustar-stock":
            producto_id = body.get("producto_id")
            stock_nuevo = int(body.get("stock", 0))
            if not producto_id or stock_nuevo < 0:
                self.send_json({"ok": False, "error": "Datos inválidos"}, status=400)
                return

            with data_lock:
                inventario = leer_json(RUTA_INVENTARIO, [])
                prod = next((p for p in inventario if p["id"] == producto_id), None)
                if not prod:
                    self.send_json({"ok": False, "error": "Producto no encontrado"}, status=404)
                    return
                prod["stock"] = stock_nuevo
                guardar_json(RUTA_INVENTARIO, inventario)

            self.send_json({"ok": True, "inventario": inventario})
            return

        # 5. API: AGREGAR NUEVA BEBIDA AL INVENTARIO
        elif path == "/api/inventario/agregar":
            nombre = body.get("nombre", "").strip()
            categoria = body.get("categoria", "Cervezas").strip()
            precio = int(body.get("precio", 0))
            stock = int(body.get("stock", 0))
            min_stock = int(body.get("min_stock", 6))

            if not nombre or precio <= 0:
                self.send_json({"ok": False, "error": "Nombre y precio válidos requeridos"}, status=400)
                return

            slug = re.sub(r'[^a-zA-Z0-9_\-]', '', nombre.replace(' ', '-').lower())
            with data_lock:
                inventario = leer_json(RUTA_INVENTARIO, [])
                nuevo_prod = {
                    "id": slug + f"-{len(inventario)+1}",
                    "nombre": nombre,
                    "categoria": categoria,
                    "precio": precio,
                    "stock": stock,
                    "min_stock": min_stock
                }
                inventario.append(nuevo_prod)
                guardar_json(RUTA_INVENTARIO, inventario)

            self.send_json({"ok": True, "inventario": inventario})
            return

        # 6. API: EDITAR PRECIO DE VENTA
        elif path == "/api/inventario/editar-precio":
            producto_id = body.get("producto_id")
            nuevo_precio = int(body.get("precio", 0))
            if not producto_id or nuevo_precio <= 0:
                self.send_json({"ok": False, "error": "Datos inválidos"}, status=400)
                return
            with data_lock:
                inventario = leer_json(RUTA_INVENTARIO, [])
                prod = next((p for p in inventario if p["id"] == producto_id), None)
                if not prod:
                    self.send_json({"ok": False, "error": "Producto no encontrado"}, status=404)
                    return
                prod["precio"] = nuevo_precio
                guardar_json(RUTA_INVENTARIO, inventario)
            self.send_json({"ok": True, "inventario": inventario})
            return

        # 7. API: EDITAR PRECIO DE COSTO (VALOR POR UNIDAD DE COMPRA)
        elif path == "/api/inventario/editar-costo":
            producto_id = body.get("producto_id")
            nuevo_costo = int(body.get("costo", 0))
            if not producto_id or nuevo_costo < 0:
                self.send_json({"ok": False, "error": "Datos inválidos"}, status=400)
                return
            with data_lock:
                inventario = leer_json(RUTA_INVENTARIO, [])
                prod = next((p for p in inventario if p["id"] == producto_id), None)
                if not prod:
                    self.send_json({"ok": False, "error": "Producto no encontrado"}, status=404)
                    return
                diferencia = nuevo_costo - prod.get("precio_costo", 0)
                prod["precio_costo"] = nuevo_costo
                # Si es cerveza base, actualizar automáticamente sus micheladas derivadas
                for derivado in inventario:
                    if derivado.get("descuenta_de_id") == producto_id:
                        derivado["precio_costo"] = max(0, derivado.get("precio_costo", nuevo_costo) + diferencia)
                guardar_json(RUTA_INVENTARIO, inventario)
            self.send_json({"ok": True, "inventario": inventario})
            return

        # 8. API: ELIMINAR PRODUCTO DE INVENTARIO
        elif path == "/api/inventario/eliminar":
            producto_id = body.get("producto_id")
            if not producto_id:
                self.send_json({"ok": False, "error": "ID de producto requerido"}, status=400)
                return
            with data_lock:
                inventario = leer_json(RUTA_INVENTARIO, [])
                inventario = [p for p in inventario if p["id"] != producto_id]
                guardar_json(RUTA_INVENTARIO, inventario)
            self.send_json({"ok": True, "inventario": inventario})
            return

        self.send_error(404, "Endpoint no encontrado")

import sys
try:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

def iniciar_servidor(puerto=5000):
    ip_local = get_local_ip()
    try:
        servidor = ThreadingHTTPServer(("0.0.0.0", puerto), PanchoHandler)
    except OSError as e:
        if getattr(e, 'winerror', None) == 10048 or "10048" in str(e):
            print("\n" + "=" * 62)
            print("  === PANCHO - SISTEMA DE BEBIDAS, CUENTAS Y TICKETS ===")
            print("=" * 62)
            print("  [OK] El servidor ya se encuentra encendido y activo!\n")
            print(f"  -> En este PC abre:")
            print(f"     http://localhost:{puerto}")
            print(f"\n  -> En tu Tablet o Celular abre:")
            print(f"     http://{ip_local}:{puerto}")
            print("=" * 62)
            return
        raise e

    print("\n" + "=" * 62)
    print("  === PANCHO - SISTEMA DE BEBIDAS, CUENTAS Y TICKETS ===")
    print("=" * 62)
    print("  [OK] Servidor web iniciado con exito!\n")
    print(f"  -> En tu PC abre en el navegador:")
    print(f"     http://localhost:{puerto}")
    print(f"\n  -> En tu Celular (conectado al mismo Wi-Fi) abre:")
    print(f"     http://{ip_local}:{puerto}")
    print("=" * 62)
    print("  Presiona Ctrl + C en esta ventana para detener el servidor.\n")

    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\n[!] Servidor detenido por el usuario.")
        servidor.server_close()

if __name__ == "__main__":
    puerto = int(os.environ.get("PORT", 5000))
    iniciar_servidor(puerto)

