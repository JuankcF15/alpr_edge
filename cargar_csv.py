import sqlite3
import csv
import os

DB_PATH = "alpr_edge.db"
CSV_PATH = "placas_autorizadas.csv"

def cargar_datos():
    if not os.path.exists(CSV_PATH):
        print(f"Error: No se encontró el archivo '{CSV_PATH}'")
        return

    # Nos conectamos a la base de datos local
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # Aseguramos que la tabla exista con la estructura minimalista (sin propietario)
    c.execute('''CREATE TABLE IF NOT EXISTS autorizados (placa TEXT PRIMARY KEY)''')

    placas_a_insertar = []
    
    # Leer el archivo CSV
    with open(CSV_PATH, mode='r', encoding='utf-8') as archivo:
        lector = csv.DictReader(archivo)
        
        for fila in lector:
            # Extraemos la placa, quitamos espacios invisibles y forzamos mayúsculas
            placa_limpia = fila.get('placa', '').strip().upper()
            if placa_limpia:
                # SQLite espera una tupla, por eso la coma: (placa,)
                placas_a_insertar.append((placa_limpia,))

    # Insertar en bloque
    if placas_a_insertar:
        # INSERT OR IGNORE evita errores si intentas cargar el mismo CSV dos veces
        c.executemany("INSERT OR IGNORE INTO autorizados (placa) VALUES (?)", placas_a_insertar)
        conn.commit()
        print(f"¡Éxito! Se procesaron {len(placas_a_insertar)} placas hacia la base de datos.")
    else:
        print("El archivo CSV está vacío o le falta el encabezado 'placa'.")

    conn.close()

if __name__ == "__main__":
    cargar_datos()
