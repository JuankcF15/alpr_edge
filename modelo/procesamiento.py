import os
import re
import cv2
import time
import numpy as np
from ultralytics import YOLO
from fast_plate_ocr import LicensePlateRecognizer
from modelo.database import consultar_autorizacion, registrar_metrica_con_consenso

# ================= CONFIGURACIÓN Y MODELOS =================
MODEL = "models/plate_detector/detector-placas-colombia.pt"
OCR_MODEL = "cct-s-v1-global-model"
# VEHICLE_MODEL = "models/yolov8n.pt"

det = YOLO(MODEL)
# veh_det = YOLO(VEHICLE_MODEL)
ocr = LicensePlateRecognizer(OCR_MODEL)

# Parámetros de clasificación de vehículo (desactivados: ya no se sobrescribe el 6.º carácter)
# COCO_MOTO = {3}
# COCO_CARRO = {2, 5, 7}
# VEHICLE_CONF = 0.25
# ASPECT_RATIO_MOTO_MAX = 1.5

OCR_CONF_MIN = 0.60  # Umbral mínimo de confianza OCR para considerar una lectura válida

TO_LETTER = {"0": "O", "1": "I", "2": "Z", "5": "S", "8": "B", "6": "G"}
TO_DIGIT = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8", "G": "6"}
PLATE_RE_CARRO = re.compile(r"[A-Z]{3}\d{3}")
PLATE_RE_MOTO = re.compile(r"[A-Z]{3}\d{2}[A-Z]")
# DIGITOS_AMBIGUOS = set(TO_LETTER)
# LETRAS_AMBIGUAS = set(TO_LETTER.values())

OUTPUT_DIR = "./output_images"
os.makedirs(OUTPUT_DIR, exist_ok=True)


# ================= FUNCIONES DE APOYO =================
def normalize(raw):
    s = re.sub(r"[^A-Z0-9]", "", raw.upper())
    for k in range(max(1, len(s) - 5)):
        w = list(s[k:k + 6])
        if len(w) < 6:
            continue

        # Posiciones 1 a 3: en Colombia SIEMPRE son letras (carro y moto)
        for i in range(3):
            w[i] = TO_LETTER.get(w[i], w[i])

        # Posiciones 4 y 5: en Colombia SIEMPRE son dígitos (carro y moto)
        for i in (3, 4):
            w[i] = TO_DIGIT.get(w[i], w[i])

        head = "".join(w[:5])
        last = w[5]

        # Posición 6: respetar lo que leyó el OCR (dígito = carro, letra = moto)
        candidato = head + last
        if PLATE_RE_CARRO.fullmatch(candidato):
            return candidato, "carro"
        if PLATE_RE_MOTO.fullmatch(candidato):
            return candidato, "moto"

    return None, None


# def tipo_por_vehiculo(plate_box, vehicle_boxes):
#     px1, py1, px2, py2 = plate_box
#     pcx, pcy = (px1 + px2) / 2, (py1 + py2) / 2
#     mejor_area, mejor_cls = None, None
#     for vx1, vy1, vx2, vy2, cls in vehicle_boxes:
#         if not (vx1 <= pcx <= vx2 and vy1 <= pcy <= vy2):
#             continue
#         area = (vx2 - vx1) * (vy2 - vy1)
#         if mejor_area is None or area < mejor_area:
#             mejor_area = area
#             mejor_cls = cls
#     if mejor_cls is None:
#         return None
#     if mejor_cls in COCO_MOTO:
#         return True
#     if mejor_cls in COCO_CARRO:
#         return False
#     return None


def _extraer_confianza_de_pred(pred, raw_len: int):
    """Extrae el promedio de confianza de un objeto de predicción de fast-plate-ocr."""
    for attr in ("char_probs", "probs", "confidences"):
        val = getattr(pred, attr, None)
        if val is not None:
            arr = np.asarray(val, dtype=float).flatten()
            if raw_len > 0 and len(arr) >= raw_len:
                arr = arr[:raw_len]
            if arr.size > 0:
                return float(np.mean(arr))
    for attr in ("confidence", "score", "prob"):
        val = getattr(pred, attr, None)
        if val is not None:
            return float(val)
    return None


def ejecutar_ocr_con_confianza(crop):
    """Ejecuta fast-plate-ocr de forma compatible con distintas versiones de la librería."""
    try:
        salida = ocr.run(crop, return_confidence=True)
    except TypeError:
        salida = ocr.run(crop)

    confianza = None
    if isinstance(salida, tuple) and len(salida) == 2:
        preds, probs = salida
        pred = preds[0]
        raw_full = pred.plate if hasattr(pred, "plate") else str(pred)
        raw = raw_full.rstrip("_")
        arr = np.asarray(probs[0], dtype=float).flatten()
        if len(raw) > 0 and len(arr) >= len(raw):
            arr = arr[:len(raw)]
        confianza = float(np.mean(arr)) if arr.size > 0 else 0.0
    else:
        pred = salida[0]
        raw_full = pred.plate if hasattr(pred, "plate") else str(pred)
        raw = raw_full.rstrip("_")
        confianza = _extraer_confianza_de_pred(pred, len(raw))

    return raw, confianza


# ================= FUNCIÓN PRINCIPAL DE EJECUCIÓN =================
def ejecutar_modelo(
    img,
    t_captura_ms: float = 0.0,
    t_transmision_ms: float = 0.0,
    evaluador=None,
):
    """Procesa una imagen, mide tiempos por etapa y alimenta tanto /stream como /pruebas."""
    if img is None:
        return

    tiempo_inicio = time.perf_counter()

    # Guardar copia limpia ANTES de dibujar cuadros (para evidencias/C00X_orig.jpg)
    img_original = img.copy()
    alto_img, ancho_img = img.shape[:2]

    # 1. Etapa de Detección (solo YOLO de placas)
    t_det_inicio = time.perf_counter()
    res = det(img, conf=0.25, verbose=False)[0]
    # res_veh = veh_det(img, conf=VEHICLE_CONF, classes=sorted(COCO_MOTO | COCO_CARRO), verbose=False)[0]
    # vehicle_boxes = [(*map(float, vbox.xyxy[0]), int(vbox.cls[0])) for vbox in res_veh.boxes]
    t_deteccion_ms = (time.perf_counter() - t_det_inicio) * 1000.0

    candidatos_eval = []
    modo_pruebas_activo = bool(evaluador and evaluador.activo)

    # 2. Procesamiento de detecciones
    for box in res.boxes:
        x1, y1, x2, y2 = map(int, box.xyxy[0])
        pad = 4
        crop = img_original[max(0, y1 - pad):min(alto_img, y2 + pad), max(0, x1 - pad):min(ancho_img, x2 + pad)]

        if crop.shape[0] == 0 or crop.shape[1] == 0:
            continue

        # Desactivado: ya no forzamos carro/moto por relación de aspecto ni por yolov8n
        # ancho, alto = x2 - x1, y2 - y1
        # aspect_ratio = ancho / alto if alto else None
        # prefer_moto = tipo_por_vehiculo((x1, y1, x2, y2), vehicle_boxes)
        # if prefer_moto is None and aspect_ratio is not None:
        #     prefer_moto = aspect_ratio < ASPECT_RATIO_MOTO_MAX

        # 3. Etapa de OCR y Normalización
        t_ocr_inicio = time.perf_counter()
        raw, confianza_ocr = ejecutar_ocr_con_confianza(crop)
        plate, tipo = normalize(raw)
        t_ocr_ms = (time.perf_counter() - t_ocr_inicio) * 1000.0

        # Clasificar validez y motivo de fallo para el evaluador
        conf_valor = confianza_ocr if confianza_ocr is not None else 0.0
        if plate is None:
            es_valida = False
            motivo_fallo = "formato_invalido"
        elif confianza_ocr is not None and confianza_ocr < OCR_CONF_MIN:
            es_valida = False
            motivo_fallo = "confianza_baja"
        else:
            es_valida = True
            motivo_fallo = ""

        latencia_ms = (time.perf_counter() - tiempo_inicio) * 1000.0

        # 4. Lógica de Decisión y dibujo para /stream
        if not es_valida:
            estado = "NO CONCLUYENTE"
            color = (0, 165, 255)
            etiqueta = plate if plate else raw
            texto_final = f"INCIERTO: {etiqueta} ({latencia_ms:.0f}ms)"
            if not modo_pruebas_activo:
                registrar_metrica_con_consenso(raw, latencia_ms)
        else:
            estado = consultar_autorizacion(plate)
            if not modo_pruebas_activo:
                registrar_metrica_con_consenso(plate, latencia_ms)
            color = (0, 255, 0) if estado == "REGISTRADA" else (0, 0, 255)
            texto_final = f"{plate} - {estado} ({latencia_ms:.0f}ms)"

        cv2.rectangle(img, (x1, y1), (x2, y2), color, 2)
        cv2.putText(img, texto_final, (x1, max(20, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)

        # Guardar candidato para el evaluador de campo
        en_roi = evaluador._en_roi_y_tamano((x1, y1, x2, y2), ancho_img, alto_img) if evaluador else False
        candidatos_eval.append({
            "en_roi": en_roi,
            "area": max(0, x2 - x1) * max(0, y2 - y1),
            "bbox": (x1, y1, x2, y2),
            "crop": crop,
            "raw": raw,
            "plate": plate or "",
            "conf": conf_valor,
            "es_valida": es_valida,
            "motivo_fallo": motivo_fallo,
            "t_ocr_ms": t_ocr_ms,
        })

    # 5. Guardar fotograma limpio para /stream (escritura atómica)
    tmp_path = f"{OUTPUT_DIR}/resultado_actual_tmp.jpg"
    output_path = f"{OUTPUT_DIR}/resultado_actual.jpg"
    cv2.imwrite(tmp_path, img)
    os.replace(tmp_path, output_path)

    # 6. Alimentar el evaluador de /pruebas (prioriza la placa más grande dentro del ROI)
    if evaluador is not None:
        if candidatos_eval:
            candidatos_eval.sort(key=lambda c: (c["en_roi"], c["area"]), reverse=True)
            mejor = candidatos_eval[0]
            evaluador.procesar_frame(
                img_original=img_original,
                img_anotada=img,
                bbox=mejor["bbox"],
                img_crop=mejor["crop"],
                texto_ocr_crudo=mejor["raw"],
                texto_normalizado=mejor["plate"],
                confianza_ocr=mejor["conf"],
                es_valida=mejor["es_valida"],
                motivo_fallo=mejor["motivo_fallo"],
                t_captura_ms=t_captura_ms,
                t_transmision_ms=t_transmision_ms,
                t_deteccion_ms=t_deteccion_ms,
                t_ocr_ms=mejor["t_ocr_ms"],
            )
        else:
            # Avisar al evaluador que no hubo placa para mantener vivo /stream_pruebas y soltar BLOQUEADO
            evaluador.procesar_frame(
                img_original=img_original,
                img_anotada=img,
                bbox=None,
                img_crop=None,
                texto_ocr_crudo="",
                texto_normalizado="",
                confianza_ocr=0.0,
                es_valida=False,
                motivo_fallo="placa_no_detectada",
                t_captura_ms=t_captura_ms,
                t_transmision_ms=t_transmision_ms,
                t_deteccion_ms=t_deteccion_ms,
                t_ocr_ms=0.0,
            )