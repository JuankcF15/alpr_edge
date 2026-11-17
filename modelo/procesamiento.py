import re
import cv2
import time
from ultralytics import YOLO
from fast_plate_ocr import LicensePlateRecognizer
from modelo.database import consultar_autorizacion, registrar_metrica_con_consenso

# ================= CONFIGURACIÓN Y MODELOS =================
# Los modelos se cargan aquí afuera para que se suban a la RAM 
# una sola vez al iniciar el servidor, reduciendo la latencia.
MODEL = "models/plate_detector/detector-placas-colombia.pt"  
OCR_MODEL = "cct-s-v1-global-model"  
VEHICLE_MODEL = "models/yolov8n.pt"  

det = YOLO(MODEL)
veh_det = YOLO(VEHICLE_MODEL)
ocr = LicensePlateRecognizer(OCR_MODEL)

COCO_MOTO = {3}            
COCO_CARRO = {2, 5, 7}     
VEHICLE_CONF = 0.25
ASPECT_RATIO_MOTO_MAX = 1.5

TO_LETTER = {"0": "O", "1": "I", "2": "Z", "5": "S", "8": "B", "6": "G"}
TO_DIGIT = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8", "G": "6"}
PLATE_RE_CARRO = re.compile(r"[A-Z]{3}\d{3}")
PLATE_RE_MOTO = re.compile(r"[A-Z]{3}\d{2}[A-Z]")
DIGITOS_AMBIGUOS = set(TO_LETTER)          
LETRAS_AMBIGUAS = set(TO_LETTER.values())  

# SIMULACIÓN DE BASE DE DATOS AUTORIZADA
# Requisito: Consultar datos simulados o autorizados
PLACAS_REGISTRADAS = {"ABC123", "XYZ987", "MOT01A"}

# ================= FUNCIONES DE APOYO =================
def normalize(raw, prefer_moto=None):
    s = re.sub(r"[^A-Z0-9]", "", raw.upper())
    for k in range(max(1, len(s) - 5)):
        w = list(s[k:k + 6])
        if len(w) < 6: continue
        
        for i in range(3): w[i] = TO_LETTER.get(w[i], w[i])
        for i in (3, 4): w[i] = TO_DIGIT.get(w[i], w[i])
        head = "".join(w[:5])
        last = w[5]

        if last.isdigit() and last not in DIGITOS_AMBIGUOS:
            directo = head + last
            if PLATE_RE_CARRO.fullmatch(directo): return directo, "carro"
        if last.isalpha() and last not in LETRAS_AMBIGUAS:
            directo = head + last
            if PLATE_RE_MOTO.fullmatch(directo): return directo, "moto"

        carro = head + TO_DIGIT.get(last, last)
        moto = head + TO_LETTER.get(last, last)
        validos = []
        if PLATE_RE_CARRO.fullmatch(carro): validos.append((carro, "carro"))
        if PLATE_RE_MOTO.fullmatch(moto): validos.append((moto, "moto"))

        if not validos: continue
        if len(validos) == 1: return validos[0]
        if prefer_moto is True: return next(v for v in validos if v[1] == "moto")
        if prefer_moto is False: return next(v for v in validos if v[1] == "carro")
        return validos[0]
    return None, None

def tipo_por_vehiculo(plate_box, vehicle_boxes):
    px1, py1, px2, py2 = plate_box
    pcx, pcy = (px1 + px2) / 2, (py1 + py2) / 2
    mejor_area, mejor_cls = None, None
    for vx1, vy1, vx2, vy2, cls in vehicle_boxes:
        if not (vx1 <= pcx <= vx2 and vy1 <= pcy <= vy2): continue
        area = (vx2 - vx1) * (vy2 - vy1)
        if mejor_area is None or area < mejor_area:
            mejor_area = area
            mejor_cls = cls
    if mejor_cls is None: return None
    if mejor_cls in COCO_MOTO: return True
    if mejor_cls in COCO_CARRO: return False
    return None

# ================= FUNCIÓN PRINCIPAL DE EJECUCIÓN =================
def ejecutar_modelo(img):
    
    tiempo_inicio = time.time()

    """Procesa una sola imagen, aplica la lógica de validación y guarda el resultado."""
    if img is None: return

    # 1. Inferencia
    res = det(img, conf=0.25, verbose=False)[0]
    res_veh = veh_det(img, conf=VEHICLE_CONF, classes=sorted(COCO_MOTO | COCO_CARRO), verbose=False)[0]
    vehicle_boxes = [(*map(float, vbox.xyxy[0]), int(vbox.cls[0])) for vbox in res_veh.boxes]

    # 2. Procesamiento de detecciones
    for box in res.boxes:
        x1, y1, x2, y2 = map(int, box.xyxy[0])
        pad = 4
        crop = img[max(0, y1 - pad):y2 + pad, max(0, x1 - pad):x2 + pad]
        
        # Validar dimensiones para evitar errores en el OCR
        if crop.shape[0] == 0 or crop.shape[1] == 0: continue

        ancho, alto = x2 - x1, y2 - y1
        aspect_ratio = ancho / alto if alto else None
        prefer_moto = tipo_por_vehiculo((x1, y1, x2, y2), vehicle_boxes)
        if prefer_moto is None and aspect_ratio is not None:
            prefer_moto = aspect_ratio < ASPECT_RATIO_MOTO_MAX

        # 3. OCR y Normalización
        pred = ocr.run(crop)[0]
        raw = pred.plate.rstrip("_")
        plate, tipo = normalize(raw, prefer_moto=prefer_moto)

        # Detiene el cronómetro justo en la decisión final
        latencia_ms = (time.time() - tiempo_inicio) * 1000

        # 4. Lógica de Decisión del Proyecto Edge IoT (Con Consenso y Antirrebote)
        if plate is None:
            estado = "NO CONCLUYENTE"
            color = (0, 165, 255) 
            texto_final = f"INCIERTO: {raw} ({latencia_ms:.0f}ms)"
            # Los casos no concluyentes pasan por el buffer para evitar spam[cite: 1]
            registrar_metrica_con_consenso(raw, latencia_ms)
        else:
            # Consultamos la base de datos solo para saber de qué color pintar el cuadro
            estado = consultar_autorizacion(plate)
            
            # Enviamos la placa al filtro de consenso para las métricas del proyecto
            registrar_metrica_con_consenso(plate, latencia_ms)
            
            color = (0, 255, 0) if estado == "REGISTRADA" else (0, 0, 255)
            texto_final = f"{plate} - {estado} ({latencia_ms:.0f}ms)"

        # 5. Dibujar en la imagen
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 2)
        cv2.putText(img, texto_final, (x1, max(20, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)

    # 6. Guardar para el stream
    output_path = "./output_images/resultado_actual.jpg"
    cv2.imwrite(output_path, img)
