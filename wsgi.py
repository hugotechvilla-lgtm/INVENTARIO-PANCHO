import sys
import os
import json
import mimetypes
import urllib.parse
from datetime import datetime
import re

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from app import (
    RUTA_INVENTARIO, RUTA_CLIENTES, RUTA_HISTORIAL, RUTA_ENTRADAS,
    TICKETS_DIR, STATIC_DIR, BASE_DIR,
    leer_json, guardar_json, data_lock, get_local_ip,
    generar_ticket_cobro, agrupar_consumos_por_categoria, obtener_abonos_activos,
    ahora_colombia, corregir_fechas_utc_oct18, descontar_stock_peps,
    descontar_consumos_por_abono
)

def application(environ, start_response):
    path = environ.get('PATH_INFO', '/')
    method = environ.get('REQUEST_METHOD', 'GET').upper()

    # CORS OPTIONS
    if method == 'OPTIONS':
        start_response('200 OK', [
            ('Content-Type', 'text/plain'),
            ('Access-Control-Allow-Origin', '*'),
            ('Access-Control-Allow-Methods', 'GET, POST, OPTIONS'),
            ('Access-Control-Allow-Headers', 'Content-Type')
        ])
        return [b'']

    def respond_json(data, status='200 OK'):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        start_response(status, [
            ('Content-Type', 'application/json; charset=utf-8'),
            ('Content-Length', str(len(body))),
            ('Access-Control-Allow-Origin', '*')
        ])
        return [body]

    def respond_file(filepath, content_type):
        if not os.path.exists(filepath):
            start_response('404 Not Found', [('Content-Type', 'text/plain')])
            return [b'File not found']
        with open(filepath, 'rb') as f:
            content = f.read()
        start_response('200 OK', [
            ('Content-Type', content_type),
            ('Content-Length', str(len(content))),
            ('Access-Control-Allow-Origin', '*'),
            ('Cache-Control', 'no-cache, no-store, must-revalidate'),
            ('Pragma', 'no-cache'),
            ('Expires', '0')
        ])
        return [content]

    if method == 'GET':
        if path == '/api/estado':
            return respond_json({
                "ok": True,
                "ip_local": get_local_ip(),
                "port": 5000,
                "hora": ahora_colombia().strftime("%Y-%m-%d %H:%M:%S")
            })
        elif path == '/api/inventario':
            with data_lock:
                inv = leer_json(RUTA_INVENTARIO, [])
            return respond_json(inv)
        elif path == '/api/clientes':
            with data_lock:
                corregir_fechas_utc_oct18()
                cli = leer_json(RUTA_CLIENTES, [])
            return respond_json(cli)
        elif path == '/api/historial':
            with data_lock:
                corregir_fechas_utc_oct18()
                hist = leer_json(RUTA_HISTORIAL, [])
            return respond_json(hist)
        elif path == '/api/inventario/entradas':
            with data_lock:
                entradas = leer_json(RUTA_ENTRADAS, [])
            return respond_json(entradas)
        elif path.startswith('/tickets/'):
            filename = os.path.basename(path)
            ticket_path = os.path.join(TICKETS_DIR, filename)
            return respond_file(ticket_path, 'image/png')
        elif path == '/logo.png':
            return respond_file(os.path.join(BASE_DIR, 'logo.png'), 'image/png')
        elif path == '/manifest.json':
            return respond_json({
                "name": "PANCHO Bebidas",
                "short_name": "PANCHO",
                "start_url": "/",
                "display": "standalone",
                "background_color": "#121214",
                "theme_color": "#FFAA00",
                "icons": [{"src": "/logo.png", "sizes": "192x192 512x512", "type": "image/png"}]
            })
        elif path in ['/', '/index.html']:
            return respond_file(os.path.join(STATIC_DIR, 'index.html'), 'text/html; charset=utf-8')
        else:
            static_file = os.path.join(STATIC_DIR, path.lstrip('/'))
            if os.path.exists(static_file) and os.path.isfile(static_file):
                mime_type, _ = mimetypes.guess_type(static_file)
                return respond_file(static_file, mime_type or 'application/octet-stream')
            start_response('404 Not Found', [('Content-Type', 'text/plain')])
            return [b'Not found']

    elif method == 'POST':
        try:
            content_length = int(environ.get('CONTENT_LENGTH', 0))
        except (ValueError, TypeError):
            content_length = 0
        body_data = environ['wsgi.input'].read(content_length) if content_length > 0 else b'{}'
        try:
            body = json.loads(body_data.decode('utf-8'))
        except Exception:
            body = {}

        if path == "/api/clientes/crear":
            nombre = body.get("nombre", "").strip().upper()
            if not nombre:
                return respond_json({"ok": False, "error": "Nombre requerido"}, '400 Bad Request')
            slug = re.sub(r'[^a-zA-Z0-9_\-]', '', nombre.replace(' ', '-').lower())
            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                existente = next((c for c in clientes if c["nombre"] == nombre), None)
                if existente:
                    return respond_json(existente)
                nuevo_cli = {
                    "id": slug + f"-{len(clientes)+1}",
                    "nombre": nombre,
                    "saldo_actual": 0,
                    "consumos_semana": [],
                    "fecha_inicio_semana": ahora_colombia().strftime("%Y-%m-%d")
                }
                clientes.append(nuevo_cli)
                guardar_json(RUTA_CLIENTES, clientes)
            return respond_json(nuevo_cli)

        elif path == "/api/clientes/eliminar":
            cliente_id = body.get("cliente_id")
            if not cliente_id:
                return respond_json({"ok": False, "error": "ID de cliente requerido"}, '400 Bad Request')
            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                clientes = [c for c in clientes if c["id"] != cliente_id]
                guardar_json(RUTA_CLIENTES, clientes)
            return respond_json({"ok": True, "clientes": clientes})

        elif path == "/api/clientes/reiniciar-cuenta":
            cliente_id = body.get("cliente_id")
            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                cli = next((c for c in clientes if c["id"] == cliente_id), None)
                if cli:
                    cli["saldo_actual"] = 0
                    cli["consumos_semana"] = []
                    guardar_json(RUTA_CLIENTES, clientes)
            return respond_json({"ok": True, "clientes": clientes})

        elif path == "/api/clientes/borrar-todos":
            with data_lock:
                guardar_json(RUTA_CLIENTES, [])
            return respond_json({"ok": True, "clientes": []})

        elif path == "/api/clientes/eliminar-consumo":
            cliente_id = body.get("cliente_id")
            item_index = body.get("item_index")
            cant_quitar = body.get("cantidad")

            if not cliente_id or item_index is None:
                return respond_json({"ok": False, "error": "Faltan datos requeridos"}, '400 Bad Request')

            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                inventario = leer_json(RUTA_INVENTARIO, [])

                cliente = next((c for c in clientes if c["id"] == cliente_id), None)
                if not cliente:
                    return respond_json({"ok": False, "error": "Cliente no encontrado"}, '404 Not Found')

                consumos = cliente.get("consumos_semana", [])
                try:
                    idx = int(item_index)
                    if idx < 0 or idx >= len(consumos):
                        return respond_json({"ok": False, "error": "Consumo no encontrado"}, '404 Not Found')
                except:
                    return respond_json({"ok": False, "error": "Índice de consumo inválido"}, '400 Bad Request')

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

                cliente["saldo_actual"] = max(0, cliente.get("saldo_actual", 0) - monto_a_restar)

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

            return respond_json({
                "ok": True,
                "cliente": cliente,
                "clientes": clientes,
                "inventario": inventario
            })

        elif path == "/api/clientes/consumo":
            cliente_id = body.get("cliente_id")
            items = body.get("items", [])
            fecha_personalizada = body.get("fecha") # Opcional: "YYYY-MM-DD" para retroactivos
            if not cliente_id or not items:
                return respond_json({"ok": False, "error": "Faltan datos"}, '400 Bad Request')
            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                inventario = leer_json(RUTA_INVENTARIO, [])
                cliente = next((c for c in clientes if c["id"] == cliente_id), None)
                if not cliente:
                    return respond_json({"ok": False, "error": "Cliente no encontrado"}, '404 Not Found')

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
                guardar_json(RUTA_INVENTARIO, inventario)
                guardar_json(RUTA_CLIENTES, clientes)
            return respond_json({"ok": True, "cliente": cliente, "inventario": inventario})

        elif path == "/api/clientes/pago-contado":
            cliente_id = body.get("cliente_id")
            items = body.get("items", [])
            nombre_custom = body.get("nombre_cliente", "").strip().upper()
            fecha_personalizada = body.get("fecha") # Opcional: "YYYY-MM-DD" para retroactivos

            if not items:
                return respond_json({"ok": False, "error": "No hay productos en el pedido"}, '400 Bad Request')

            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                inventario = leer_json(RUTA_INVENTARIO, [])
                historial = leer_json(RUTA_HISTORIAL, [])

                cliente = next((c for c in clientes if c["id"] == cliente_id), None)
                nombre_cliente = cliente["nombre"] if cliente else (nombre_custom or "CLIENTE DE CONTADO")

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

                partes_concepto = agrupar_consumos_por_categoria(consumos_detallados)
                concepto_texto = " · ".join(partes_concepto)

                try:
                    ruta_img, filename, comprobante = generar_ticket_cobro(
                        cliente=nombre_cliente,
                        concepto=partes_concepto,
                        monto_val=subtotal_pedido,
                        titular_nequi="HUGO BRION"
                    )
                except Exception as err:
                    print(f"[!] Error generando ticket contado en WSGI: {err}")
                    return respond_json({"ok": False, "error": f"Error generando ticket: {err}"}, '500 Internal Server Error')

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

                # Si se proporcionó cliente_id, eliminar la tarjeta del cliente porque pagó de contado de una vez
                if cliente_id:
                    clientes = [c for c in clientes if c["id"] != cliente_id]
                    guardar_json(RUTA_CLIENTES, clientes)

                guardar_json(RUTA_INVENTARIO, inventario)
                guardar_json(RUTA_HISTORIAL, historial)

            return respond_json({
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

        elif path == "/api/clientes/cerrar-semana":
            cliente_id = body.get("cliente_id")
            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                historial = leer_json(RUTA_HISTORIAL, [])
                cliente = next((c for c in clientes if c["id"] == cliente_id), None)
                if not cliente or cliente["saldo_actual"] <= 0:
                    return respond_json({"ok": False, "error": "No hay saldo"}, '400 Bad Request')
                partes_concepto = agrupar_consumos_por_categoria(cliente.get("consumos_semana", []))
                concepto_texto = " · ".join(partes_concepto)
                total_saldo = cliente["saldo_actual"]
                try:
                    abonos_activos = obtener_abonos_activos(cliente)
                    ruta_img, filename, comprobante = generar_ticket_cobro(
                        cliente=cliente["nombre"],
                        concepto=partes_concepto,
                        monto_val=total_saldo,
                        titular_nequi="HUGO BRION",
                        abonos=abonos_activos
                    )
                except Exception as err:
                    print(f"[!] Error generando ticket en WSGI: {err}")
                    return respond_json({"ok": False, "error": f"Error generando imagen de ticket: {err}"}, '500 Internal Server Error')
                # Guardar referencia del ticket sin borrar la deuda ni los consumos (No suma a caja hasta que abone)
                cliente["ultimo_ticket"] = {
                    "fecha": ahora_colombia().strftime("%d/%m/%Y %H:%M"),
                    "comprobante": comprobante,
                    "ticket_url": f"/tickets/{filename}"
                }
                guardar_json(RUTA_CLIENTES, clientes)
            return respond_json({
                "ok": True,
                "ticket_url": f"/tickets/{filename}",
                "cliente_nombre": cliente["nombre"],
                "total": total_saldo,
                "comprobante": comprobante,
                "concepto": concepto_texto
            })

        elif path == "/api/clientes/abonar":
            cliente_id = body.get("cliente_id")
            monto_abono = int(body.get("monto", 0))
            metodo = body.get("metodo", "NEQUI").strip().upper()
            nota = body.get("nota", "").strip()

            if not cliente_id or monto_abono <= 0:
                return respond_json({"ok": False, "error": "Datos de abono inválidos"}, '400 Bad Request')

            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                historial = leer_json(RUTA_HISTORIAL, [])
                cliente = next((c for c in clientes if c["id"] == cliente_id), None)
                if not cliente:
                    return respond_json({"ok": False, "error": "Cliente no encontrado"}, '404 Not Found')

                saldo_anterior = cliente.get("saldo_actual", 0)
                if saldo_anterior <= 0:
                    return respond_json({"ok": False, "error": "El cliente no tiene saldo pendiente"}, '400 Bad Request')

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

            return respond_json({
                "ok": True,
                "cliente": cliente,
                "saldo_anterior": saldo_anterior,
                "nuevo_saldo": nuevo_saldo,
                "monto_abonado": monto_real,
                "historial": historial
            })

        elif path == "/api/clientes/pago-total":
            cliente_id = body.get("cliente_id")
            metodo = body.get("metodo", "EFECTIVO").strip().upper()
            if metodo not in ["EFECTIVO", "NEQUI"]:
                metodo = "EFECTIVO"
            nota = body.get("nota", "").strip()

            if not cliente_id:
                return respond_json({"ok": False, "error": "ID de cliente requerido"}, '400 Bad Request')

            with data_lock:
                clientes = leer_json(RUTA_CLIENTES, [])
                historial = leer_json(RUTA_HISTORIAL, [])

                cliente = next((c for c in clientes if c["id"] == cliente_id), None)
                if not cliente:
                    return respond_json({"ok": False, "error": "Cliente no encontrado"}, '404 Not Found')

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

            return respond_json({
                "ok": True,
                "cliente_nombre": nombre_cliente,
                "total_pagado": total_pagado,
                "metodo": metodo,
                "clientes": clientes,
                "historial": historial
            })

        elif path == "/api/historial/borrar-todos":
            with data_lock:
                guardar_json(RUTA_HISTORIAL, [])
                try:
                    with open(os.path.join(BASE_DIR, "contador.txt"), "w", encoding="utf-8") as f:
                        f.write("1")
                except Exception:
                    pass
            return respond_json({"ok": True, "historial": []})

        elif path == "/api/historial/eliminar":
            comprobante = body.get("comprobante", "").strip()
            restaurar_stock = body.get("restaurar_stock", True)
            if not comprobante:
                return respond_json({"ok": False, "error": "Comprobante requerido"}, '400 Bad Request')

            with data_lock:
                historial = leer_json(RUTA_HISTORIAL, [])
                inventario = leer_json(RUTA_INVENTARIO, [])

                registro = next((h for h in historial if str(h.get("comprobante", "")).strip() == comprobante), None)
                if not registro:
                    return respond_json({"ok": False, "error": "Registro no encontrado en historial"}, '404 Not Found')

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

            return respond_json({
                "ok": True,
                "mensaje": f"Pago {comprobante} eliminado y stock restaurado",
                "historial": historial,
                "inventario": inventario
            })

        elif path == "/api/inventario/reponer":
            producto_id = body.get("producto_id")
            cantidad = int(body.get("cantidad", 0))
            costo_compra = body.get("costo")
            nota = body.get("nota", "").strip()
            if not producto_id or cantidad <= 0:
                return respond_json({"ok": False, "error": "Datos inválidos"}, '400 Bad Request')
            with data_lock:
                inventario = leer_json(RUTA_INVENTARIO, [])
                prod = next((p for p in inventario if p["id"] == producto_id), None)
                if not prod:
                    return respond_json({"ok": False, "error": "No encontrado"}, '404 Not Found')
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

            return respond_json({
                "ok": True,
                "inventario": inventario,
                "entrada": registro_entrada,
                "entradas": entradas
            })

        elif path == "/api/inventario/eliminar-entrada":
            entrada_id = body.get("entrada_id")
            if not entrada_id:
                return respond_json({"ok": False, "error": "ID de entrada requerido"}, '400 Bad Request')

            with data_lock:
                entradas = leer_json(RUTA_ENTRADAS, [])
                entrada = next((e for e in entradas if e["id"] == entrada_id), None)
                if not entrada:
                    return respond_json({"ok": False, "error": "Entrada no encontrada"}, '404 Not Found')

                # Revertir stock en inventario
                inventario = leer_json(RUTA_INVENTARIO, [])
                prod = next((p for p in inventario if p["id"] == entrada.get("producto_id")), None)
                if prod:
                    prod["stock"] = max(0, prod.get("stock", 0) - entrada.get("cantidad", 0))
                    guardar_json(RUTA_INVENTARIO, inventario)

                entradas = [e for e in entradas if e["id"] != entrada_id]
                guardar_json(RUTA_ENTRADAS, entradas)

            return respond_json({"ok": True, "entradas": entradas, "inventario": inventario})

        elif path == "/api/inventario/borrar-entradas":
            with data_lock:
                guardar_json(RUTA_ENTRADAS, [])
            return respond_json({"ok": True, "entradas": []})

        elif path == "/api/inventario/ajustar-stock":
            producto_id = body.get("producto_id")
            stock_nuevo = int(body.get("stock", 0))
            if not producto_id or stock_nuevo < 0:
                return respond_json({"ok": False, "error": "Datos inválidos"}, '400 Bad Request')
            with data_lock:
                inventario = leer_json(RUTA_INVENTARIO, [])
                prod = next((p for p in inventario if p["id"] == producto_id), None)
                if not prod:
                    return respond_json({"ok": False, "error": "No encontrado"}, '404 Not Found')
                prod["stock"] = stock_nuevo
                guardar_json(RUTA_INVENTARIO, inventario)
            return respond_json({"ok": True, "inventario": inventario})

        elif path == "/api/inventario/agregar":
            nombre = body.get("nombre", "").strip()
            categoria = body.get("categoria", "Cervezas").strip()
            precio = int(body.get("precio", 0))
            stock = int(body.get("stock", 0))
            min_stock = int(body.get("min_stock", 6))
            if not nombre or precio <= 0:
                return respond_json({"ok": False, "error": "Datos requeridos"}, '400 Bad Request')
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
            return respond_json({"ok": True, "inventario": inventario})

        elif path == "/api/inventario/editar-precio":
            producto_id = body.get("producto_id")
            nuevo_precio = int(body.get("precio", 0))
            if not producto_id or nuevo_precio <= 0:
                return respond_json({"ok": False, "error": "Datos inválidos"}, '400 Bad Request')
            with data_lock:
                inventario = leer_json(RUTA_INVENTARIO, [])
                prod = next((p for p in inventario if p["id"] == producto_id), None)
                if not prod:
                    return respond_json({"ok": False, "error": "No encontrado"}, '404 Not Found')
                prod["precio"] = nuevo_precio
                guardar_json(RUTA_INVENTARIO, inventario)
            return respond_json({"ok": True, "inventario": inventario})

        elif path == "/api/inventario/editar-costo":
            producto_id = body.get("producto_id")
            nuevo_costo = int(body.get("costo", 0))
            if not producto_id or nuevo_costo < 0:
                return respond_json({"ok": False, "error": "Datos inválidos"}, '400 Bad Request')
            with data_lock:
                inventario = leer_json(RUTA_INVENTARIO, [])
                prod = next((p for p in inventario if p["id"] == producto_id), None)
                if not prod:
                    return respond_json({"ok": False, "error": "No encontrado"}, '404 Not Found')
                diferencia = nuevo_costo - prod.get("precio_costo", 0)
                prod["precio_costo"] = nuevo_costo
                for derivado in inventario:
                    if derivado.get("descuenta_de_id") == producto_id:
                        derivado["precio_costo"] = max(0, derivado.get("precio_costo", nuevo_costo) + diferencia)
                guardar_json(RUTA_INVENTARIO, inventario)
            return respond_json({"ok": True, "inventario": inventario})

        elif path == "/api/inventario/eliminar":
            producto_id = body.get("producto_id")
            if not producto_id:
                return respond_json({"ok": False, "error": "ID requerido"}, '400 Bad Request')
            with data_lock:
                inventario = leer_json(RUTA_INVENTARIO, [])
                inventario = [p for p in inventario if p["id"] != producto_id]
                guardar_json(RUTA_INVENTARIO, inventario)
            return respond_json({"ok": True, "inventario": inventario})

        start_response('404 Not Found', [('Content-Type', 'text/plain')])
        return [b'Endpoint no encontrado']

    start_response('405 Method Not Allowed', [('Content-Type', 'text/plain')])
    return [b'Method not allowed']

