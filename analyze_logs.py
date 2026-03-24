
import pandas as pd
from bot import read_dataset_from_sheets, normalize_text

def analyze_27_dec():
    # Descargar dataset completo
    df = read_dataset_from_sheets()
    if df is None: return

    # Normalizar columnas
    df.columns = [normalize_text(c) for c in df.columns]
    
    # Intentar buscar columna de timestamp o fecha de ejecución si existe en el sheet principal
    # Si no existe en el principal, tendríamos que ver el de 'exitosis' o 'procesados'
    # Pero asumiremos que buscas en los datos actuales si queda rastro.
    
    # Si no, buscamos específicamente los VINs reportados para ver si tienen alguna anomalía en otras columnas
    target_vins = ["9BWDL6BZXSP013829", "WAUZZZGU4S2101959"]
    target_vins = [v.lower() for v in target_vins]
    
    if 'vin' in df.columns:
        df['vin_norm'] = df['vin'].astype(str).str.strip().str.lower()
        found = df[df["vin_norm"].isin(target_vins)]
        
        print(f"\n--- VINs Reportados (Estado Actual del Sheet) ---")
        for idx, row in found.iterrows():
            print(f"VIN: {row['vin']}")
            # Mostrar todas las columnas que tengan 'fecha' o 'dias'
            cols = [c for c in df.columns if 'fecha' in c or 'dias' in c or 'timestamp' in c]
            for c in cols:
                print(f"  {c}: {row[c]}")
            print("-" * 30)

if __name__ == "__main__":
    analyze_27_dec()
