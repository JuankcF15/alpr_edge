import sqlite3
import os

DB_PATH = "alpr_edge.db"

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
    placas_prueba = [('ABC123', 'Prueba 1'), ('XYZ987', 'Prueba 2'), ('MOT01A', 'Prueba 3')]
    c.executemany("INSERT OR IGNORE INTO autorizados (placa, propietario) VALUES (?, ?)", placas_prueba)
    
    conn.commit()
    conn.close()

def validar_y_registrar(placa: str, latencia_ms: float):
    """Consulta la base de datos y guarda el registro de la lectura."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    # 1. Consultar si está registrada
    c.execute("SELECT 1 FROM autorizados WHERE placa = ?", (placa,))
    es_autorizada = c.fetchone() is not None
    
    estado = "REGISTRADA" if es_autorizada else "NO REGISTRADA"
    
    # 2. Guardar el resultado para el análisis y matriz de confusión[cite: 1]
    c.execute("INSERT INTO historial_lecturas (placa, estado) VALUES (?, ?)", (placa, estado))
    
    conn.commit()
    conn.close()
    
    return estado