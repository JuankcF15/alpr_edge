import sqlite3
import os
import time
import difflib
from collections import Counter

DB_PATH = "alpr_edge.db"
COOLDOWN_SEGUNDOS = 5
FRAMES_PARA_CONSENSO = 4  # Cuántas fotos necesita ver de la misma placa para decidir

# Memoria RAM
cooldown_placas = {}  # { "ABC12G": timestamp }
buffer_activo = {}    # { "ABC12G": {"lecturas": ["ABC126", "ABC12G..."], "ultima_vez": timestamp} }

def inicializar_bd():
    """Crea las tablas e inyecta datos de prueba si no existen."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    # Tabla de vehículos autorizados
    c.execute('''CREATE TABLE IF NOT EXISTS autorizados 
                 (placa TEXT PRIMARY KEY, propietario TEXT)''')
    
    # Tabla de registros (historial para métricas)
    c.execute('''CREATE TABLE IF NOT EXISTS historial_lecturas 
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, 
                  placa TEXT, 
                  estado TEXT, 
                  latencia_ms REAL,
                  timestamp DATETIME DEFAULT CURRENT_TIMESTAMP)''')
    
    # Insertar placas de prueba simuladas[cite: 1]
    placas_prueba = [('ABC123', 'Prueba 1'), ('CZR263', 'Prueba 2'), ('MOT01A', 'Prueba 3')]
    c.executemany("INSERT OR IGNORE INTO autorizados (placa, propietario) VALUES (?, ?)", placas_prueba)
    
    conn.commit()
    conn.close()

def consultar_autorizacion(placa: str):
    """Consulta rápida para la interfaz de video, sin guardar en DB."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT 1 FROM autorizados WHERE placa = ?", (placa,))
    es_autorizada = c.fetchone() is not None
    conn.close()
    return "REGISTRADA" if es_autorizada else "NO REGISTRADA"

def son_similares(str1, str2):
    """Retorna True si los textos son iguales o tienen máximo 1 carácter de diferencia."""
    # ratio() > 0.8 cubre placas de 6 caracteres con 1 error (5/6 = 0.83)
    return difflib.SequenceMatcher(None, str1, str2).ratio() > 0.8

def registrar_metrica_con_consenso(placa_leida: str, latencia_ms: float):
    """
    Acumula lecturas y guarda en la base de datos solo la más repetida,
    evitando registros basura del primer fotograma.
    """
    tiempo_actual = time.time()
    
    # 1. LIMPIEZA DE MEMORIA (Garbage Collection)
    # Evita que la RAM de la Raspberry Pi se llene con el paso de las horas
    llaves_viejas = [k for k, v in cooldown_placas.items() if (tiempo_actual - v) > COOLDOWN_SEGUNDOS]
    for k in llaves_viejas: del cooldown_placas[k]

    # 2. VERIFICAR COOLDOWN (¿Ya la procesamos hace poco?)
    for placa_guardada in cooldown_placas.keys():
        if son_similares(placa_leida, placa_guardada):
            cooldown_placas[placa_guardada] = tiempo_actual # Renovar cooldown
            return None # Ignorar lectura

    # 3. GESTIÓN DEL BUFFER DE CONSENSO
    llave_buffer = None
    for placa_en_buffer in buffer_activo.keys():
        if son_similares(placa_leida, placa_en_buffer):
            llave_buffer = placa_en_buffer
            break
            
    if llave_buffer:
        # Añadir al expediente existente
        buffer_activo[llave_buffer]["lecturas"].append(placa_leida)
        buffer_activo[llave_buffer]["ultima_vez"] = tiempo_actual
        
        # Si ya reunimos suficientes fotogramas, tomamos la decisión final
        if len(buffer_activo[llave_buffer]["lecturas"]) >= FRAMES_PARA_CONSENSO:
            # Obtener el texto que más se repitió (La Moda)
            conteo = Counter(buffer_activo[llave_buffer]["lecturas"])
            placa_ganadora = conteo.most_common(1)[0][0]
            
            # Consultar y Guardar el ganador oficial en SQLite
            estado_oficial = consultar_autorizacion(placa_ganadora)
            
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute("INSERT INTO historial_lecturas (placa, estado, latencia_ms) VALUES (?, ?, ?)", 
                      (placa_ganadora, estado_oficial, latencia_ms))
            conn.commit()
            conn.close()
            
            # Pasar al cooldown y destruir el buffer
            cooldown_placas[placa_ganadora] = tiempo_actual
            del buffer_activo[llave_buffer]
            
            return placa_ganadora # Retornamos la placa por si sirve para depurar
            
    else:
        # Es totalmente nueva, crear su primer expediente
        buffer_activo[placa_leida] = {
            "lecturas": [placa_leida],
            "ultima_vez": tiempo_actual
        }
    
    return None