from fastapi import FastAPI, UploadFile, File, BackgroundTasks
from fastapi.responses import StreamingResponse
import numpy as np
import cv2
import time
import os
from modelo.procesamiento import ejecutar_modelo
from modelo.database import inicializar_bd
import sqlite3

app = FastAPI()

OUTPUT_DIR = "./output_images"

# Inicializar SQLite al arrancar el servidor
inicializar_bd()

# 1. Endpoint para recibir la foto de la ESP32-CAM
@app.post("/upload")
async def receive_image(background_tasks: BackgroundTasks, file: UploadFile = File(...)):
    
    contents = await file.read()
    nparr = np.frombuffer(contents, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    
    if img is not None:
        background_tasks.add_task(ejecutar_modelo, img)

    #input_path = f"{INPUT_DIR}/captura_actual.jpg"
    
    # Guardar imagen cruda
    #async with aiofiles.open(input_path, 'wb') as out_file:
    #    content = await file.read()
    #    await out_file.write(content)
    
    # Enviar a procesar a YOLO/Tesseract sin bloquear la respuesta a la ESP32
    #background_tasks.add_task(ejecutar_modelo, input_path)
        
    return {"status": "success", "message": "Imagen en cola de procesamiento"}

# 2. Generador para el streaming MJPEG
def iterar_imagen_procesada():
    output_path = f"{OUTPUT_DIR}/resultado_actual.jpg"
    while True:
        if os.path.exists(output_path):
            with open(output_path, "rb") as image_file:
                yield (b'--frame\r\n'
                       b'Content-Type: image/jpeg\r\n\r\n' + image_file.read() + b'\r\n')
        time.sleep(0.1) # Prevención de saturación de CPU

# 3. Endpoint de visualización para la interfaz
@app.get("/stream")
def video_feed():
    return StreamingResponse(iterar_imagen_procesada(), media_type="multipart/x-mixed-replace; boundary=frame")


@app.get("/metricas")
def obtener_metricas():
    conn = sqlite3.connect("alpr_edge.db")
    c = conn.cursor()

    # 1. Calcular Latencia Promedio
    c.execute("SELECT AVG(latencia_ms) FROM historial_lecturas WHERE latencia_ms IS NOT NULL")
    latencia_promedio = c.fetchone()[0]
    latencia_promedio = round(latencia_promedio, 2) if latencia_promedio else 0.0

    # 2. Contar resultados por estado para detectar lecturas inciertas[cite: 3]
    c.execute("SELECT estado, COUNT(*) FROM historial_lecturas GROUP BY estado")
    conteos = dict(c.fetchall())
    
    total_registradas = conteos.get("REGISTRADA", 0)
    total_no_registradas = conteos.get("NO REGISTRADA", 0)
    total_no_concluyentes = conteos.get("NO CONCLUYENTE", 0)
    total_procesadas = total_registradas + total_no_registradas + total_no_concluyentes

    conn.close()

    # 3. Estructura JSON para el informe del proyecto
    return {
        "resumen_ejecucion": {
            "total_imagenes_procesadas": total_procesadas,
            "latencia_promedio_ms": latencia_promedio,
            "casos_no_concluyentes": total_no_concluyentes
        },
        "instrucciones_matriz_confusion": {
            "nota": "Para calcular VP, FP, VN y FN exactos, cruza estos datos con tu lista de 100 imágenes de prueba reales.",
            "metricas_a_calcular": [
                "Precision = VP / (VP + FP)",
                "Recall (Tasa VP) = VP / (VP + FN)",
                "Especificidad = VN / (VN + FP)",
                "Accuracy = (VP + VN) / Total"
            ]
        },
        "datos_crudos": conteos
    }