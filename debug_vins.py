
import pandas as pd
import json
from bot import read_dataset_from_sheets, normalize_text

def debug_vins():
    df = read_dataset_from_sheets()
    if df is None:
        print("Error: No se pudo descargar el dataset.")
        return

    # Normalizar columnas
    df.columns = [normalize_text(c) for c in df.columns]

    target_vins = ["9BWDL6BZXSP013829", "WAUZZZGU4S2101959"]
    target_vins = [v.strip().lower() for v in target_vins]
    
    if 'vin' not in df.columns:
         print("ERROR: No se encuentra la columna 'vin'")
         return

    df['vin_norm'] = df['vin'].astype(str).str.strip().str.lower()
    
    found = df[df["vin_norm"].isin(target_vins)]
    
    results = []
    for idx, row in found.iterrows():
        data = {
            "vin": row['vin'],
            "marca": row.get('marca', ''),
            "modelo": row.get('modelo', ''),
            "fecha_sima": str(row.get('fecha_sima', '')),
            "fecha_sima_dt": str(row.get('fecha_sima_dt', '')),
            "dias": str(row.get('dias', '')),
            "dias_retraso_vari": str(row.get('dias_retraso_vari', '')),
            "dias_retraso_proceso": str(row.get('dias_retraso_proceso', '')),
            "status_birrak": str(row.get('status_birrak', ''))
        }
        results.append(data)
    
    with open("debug_result.json", "w") as f:
        json.dump(results, f, indent=4)
    
    print("Resultados guardados en debug_result.json")

if __name__ == "__main__":
    debug_vins()
