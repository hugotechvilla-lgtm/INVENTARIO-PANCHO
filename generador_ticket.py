from PIL import Image, ImageDraw, ImageFont, ImageFilter
from datetime import datetime, timezone, timedelta
import os
import re

TZ_COLOMBIA = timezone(timedelta(hours=-5))

def ahora_colombia():
    return datetime.now(TZ_COLOMBIA)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ARCHIVO_CONTADOR = os.path.join(BASE_DIR, "contador.txt")
DIR_TICKETS = os.path.join(BASE_DIR, "tickets")
os.makedirs(DIR_TICKETS, exist_ok=True)

def obtener_siguiente_consecutivo():
    if os.path.exists(ARCHIVO_CONTADOR):
        try:
            with open(ARCHIVO_CONTADOR, "r", encoding="utf-8") as f:
                num = int(f.read().strip())
        except:
            num = 1
    else:
        num = 1
    return num

def incrementar_consecutivo(num_actual):
    try:
        with open(ARCHIVO_CONTADOR, "w", encoding="utf-8") as f:
            f.write(str(num_actual + 1))
    except Exception as e:
        print(f"[!] Error al actualizar contador: {e}")

def limpiar_nombre_archivo(texto):
    s = re.sub(r'[^a-zA-Z0-9_\- ]', '', texto).strip()
    return s.replace(' ', '_').upper()

def hex_to_rgb(hex_color):
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4))

def _formatear_fecha_corta(fecha_raw):
    """Convierte '2026-10-21 20:23' o '21/10/2026 20:23' a '21/10'."""
    if not fecha_raw:
        return ""
    s = str(fecha_raw).strip().split(" ")[0]
    if "-" in s:
        partes = s.split("-")
        if len(partes) >= 3:
            return f"{partes[2][:2]}/{partes[1][:2]}"
    elif "/" in s:
        partes = s.split("/")
        if len(partes) >= 2:
            return f"{partes[0][:2]}/{partes[1][:2]}"
    return ""


def agrupar_consumos_por_categoria(consumos):
    """
    Agrupa una lista de consumos por día (DD/MM) y nombre exacto del producto sumando cantidades:
    Ejemplo: 2 SODA (21/10) + 1 SODA (26/10) -> ["21/10 · 2 SODA", "26/10 · 1 SODA"]
    """
    if not consumos:
        return ["CONSUMO SEMANAL"]

    conteo_productos = {}
    for item in consumos:
        cant = int(item.get("cantidad", 1) or 1)
        nom = str(item.get("nombre", "")).strip().upper()
        if not nom:
            nom = "BEBIDA"
        f_corta = _formatear_fecha_corta(item.get("fecha", ""))
        clave = (f_corta, nom)
        conteo_productos[clave] = conteo_productos.get(clave, 0) + cant

    resultado = []
    for (f_corta, nom), cant in conteo_productos.items():
        if cant > 0:
            if f_corta:
                resultado.append(f"{f_corta} · {cant} {nom}")
            else:
                resultado.append(f"{cant} {nom}")

    if not resultado:
        return ["CONSUMO SEMANAL"]

    return resultado

def obtener_abonos_activos(cliente):
    """
    Retorna solo los abonos hechos a la cuenta/semana abierta actual del cliente
    (excluye abonos de semanas anteriores ya saldadas en $0).
    """
    abonos = cliente.get("abonos", []) if isinstance(cliente, dict) else []
    if not abonos:
        return []
    activos = []
    for ab in reversed(abonos):
        if int(ab.get("saldo_restante", -1)) == 0:
            break
        activos.append(ab)
    activos.reverse()
    return activos


def generar_ticket_cobro(cliente, concepto, monto_val, titular_nequi="HUGO BRION", guardar_en_tickets=True, abonos=None):
    """
    Genera la imagen oficial del ticket de cobro de PANCHO remodelado.
    Retorna una tupla: (ruta_archivo_absoluta, nombre_archivo_relativo, numero_comprobante)
    """
    consecutivo_num = obtener_siguiente_consecutivo()
    numero_comprobante = f"#CC-{ahora_colombia().year}-{consecutivo_num:04d}"
    
    # Formateo de monto
    if isinstance(monto_val, (int, float)):
        txt_monto = f"$ {int(monto_val):,.0f}".replace(",", ".")
    else:
        m_str = str(monto_val).replace("$", "").replace(" ", "").replace(".", "").strip()
        if m_str.isdigit():
            txt_monto = f"$ {int(m_str):,.0f}".replace(",", ".")
        else:
            txt_monto = f"$ {monto_val}"

    # Procesar líneas de concepto/consumo de forma limpia
    if isinstance(concepto, list):
        lineas_concepto = [str(c).strip().upper() for c in concepto if str(c).strip()]
    elif isinstance(concepto, str):
        c_str = concepto.strip().upper()
        if "\n" in c_str:
            lineas_concepto = [l.strip() for l in c_str.split("\n") if l.strip()]
        elif " · " in c_str:
            lineas_concepto = [l.strip() for l in c_str.split(" · ") if l.strip()]
        elif " + " in c_str:
            lineas_concepto = [l.strip() for l in c_str.split(" + ") if l.strip()]
        else:
            lineas_concepto = [c_str]
    else:
        lineas_concepto = [str(concepto).strip().upper()]

    if not lineas_concepto:
        lineas_concepto = ["CONSUMO SEMANAL"]

    # Procesar lista de abonos activos si existen
    abonos_lista = []
    if abonos and isinstance(abonos, list):
        for ab in abonos:
            if isinstance(ab, dict) and int(ab.get("monto", 0) or 0) > 0:
                abonos_lista.append(ab)

    # Calcular altura dinámica si hay abonos + muchos consumos para que nada se monte
    num_consumos_visibles = 1 if len(lineas_concepto) == 1 else min(len(lineas_concepto), 14)
    y_consumos_fin_est = 322 + (28 if num_consumos_visibles == 1 else (22 + num_consumos_visibles * 22))
    abonos_mostrar = abonos_lista[-5:] if len(abonos_lista) > 5 else abonos_lista
    alto_bloque_abonos = (38 + len(abonos_mostrar) * 22 + 12) if abonos_mostrar else 0
    box2_y2_req = y_consumos_fin_est + alto_bloque_abonos + 14
    extra_alto = max(0, box2_y2_req - 535)

    # Dimensiones
    ancho, alto = 560, 800 + extra_alto
    radio_externo = 22
    radio_tarjeta = 14

    color_top = hex_to_rgb("#070913")
    color_mid = hex_to_rgb("#0b1020")
    color_bot = hex_to_rgb("#130a24")
    color_marco = (0, 242, 254, 200)
    color_texto = "#FFFFFF"
    color_secundario = "#94a3b8"

    # Degradado oficial PANCHO Cyberpunk Neón (100% nativo Pillow)
    grad_base = Image.new("RGB", (1, alto))
    for y in range(alto):
        t = y / alto
        if t < 0.5:
            f = t / 0.5
            r = int(color_top[0] + (color_mid[0] - color_top[0]) * f)
            g = int(color_top[1] + (color_mid[1] - color_top[1]) * f)
            b = int(color_top[2] + (color_mid[2] - color_top[2]) * f)
        else:
            f = (t - 0.5) / 0.5
            r = int(color_mid[0] + (color_bot[0] - color_mid[0]) * f)
            g = int(color_mid[1] + (color_bot[1] - color_mid[1]) * f)
            b = int(color_mid[2] + (color_bot[2] - color_mid[2]) * f)
        grad_base.putpixel((0, y), (r, g, b))

    ticket = grad_base.resize((ancho, alto), Image.Resampling.BILINEAR).convert("RGBA")

    # Máscara redondeada
    mask = Image.new("L", (ancho, alto), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle([(0, 0), (ancho - 1, alto - 1)], radius=radio_externo, fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(radius=1.5))
    ticket.putalpha(mask)

    # Logo oficial como marca de agua en la esquina superior derecha
    ruta_logo = os.path.join(BASE_DIR, "logo.png")
    if os.path.exists(ruta_logo):
        try:
            logo_base = Image.open(ruta_logo).convert("RGBA")
            logo_w = 90
            logo_h = int(logo_base.height * (logo_w / logo_base.width))
            logo_corner = logo_base.resize((logo_w, logo_h), Image.Resampling.LANCZOS)
            
            # Efecto marca de agua suave (opacidad al 35%)
            r, g, b, a = logo_corner.split()
            a = a.point(lambda p: int(p * 0.35))
            logo_corner.putalpha(a)

            # Integrar como marca de agua con alpha blending perfecto
            overlay_logo = Image.new("RGBA", (ancho, alto), (0, 0, 0, 0))
            overlay_logo.paste(logo_corner, (ancho - logo_w - 20, 14))
            ticket = Image.alpha_composite(ticket, overlay_logo)
        except Exception as e:
            print(f"[!] Error al aplicar logo como marca de agua: {e}")

    draw = ImageDraw.Draw(ticket)
    draw.rounded_rectangle([(3, 3), (ancho - 4, alto - 4)], radius=radio_externo, outline=color_marco, width=2)

    # Carga de tipografías con soporte para listas de alternativas
    def cargar_fuente(nombres, tam):
        lista = [nombres] if isinstance(nombres, str) else list(nombres)
        for nom in lista:
            ruta_directa = os.path.join(BASE_DIR, nom)
            if os.path.exists(ruta_directa):
                try:
                    return ImageFont.truetype(ruta_directa, tam)
                except Exception as e:
                    print(f"[!] Error cargando fuente directa {nom}: {e}")

            nom_clean = os.path.splitext(os.path.basename(nom))[0].lower()
            nom_lower = os.path.basename(nom).lower()
            if os.path.exists(BASE_DIR):
                for archivo in os.listdir(BASE_DIR):
                    arch_lower = archivo.lower()
                    arch_clean = os.path.splitext(arch_lower)[0]
                    if arch_lower == nom_lower or arch_clean == nom_clean:
                        ruta_real = os.path.join(BASE_DIR, archivo)
                        try:
                            return ImageFont.truetype(ruta_real, tam)
                        except Exception as e:
                            print(f"[!] Error cargando fuente {archivo}: {e}")
        return ImageFont.load_default()

    FONT_SUPLEX = ["Suplexmentary Comic NC.ttf", "SUPLEX.ttf"]
    FONT_RUGIS = ["rugis.otf", "rugis.ttf", "RUGIS.otf", "HAPPY.ttf"]
    font_titulo = cargar_fuente(FONT_RUGIS, 46)
    font_sub = cargar_fuente(FONT_SUPLEX, 13)
    font_lbl_cobro = cargar_fuente(FONT_SUPLEX, 13)
    font_monto = cargar_fuente(FONT_SUPLEX, 42)
    font_campo_lbl = cargar_fuente(FONT_SUPLEX, 13)
    font_campo_val = cargar_fuente(FONT_SUPLEX, 16)
    font_consumo = cargar_fuente(FONT_SUPLEX, 15)
    font_pago_tit = cargar_fuente(FONT_SUPLEX, 15)
    font_pago_num = cargar_fuente(FONT_SUPLEX, 23)
    font_nota = cargar_fuente(FONT_SUPLEX, 13)
    font_pie = cargar_fuente(FONT_SUPLEX, 17)

    cx = ancho // 2

    # Encabezado PANCHO (Con fuente RUGIS y color Cyan Eléctrico Neón)
    titulo = "PANCHO"
    bbox_t = draw.textbbox((0, 0), titulo, font=font_titulo)
    w_t = bbox_t[2] - bbox_t[0]
    y_titulo = 12
    # Sombra cyan glow suave
    draw.text((cx - w_t // 2 - bbox_t[0] + 1, y_titulo + 1), titulo, font=font_titulo, fill=(0, 242, 254, 80))
    # Texto principal en Cyan Neón oficial (#00f2fe)
    draw.text((cx - w_t // 2 - bbox_t[0], y_titulo), titulo, font=font_titulo, fill="#00f2fe")

    badge_tipo = "CUENTA DE COBRO DIGITAL"
    bbox_bt = draw.textbbox((0, 0), badge_tipo, font=font_sub)
    ancho_bt = bbox_bt[2] - bbox_bt[0]
    badge_y = 64
    draw.rounded_rectangle(
        [(cx - ancho_bt // 2 - 12, badge_y), (cx + ancho_bt // 2 + 12, badge_y + 24)],
        radius=11,
        fill=(14, 19, 34, 240),
        outline=(0, 242, 254, 150),
        width=1
    )
    draw.text((cx - ancho_bt // 2, badge_y + 4), badge_tipo, font=font_sub, fill="#00f2fe")

    # 1. Caja Hero: TOTAL A PAGAR
    box1_x1, box1_y1 = 30, 102
    box1_x2, box1_y2 = ancho - 30, 192

    overlay1 = Image.new("RGBA", (ancho, alto), (0, 0, 0, 0))
    d_ov1 = ImageDraw.Draw(overlay1)
    d_ov1.rounded_rectangle([(box1_x1, box1_y1), (box1_x2, box1_y2)], radius=radio_tarjeta, fill=(14, 19, 34, 235), outline=(0, 242, 254, 160), width=2)
    ticket = Image.alpha_composite(ticket, overlay1)
    draw = ImageDraw.Draw(ticket)

    lbl_saldo = "TOTAL A PAGAR:"
    bbox_ls = draw.textbbox((0, 0), lbl_saldo, font=font_lbl_cobro)
    draw.text((cx - (bbox_ls[2] - bbox_ls[0]) // 2, box1_y1 + 14), lbl_saldo, font=font_lbl_cobro, fill=color_secundario)

    bbox_m = draw.textbbox((0, 0), txt_monto, font=font_monto)
    draw.text((cx - (bbox_m[2] - bbox_m[0]) // 2, box1_y1 + 36), txt_monto, font=font_monto, fill="#00f2fe")

    # 2. Tarjeta de Detalles y Consumos
    box2_x1, box2_y1 = 30, 206
    box2_x2, box2_y2 = ancho - 30, 535 + extra_alto

    overlay2 = Image.new("RGBA", (ancho, alto), (0, 0, 0, 0))
    d_ov2 = ImageDraw.Draw(overlay2)
    d_ov2.rounded_rectangle([(box2_x1, box2_y1), (box2_x2, box2_y2)], radius=radio_tarjeta, fill=(14, 19, 34, 235), outline=(0, 242, 254, 100), width=1)
    ticket = Image.alpha_composite(ticket, overlay2)
    draw = ImageDraw.Draw(ticket)

    # Fila 1: CLIENTE
    y_r1 = box2_y1 + 14
    draw.text((box2_x1 + 18, y_r1), "CLIENTE", font=font_campo_lbl, fill=color_secundario)
    nom_cli = cliente.upper()
    bbox_cli = draw.textbbox((0, 0), nom_cli, font=font_campo_val)
    draw.text((box2_x2 - 18 - (bbox_cli[2] - bbox_cli[0]), y_r1 - 2), nom_cli, font=font_campo_val, fill="#FFFFFF")
    draw.line([(box2_x1 + 16, y_r1 + 26), (box2_x2 - 16, y_r1 + 26)], fill=(255, 255, 255, 25), width=1)

    # Fila 2: FECHA DE EMISIÓN
    y_r2 = y_r1 + 34
    draw.text((box2_x1 + 18, y_r2), "FECHA DE EMISIÓN", font=font_campo_lbl, fill=color_secundario)
    txt_fecha = ahora_colombia().strftime("%d / %m / %Y")
    bbox_fec = draw.textbbox((0, 0), txt_fecha, font=font_campo_val)
    draw.text((box2_x2 - 18 - (bbox_fec[2] - bbox_fec[0]), y_r2 - 2), txt_fecha, font=font_campo_val, fill="#FFFFFF")
    draw.line([(box2_x1 + 16, y_r2 + 26), (box2_x2 - 16, y_r2 + 26)], fill=(255, 255, 255, 25), width=1)

    # Fila 3: N° DE COMPROBANTE
    y_r3 = y_r2 + 34
    draw.text((box2_x1 + 18, y_r3), "N° DE COMPROBANTE", font=font_campo_lbl, fill=color_secundario)
    bbox_comp = draw.textbbox((0, 0), numero_comprobante, font=font_campo_val)
    draw.text((box2_x2 - 18 - (bbox_comp[2] - bbox_comp[0]), y_r3 - 2), numero_comprobante, font=font_campo_val, fill="#00f2fe")
    draw.line([(box2_x1 + 16, y_r3 + 26), (box2_x2 - 16, y_r3 + 26)], fill=(255, 255, 255, 25), width=1)

    # Fila 4: CONSUMO(S)
    y_r4 = y_r3 + 34
    draw.text((box2_x1 + 18, y_r4), "CONSUMOS:", font=font_campo_lbl, fill=color_secundario)

    if len(lineas_concepto) == 1:
        it = lineas_concepto[0]
        bbox_it = draw.textbbox((0, 0), it, font=font_consumo)
        ancho_it = bbox_it[2] - bbox_it[0]
        if ancho_it < (box2_x2 - box2_x1 - 190):
            draw.text((box2_x2 - 18 - ancho_it, y_r4 - 2), it, font=font_consumo, fill="#e2e8f0")
            y_fin_consumos = y_r4 + 26
        else:
            it_txt = it if len(it) <= 38 else it[:35] + "..."
            draw.text((box2_x1 + 22, y_r4 + 22), f"•  {it_txt}", font=font_consumo, fill="#e2e8f0")
            y_fin_consumos = y_r4 + 46
    else:
        badge_sem = "SEMANA"
        bbox_bs = draw.textbbox((0, 0), badge_sem, font=font_sub)
        draw.text((box2_x2 - 18 - (bbox_bs[2] - bbox_bs[0]), y_r4), badge_sem, font=font_sub, fill="#a855f7")

        y_item = y_r4 + 22
        for item in lineas_concepto[:14]:
            it_txt = item if len(item) <= 38 else item[:35] + "..."
            draw.text((box2_x1 + 22, y_item), f"•  {it_txt}", font=font_consumo, fill="#e2e8f0")
            y_item += 22
        y_fin_consumos = y_item + 4

    # Fila 5 (Opcional): ABONOS REALIZADOS
    if abonos_mostrar:
        y_ab_div = max(y_fin_consumos + 4, box2_y2 - alto_bloque_abonos - 6)
        draw.line([(box2_x1 + 16, y_ab_div), (box2_x2 - 16, y_ab_div)], fill=(0, 255, 157, 70), width=1)

        y_ab_hdr = y_ab_div + 10
        total_abonado = sum(int(a.get("monto", 0) or 0) for a in abonos_lista)
        txt_tot_ab = f"- $ {total_abonado:,.0f}".replace(",", ".")
        draw.text((box2_x1 + 18, y_ab_hdr), "ABONOS REALIZADOS:", font=font_campo_lbl, fill="#00ff9d")
        bbox_ta = draw.textbbox((0, 0), txt_tot_ab, font=font_campo_val)
        draw.text((box2_x2 - 18 - (bbox_ta[2] - bbox_ta[0]), y_ab_hdr - 2), txt_tot_ab, font=font_campo_val, fill="#00ff9d")

        y_ab_row = y_ab_hdr + 24
        for ab in abonos_mostrar:
            f_ab = str(ab.get("fecha", "")).split(" ")[0]
            if len(f_ab) >= 5:
                f_ab = f_ab[:5]
            met_ab = str(ab.get("metodo", "ABONO")).upper()
            m_ab = int(ab.get("monto", 0) or 0)
            txt_izq = f"•  {f_ab} · {met_ab}" if f_ab else f"•  {met_ab}"
            txt_der = f"- $ {m_ab:,.0f}".replace(",", ".")
            draw.text((box2_x1 + 22, y_ab_row), txt_izq, font=font_consumo, fill="#a7f3d0")
            bbox_der = draw.textbbox((0, 0), txt_der, font=font_consumo)
            draw.text((box2_x2 - 18 - (bbox_der[2] - bbox_der[0]), y_ab_row), txt_der, font=font_consumo, fill="#00ff9d")
            y_ab_row += 22

    # 3. Caja Canal de Pago (Nequi)
    box3_x1, box3_y1 = 30, 550 + extra_alto
    box3_x2, box3_y2 = ancho - 30, 662 + extra_alto

    overlay3 = Image.new("RGBA", (ancho, alto), (0, 0, 0, 0))
    d_ov3 = ImageDraw.Draw(overlay3)
    d_ov3.rounded_rectangle([(box3_x1, box3_y1), (box3_x2, box3_y2)], radius=radio_tarjeta, fill=(14, 19, 34, 235), outline=(168, 85, 247, 180), width=2)
    ticket = Image.alpha_composite(ticket, overlay3)
    draw = ImageDraw.Draw(ticket)

    tit_transf = "CANAL DE PAGO OFICIAL"
    bbox_pt = draw.textbbox((0, 0), tit_transf, font=font_pago_tit)
    draw.text((cx - (bbox_pt[2] - bbox_pt[0]) // 2, box3_y1 + 14), tit_transf, font=font_pago_tit, fill="#a855f7")

    draw.line([(box3_x1 + 25, box3_y1 + 38), (box3_x2 - 25, box3_y1 + 38)], fill=(168, 85, 247, 60), width=1)

    nequi_txt = "NEQUI: 301 343 27 75"
    bbox_nq = draw.textbbox((0, 0), nequi_txt, font=font_pago_num)
    draw.text((cx - (bbox_nq[2] - bbox_nq[0]) // 2, box3_y1 + 48), nequi_txt, font=font_pago_num, fill="#FFFFFF")

    sub_nequi = f"A NOMBRE DE: {titular_nequi.upper()}"
    bbox_sn = draw.textbbox((0, 0), sub_nequi, font=font_nota)
    draw.text((cx - (bbox_sn[2] - bbox_sn[0]) // 2, box3_y1 + 82), sub_nequi, font=font_nota, fill=color_secundario)

    # 4. Footer Minimalista
    pie = "¡MUCHAS GRACIAS POR SU PREFERENCIA!"
    bbox_pie = draw.textbbox((0, 0), pie, font=font_pie)
    pie_w = bbox_pie[2] - bbox_pie[0]
    pie_h = bbox_pie[3] - bbox_pie[1]
    pie_x = cx - pie_w // 2
    pie_y = (732 + extra_alto) - pie_h // 2

    # Texto en cyan electrico brillante
    draw.text((pie_x, pie_y), pie, font=font_pie, fill="#00f2fe")

    # Guardado de imagen
    cli_slug = limpiar_nombre_archivo(cliente)
    nombre_archivo = f"{cli_slug}_{numero_comprobante.replace('#', '').replace('-', '_')}.png"
    
    if guardar_en_tickets:
        ruta_guardado = os.path.join(DIR_TICKETS, nombre_archivo)
    else:
        ruta_guardado = os.path.join(BASE_DIR, nombre_archivo)

    ticket.save(ruta_guardado, quality=95)

    try:
        ticket.save(os.path.join(BASE_DIR, "ticket.png"), quality=95)
    except:
        pass

    incrementar_consecutivo(consecutivo_num)

    return ruta_guardado, nombre_archivo, numero_comprobante
