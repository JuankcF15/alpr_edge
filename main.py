from fastapi import FastAPI, UploadFile, File, BackgroundTasks
from fastapi.responses import StreamingResponse
import numpy as np
import cv2
import time
import os
from modelo.procesamiento import ejecutar_modelo
from modelo.database import inicializar_bd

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
