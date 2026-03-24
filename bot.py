import os
import time
import pandas as pd
import difflib
import gspread
from datetime import datetime, timedelta
from playwright.sync_api import sync_playwright
from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import HumanMessage
from google.oauth2.service_account import Credentials

# Cargar variables de entorno
load_dotenv()

# --- OBSERVACIONES ---

def format_observaciones_with_gemini(concat_pintura, concat_repuestos):
    """
    Usa Gemini 2.5 Flash Lite para formatear observaciones de pintura y repuestos.
    Retorna texto conciso, máximo 50 palabras.
    """
    try:
        # Si ambos están vacíos, retornar placeholder
        if not (concat_pintura or concat_repuestos):
            return "Reprogramación solicitada"
        
        # Construir prompt para Gemini
        prompt = f"""Eres un asistente experto en resumir observaciones de vehículos de forma concisa y clara.

DATOS DE ENTRADA:

CONCATENADO PINTURA:
{concat_pintura if concat_pintura else "N/A"}

CONCATENADO REPUESTOS:
{concat_repuestos if concat_repuestos else "N/A"}

INSTRUCCIONES:
- DEBES comenzar con "Se reprograma por"
- Resume las observaciones de forma natural y concisa
- Máximo 50 palabras
- Menciona las áreas/piezas afectadas de forma clara
- Si la validación es "Revisar", NO menciones "revisar" ni "se recomienda revisar"
  * Solo di "Se reprograma por observaciones de repuestos en [área]"
- Si la validación es "Solicitar garantía", "Proveedor externo", "Pintar", "Reparar", etc., SÍ menciona la acción específica
- Formato simple y profesional
- Sé breve y directo

EJEMPLOS:
Input: "PAÑOS | Puerta Del LH | Abll pta grumo, Techo externo | Moldura con manchas | Solicitar garantía"
Output: "Se reprograma por observaciones en puerta delantera izquierda con grumo y moldura de techo con manchas - Se solicitó garantía"

Input: "Asientos traseros | Manchas | Revisar, Cielo Raso | Sucio | Revisar"
Output: "Se reprograma por observaciones de repuestos en asientos traseros y cielo raso"

Input: "Luna puerta Del LH | Grumo | Proveedor externo"
Output: "Se reprograma por luna de puerta delantera izquierda con grumo de proveedor externo"

RESPONDE SOLO CON EL TEXTO RESUMIDO:"""

        # Inicializar modelo
        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            return "Reprogramación solicitada"
        
        llm = ChatGoogleGenerativeAI(
            model="gemini-2.5-flash-lite",
            google_api_key=api_key,
            temperature=0.3
        )
        
        # Enviar prompt
        msg = HumanMessage(content=prompt)
        response = llm.invoke([msg])

        result = response.content.strip()

        # Limitar a 50 palabras por seguridad
        words = result.split()
        if len(words) > 50:
            result = " ".join(words[:50]) + "..."

        return result if result else "Reprogramación solicitada"

    except Exception as e:
        print(f"Error en format_observaciones_with_gemini: {e}")
        return "Reprogramación solicitada"

# --- CONFIGURACION ---
def load_config():
    return {
        "CSV_URL": os.getenv("CSV_URL"),
        "HEADLESS": os.getenv("HEADLESS", "False").lower() == "true",
        "MONTHS_THRESHOLD": int(os.getenv("MONTHS_THRESHOLD", "3")),
        "USE_SPECIAL_LOCATIONS": os.getenv("USE_SPECIAL_LOCATIONS", "False").lower() == "true",
    }

# --- MAPEO DE COLUMNAS ---
COLUMN_MAP = {
    "vin": "vin",
    "marca": "marca",
    "modelo": "modelo",
    "concesionario": "concesionario_raw",
    "observación": "observacion",
    "observacion": "observacion",
    "ubicación": "ubicacion",
    "ubicacion": "ubicacion",
    "fecha planificada (sima)": "fecha_sima",
    "fecha planificada (esum)": "fecha_esum",
    "días": "dias",
    "dias": "dias",
    "dias-retraso-proceso": "dias_retraso_proceso",
    "dias-retraso-vari": "dias_retraso_vari",
    "status birrak": "status_birrak",
    "status_birrak": "status_birrak",
    "cuantos paños por vin": "panos",
    "cuantas revisiones por vin": "revisiones",
    "cuantas solicitudes de garantía por vin": "solicitudes_garantia",
    "concatenado repuestos": "conca_repuestos",
    "concatenado pintura": "conca_pintura",
    "concatenado_pintura": "conca_pintura",
}

REQUIRED_COLS = ["vin", "modelo", "concesionario_raw", "fecha_sima", "dias"]

# Texto de retraso Vari para agregar a observaciones
TEXTO_RETRASO_VARI = "Retraso en entrega de unidad – Vari"

# Lista hardcodeada de concesionarios válidos (extraída del dropdown real)
VALID_CONCESIONARIOS = [
    "Altos Andes",
    "AUTOCAMIONES DEL CENTRO S.A.C.",
    "AUTOMOTRIZ HUACHO VIP",
    "AUTOS DEL SUR S.A.C.",
    "AUTOSHOP CAJAMARCA",
    "AUTOSHOP PERU S.A.C.",
    "AUTOSHOP TRUJILLO",
    "AUTOTAXI SATELITAL S.A.C.",
    "Audi Surquillo",
    "Audi Derby",
    "CARPIO S.A.C.",
    "Cupra Surquillo",
    "Ducati",
    "EURO CAMIONES S.A.",
    "Euromotors",
    "FLOTAS VW",
    "GALI AUTOS S.A.C.",
    "GNECCO Y COMPAÑIA S.A",
    "HS TALLERES S.R.L.",
    "INTERAMERICANA NORTE S.A.C.",
    "INTERAMERICANA PIURA",
    "INTERAMERICANA TRUJILLO S.A.",
    "IWAGEN S.A.C.",
    "LIMAWAGEN CHORRILLOS",
    "PANDERO S.A. EAFC",
    "PERUMOTOR H.G. S.A.C.",
    "Porsche",
    "REVO MOTORS S.A.",
    "SAN BARTOLOME S.A.",
    "Seat Surquillo",
    "SUR MOTORS AREQUIPA",
    "SUR MOTORS ILO",
    "SUR MOTORS JULIACA",
    "VW San Borja",
    "VW San Miguel",
    "VW Camacho",
    "VW Surquillo",
    "WANKAMOTORS S.A.C.",
    "Mannucci Diesel S.A.C.",
    "Wigo",
    "International Camiones del Perú",
    "AION S.A.C",
    "EAFC MAQUISISTEMA S.A"
]

# Mapeo de palabras clave en observaciones -> Nombre exacto en desplegable
KEYWORD_MAPPING = {
    "revo": "REVO MOTORS S.A.",
    "limawagen": "LIMAWAGEN CHORRILLOS",
    "gacsa": "Wigo",
    "autoshop": "AUTOSHOP PERU S.A.C.",
    "molina": "VW Camacho",
    "camacho": "VW Camacho",
    "san luis": "VW San Borja",
    "san borja": "VW San Borja",
    "san miguel": "VW San Miguel",
    "surquillo": "VW Surquillo",
    "maqui": "EAFC MAQUISISTEMA S.A",
    "maquisistema": "EAFC MAQUISISTEMA S.A",
}

# Palabras a ignorar al buscar coincidencias inteligentes
STOP_WORDS = {"s.a.", "s.a.c.", "s.r.l.", "e.i.r.l.", "motors", "automotriz", "peru", "del", "y", "el", "la", "los", "las"}

# --- FUNCIONES DE TEXTO ---
def normalize_text(text):
    if not isinstance(text, str):
        return ""
    return text.lower().strip()

def normalize_col(col_name):
    return normalize_text(col_name)

# --- FERIADOS (días no hábiles para reprogramación) ---
# Lista de feriados que se deben saltar al calcular fechas de reprogramación
# Formato: (día, mes) - Se aplica a cualquier año
# Puedes agregar más feriados según sea necesario
FERIADOS_NO_HABILES = [
    (24, 12),  # Navidad
    (25, 12),  # Navidad
    (31, 12),  # Fin de año
    (1, 1),    # Año Nuevo
    (2, 1),    # 2 de Enero
    # Agregar más feriados aquí según sea necesario:
    (28, 7),   # Fiestas Patrias
    (29, 7),   # Fiestas Patrias
]

def is_feriado(fecha):
    """
    Verifica si una fecha es feriado.
    
    Args:
        fecha: date object
    
    Returns:
        True si es feriado, False si no
    """
    # Ahora comparamos (día, mes)
    return (fecha.day, fecha.month) in FERIADOS_NO_HABILES

def add_business_days(start_date, days_to_add):
    """
    Suma días hábiles a una fecha, saltando domingos y feriados.
    Sábado SÍ es hábil, solo domingo NO es hábil.
    Los feriados definidos en FERIADOS_NO_HABILES también se saltan.
    
    Args:
        start_date: Fecha inicial (date object)
        days_to_add: Número de días hábiles a sumar
    
    Returns:
        Fecha resultante (date object)
    """
    if days_to_add <= 0:
        return start_date
    
    current_date = start_date
    days_added = 0
    
    while days_added < days_to_add:
        current_date += timedelta(days=1)
        # Si NO es domingo (weekday 6) Y NO es feriado, cuenta como día hábil
        if current_date.weekday() != 6 and not is_feriado(current_date):
            days_added += 1
    
    return current_date

def clean_keywords(text: str) -> set:
    """Extrae palabras clave unicas y limpias de un texto."""
    norm = normalize_text(text)
    words = set()
    for w in norm.split():
        w_clean = "".join(ch for ch in w if ch.isalnum())
        if len(w_clean) > 2 and w_clean not in STOP_WORDS:
            words.add(w_clean)
    return words

def find_option_in_text(text: str, options: list) -> str:
    """Busca si alguna opcion (o sus palabras clave) esta presente en el texto."""
    if not text or not options:
        return None
    
    text_norm = normalize_text(text)
    
    # 1. Busqueda exacta de la opcion completa (normalizada)
    for opt in options:
        if normalize_text(opt) in text_norm:
            return opt
            
    # 2. Busqueda por palabras clave significativas
    best_match = None
    max_matches = 0
    
    text_keywords = clean_keywords(text)
    
    for opt in options:
        opt_keywords = clean_keywords(opt)
        if not opt_keywords:
            continue
            
        # Cuantas palabras clave de la opcion estan en el texto?
        matches = len(text_keywords.intersection(opt_keywords))
        
        if matches > 0 and matches == len(opt_keywords):
            # Preferir la coincidencia con mas palabras (mas especifica)
            if matches > max_matches:
                max_matches = matches
                best_match = opt
                
    return best_match

# --- DATASET ---

# URL del Google Sheet principal (REPROGRAMACIONES_CONTANDO_RETRASO_BIRRAK)
MAIN_SHEET_URL = "https://docs.google.com/spreadsheets/d/15nEl-SJ1K6WqgPZikTLwQVaahTTEErZw_V13aLtBB9E/edit?pli=1&gid=256672642#gid=256672642"
MAIN_SHEET_NAME = "REPROGRAMACIONES_CONTANDO_RETRASO_BIRRAK"

def read_dataset_from_sheets():
    """
    Lee el dataset principal desde Google Sheets (hoja REPROGRAMACIONES_CONTANDO_RETRASO_BIRRAK).
    Retorna DataFrame con los datos.
    """
    try:
        print(f"Descargando datos desde Google Sheets: {MAIN_SHEET_NAME}...")
        
        # Autenticar con service account
        SCOPES = ['https://www.googleapis.com/auth/spreadsheets.readonly']
        creds = Credentials.from_service_account_file('secrets/sa.json', scopes=SCOPES)
        client = gspread.authorize(creds)
        
        # Abrir el sheet
        sheet = client.open_by_url(MAIN_SHEET_URL)
        
        # Buscar la hoja por nombre
        worksheet = None
        for ws in sheet.worksheets():
            if MAIN_SHEET_NAME in ws.title or ws.title == MAIN_SHEET_NAME:
                worksheet = ws
                break
        
        if not worksheet:
            # Intentar con gid
            worksheet = sheet.get_worksheet_by_id(256672642)
        
        if not worksheet:
            print(f"ERROR: No se encontró la hoja {MAIN_SHEET_NAME}")
            return None
        
        # Obtener todos los registros
        records = worksheet.get_all_records()
        
        if not records:
            print("No hay datos en la hoja")
            return None
        
        # Convertir a DataFrame
        df = pd.DataFrame(records)
        
        print(f"Se descargaron {len(df)} registros de {MAIN_SHEET_NAME}")
        
        # Guardar copia local
        df.to_csv("datos_programacion.csv", index=False)
        print("Copia guardada en datos_programacion.csv")
        
        return df
        
    except FileNotFoundError:
        print("ERROR: No se encontró secrets/sa.json")
        return None
    except Exception as e:
        print(f"ERROR al descargar desde Google Sheets: {e}")
        return None

def read_dataset(url):
    """Legacy: Lee dataset desde URL CSV (mantener por compatibilidad)."""
    print(f"Descargando CSV desde: {url}")
    try:
        df = pd.read_csv(url)
        print(f"CSV descargado ({len(df)} filas), copia en datos_programacion.csv")
        df.to_csv("datos_programacion.csv", index=False)
        return df
    except Exception as e:
        print(f"Error leyendo CSV: {e}")
        return None

def prepare_dataset(df: pd.DataFrame, requested_vins=None) -> pd.DataFrame:
    """
    Prepara el dataset aplicando los filtros iniciales:
    - fecha_sima no vacío
    - ubicación no sea LISTOS-REVISADO, '-', o vacío o despacho
    - VIN debe existir (no vacío)
    - DIAS > 0
    """
    def is_bad_value(val: str) -> bool:
        norm = normalize_text(val)
        return norm in {"-", "- -", "--", ""} 
    
    def is_bad_ubicacion(val: str) -> bool:
        """Verifica si la ubicación es inválida (vacía, guión, LISTOS-REVISADO, o DESPACHO)."""
        norm = normalize_text(val)
        # Vacío o guiones
        if norm in {"-", "- -", "--", ""}:
            return True
        # LISTOS - REVISADO
        if "listos" in norm and "revisado" in norm:
            return True
        # DESPACHO
        if "despacho" in norm:
            return True
        return False

    # Renomar columnas usando el mapa normalizado
    rename_map = {}
    for col in df.columns:
        key = normalize_col(col)
        if key in COLUMN_MAP:
            rename_map[col] = COLUMN_MAP[key]
    df = df.rename(columns=rename_map)

    # Validar columnas requeridas
    missing = [c for c in REQUIRED_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"Faltan columnas requeridas en el CSV: {missing}")

    # Tipos y normalizacion
    df["vin"] = df["vin"].astype(str).str.strip()
    df["modelo"] = df["modelo"].astype(str).str.strip()
    df["concesionario_raw"] = df["concesionario_raw"].astype(str).str.strip()
    df["observacion"] = df["observacion"].fillna("").astype(str)
    
    if "ubicacion" in df.columns:
        df["ubicacion"] = df["ubicacion"].fillna("").astype(str).str.strip()
    else:
        df["ubicacion"] = ""

    if "conca_repuestos" in df.columns:
        df["conca_repuestos"] = df["conca_repuestos"].fillna("").astype(str)
    else:
        df["conca_repuestos"] = ""
    
    if "conca_pintura" in df.columns:
        df["conca_pintura"] = df["conca_pintura"].fillna("").astype(str)
    else:
        df["conca_pintura"] = ""

    df["panos"] = pd.to_numeric(df["panos"], errors="coerce").fillna(0) if "panos" in df.columns else 0
    df["revisiones"] = pd.to_numeric(df["revisiones"], errors="coerce").fillna(0) if "revisiones" in df.columns else 0
    df["dias"] = pd.to_numeric(df["dias"], errors="coerce").fillna(0).astype(int) if "dias" in df.columns else 0
    
    # Nuevos campos de retraso (pueden no existir en fuentes de datos antiguas)
    if "dias_retraso_proceso" in df.columns:
        df["dias_retraso_proceso"] = pd.to_numeric(df["dias_retraso_proceso"], errors="coerce").fillna(0).astype(int)
    else:
        df["dias_retraso_proceso"] = 0
    
    if "dias_retraso_vari" in df.columns:
        df["dias_retraso_vari"] = pd.to_numeric(df["dias_retraso_vari"], errors="coerce").fillna(0).astype(int)
    else:
        df["dias_retraso_vari"] = 0
    
    # Campo STATUS BIRRAK (nuevo)
    if "status_birrak" in df.columns:
        df["status_birrak"] = df["status_birrak"].fillna("").astype(str).str.strip()
    else:
        df["status_birrak"] = ""

    # Forzar formato dia-mes-año (DD-MM-YY o DD-MM-YYYY)
    df["fecha_sima_dt"] = pd.to_datetime(df["fecha_sima"], dayfirst=True, errors="coerce").dt.date
    
    # fecha_esum puede no existir en el nuevo sheet
    if "fecha_esum" in df.columns:
        df["fecha_esum_dt"] = pd.to_datetime(df["fecha_esum"], dayfirst=True, errors="coerce").dt.date
    else:
        df["fecha_esum_dt"] = None

    original = len(df)
    today = datetime.now().date()
    
    # Registrar VINs excluidos
    exclusions = []

    # NUEVO FILTRO INICIAL:
    # - fecha_sima no vacío (puede ser < hoy, se ajustará después)
    # - VIN no vacío
    # - DIAS > 0
    # - Ubicación válida (no vacía, no guión, no LISTOS-REVISADO)
    
    valid_indices = []
    
    for idx, row in df.iterrows():
        vin = row["vin"]
        reasons = []
        
        # Check 1: VIN válido (no vacío)
        if is_bad_value(vin):
            reasons.append("VIN vacío o inválido")
            
        # Check 2: Fecha SIMA válida (no vacía)
        if pd.isna(row["fecha_sima_dt"]):
            reasons.append("Fecha SIMA vacía o inválida")
            
        # Check 3: Dias > 0
        if row["dias"] <= 0:
            reasons.append(f"Dias invalido (dias={row['dias']})")
            
        # Check 4: Ubicación válida
        ubicacion = row.get("ubicacion", "")
        if is_bad_ubicacion(ubicacion):
            reasons.append(f"Ubicacion invalida: '{ubicacion}'")
        
        if reasons:
            # Este VIN no pasa los filtros iniciales
            if not is_bad_value(vin):  # Solo registrar si el VIN existe
                exclusions.append(f"{vin}: {', '.join(reasons)}")
        else:
            # Este VIN pasa todos los filtros iniciales
            valid_indices.append(idx)
    
    # Escribir exclusiones a archivo
    if exclusions:
        with open("vins_observados.txt", "w", encoding="utf-8") as f:
            f.write(f"VINs excluidos por no cumplir filtros iniciales:\n")
            f.write(f"Total: {len(exclusions)}\n\n")
            for exc in exclusions:
                f.write(exc + "\n")
            
            # Si hay VINs solicitados, agregar sección especial
            if requested_vins:
                requested_exclusions = [exc for exc in exclusions if any(vin in exc for vin in requested_vins)]
                if requested_exclusions:
                    f.write(f"\n{'='*50}\n")
                    f.write(f"=== VINs SOLICITADOS EXCLUIDOS ===\n")
                    f.write(f"{'='*50}\n\n")
                    for exc in requested_exclusions:
                        f.write(exc + "\n")
        
        print(f"Se registraron {len(exclusions)} VINs excluidos en vins_observados.txt")
    
    # Crear DataFrame final solo con los válidos
    df_valid = df.loc[valid_indices].copy()
    
    after_filter = len(df_valid)
    print(f"Filtrado inicial: {original} -> válidos: {after_filter} filas")

    if df_valid.empty:
        print("No hay filas válidas después del filtrado inicial")
        stats = {"original": original, "filtradas": 0}
        return pd.DataFrame(), stats

    # FILTRO ADICIONAL: Fecha SIMA no puede estar vencida hace más de 2 días
    # EXCEPCIÓN: Si hay VINs específicos (modo TEST), permitir cualquier fecha
    if not requested_vins:
        limite_fecha = today - timedelta(days=2)
        vencidos_indices = df_valid[df_valid["fecha_sima_dt"] < limite_fecha].index
        
        if len(vencidos_indices) > 0:
            vins_vencidos = df_valid.loc[vencidos_indices, "vin"].tolist()
            print(f"⚠️  Excluidos {len(vins_vencidos)} VINs con fecha SIMA vencida hace >2 días (usar modo TEST con VIN específico para forzar)")
            
            # Registrar en archivo de exclusiones
            with open("vins_observados.txt", "a", encoding="utf-8") as f:
                f.write(f"\n{'='*50}\n")
                f.write(f"VINs con FECHA SIMA VENCIDA (>2 días):\n")
                f.write(f"Total: {len(vins_vencidos)}\n\n")
                for vin in vins_vencidos:
                    fecha = df_valid.loc[df_valid["vin"] == vin, "fecha_sima_dt"].iloc[0]
                    dias_vencido = (today - fecha).days
                    f.write(f"{vin}: Fecha SIMA {fecha} (vencida hace {dias_vencido} días)\n")
            
            # Registrar en archivo de ALERTAS DE FECHA VENCIDA (archivo separado)
            import csv
            alertas_file = "vins_alerta_fecha_vencida.csv"
            file_exists = os.path.exists(alertas_file)
            
            with open(alertas_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                if not file_exists:
                    writer.writerow(["vin", "modelo", "color", "fecha_sima", "dias_vencido", "dias_vari", "reason", "fecha_registro"])
                
                for vin in vins_vencidos:
                    row_data = df_valid.loc[df_valid["vin"] == vin].iloc[0]
                    fecha = row_data["fecha_sima_dt"]
                    dias_vencido = (today - fecha).days
                    modelo = row_data.get("modelo", "N/A")
                    color = row_data.get("color", "N/A")
                    dias_vari = row_data.get("dias_retraso_vari", 0)
                    
                    writer.writerow([
                        vin[:17],
                        modelo,
                        color,
                        fecha.strftime("%Y-%m-%d"),
                        dias_vencido,
                        dias_vari,
                        f"Fecha SIMA vencida hace {dias_vencido} días - Requiere intervención manual",
                        datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    ])
            
            print(f"✅ {len(vins_vencidos)} VINs agregados a vins_alerta_fecha_vencida.csv")
            
            # Excluir del DataFrame
            df_valid = df_valid.drop(vencidos_indices)
            after_filter = len(df_valid)
    
    stats = {"original": original, "filtradas": after_filter}
    return df_valid.reset_index(drop=True), stats


def _parse_sheet_date(record: dict):
    """
    Extrae la fecha de la columna 'Fecha de Registro' (sheet reprogramaciones exitosas) y la convierte a date.
    Busca múltiples variantes del nombre de columna.
    """
    # Buscar la columna de fecha con diferentes nombres posibles
    raw = None
    for key in record.keys():
        key_lower = key.lower().strip()
        if "fecha" in key_lower and "registro" in key_lower:
            raw = record.get(key)
            break
    
    # Fallback a nombres exactos
    if raw is None:
        raw = record.get("Fecha de Registro") or record.get("fecha de registro") or record.get("Fecha de registro")
    
    if raw is None or raw == "":
        return None
    try:
        parsed = pd.to_datetime(raw, dayfirst=True, errors="coerce")
        if pd.notna(parsed):
            return parsed.date()
    except Exception:
        return None
    return None

def _has_vari_text(observacion: str) -> bool:
    """
    Verifica si la observación contiene texto relacionado con retraso Vari.
    Busca: "Retraso en entrega de unidad – Vari" o "Unidad entregado fuera de tiempo"
    """
    if not observacion:
        return False
    obs_lower = observacion.lower()
    # Buscar variantes del texto de retraso Vari
    if "retraso en entrega de unidad" in obs_lower and "vari" in obs_lower:
        return True
    if "unidad entregado fuera de tiempo" in obs_lower:
        return True
    if "unidad entregada fuera de tiempo" in obs_lower:  # Variante con género
        return True
    return False

def _has_only_vari_text(observacion: str) -> bool:
    """
    Verifica si la observación es EXACTAMENTE el texto de solo Vari.
    Solo retorna True si coincide exactamente con: "Reprogramación solicitada. Retraso en entrega de unidad – Vari"
    """
    if not observacion:
        return False
    
    # Texto exacto que indica SOLO Vari (sin proceso)
    SOLO_VARI_EXACT = "Reprogramación solicitada. Retraso en entrega de unidad – Vari"
    
    # Comparación exacta (con strip para limpiar espacios)
    return observacion.strip() == SOLO_VARI_EXACT

def _is_demora_pendiente(status_birrak: str) -> bool:
    """
    Verifica si el STATUS BIRRAK indica que está en demora pero NO entregado.
    - 'Demora' -> True (pendiente de entrega, se puede reprogramar)
    - 'Entregado a Tiempo', 'Entregado con Demora', 'N/A', vacío -> False (ya entregado o sin info)
    """
    if not status_birrak:
        return False
    
    status_lower = status_birrak.lower().strip()
    
    # Si contiene 'entregad' (entregado/entregada) -> ya fue entregado, no es demora pendiente
    if 'entregad' in status_lower:
        return False
    
    # Si es N/A o vacío -> lógica normal (no es demora pendiente)
    if status_lower in ['n/a', 'na', '-', '']:
        return False
    
    # Si contiene 'demora' pero NO 'entregad' -> está en demora pendiente
    if 'demora' in status_lower:
        return True
    
    return False

def _calculate_business_days_between(start_date, end_date):
    """
    Calcula los días hábiles entre dos fechas (excluyendo domingos).
    Retorna 0 si las fechas son inválidas o end_date <= start_date.
    """
    if not start_date or not end_date:
        return 0
    if end_date <= start_date:
        return 0
    
    days = 0
    current = start_date
    while current < end_date:
        current += timedelta(days=1)
        # Contar solo si NO es domingo
        if current.weekday() != 6:
            days += 1
    return days

def get_processed_vins_from_sheets():
    """
    Descarga el listado de VINs ya procesados desde Google Sheets.
    Retorna un dict {vin_17: {"fecha": date|None, "observacion": str, "tiene_vari": bool, "dias_reprogramados_vari": int}}
    """
    try:
        print("Descargando VINs ya procesados desde Google Sheets...")

        # Autenticar con service account
        SCOPES = ['https://www.googleapis.com/auth/spreadsheets.readonly']
        creds = Credentials.from_service_account_file('secrets/sa.json', scopes=SCOPES)
        client = gspread.authorize(creds)

        # Abrir el sheet de reprogramaciones exitosas
        SHEET_URL = "https://docs.google.com/spreadsheets/d/1ZQK3WWW6nWArZcfyoGSXnu1-1J_iry1Ko3pXMuVBgOg/edit?gid=202490678#gid=202490678"
        sheet = client.open_by_url(SHEET_URL)
        worksheet = sheet.get_worksheet(0)  # Primera hoja

        # Obtener todos los registros
        records = worksheet.get_all_records()

        # Extraer VINs con su información completa
        processed_vins = {}
        for record in records:
            vin = str(record.get("Chasis", "")).strip()
            if not vin:
                continue
            
            fecha_registro = _parse_sheet_date(record)
            
            # Parsear Fecha Inicial (la fecha desde la que se reprogramó)
            fecha_inicial_raw = record.get("Fecha Inicial", "") or record.get("fecha inicial", "") or record.get("Fecha inicial", "")
            fecha_inicial = None
            if fecha_inicial_raw:
                try:
                    parsed = pd.to_datetime(fecha_inicial_raw, dayfirst=True, errors="coerce")
                    if pd.notna(parsed):
                        fecha_inicial = parsed.date()
                except Exception:
                    pass
            
            # Parsear Nueva Fecha (la fecha a la que se reprogramó)
            nueva_fecha_raw = record.get("Nueva Fecha", "") or record.get("nueva fecha", "")
            nueva_fecha = None
            if nueva_fecha_raw:
                try:
                    parsed = pd.to_datetime(nueva_fecha_raw, dayfirst=True, errors="coerce")
                    if pd.notna(parsed):
                        nueva_fecha = parsed.date()
                except Exception:
                    pass
            
            # Calcular días reprogramados (diferencia entre fecha inicial y nueva fecha)
            # Solo para registros con solo_vari, esto indica cuántos días ya se reprogramaron por Vari
            dias_reprogramados = _calculate_business_days_between(fecha_inicial, nueva_fecha)
            
            # Buscar columna de observaciones (puede variar el nombre)
            observacion = str(record.get("Observaciones", "") or record.get("observaciones", "") or record.get("Observación", "") or "")
            tiene_vari = _has_vari_text(observacion)
            
            vin_key = vin[:17]
            solo_vari = _has_only_vari_text(observacion)  # True si SOLO tiene texto Vari
            
            # Guardar días reprogramados solo si es solo_vari (relevante para cálculo diferencial)
            dias_reprogramados_vari = dias_reprogramados if solo_vari else 0
            
            # Si el VIN ya existe, aplicar lógica de priorización:
            # 1. Priorizar registros más completos (Vari + Proceso) sobre solo_vari
            # 2. Usar fecha de registro más reciente para desempatar
            if vin_key in processed_vins:
                existing = processed_vins[vin_key]
                existing_solo_vari = existing.get("solo_vari", False)
                existing_tiene_vari = existing.get("tiene_vari", False)
                existing_fecha = existing.get("fecha")
                
                # Determinar si el nuevo registro es "mejor" que el existente
                reemplazar = False
                
                # PRIORIDAD 1: Vari + Proceso completo es mejor que solo_vari
                if tiene_vari and not solo_vari and existing_solo_vari:
                    reemplazar = True
                    print(f"    → Actualizando {vin_key}: solo_vari → Vari+Proceso completo")
                
                # PRIORIDAD 2: Cualquier registro con Vari es mejor que sin Vari
                elif tiene_vari and not existing_tiene_vari:
                    reemplazar = True
                    print(f"    → Actualizando {vin_key}: sin Vari → con Vari")
                
                # PRIORIDAD 3: Entre dos solo_vari, acumular días y usar el más reciente
                elif solo_vari and existing_solo_vari:
                    # Acumular días reprogramados
                    existing["dias_reprogramados_vari"] = existing.get("dias_reprogramados_vari", 0) + dias_reprogramados_vari
                    # Actualizar nueva_fecha al más reciente
                    if nueva_fecha and (not existing.get("nueva_fecha") or nueva_fecha > existing["nueva_fecha"]):
                        existing["nueva_fecha"] = nueva_fecha
                    # Actualizar fecha de registro si es más reciente
                    if fecha_registro and (not existing_fecha or fecha_registro > existing_fecha):
                        existing["fecha"] = fecha_registro
                        existing["fecha_inicial"] = fecha_inicial
                        existing["observacion"] = observacion
                
                # PRIORIDAD 4: Entre dos registros completos, usar el más reciente
                elif tiene_vari and not solo_vari and existing_tiene_vari and not existing_solo_vari:
                    # Ambos tienen Vari + Proceso, usar el más reciente
                    if fecha_registro and existing_fecha and fecha_registro > existing_fecha:
                        reemplazar = True
                        print(f"    → Actualizando {vin_key}: registro más reciente")
                
                # Ejecutar reemplazo si es necesario
                if reemplazar:
                    processed_vins[vin_key] = {
                        "fecha": fecha_registro,
                        "fecha_inicial": fecha_inicial,
                        "nueva_fecha": nueva_fecha,
                        "observacion": observacion,
                        "tiene_vari": tiene_vari,
                        "solo_vari": solo_vari,
                        "dias_reprogramados_vari": dias_reprogramados_vari
                    }
            else:
                processed_vins[vin_key] = {
                    "fecha": fecha_registro,
                    "fecha_inicial": fecha_inicial,
                    "nueva_fecha": nueva_fecha,
                    "observacion": observacion,
                    "tiene_vari": tiene_vari,
                    "solo_vari": solo_vari,
                    "dias_reprogramados_vari": dias_reprogramados_vari
                }

        print(f"Se encontraron {len(processed_vins)} VINs ya procesados en Google Sheets")
        
        # Contar estadísticas
        con_vari = sum(1 for v in processed_vins.values() if v["tiene_vari"])
        solo_vari = sum(1 for v in processed_vins.values() if v.get("solo_vari", False))
        print(f"  - {con_vari} con texto de retraso Vari")
        print(f"  - {solo_vari} con SOLO texto Vari (sin pintura/repuestos)")
        
        return processed_vins

    except FileNotFoundError:
        print("ADVERTENCIA: No se encontró secrets/sa.json, continuando sin verificación de Google Sheets")
        return {}
    except Exception as e:
        print(f"ADVERTENCIA: Error al descargar de Google Sheets: {e}")
        print("Continuando sin verificación de Google Sheets")
        return {}

def is_reprogramming_old_enough(fecha_registro, months_threshold):
    """
    Determina si una reprogramación es lo suficientemente antigua (en meses).
    Si no hay fecha, devuelve False para evitar reprocesar sin información.
    """
    if not fecha_registro:
        return False

    try:
        months_threshold = int(months_threshold)
    except Exception:
        months_threshold = 3

    # Parsear strings a fecha si es necesario
    if isinstance(fecha_registro, str):
        fecha_registro = pd.to_datetime(fecha_registro, dayfirst=True, errors="coerce")
    if isinstance(fecha_registro, datetime):
        fecha_registro = fecha_registro.date()

    if pd.isna(fecha_registro):
        return False

    try:
        today = datetime.now().date()
        delta_days = (today - fecha_registro).days
        # Aproximación simple: 1 mes ~ 30 días
        return delta_days >= months_threshold * 30
    except Exception:
        return False

def get_forced_reprogramming_data():
    """
    Descarga datos de reprogramaciones forzadas desde Google Sheets.
    Retorna DataFrame con las columnas necesarias.
    """
    try:
        print("Descargando datos de REPROGRAMACIONES FORZADAS desde Google Sheets...")
        
        # Autenticar con service account
        SCOPES = ['https://www.googleapis.com/auth/spreadsheets.readonly']
        creds = Credentials.from_service_account_file('secrets/sa.json', scopes=SCOPES)
        client = gspread.authorize(creds)
        
        # Abrir el sheet
        SHEET_URL = "https://docs.google.com/spreadsheets/d/15nEl-SJ1K6WqgPZikTLwQVaahTTEErZw_V13aLtBB9E/edit?pli=1&gid=576663352#gid=576663352"
        sheet = client.open_by_url(SHEET_URL)
        
        # Buscar la hoja REPROGRAMACIONES_FORZADAS
        worksheet = None
        for ws in sheet.worksheets():
            if "REPROGRAMACIONES_FORZADAS" in ws.title.upper() or ws.title == "REPROGRAMACIONES_FORZADAS":
                worksheet = ws
                break
        
        if not worksheet:
            # Intentar con la hoja por gid
            worksheet = sheet.get_worksheet_by_id(576663352)
        
        if not worksheet:
            print("ADVERTENCIA: No se encontró la hoja REPROGRAMACIONES_FORZADAS")
            return None
        
        # Obtener todos los registros
        records = worksheet.get_all_records()
        
        if not records:
            print("No hay datos en REPROGRAMACIONES_FORZADAS")
            return None
        
        # Convertir a DataFrame
        df = pd.DataFrame(records)
        
        print(f"Se descargaron {len(df)} registros de REPROGRAMACIONES_FORZADAS")
        return df
        
    except FileNotFoundError:
        print("ERROR: No se encontró secrets/sa.json")
        return None
    except Exception as e:
        print(f"ERROR al descargar REPROGRAMACIONES_FORZADAS: {e}")
        return None

# --- LOGICA DE NEGOCIO ---
def best_label_match(raw_val, options, threshold=0.6):
    if not raw_val or not options:
        return None, 0.0
    
    # Normalizacion simple para match exacto
    raw_norm = normalize_text(raw_val)
    for opt in options:
        if normalize_text(opt) == raw_norm:
            return opt, 1.0
            
    # Fuzzy match basico (token overlap)
    best_opt = None
    best_score = 0.0
    
    raw_tokens = set(raw_norm.split())
    
    for opt in options:
        opt_norm = normalize_text(opt)
        opt_tokens = set(opt_norm.split())
        
        intersection = raw_tokens.intersection(opt_tokens)
        union = raw_tokens.union(opt_tokens)
        
        if not union:
            score = 0.0
        else:
            score = len(intersection) / len(union)
            
        if score > best_score:
            best_score = score
            best_opt = opt
            
    if best_score >= threshold:
        return best_opt, best_score
        
    return None, best_score

def choose_importador(modelo, raw_concesionario, observacion, options, precalc_result=None):
    # PRIORIDAD 1: Usar resultado de Gemini smart select
    # Usar las opciones del formulario si están disponibles, sino usar lista hardcodeada
    target_options = options if options else VALID_CONCESIONARIOS
    
    if precalc_result:
        importador_gemini, _, confidence, _ = precalc_result
    else:
        importador_gemini, _, confidence, _ = gemini_smart_select(modelo, raw_concesionario, observacion, target_options)
    if importador_gemini and confidence > 0.5:
        # Validar que sea Euromotors o Altos Andes
        if importador_gemini in ["Euromotors", "Altos Andes"]:
            match, score = best_label_match(importador_gemini, options, threshold=0.5)
            return match if match else importador_gemini
    
    # PRIORIDAD 2: Extracción directa del campo CONCESIONARIO del CSV
    raw_upper = raw_concesionario.upper()
    
    # Verificar si menciona Altos Andes
    if "ALTOS ANDES" in raw_upper:
        candidate = "Altos Andes"
    else:
        # Default es Euromotors
        candidate = "Euromotors"
        
    match, score = best_label_match(candidate, options, threshold=0.5)
    return match if match else candidate

def find_best_match_strict(candidate: str, options: list) -> str:
    """
    Busca una coincidencia estricta pero tolerante a:
    - Mayusculas/minusculas (aunque Gemini suele mandar bien)
    - Espacios extra
    - Puntos finales o en siglas (S.A. vs S.A)
    - Sufijos comunes como S.A.C. si el nucleo es igual
    """
    if not candidate:
        return None
        
    cand_norm = normalize_text(candidate).replace(".", "").replace(" ", "")
    
    # 1. Busqueda exacta (normalizada)
    for opt in options:
        opt_norm = normalize_text(opt).replace(".", "").replace(" ", "")
        if cand_norm == opt_norm:
            return opt
            
    # 2. Busqueda tolerante a sufijos (e.g. "Altos Andes S.A.C." vs "Altos Andes")
    # Si el candidato contiene la opcion (o viceversa) y la diferencia es solo "sac", "sa", "srl"
    for opt in options:
        opt_norm = normalize_text(opt).replace(".", "").replace(" ", "")
        
        # Check si cand_norm contiene opt_norm (Gemini agrego cosas)
        if opt_norm in cand_norm:
            remainder = cand_norm.replace(opt_norm, "")
            if remainder in ["sac", "sa", "srl", "eirl"]:
                return opt
                
        # Check si opt_norm contiene cand_norm (Gemini olvido cosas)
        if cand_norm in opt_norm:
            remainder = opt_norm.replace(cand_norm, "")
            if remainder in ["sac", "sa", "srl", "eirl"]:
                return opt
                
    return None

# --- GEMINI SMART SELECTOR ---
def gemini_smart_select(modelo, concesionario_csv, observacion, valid_concesionarios):
    """
    Usa Gemini 2.5 Flash Lite para elegir IMPORTADOR y CONCESIONARIO de forma inteligente.
    Devuelve: (importador, concesionario, confidence)
    """
    # Fallback a la lista completa si se pasa lista vacia
    if not valid_concesionarios:
        valid_concesionarios = VALID_CONCESIONARIOS
        
    try:
        # Verificar que haya API key
        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            return None, None, 0.0
        
        # Inicializar modelo
        llm = ChatGoogleGenerativeAI(
            model="gemini-2.5-flash-lite",
            google_api_key=api_key,
            temperature=0
        )
        
        # Crear prompt base
        valid_list_str = "\n".join(f"- {c}" for c in valid_concesionarios[:42])
        
        base_prompt = f"""Eres un experto en selección de concesionarios de vehículos en Perú.

DATOS DEL CSV:
- MODELO (campo CSV): "{modelo}"
- CONCESIONARIO (campo CSV): "{concesionario_csv}"
- OBSERVACIÓN: "{observacion}"

OPCIONES VÁLIDAS DE CONCESIONARIOS:
{valid_list_str}

REGLAS:
1. IMPORTADOR: Solo puede ser "Euromotors" o "Altos Andes"
   - Extrae del campo CONCESIONARIO (CSV)
   - Si es marca china (JETOUR,KYC,SOUEAST) → "Altos Andes"
   - Si tiene concesionario Altos Andes, el importador es Altos Andes
   - Cualquier otro es Euromotors

2. CONCESIONARIO: Debe ser UNA de las opciones válidas listadas arriba
   - PRIORIDAD 1: Busca en OBSERVACIÓN palabras como REVO, AUTOCAMIONES, VW, LIMAWAGEN, etc.
   - PRIORIDAD 2: Si no hay info en observación, usa el campo CONCESIONARIO del CSV
   - Ejemplos:
     * "VENTA REVO" → "REVO MOTORS S.A."
     * "AUTOCAMIONES" → "AUTOCAMIONES DEL CENTRO S.A.C."
     * "VW SAN MIGUEL" → "VW San Miguel"
     * "VW LA MOLINA" -> "VW Camacho"
     * "VW Surquillo" -> "VW Surquillo"
     * "GACSA" -> "Wigo"
     * "MAQUI" o "MAQUISISTEMA" → "EAFC MAQUISISTEMA S.A" (NO confundir con PANDERO S.A. EAFC)

IMPORTANTE: No confundas estos dos concesionarios diferentes:
- "PANDERO S.A. EAFC" - para ventas Pandero
- "EAFC MAQUISISTEMA S.A" - para ventas Maqui/Maquisistema

RESPONDE SOLO EN ESTE FORMATO (sin markdown ni explicaciones):
IMPORTADOR: <Euromotors o Altos Andes>
CONCESIONARIO: <nombre exacto de la lista>"""
        
        current_prompt = base_prompt
        
        for attempt in range(3):
            # Hacer llamada a Gemini
            response = llm.invoke([HumanMessage(content=current_prompt)])
            result = response.content.strip()
            
            # Guardar raw response para debug posterior
            raw_response = result
            
            # Parsear respuesta
            lines = result.split("\n")
            importador = None
            concesionario = None
            
            for line in lines:
                if line.startswith("IMPORTADOR:"):
                    importador = line.replace("IMPORTADOR:", "").strip()
                elif line.startswith("CONCESIONARIO:"):
                    concesionario = line.replace("CONCESIONARIO:", "").strip()
            
            # Verificar validez
            if importador and concesionario:
                # Validacion con helper estricto
                match = find_best_match_strict(concesionario, valid_concesionarios)
                if match:
                    return importador, match, 1.0, raw_response
                else:
                    # Fallo validacion
                    error_msg = f"\n\nERROR: El concesionario '{concesionario}' NO es valido. Debe ser EXACTAMENTE uno de la lista provista (copia y pega)."
                    
                    # Intentar dar una sugerencia
                    suggestions = difflib.get_close_matches(concesionario, valid_concesionarios, n=1, cutoff=0.4)
                    if suggestions:
                        error_msg += f"\nQuizas quisiste decir: {suggestions[0]}"
                        print(f"DEBUG: Suggestion added -> {suggestions[0]}")
                    else:
                        print(f"DEBUG: No suggestion found for '{concesionario}'")
                        
                    current_prompt += error_msg
            else:
                error_msg = "\n\nERROR: Formato de respuesta invalido. Asegurate de incluir IMPORTADOR: y CONCESIONARIO:"
                current_prompt += error_msg
                
        return None, None, 0.0, None
        
    except Exception as e:
        print(f"Error en Gemini smart select: {e}")
        return None, None, 0.0, None
def choose_concesionario(modelo, raw, observacion, options, precalc_result=None):
    # Usar las opciones del formulario si están disponibles, sino usar lista hardcodeada
    target_options = options if options else VALID_CONCESIONARIOS
    
    # PRIORIDAD 1: Gemini smart select
    if precalc_result:
        _, concesionario_gemini, confidence, _ = precalc_result
    else:
        _, concesionario_gemini, confidence, _ = gemini_smart_select(modelo, raw, observacion, target_options)
    if concesionario_gemini and confidence > 0.5:
        return concesionario_gemini, confidence
    
    # PRIORIDAD 2: Fuzzy match directo de OBSERVACIÓN
    if observacion and observacion.strip():
        match, score = best_label_match(observacion, target_options, threshold=0.3)
        if match and score > 0.3:
            return match, score
    
    # PRIORIDAD 3: FALLBACK - usar campo CONCESIONARIO del CSV
    if raw and raw.strip():
        raw_upper = raw.strip().upper()
        candidate = raw
        
        if "ALTOS ANDES" in raw_upper:
            candidate = "Altos Andes"
        elif "EUROMOTORS" in raw_upper:
            candidate = "Euromotors"
        
        match, score = best_label_match(candidate, target_options, threshold=0.5)
        if match:
            return match, score
    
    # Último recurso
    if target_options:
        return target_options[0], 0.0
    return raw, 0

def parse_repuestos(concat_str: str):
    """
    Parsea la cadena 'Seccion|X|Validacion'
    Retorna dict {seccion, validacion} o None
    """
    if not concat_str or "|" not in concat_str:
        return None
    parts = concat_str.split("|")
    if len(parts) >= 3:
        return {"seccion": parts[0].strip(), "validacion": parts[2].strip()}
    return None

def build_observaciones(row):
    panos = row.get("panos", 0)
    revisiones = row.get("revisiones", 0)
    concat = row.get("conca_repuestos", "")
    obs_src = str(row.get("observacion", "")).strip()

    reasons = []

    # 1. Pintura
    if panos and panos >= 2:
        reasons.append("'Observaciones en pintura'")

    # 2. Repuestos
    if (revisiones and revisiones > 0) or (concat and concat.strip()):
        parsed = parse_repuestos(concat)
        if parsed:
            reasons.append(f"'{parsed['validacion']}' en '{parsed['seccion']}'")
        else:
            reasons.append("'Observaciones de repuestos'")

    # 3. Observacion original del CSV
    # NOTA: El usuario solicito EXCLUIR completamente la columna observacion del texto final.
    # Se usa solo para logica de concesionario.
    pass

    if not reasons:
        return "Reprogramacion solicitada"

    if len(reasons) == 1:
        # Si solo hay una razon, devolverla directa (o con prefijo si es la original)
        r = reasons[0]
        return f"Se reprograma por {r}"

    # Si hay multiples razones, formato lista numerada
    lines = ["Se reprograma por:"]
    for idx, r in enumerate(reasons, 1):
        lines.append(f"{idx}. {r}")
    
    return "\n".join(lines)

def get_motivo_reprogramacion_checkboxes(row, observaciones_text=""):
    """
    Determina qué checkboxes marcar en 'Motivo Reprogramación' basándose en las observaciones.
    Retorna lista de valores a marcar: ['Pintura', 'Repuestos', 'Demora de Almacén', etc.]
    """
    panos = row.get("panos", 0)
    revisiones = row.get("revisiones", 0)
    concat = row.get("conca_repuestos", "")
    
    motivos = []
    
    # Pintura: si tiene 2 o más paños
    if panos and panos >= 2:
        motivos.append("Pintura")
    
    # Repuestos: si tiene revisiones o repuestos concatenados
    if (revisiones and revisiones > 0) or (concat and concat.strip()):
        motivos.append("Repuestos")
    
    # Demora de Almacén: si las observaciones contienen "Retraso en entrega"
    if "Retraso en entrega" in observaciones_text:
        motivos.append("Demora de Almacén")
    
    return motivos


def format_fecha(dt_obj):
    # Formato deseado: 24 Nov 2025
    # strftime %d %b %Y -> 24 Nov 2025 (depende locale, pero en ingles es Nov)
    return dt_obj.strftime("%d %b %Y")

def _first_nonempty(row, keys):
    """Devuelve el primer valor no vacío para las claves dadas en row, normalizado a str."""
    for key in keys:
        if key in row:
            val = row.get(key, "")
            if pd.isna(val):
                continue
            val = str(val).strip()
            if val:
                return val
    return ""

def compute_payload(row, conces_options=None, import_options=None, forced_razon=None, debug_observaciones=False, procesado_pero_texto_vari_faltante=False, nueva_fecha_procesado=None, procesado_solo_vari_ahora_proceso=False, reprogramar_vari_diferencial=False, dias_vari_a_reprogramar=None, usar_dias_proceso_diferencial=False, dias_proceso_a_usar=None, reutilizar_observaciones_anteriores=False, observaciones_anteriores="", forced_fecha_final=None, config=None):
    """
    Calcula el payload para llenar el formulario de reprogramación.
    
    Args:
        row: Fila del DataFrame con los datos del vehículo
        conces_options: Lista de concesionarios válidos
        import_options: Lista de importadores válidos
        forced_razon: Razón forzada para observaciones (override)
        debug_observaciones: Flag para debug de Gemini
        procesado_pero_texto_vari_faltante: True si es un VIN ya procesado que se reprocesa para agregar texto Vari
        nueva_fecha_procesado: Fecha a la que se reprogramó anteriormente (para calcular nueva fecha Vari)
        procesado_solo_vari_ahora_proceso: True si el VIN fue procesado solo con Vari y ahora tiene días proceso
        reprogramar_vari_diferencial: True si es reprogramación diferencial por STATUS BIRRAK='Demora'
        dias_vari_a_reprogramar: Días de Vari a reprogramar (diferencial o total)
        usar_dias_proceso_diferencial: True si se deben usar solo días de proceso (SIMA ya actualizó por Vari previo)
        dias_proceso_a_usar: Días de proceso a usar cuando es diferencial
        reutilizar_observaciones_anteriores: True si se deben reutilizar observaciones del registro anterior (sin llamar Gemini)
        observaciones_anteriores: Observaciones del registro anterior a reutilizar
        reutilizar_observaciones_anteriores: True si se deben reutilizar observaciones del registro anterior (sin llamar Gemini)
        observaciones_anteriores: Observaciones del registro anterior a reutilizar
        forced_fecha_final: Fecha final forzada (date object). Si se provee, ignora cálculos de días.
        config: Diccionario de configuración con flags como USE_SPECIAL_LOCATIONS
    """
    # Cargar config si no se proporciona
    if config is None:
        config = load_config()
    
    fecha_sima_dt = row["fecha_sima_dt"]
    today = datetime.now().date()
    
    # Obtener días de retraso Vari para agregar a observaciones
    dias_retraso_vari = int(row.get("dias_retraso_vari", 0))
    
    # Si se especificaron días a reprogramar (diferencial), usar esos
    if dias_vari_a_reprogramar is not None:
        dias_vari_efectivos = dias_vari_a_reprogramar
    else:
        dias_vari_efectivos = dias_retraso_vari
    
    # --- FECHA INICIAL: Siempre es Fecha SIMA (ajustada a HOY si es menor) ---
    if fecha_sima_dt < today:
        fecha_inicial_dt = today
        print(f"  [FECHA AJUSTADA] Fecha SIMA {fecha_sima_dt} < hoy -> usando {today}")
    else:
        fecha_inicial_dt = fecha_sima_dt
    
    # --- LÓGICA DE FECHAS (FORZADA O CALCULADA) ---
    dias = 0
    fecha_reprog_dt = None
    
    if forced_fecha_final:
        # --- LÓGICA FORZADA POR FECHA FINAL ---
        print(f"  [MODO FORZADO] Usando FECHA FINAL directa: {forced_fecha_final}")
        fecha_reprog_dt = forced_fecha_final
        
        # Validación básica: La fecha reprogramada no debería ser anterior a la inicial
        if fecha_reprog_dt < fecha_inicial_dt:
             print(f"WARNING: Fecha reprogramada forzada ({fecha_reprog_dt}) es MENOR que la fecha inicial ({fecha_inicial_dt}). Se usará igual.")
        
        # Calcular dias solo para referencia visual / logs
        dias = (fecha_reprog_dt - fecha_inicial_dt).days
        
    elif reprogramar_vari_diferencial and dias_vari_efectivos > 0:
        # --- LÓGICA ESPECIAL PARA REPROGRAMACIÓN DIFERENCIAL VARI (STATUS BIRRAK = Demora) ---
        # Nueva Fecha basada en la Nueva Fecha del sheet anterior + días diferenciales
        if nueva_fecha_procesado and nueva_fecha_procesado >= today:
            # Nueva Fecha del sheet >= HOY: Nueva Fecha reprog = Nueva Fecha sheet + días Vari diferenciales
            fecha_reprog_dt = add_business_days(nueva_fecha_procesado, dias_vari_efectivos)
            dias = dias_vari_efectivos
            print(f"  [VARI DIFERENCIAL] Nueva Fecha sheet ({nueva_fecha_procesado}) + {dias_vari_efectivos} días hábiles = {fecha_reprog_dt}")
        else:
            # Nueva Fecha del sheet < HOY o no existe: Nueva Fecha reprog = HOY + días Vari diferenciales
            fecha_reprog_dt = add_business_days(today, dias_vari_efectivos)
            dias = dias_vari_efectivos
            fecha_txt = nueva_fecha_procesado.strftime('%d/%m/%Y') if nueva_fecha_procesado else 'N/A'
            print(f"  [VARI DIFERENCIAL] Nueva Fecha sheet ({fecha_txt}) < HOY -> HOY + {dias_vari_efectivos} días hábiles = {fecha_reprog_dt}")
    # --- LÓGICA ESPECIAL PARA REPROCESO VARI ---
    # Si es un VIN ya procesado sin texto Vari, calcular Nueva Fecha basada en Nueva Fecha del sheet
    elif procesado_pero_texto_vari_faltante and dias_retraso_vari > 0:
        if nueva_fecha_procesado and nueva_fecha_procesado >= today:
            # Nueva Fecha del sheet >= HOY: Nueva Fecha reprog = Nueva Fecha sheet + días Vari (hábiles)
            fecha_reprog_dt = add_business_days(nueva_fecha_procesado, dias_retraso_vari)
            dias = (fecha_reprog_dt - fecha_inicial_dt).days  # Para mostrar en debug
            print(f"  [VARI REPROCESO] Nueva Fecha sheet ({nueva_fecha_procesado}) + {dias_retraso_vari} días hábiles = {fecha_reprog_dt}")
        else:
            # Nueva Fecha del sheet < HOY o no existe: Nueva Fecha reprog = HOY + días Vari (hábiles)
            fecha_reprog_dt = add_business_days(today, dias_retraso_vari)
            dias = (fecha_reprog_dt - fecha_inicial_dt).days  # Para mostrar en debug
            fecha_txt = nueva_fecha_procesado.strftime('%d/%m/%Y') if nueva_fecha_procesado else 'N/A'
            print(f"  [VARI REPROCESO] Nueva Fecha sheet ({fecha_txt}) < HOY -> HOY + {dias_retraso_vari} días hábiles = {fecha_reprog_dt}")
    else:
        # --- LÓGICA NORMAL ---
        # Por defecto usar DIAS (el total que incluye todo: repuestos, pintura, vari)
        dias = int(row.get("dias", 0))
        
        # --- LÓGICA DIFERENCIAL PROCESO ---
        # Si el VIN tenía solo Vari y SIMA ya actualizó la fecha, usar solo días de proceso
        if usar_dias_proceso_diferencial and dias_proceso_a_usar is not None:
            dias = dias_proceso_a_usar
            print(f"  [PROCESO DIFERENCIAL] Usando solo días proceso: {dias} (SIMA ya actualizó por Vari)")
    
        # --- LÓGICA ESPECIAL: Sobreescribir días según ubicación (si está habilitado) ---
        if config.get("USE_SPECIAL_LOCATIONS", False):
            # Para ubicaciones avanzadas en el proceso, usar días fijos en lugar del CSV
            UBICACIONES_DIAS_ESPECIALES = [
                "zona de espera acondicionado",
                "acondicionado",
                "zona de espera control de calidad",
                "control de calidad",
                "despacho",
                "listos",  # Solo "LISTOS" a secas, no "LISTOS - REVISADO"
            ]
            
            ubicacion_norm = normalize_text(row.get("ubicacion", ""))
            
            # Verificar si la ubicación está en la lista especial
            # Nota: "listos" debe ser exacto, no incluir "listos - revisado"
            ubicacion_es_especial = False
            for ubi_especial in UBICACIONES_DIAS_ESPECIALES:
                if ubi_especial == "listos":
                    # Para "listos", debe ser exacto (no contener "revisado")
                    if ubicacion_norm == "listos" or (ubicacion_norm.startswith("listos") and "revisado" not in ubicacion_norm):
                        ubicacion_es_especial = True
                        break
                elif ubi_especial in ubicacion_norm:
                    ubicacion_es_especial = True
                    break
            
            if ubicacion_es_especial:
                # Si fecha inicial es HOY -> 2 días, sino -> 1 día
                if fecha_inicial_dt == today:
                    dias = 2
                    print(f"  [UBICACIÓN ESPECIAL] '{row.get('ubicacion', '')}' + Fecha=HOY -> días=2")
                else:
                    dias = 1
                    print(f"  [UBICACIÓN ESPECIAL] '{row.get('ubicacion', '')}' + Fecha≠HOY -> días=1")
        
        # Fecha reprogramada: sumando dias hábiles a la fecha inicial (saltando domingos)
        fecha_reprog_dt = add_business_days(fecha_inicial_dt, dias)
        
        # --- SAFETY CAP: Evitar saltos absurdos (ej. Dic -> Feb) ---
        # Si la fecha reprogramada es mayor a hoy + 45 días, algo está mal con los inputs
        limite_seguridad = today + timedelta(days=45)
        
        if fecha_reprog_dt > limite_seguridad:
            print(f"ALERTA: Fecha reprogramada {fecha_reprog_dt} excede límite de seguridad ({limite_seguridad}).")
            print(f"   Días solicitados: {dias} (posible error en Excel). Ajustando al límite de seguridad...")
            
            # Ajustar al límite de seguridad
            fecha_reprog_dt = limite_seguridad
            
            # Recalcular días aproximados solo para log
            dias_ajustados = (fecha_reprog_dt - fecha_inicial_dt).days
            print(f"   Fecha ajustada: {fecha_reprog_dt} (aprox {dias_ajustados} días)")

    # Llamada UNICA a Gemini para concesionario/importador
    gemini_result = gemini_smart_select(row["modelo"], row["concesionario_raw"], row["observacion"], conces_options or [])
    gemini_raw_response = gemini_result[3] if gemini_result and len(gemini_result) > 3 else None

    concesionario_label, conces_score = choose_concesionario(row["modelo"], row["concesionario_raw"], row["observacion"], conces_options or [], precalc_result=gemini_result[:3])
    importador_label = choose_importador(row["modelo"], row["concesionario_raw"], row["observacion"], import_options or [], precalc_result=gemini_result[:3])

    # Determinar observaciones
    dias_retraso_proceso = int(row.get("dias_retraso_proceso", 0))
    
    if forced_razon:
        observaciones = forced_razon
    elif reutilizar_observaciones_anteriores and observaciones_anteriores:
        # CRÍTICO: Reutilizar observaciones del registro anterior sin llamar a Gemini
        # Esto evita duplicados innecesarios cuando solo cambian los días Vari
        observaciones = observaciones_anteriores
        print(f"  [OBS] Reutilizando observaciones del registro anterior (sin Gemini)")
    else:
        # Obtener CONCATENADO PINTURA y CONCATENADO REPUESTOS
        concat_pintura = _first_nonempty(row, ["conca_pintura", "concatenado_pintura", "concatenado pintura"])
        concat_repuestos = _first_nonempty(row, ["conca_repuestos", "concatenado_repuestos", "concatenado repuestos"])

        if debug_observaciones:
            print(f"[DEBUG Gemini] VIN {row.get('vin','')} | Pintura: '{concat_pintura}' | Repuestos: '{concat_repuestos}'")

        # --- LÓGICA DE OBSERVACIONES ---
        # Si es reproceso SOLO para agregar Vari (sin días proceso) o es reprogramación diferencial Vari, NO usar observaciones de Gemini
        # Solo poner texto Vari
        if (procesado_pero_texto_vari_faltante and dias_retraso_proceso <= 0) or reprogramar_vari_diferencial:
            # Solo agregar texto Vari, sin llamar a Gemini para observaciones
            observaciones = TEXTO_RETRASO_VARI
            if reprogramar_vari_diferencial:
                print(f"  [OBS] Vari diferencial ({dias_vari_efectivos}d) -> '{observaciones}'")
            else:
                print(f"  [OBS] Solo Vari (sin proceso) -> '{observaciones}'")
        else:
            # Flujo normal: usar Gemini para formatear observaciones
            observaciones = format_observaciones_with_gemini(concat_pintura, concat_repuestos)
            
            # --- LÓGICA DE RETRASO VARI ---
            # Agregar texto Vari si: tiene días de retraso Vari O si es reproceso de VIN sin Vari
            if dias_retraso_vari > 0 or procesado_pero_texto_vari_faltante:
                # Agregar el texto de retraso Vari al final
                if observaciones and not observaciones.endswith("."):
                    observaciones += ". "
                elif observaciones:
                    observaciones += " "
                observaciones += TEXTO_RETRASO_VARI
    
    return {
        "vin": row["vin"][:17],  # Truncar a 17 caracteres
        "modelo": row["modelo"],
        "importador": importador_label,
        "concesionario": concesionario_label,
        "concesionario_score": conces_score,
        "fecha_inicial_dt": fecha_inicial_dt,
        "fecha_reprog_dt": fecha_reprog_dt,
        "fecha_inicial": format_fecha(fecha_inicial_dt),
        "fecha_reprogramada": format_fecha(fecha_reprog_dt),
        "observaciones": observaciones,
        "motivos_reprogramacion": get_motivo_reprogramacion_checkboxes(row, observaciones),
        "dias": dias,
        "dias_retraso_vari": dias_retraso_vari,
        "dias_vari_efectivos": dias_vari_efectivos if dias_vari_a_reprogramar is not None else dias_retraso_vari,
        "procesado_pero_texto_vari_faltante": procesado_pero_texto_vari_faltante,
        "reprogramar_vari_diferencial": reprogramar_vari_diferencial,
        "panos": row.get("panos", 0),  # Útil para debugging
        "revisiones": row.get("revisiones", 0),  # Útil para debugging
        "gemini_raw_response": gemini_raw_response,  # Para debug
    }

# --- CORE LOGIC ---

def verify_and_retry_missing(expected_vins, marcas, max_retries=2):
    """
    Verifica si todos los VINs esperados fueron procesados correctamente en Google Sheets.
    Si faltan, intenta reprocesarlos hasta max_retries veces.
    """
    print(f"\n--- Verificando procesamiento en Google Sheets (Max reintentos: {max_retries}) ---")
    
    for retry in range(max_retries):
        # Descargar sheet actualizado
        processed_data = get_processed_vins_from_sheets()
        if isinstance(processed_data, dict):
            processed_vins = set(processed_data.keys())
        else:
            processed_vins = set(processed_data)
        
        # Identificar faltantes
        # Nota: expected_vins son los VINs completos (17 chars)
        missing = [v for v in expected_vins if v[:17] not in processed_vins]
        
        if not missing:
            print("✓ Todos los VINs fueron procesados correctamente y verificados en Google Sheets.")
            return
        
        print(f"ALERTA: Faltan {len(missing)} VINs por aparecer en el sheet.")
        print(f"Reintento {retry+1}/{max_retries} para los faltantes...")
        
        # Ejecutar reprogramación solo para los faltantes
        # Llamada recursiva con max_retries=0 para evitar bucle infinito en reintentos
        run_reprogramming(marcas=marcas, specific_vins=missing, is_retry=True)
        
        # Esperar un momento antes de verificar de nuevo
        if retry < max_retries - 1:
            print("Esperando 30 segundos para propagación en Sheets...")
            time.sleep(30)

def run_reprogramming(marcas=None, specific_vins=None, is_retry=False):
    """
    Función principal para ejecutar el job de reprogramación.
    Puede ser llamada desde CLI (run) o desde API.
    
    NUEVA LÓGICA:
    - Lee datos desde Google Sheets (REPROGRAMACIONES_CONTANDO_RETRASO_BIRRAK)
    - Filtro inicial: fecha_sima válida, ubicación válida, VIN existe, DIAS > 0
    - Si VIN ya procesado pero SIN texto Vari -> reprogramar solo por DIAS-RETRASO-VARI
    - Si VIN nuevo y DIAS-RETRASO-VARI > 0 -> agregar texto Vari a observaciones
    
    Args:
        marcas: Lista de strings con las marcas a filtrar (e.g. ["VW", "AUDI"])
        specific_vins: Lista de VINs específicos
        is_retry: Flag para indicar si es un reintento
    """
    cfg = load_config()
    marcas_str = ", ".join(marcas) if marcas else "Todas"
    print(f"\nIniciando job de reprogramación (Marcas: {marcas_str}, VINs específicos: {len(specific_vins) if specific_vins else 0})")
    
    # 1. Leer datos desde Google Sheets
    df_raw = read_dataset_from_sheets()
    if df_raw is None:
        print("Error al cargar dataset desde Google Sheets.")
        return

    # 2. Preparar dataset (filtros iniciales)
    df, stats = prepare_dataset(df_raw, requested_vins=specific_vins)
    print(f"Dataset preparado: {len(df)} filas válidas de {stats['original']}")

    if df.empty:
        print("No hay registros válidos para procesar.")
        return

    # 3. Filtrar por VINs específicos o marcas
    if specific_vins:
        df = df[df["vin"].isin(specific_vins)]
        print(f"Filtrado por VINs específicos: {len(df)} registros.")
    
    if marcas:
        # Filtrar por cualquiera de las marcas en la lista
        pattern = "|".join([m.upper() for m in marcas])
        # Buscar en columna MARCA si existe, sino en MODELO
        if "marca" in df.columns:
            df = df[df["marca"].str.upper().str.contains(pattern, na=False, regex=True)]
        else:
            df = df[df["modelo"].str.upper().str.contains(pattern, na=False, regex=True)]
        print(f"Filtrado por marcas {marcas}: {len(df)} registros.")
        
        # Ordenar por fecha (más antiguo primero)
        df = df.sort_values(by="fecha_sima_dt", ascending=True)

    if df.empty:
        print("No hay registros para procesar después de filtros.")
        return

    # Guardar lista de VINs esperados para verificación posterior
    expected_vins = df["vin"].tolist()

    # 4. Verificar historial en Google Sheets (con info de Vari)
    sheets_processed_vins = get_processed_vins_from_sheets()

    # 5. Cargar cookies
    cookies = load_cookies()

    # 6. Iniciar Playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=cfg["HEADLESS"], args=["--start-maximized"])
        context = browser.new_context(viewport={"width": 1920, "height": 1080})
        
        if cookies:
            context.add_cookies(cookies)
        
        page = context.new_page()

        try:
            page.goto("https://dbi.euroconnect.com.pe/dashboard/382", timeout=60000)
        except Exception as e:
            print(f"Error cargando pagina: {e}")
            return

        frame = get_form_frame(page)
        if not frame:
            print("No se detecto el iframe del formulario.")
            return

        conces_opts = VALID_CONCESIONARIOS
        import_opts = []

        processed_count = 0
        skipped_count = 0
        vari_only_count = 0  # Contador para reprogramaciones solo por Vari
        vari_diferencial_count = 0  # Contador para reprogramaciones diferenciales por Vari (STATUS BIRRAK = Demora)
        
        # Listas para logging detallado
        vins_procesados = []  # [(vin, modo, fecha_inicial, fecha_final)]
        vins_omitidos = []  # [(vin, razon)]
        
        for idx, row in df.iterrows():
            vin = row["vin"]
            vin_key = vin[:17]
            dias_retraso_vari = int(row.get("dias_retraso_vari", 0))
            dias_retraso_proceso = int(row.get("dias_retraso_proceso", 0))
            status_birrak = row.get("status_birrak", "")
            
            procesado_pero_texto_vari_faltante = False  # Flag para indicar si agregar texto Vari (VIN procesado sin Vari)
            procesado_solo_vari_ahora_proceso = False  # Flag para indicar reproceso por días proceso nuevos
            reprogramar_vari_diferencial = False  # Flag para indicar reprogramación diferencial por Demora + solo_vari
            usar_dias_proceso_diferencial = False  # Flag para indicar que se deben usar solo días proceso (no totales)
            dias_proceso_a_usar = None  # Días de proceso a usar cuando es diferencial
            nueva_fecha_procesado = None  # Fecha a la que se reprogramó anteriormente
            dias_vari_a_reprogramar = dias_retraso_vari  # Por defecto, los días totales
            dias_ya_reprogramados_vari = 0  # Días ya reprogramados previamente por Vari
            reutilizar_observaciones_anteriores = False  # Flag para reutilizar observaciones (no llamar a Gemini)
            observaciones_anteriores = ""  # Observaciones del registro anterior
            
            # --- LÓGICA DE FILTRO ---
            if vin_key in sheets_processed_vins:
                vin_info = sheets_processed_vins[vin_key]
                tiene_vari = vin_info.get("tiene_vari", False)
                solo_vari = vin_info.get("solo_vari", False)  # True si SOLO tiene texto Vari en observaciones
                nueva_fecha_procesado = vin_info.get("nueva_fecha")  # Obtener nueva fecha del registro
                dias_ya_reprogramados_vari = vin_info.get("dias_reprogramados_vari", 0)  # Días ya reprogramados por Vari
                
                # CASO 1: Ya tiene Vari pero SOLO Vari, y ahora tiene días proceso -> Reprocesar
                # Aplicar lógica diferencial: Si SIMA ya actualizó, usar solo días proceso
                if tiene_vari and solo_vari and dias_retraso_proceso > 0:
                    fecha_sima_dt = row.get("fecha_sima_dt")
                    fecha_inicial_anterior = vin_info.get("fecha_inicial")  # Fecha SIMA cuando se reprogramó antes
                    
                    if fecha_sima_dt and fecha_inicial_anterior and fecha_sima_dt == fecha_inicial_anterior:
                        # Fecha SIMA NO ha cambiado: SIMA no actualizó -> usar días TOTALES (proceso + vari ya incluido)
                        print(f"VIN {vin} solo_vari + {dias_retraso_proceso}d proceso. Fecha SIMA ({fecha_sima_dt}) == anterior ({fecha_inicial_anterior}). Usando días TOTALES...")
                        procesado_solo_vari_ahora_proceso = True
                        # usar_dias_proceso_diferencial queda False, se usará row['dias'] completo
                    else:
                        # Fecha SIMA ha cambiado: SIMA ya actualizó por Vari previo -> usar solo días PROCESO
                        fecha_anterior_str = fecha_inicial_anterior.strftime('%d/%m/%Y') if fecha_inicial_anterior else 'N/A'
                        print(f"VIN {vin} solo_vari + {dias_retraso_proceso}d proceso. Fecha SIMA ({fecha_sima_dt}) != anterior ({fecha_anterior_str}). Usando solo días PROCESO...")
                        procesado_solo_vari_ahora_proceso = True
                        usar_dias_proceso_diferencial = True
                        dias_proceso_a_usar = dias_retraso_proceso
                
                
                # CASO 2: Ya tiene Vari completo (con proceso) → SALTAR
                elif tiene_vari and not solo_vari:
                    print(f"VIN {vin} ya procesado CON Vari y proceso. Saltando...")
                    skipped_count += 1
                    continue
                
                # CASO 3: Tiene Vari solo, sin días proceso nuevos → SALTAR
                elif tiene_vari and solo_vari and dias_retraso_proceso <= 0:
                    print(f"VIN {vin} ya procesado con Vari (STATUS: '{status_birrak}'). Saltando...")
                    skipped_count += 1
                    continue
                
                # CASO 5: No tiene Vari, pero tiene días Vari pendientes -> Agregar Vari
                elif not tiene_vari and dias_retraso_vari > 0:
                    print(f"VIN {vin} procesado SIN Vari, tiene {dias_retraso_vari} días Vari. Reprogramando...")
                    procesado_pero_texto_vari_faltante = True
                    vari_only_count += 1
                
                # CASO 6: No tiene Vari, no tiene días Vari -> Saltar
                else:
                    print(f"VIN {vin} ya procesado y sin días Vari pendientes. Saltando...")
                    skipped_count += 1
                    continue
            
            modo_str = ""
            if procesado_pero_texto_vari_faltante:
                modo_str = " [+VARI]"
            elif procesado_solo_vari_ahora_proceso and usar_dias_proceso_diferencial:
                modo_str = f" [+PROCESO DIFERENCIAL: {dias_proceso_a_usar}d]"
            elif procesado_solo_vari_ahora_proceso:
                modo_str = " [+PROCESO TOTAL]"
            elif reprogramar_vari_diferencial:
                modo_str = f" [+VARI DIFERENCIAL: {dias_vari_a_reprogramar}d]"
            print(f"\nProcesando [{processed_count+1}/{len(df)}] VIN: {vin}{modo_str}")
            
            payload = compute_payload(
                row, conces_opts, import_opts, 
                procesado_pero_texto_vari_faltante=procesado_pero_texto_vari_faltante, 
                nueva_fecha_procesado=nueva_fecha_procesado, 
                procesado_solo_vari_ahora_proceso=procesado_solo_vari_ahora_proceso,
                reprogramar_vari_diferencial=reprogramar_vari_diferencial,
                dias_vari_a_reprogramar=dias_vari_a_reprogramar,
                usar_dias_proceso_diferencial=usar_dias_proceso_diferencial,
                dias_proceso_a_usar=dias_proceso_a_usar,
                reutilizar_observaciones_anteriores=reutilizar_observaciones_anteriores,
                observaciones_anteriores=observaciones_anteriores,
                config=cfg
            )
            
            # --- DEBUG DETALLADO ---
            fecha_sima_original = row.get("fecha_sima_dt")
            fecha_ajustada = payload['fecha_inicial_dt'] != fecha_sima_original if fecha_sima_original else False
            
            print(f"  Modelo: {payload['modelo']}")
            print(f"  Concesionario: {payload['concesionario']} (score {payload['concesionario_score']:.2f})")
            
            fecha_info = f"  Fecha inicial: {payload['fecha_inicial']}"
            if fecha_ajustada:
                fecha_info += f" [AJUSTADA desde {fecha_sima_original}]"
            fecha_info += f"  ->  Fecha reprog: {payload['fecha_reprogramada']} (+{payload['dias']} días)"
            print(fecha_info)
            
            dias_vari = payload.get('dias_retraso_vari', 0)
            agregar_vari_flag = payload.get('procesado_pero_texto_vari_faltante', False)
            vari_diferencial_flag = payload.get('reprogramar_vari_diferencial', False)
            if dias_vari > 0 or agregar_vari_flag or vari_diferencial_flag:
                dias_efectivos = payload.get('dias_vari_efectivos', dias_vari)
                print(f"  Días Vari: {dias_vari} (efectivos: {dias_efectivos}) | Diferencial: {vari_diferencial_flag}")
            
            print(f"  Observaciones: {payload['observaciones']}")
            print(f"  Motivos: {payload['motivos_reprogramacion']}")
            # --- FIN DEBUG ---
            
            # Retry loop para llenado
            success = False
            for attempt in range(2):
                try:
                    success = fill_form(frame, payload)
                except Exception as e:
                    print(f"Excepción al llenar formulario: {e}")
                    success = False

                if success:
                    processed_count += 1
                    # Refrescar página para dejarla lista para el siguiente VIN
                    print("Refrescando página para siguiente VIN...")
                    try:
                        page.reload(timeout=60000)
                        page.wait_for_timeout(2000)
                        frame = get_form_frame(page)
                        if not frame:
                            print("ADVERTENCIA: No se pudo recuperar el iframe después de recargar.")
                    except Exception as e:
                        print(f"Error al refrescar: {e}")
                    break
                else:
                    print(f"Reintento {attempt+1} fallido para {vin}")
                    if attempt < 1:
                        print("Recargando página para limpiar formulario...")
                        try:
                            page.reload(timeout=60000)
                            page.wait_for_timeout(3000)
                            frame = get_form_frame(page)
                            if not frame:
                                print("Error fatal: No se pudo recuperar el iframe después de recargar.")
                                break
                        except Exception as e:
                            print(f"Error al recargar página: {e}")
                            break
            
            if not success:
                skipped_count += 1
                
        print(f"\nJob finalizado. Procesados: {processed_count} (Vari-only: {vari_only_count}, Vari-diferencial: {vari_diferencial_count}), Omitidos: {skipped_count}")
        browser.close()

    # 7. Verificación y reintentos (solo si no es ya un reintento y hubo procesados)
    if not is_retry and processed_count > 0:
        print("Esperando 60 segundos para actualización de Google Sheets antes de verificar...")
        time.sleep(60)
        verify_and_retry_missing(expected_vins, marcas)

# --- PLAYWRIGHT ---
def load_cookies():
    if os.path.exists("matias_cookies.txt"):
        try:
            cookies = []
            with open("matias_cookies.txt", "r") as f:
                for line in f:
                    line = line.strip()
                    # Skip comments, empty lines
                    if not line or line.startswith("#"):
                        continue
                    
                    # Parse Netscape format: domain \t flag \t path \t secure \t expiration \t name \t value
                    parts = line.split("\t")
                    if len(parts) == 7:
                        domain, flag, path, secure, expiration, name, value = parts
                        cookies.append({
                            "name": name,
                            "value": value,
                            "domain": domain,
                            "path": path,
                            "expires": int(expiration) if expiration.isdigit() else -1,
                            "httpOnly": False,
                            "secure": secure == "TRUE"
                        })
            return cookies
        except Exception as e:
            print(f"Error cargando cookies: {e}")
            return []
    return []

def get_form_frame(page):
    # Buscar iframe que contenga jotform
    # A veces el selector es generico
    frames = page.frames
    for f in frames:
        if "jotform.com" in f.url:
            return f
    return None

def fill_form(frame, payload):
    try:
        # 1. VIN
        frame.locator("#input_171").fill(payload["vin"])
        frame.wait_for_timeout(500)
        
        # 2. Modelo
        frame.locator("#input_181").fill(payload["modelo"])
        frame.wait_for_timeout(500)
        
        # 3. Importador (Dropdown) - ID correcto del dashboard
        imp_sel = frame.locator("#input_210")
        if imp_sel.is_visible():
            imp_sel.select_option(label=payload["importador"])
        frame.wait_for_timeout(500)
        
        # 4. Concesionario (Dropdown) - ID correcto del dashboard
        conc_sel = frame.locator("#input_211")
        if conc_sel.is_visible():
            conc_sel.select_option(label=payload["concesionario"])
        frame.wait_for_timeout(500)
            
        # 5. Fecha Inicial - El datepicker está en un iframe anidado
        print(f"Intentando llenar fecha inicial: {payload['fecha_inicial']}")
        
        # El widget de fechas está en un iframe separado (customFieldFrame_170)
        # Primero necesitamos acceder a ese iframe
        widget_frame_locator = frame.frame_locator("#customFieldFrame_170")
        
        # Ahora dentro de ese iframe, buscar el date-container
        widget_frame_locator.locator("#date-container").wait_for(state="visible", timeout=5000)
        
        # Click en el primer botón datepicker (asociado a check-in)
        check_in_btn = widget_frame_locator.locator("#check-in").locator("..").locator("button.Zebra_DatePicker_Icon")
        check_in_btn.click()
        frame.wait_for_timeout(1000)
        from datetime import datetime
        hoy = datetime.now()
        fecha_inicial_dt = payload["fecha_inicial_dt"]
        
        # Esperar a que el calendario sea visible (en el iframe del widget)
        widget_frame_locator.locator("div.Zebra_DatePicker:not(.dp_hidden)").wait_for(state="visible", timeout=5000)
        

        while fecha_inicial_dt.year > hoy.year or (fecha_inicial_dt.year == hoy.year and fecha_inicial_dt.month > hoy.month):
            print(f"Fecha inicial en mes diferente, navegando al mes siguiente...")
            next_month_btn = widget_frame_locator.locator("div.Zebra_DatePicker:not(.dp_hidden) .dp_next")
            next_month_btn.click()
            frame.wait_for_timeout(800)
            # Importante: Actualizar 'hoy' para no entrar en bucle infinito si la fecha inicial es muy lejana.
            # Alternativamente, se debe parsear el mes/año del calendario.
            # Como el parsing es complejo, se puede iterar directamente sobre la diferencia de meses.
            hoy = hoy.replace(day=1) + timedelta(days=32)
            hoy = hoy.replace(day=1) # Este es solo un truco. La forma correcta es leer el título.

        # Seleccionar el día en el calendario
        dia_inicial = fecha_inicial_dt.day
        day_selector = f"div.Zebra_DatePicker:not(.dp_hidden) table.dp_daypicker td:not(.dp_disabled):not(.dp_not_in_month)"
        all_days = widget_frame_locator.locator(day_selector).all()
        
        clicked = False
        for day in all_days:
            if day.inner_text().strip() == str(dia_inicial):
                day.click()
                clicked = True
                print(f"Click en día {dia_inicial} para fecha inicial")
                break
        
        if not clicked:
            print(f"ADVERTENCIA: No se pudo hacer click en día {dia_inicial}")
        
        frame.wait_for_timeout(1500)  # Esperar más tiempo para que se habilite el segundo datepicker
        
        frame.wait_for_timeout(800)
        
        # 6. Fecha Reprogramada (CON VERIFICACION Y REINTENTOS)
        print(f"Intentando llenar fecha reprogramada: {payload['fecha_reprogramada']}")
        
        max_date_retries = 3
        date_success = False
        
        for date_attempt in range(max_date_retries):
            try:
                # Click en el segundo botón datepicker (asociado a check-out)
                check_out_btn = widget_frame_locator.locator("#check-out").locator("..").locator("button.Zebra_DatePicker_Icon")
                check_out_btn.click()
                frame.wait_for_timeout(1000)
                
                # Esperar a que el calendario sea visible
                widget_frame_locator.locator("div.Zebra_DatePicker:not(.dp_hidden)").wait_for(state="visible", timeout=5000)
                
                # Verificar si necesita navegar al siguiente mes
                fecha_inicial_dt = payload["fecha_inicial_dt"]
                fecha_reprog_dt = payload["fecha_reprog_dt"]
                
                # Si está en un mes diferente, hacer clic en la flecha siguiente
                # IMPORTANTE: Esto asume que el calendario empieza en la fecha inicial o en la fecha actual
                # Si fallamos y reintentamos, puede que ya estemos en el mes correcto.
                # Verificar primero si el mes visible es el correcto?
                # Por simplicidad, si es el primer intento o si se reseteó navegación.
                # Pero Zebra Datepicker suele recordar ultimo estado o resetearse al valor del input.
                
                # Estrategia: Navegar si dia no está visible (dp_not_in_month)
                
                if fecha_reprog_dt.month != fecha_inicial_dt.month or fecha_reprog_dt.year != fecha_inicial_dt.year:
                    # Solo navegar si NO estamos ya viendo el mes correcto (dificil de saber sin leer cabecera)
                    # ASUMIR QUE NECESITAMOS NAVEGAR si estamos en attempt 0
                    if date_attempt == 0:
                        print(f"Fecha reprogramada en mes diferente, navegando al mes siguiente...")
                        next_month_btn = widget_frame_locator.locator("div.Zebra_DatePicker:not(.dp_hidden) .dp_next")
                        next_month_btn.click()
                        frame.wait_for_timeout(800)
                
                # Seleccionar el día en el calendario
                dia_reprog = payload["fecha_reprog_dt"].day
                all_days2 = widget_frame_locator.locator(day_selector).all()
                
                clicked2 = False
                for day in all_days2:
                    if day.inner_text().strip() == str(dia_reprog):
                        day.click()
                        clicked2 = True
                        print(f"Click en día {dia_reprog} para fecha reprogramada (Intento {date_attempt+1})")
                        break
                
                if not clicked2:
                    print(f"ADVERTENCIA: No se pudo hacer click en día {dia_reprog}")
                
                frame.wait_for_timeout(800)
                
                # --- VERIFICACIÓN ---
                # Leer el valor del input #check-out
                actual_val = widget_frame_locator.locator("#check-out").input_value()
                print(f"  Verificación fecha: Valor leido='{actual_val}' | Esperado dia={dia_reprog}")
                
                # Comprobar si el valor contiene el día y el año correctos
                # Formato esperado: %d %b %Y (ej. 30 Dec 2025 o 30 Dic 2025)
                # El sistema puede responder en Inglés (Dec) o Español (Dic) según configuración
                expected_year = str(fecha_reprog_dt.year)
                expected_day = str(dia_reprog)
                expected_month_en = fecha_reprog_dt.strftime("%b") # Jan, Feb... Dec
                
                # Mapeo manual Inglés -> Español
                MESES_ES = {
                    "Jan": "Ene", "Feb": "Feb", "Mar": "Mar", "Apr": "Abr", "May": "May", "Jun": "Jun",
                    "Jul": "Jul", "Aug": "Ago", "Sep": "Sep", "Oct": "Oct", "Nov": "Nov", "Dec": "Dic"
                }
                expected_month_es = MESES_ES.get(expected_month_en, expected_month_en)

                # Normalizar para chequeo (ej. '03' vs '3')
                day_ok = expected_day in actual_val or (len(expected_day)==1 and f"0{expected_day}" in actual_val)
                year_ok = expected_year in actual_val
                
                # Chequeo de mes (case insensitive, cualquiera de los dos idiomas)
                month_ok = (expected_month_en.lower() in actual_val.lower()) or \
                           (expected_month_es.lower() in actual_val.lower())
                
                if day_ok and year_ok and month_ok:
                    print(f"  ✓ Fecha verificada correctamente (Día:{expected_day}, Mes:{expected_month_en}/{expected_month_es}, Año:{expected_year}).")
                    date_success = True
                    break
                else:
                    print(f"  ⚠ ADVERTENCIA: La fecha leída '{actual_val}' no coincide con la esperada (Día:{expected_day} Mes:{expected_month_en}/{expected_month_es} Año:{expected_year}). Reintentando...")
                    
            except Exception as e:
                print(f"Error en intento {date_attempt+1} de fecha: {e}")
                frame.wait_for_timeout(1000)
        
        if not date_success:
            print("ERROR FATAL: No se pudo establecer la fecha reprogramada correcta después de varios intentos.")
            return False
        
        # 7. Motivo Reprogramación (Solo para ciertos concesionarios)
        # Lista configurable de concesionarios que requieren este campo
        CONCESIONARIOS_CON_MOTIVO = ["REVO MOTORS S.A.","VW Camacho", "VW Surquillo","VW San Miguel","VW San Borja","Audi Derby","FLOTAS VW","Audi Surquillo"]
        
        if payload["concesionario"] in CONCESIONARIOS_CON_MOTIVO:
            print(f"Concesionario {payload['concesionario']} requiere Motivo Reprogramación")
            motivos = payload.get("motivos_reprogramacion", [])
            print(f"Motivos a marcar: {motivos}")
            
            # El campo aparece dinámicamente, esperar a que esté visible
            try:
                motivo_container = frame.locator("#id_212")
                motivo_container.wait_for(state="visible", timeout=10000)
                
                # Hacer scroll al elemento para asegurarse de que esté en viewport
                motivo_container.scroll_into_view_if_needed()
                frame.wait_for_timeout(1000)
                
                # Marcar los checkboxes haciendo click en el LABEL (más confiable que el input)
                if "Pintura" in motivos:
                    # Click en el label de Pintura
                    label_pintura = frame.locator("#label_input_212_1")
                    label_pintura.wait_for(state="visible", timeout=5000)
                    label_pintura.click(force=True)
                    print("Marcado checkbox: Pintura")
                    frame.wait_for_timeout(300)
                
                if "Repuestos" in motivos:
                    # Click en el label de Repuestos
                    label_repuestos = frame.locator("#label_input_212_2")
                    label_repuestos.wait_for(state="visible", timeout=5000)
                    label_repuestos.click(force=True)
                    print("Marcado checkbox: Repuestos")
                    frame.wait_for_timeout(300)
                
                if "Demora de Almacén" in motivos:
                    # Click en el label de Demora de Almacén
                    label_demora = frame.locator("#label_input_212_0")
                    label_demora.wait_for(state="visible", timeout=5000)
                    label_demora.click(force=True)
                    print("Marcado checkbox: Demora de Almacén")
                    frame.wait_for_timeout(300)
                
            except Exception as e:
                print(f"ADVERTENCIA: No se pudo marcar Motivo Reprogramación: {e}")
        

        frame.locator("#input_183").fill(payload["observaciones"])
        frame.wait_for_timeout(2000)
        
        # Click en botón de envío
        frame.locator("#input_154").click()
        
        # Esperar a que aparezca el mensaje de confirmación
        try:
            # Buscar el texto exacto: "Hemos recibido tu registro de Reprogramación"
            confirmacion_selector = "text=/[Hh]emos recibido|registro de [Rr]eprogramación|[Rr]eprogramación/i"
            frame.locator(confirmacion_selector).first.wait_for(state="visible", timeout=15000)
            print(f"✓ Confirmación detectada para {payload['vin']}")
        except Exception as e:
            # Si no detecta el mensaje en 15 segundos, asumir que se envió igual
            print(f"ADVERTENCIA: No se detectó mensaje de confirmación, pero continuando... ({e})")
        
        # Esperar 1 segundo para asegurar que se procesó
        frame.wait_for_timeout(1000)
        
        print(f"Formulario enviado para {payload['vin']}")
        return True
        
    except Exception as e:
        print(f"Error llenando formulario: {e}")
        import traceback
        traceback.print_exc()
        return False

def load_vins_from_file(filename="cargar_vins.csv"):
    """Carga VINs desde un archivo CSV (separados por comas)."""
    if not os.path.exists(filename):
        print(f"Error: No se encontro el archivo {filename}")
        return []
    
    try:
        with open(filename, "r", encoding="utf-8") as f:
            content = f.read().strip()
            if not content:
                return []
            # Separar por comas y limpiar espacios
            vins = [v.strip() for v in content.split(",") if v.strip()]
            return vins
    except Exception as e:
        print(f"Error leyendo {filename}: {e}")
        return []

def run():
    print("--- BOT REPROGRAMACIONES ---")
    print("1. Aleatorios / Pendientes (Normal)")
    print("2. Cargar VINs desde archivo (cargar_vins.csv)")
    print("3. Lotes (procesar N VINs a la vez)")
    print("4. Filtrar por marca (VW, AUDI, JETOUR, CUPRA, etc.)")
    print("5. Reprogramaciones Forzadas (Google Sheets)")
    print("6. Forzar VINs cargados (ignora procesados en Google Sheets)")
    print("7. Procesar TODOS en lotes de 10 (con pausa para revisar)")
    print("8. Procesar TODOS de una (sin pausa)")
    
    choice = input("Seleccione una opcion (1-8): ").strip()
    
    target_vins = []
    batch_size = None
    brand_filter = None
    forced_mode = False
    forced_df = None
    force_processed_vins = False
    
    if choice == "2":
        target_vins = load_vins_from_file()
        if not target_vins:
            print("No se cargaron VINs o el archivo esta vacio. Saliendo.")
            return
        print(f"Se cargaron {len(target_vins)} VINs especificos.")
    elif choice == "3":
        batch_input = input("Ingrese cantidad de VINs a procesar (default 10): ").strip()
        batch_size = int(batch_input) if batch_input.isdigit() else 10
        print(f"Se procesaran hasta {batch_size} VINs en este lote.")
    elif choice == "4":
        brand_filter = input("Ingrese marca a filtrar (VW, AUDI, JETOUR, CUPRA, etc.): ").strip().upper()
        if not brand_filter:
            print("Marca no especificada. Saliendo.")
            return
        print(f"Filtrando por marca: {brand_filter}")
        # Llamar directamente a run_reprogramming con la marca especificada
        run_reprogramming(marcas=[brand_filter])
        return  # Salir después de ejecutar
    elif choice == "5":
        # Opción 5: Reprogramaciones Forzadas
        forced_df = get_forced_reprogramming_data()
        if forced_df is None or forced_df.empty:
            print("No se pudieron cargar datos de REPROGRAMACIONES_FORZADAS. Saliendo.")
            return
        forced_mode = True
        print(f"Se cargaron {len(forced_df)} reprogramaciones forzadas.")
    elif choice == "6":
        target_vins = load_vins_from_file()
        if not target_vins:
            print("No se cargaron VINs o el archivo esta vacio. Saliendo.")
            return
        force_processed_vins = True
        print(f"Modo forzado: se procesaran {len(target_vins)} VINs ignorando historial de procesados en Google Sheets.")
    elif choice == "7":
        # Opción 7: Procesar todos en lotes de 10 con pausa
        batch_size = 10
        print(f"Modo lotes con pausa: se procesarán de {batch_size} en {batch_size} VINs.")
        print("Después de cada lote se pausará para que puedas revisar.")
    elif choice == "8":
        # Opción 8: Procesar todos de una sin pausa
        print("Modo TODOS: se procesarán todos los VINs pendientes sin pausa.")

    cfg = load_config()
    
    # Manejar modo forzado separadamente
    if forced_mode and forced_df is not None:
        # Preparar DataFrame de reprogramaciones forzadas
        # Renombrar columnas para que coincidan con el flujo normal
        df = forced_df.copy()
        
        # Mapear columnas:
        # VIN -> vin
        # MODELO -> modelo
        # FECHA PLANIFICADA (SIMA) -> fecha_sima_dt
        # DÍAS -> dias
        # OBSERVACIÓN -> observacion (para Gemini)
        # CONCESIONARIO -> concesionario_raw (para ayudar a Gemini)
        # RAZON_REPROGRAMACION -> (se usa en compute_payload)
        
        df = df.rename(columns={
            "VIN": "vin",
            "MODELO": "modelo",
            "DÍAS": "dias_referencia", # Ya no se usa para cálculo en modo forzado
            "OBSERVACIÓN": "observacion",
            "CONCESIONARIO": "concesionario_raw",
            "RAZON_REPROGRAMACION": "razon_reprogramacion",
            "FECHA_FINAL": "fecha_final_forced"
        })
        
        # Validar que exista la columna FECHA_FINAL
        if "fecha_final_forced" not in df.columns:
            print("ERROR: No se encontró columna 'FECHA_FINAL' en el sheet REPROGRAMACIONES_FORZADAS.")
            print("Columnas encontradas:", df.columns.tolist())
            return

        # Procesar fecha_final_forced
        df["fecha_final_forced_dt"] = pd.to_datetime(df["fecha_final_forced"], dayfirst=True, errors="coerce").dt.date
        
        # Filtrar registros sin fecha final válida
        records_before_final = len(df)
        df = df[df["fecha_final_forced_dt"].notna()]
        records_filtered_final = records_before_final - len(df)
        
        if records_filtered_final > 0:
            print(f"ADVERTENCIA: Se omitieron {records_filtered_final} registros sin FECHA_FINAL válida.")

        # Procesar fecha_sima_dt
        fecha_col = "FECHA PLANIFICADA (SIMA)"
        if fecha_col in forced_df.columns:
            df["fecha_sima_dt"] = pd.to_datetime(forced_df[fecha_col], dayfirst=True, errors="coerce").dt.date
        else:
            print(f"ERROR: No se encontró columna '{fecha_col}' en el sheet")
            return
        
        # Filtrar registros sin fecha válida
        records_before = len(df)
        df = df[df["fecha_sima_dt"].notna()]
        records_filtered = records_before - len(df)
        
        if records_filtered > 0:
            print(f"ADVERTENCIA: Se omitieron {records_filtered} registros sin FECHA PLANIFICADA (SIMA) válida")
        
        if df.empty:
            print("ERROR: No hay registros con fecha válida para procesar")
            return
        
        # Valores por defecto para campos que no existen en forced mode
        df["panos"] = 0
        df["revisiones"] = 0
        df["conca_repuestos"] = ""
        df["dias_retraso_vari"] = 0
        df["dias_retraso_proceso"] = 0
        
        print(f"Se procesaran {len(df)} reprogramaciones forzadas.")
    else:
        # 1. Leer desde Google Sheets (nueva fuente de datos)
        df_raw = read_dataset_from_sheets()
        if df_raw is None:
            print("Error al cargar datos desde Google Sheets.")
            return

        # 2. Preparar dataset (filtros iniciales)
        df, stats = prepare_dataset(df_raw, requested_vins=target_vins if choice in ("2", "6") else None)
        print(f"Se procesaran {len(df)} filas de {stats['original']}.")

    if df.empty:
        print("No hay registros validos para procesar.")
        return

    # 3. Filtrar por VINs especificos si se selecciono la opcion 2 o 6
    if choice in ("2", "6") and target_vins:
        # Filtrar df para que solo contenga los VINs cargados
        df = df[df["vin"].isin(target_vins)]
        print(f"Filtrado por lista de VINs: {len(df)} registros encontrados en el CSV valido.")
        if df.empty:
            print("Ninguno de los VINs cargados se encuentra en el CSV con fecha valida.")
            return
    
    # Filtrar por marca si se selecciono la opcion 4
    if choice == "4" and brand_filter:
        df = df[df["modelo"].str.upper().str.contains(brand_filter, na=False)]
        print(f"Filtrado por marca {brand_filter}: {len(df)} registros encontrados.")
        if df.empty:
            print(f"No se encontraron registros para la marca {brand_filter}.")
            return
        
        # Ordenar por fecha inicial (más antiguo primero)
        df = df.sort_values(by="fecha_sima_dt", ascending=True)
        
        # Mostrar todos los VINs que se procesarán
        print(f"\n=== VINs a procesar ({len(df)} total) ===")
        for idx, (_, row) in enumerate(df.iterrows(), 1):
            fecha_str = row["fecha_sima_dt"].strftime("%d-%b-%Y") if hasattr(row["fecha_sima_dt"], "strftime") else str(row["fecha_sima_dt"])
            print(f"{idx:3d}. {row['vin'][:17]:17s} | {row['modelo'][:40]:40s} | Fecha: {fecha_str}")
        
        # Preguntar confirmación
        confirmacion = input(f"\n¿Quieres procesar TODOS estos {len(df)} VINs? (s/N): ").strip().lower()
        if confirmacion != "s":
            print("Operación cancelada por el usuario.")
            return
        
        print(f"\nProcesando {len(df)} VINs en orden de fecha inicial (más antiguo primero)...\n")
    
    # 4. Si es opcion 3, limitar a batch_size (despues de filtrar DB)
    # Lo haremos mas adelante, primero filtramos por DB

    # 6. Verificar VINs ya procesados en Google Sheets
    sheets_processed_vins = get_processed_vins_from_sheets()

    # 6. Cargar cookies
    cookies = load_cookies()
    if not cookies:
        print("No se encontraron cookies. El bot intentara login manual (o fallara si requiere 2FA).")

    # 7. Iniciar Playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=cfg["HEADLESS"], args=["--start-maximized"])
        context = browser.new_context(viewport={"width": 1920, "height": 1080})
        
        if cookies:
            context.add_cookies(cookies)
        
        page = context.new_page()

        # Ir al dashboard
        try:
            page.goto("https://dbi.euroconnect.com.pe/dashboard/382", timeout=60000)
        except Exception as e:
            print(f"Error cargando pagina: {e}")
            return

        # Frame
        frame = get_form_frame(page)
        if not frame:
            print("No se detecto el iframe del formulario.")
            return

        # Usar lista hardcodeada de concesionarios (igual que en simular_relleno)
        # NO extraer del formulario para evitar incluir "Seleccione Concesionario"
        conces_opts = VALID_CONCESIONARIOS
        import_opts = []  # No usado actualmente, Gemini decide

        print(f"Usando {len(conces_opts)} concesionarios de lista hardcodeada")

        # Procesar filas
        processed_count = 0
        skipped_count = 0
        vari_diferencial_count = 0  # Contador para reprogramaciones diferenciales por Vari
        
        for idx, row in df.iterrows():
            vin = row["vin"]
            vin_key = vin[:17]
            
            # Variables para controlar la lógica de Vari
            procesado_pero_texto_vari_faltante = False  # Si es True, agregar texto Vari a observaciones
            procesado_solo_vari_ahora_proceso = False  # Si es True, reprocesar por días proceso nuevos
            reprogramar_vari_diferencial = False  # Si es True, reprogramación diferencial por STATUS BIRRAK='Demora'
            usar_dias_proceso_diferencial = False  # Si es True, usar solo días de proceso (SIMA ya actualizó por Vari)
            dias_proceso_a_usar = None  # Días de proceso a usar cuando es diferencial
            nueva_fecha_procesado = None  # Fecha a la que se reprogramó anteriormente
            dias_vari_a_reprogramar = None  # Días de Vari a reprogramar (diferencial o total)
            skip_vin = False
            
            # Obtener datos del registro actual
            dias_retraso_vari = row.get("dias_retraso_vari", 0)
            if pd.isna(dias_retraso_vari):
                dias_retraso_vari = 0
            else:
                dias_retraso_vari = int(dias_retraso_vari)
            
            dias_retraso_proceso = row.get("dias_retraso_proceso", 0)
            if pd.isna(dias_retraso_proceso):
                dias_retraso_proceso = 0
            else:
                dias_retraso_proceso = int(dias_retraso_proceso)
            
            status_birrak = row.get("status_birrak", "")
            
            # Verificar Google Sheets con antigüedad y lógica de Vari
            if vin_key in sheets_processed_vins:
                info_procesado = sheets_processed_vins.get(vin_key, {})
                fecha_registro = info_procesado.get("fecha")
                tiene_vari = info_procesado.get("tiene_vari", False)
                solo_vari = info_procesado.get("solo_vari", False)
                nueva_fecha_procesado = info_procesado.get("nueva_fecha")
                dias_ya_reprogramados_vari = info_procesado.get("dias_reprogramados_vari", 0)
                
                if force_processed_vins or forced_mode:
                    # Opción 6 o 5: reprocesar forzadamente
                    fecha_txt = fecha_registro.strftime("%d/%m/%Y") if hasattr(fecha_registro, "strftime") else "sin fecha"
                    print(f"VIN {vin} ya figura en Google Sheets ({fecha_txt}). Reprocesando por modo forzado/opcion 6.")
                
                # CASO: Ya tiene Vari pero SOLO Vari, y ahora tiene días proceso -> Reprocesar
                # Aplicar lógica diferencial: Si SIMA ya actualizó, usar solo días proceso
                elif tiene_vari and solo_vari and dias_retraso_proceso > 0:
                    fecha_sima_dt = row.get("fecha_sima_dt")
                    fecha_inicial_anterior = info_procesado.get("fecha_inicial")  # Fecha SIMA cuando se reprogramó antes
                    
                    if fecha_sima_dt and fecha_inicial_anterior and fecha_sima_dt == fecha_inicial_anterior:
                        # Fecha SIMA NO ha cambiado: SIMA no actualizó -> usar días TOTALES
                        print(f"VIN {vin} solo_vari + {dias_retraso_proceso}d proceso. Fecha SIMA ({fecha_sima_dt}) == anterior ({fecha_inicial_anterior}). Usando días TOTALES...")
                        procesado_solo_vari_ahora_proceso = True
                    else:
                        # Fecha SIMA ha cambiado: SIMA ya actualizó por Vari previo -> usar solo días PROCESO
                        fecha_anterior_str = fecha_inicial_anterior.strftime('%d/%m/%Y') if fecha_inicial_anterior else 'N/A'
                        print(f"VIN {vin} solo_vari + {dias_retraso_proceso}d proceso. Fecha SIMA ({fecha_sima_dt}) != anterior ({fecha_anterior_str}). Usando solo días PROCESO...")
                        procesado_solo_vari_ahora_proceso = True
                        usar_dias_proceso_diferencial = True
                        dias_proceso_a_usar = dias_retraso_proceso
                
                # CASO: Ya tiene Vari completo (con proceso) -> Saltar
                elif tiene_vari and not solo_vari:
                    print(f"VIN {vin} ya procesado CON Vari y proceso. Saltando...")
                    skipped_count += 1
                    skip_vin = True
                
                # CASO: Tiene Vari solo (ya se reprogramo por Vari) -> Saltar SIEMPRE
                # NO importa STATUS BIRRAK, si ya se reprogramo por Vari, no se vuelve a tocar
                elif tiene_vari and solo_vari and dias_retraso_proceso <= 0:
                    print(f"VIN {vin} ya procesado con Vari. Saltando (no se re-reprograma por STATUS BIRRAK)...")
                    skipped_count += 1
                    skip_vin = True
                
                # CASO: No tiene Vari, pero tiene días Vari pendientes -> Agregar Vari
                elif not tiene_vari and dias_retraso_vari > 0:
                    fecha_txt = fecha_registro.strftime("%d/%m/%Y") if hasattr(fecha_registro, "strftime") else "sin fecha"
                    print(f"VIN {vin} procesado ({fecha_txt}) pero SIN texto Vari. Reprogramando con {dias_retraso_vari} días Vari.")
                    procesado_pero_texto_vari_faltante = True
                
                elif fecha_registro is None:
                    print(f"VIN {vin} ya fue procesado (sin fecha registrada). Saltando...")
                    skipped_count += 1
                    skip_vin = True
                elif not is_reprogramming_old_enough(fecha_registro, cfg["MONTHS_THRESHOLD"]):
                    print(f"VIN {vin} ya fue procesado recientemente ({fecha_registro.strftime('%d/%m/%Y')}). Saltando...")
                    skipped_count += 1
                    skip_vin = True
                else:
                    print(f"VIN {vin} procesado anteriormente ({fecha_registro.strftime('%d/%m/%Y')}) pero es antiguo (> {cfg['MONTHS_THRESHOLD']} meses). Reprocesando.")
            
            if skip_vin:
                continue
            
            # Si es opcion 3 y ya procesamos batch_size, parar
            if choice == "3" and batch_size and processed_count >= batch_size:
                print(f"\nLote completado: {processed_count} VINs procesados.")
                break
            
            # Si es opcion 7, pausar cada batch_size VINs para revisar
            if choice == "7" and batch_size and processed_count > 0 and processed_count % batch_size == 0:
                print(f"\n{'='*50}")
                print(f"LOTE COMPLETADO: {processed_count} VINs procesados hasta ahora.")
                print(f"Omitidos: {skipped_count}")
                print(f"{'='*50}")
                continuar = input("Presiona ENTER para continuar con el siguiente lote, o 'q' para salir: ").strip().lower()
                if continuar == 'q':
                    print("Detenido por el usuario.")
                    break
            
            print(f"\nProcesando [{processed_count+1}] VIN: {vin}")
            
            # En modo forzado, usar razon_reprogramacion para observaciones y FECHA_FINAL
            if forced_mode:
                forced_razon = row.get("razon_reprogramacion", "")
                forced_fecha_final = row.get("fecha_final_forced_dt")
                payload = compute_payload(row, conces_opts, import_opts, forced_razon=forced_razon, forced_fecha_final=forced_fecha_final, config=cfg)
            else:
                payload = compute_payload(
                    row, conces_opts, import_opts, 
                    procesado_pero_texto_vari_faltante=procesado_pero_texto_vari_faltante, 
                    nueva_fecha_procesado=nueva_fecha_procesado,
                    procesado_solo_vari_ahora_proceso=procesado_solo_vari_ahora_proceso,
                    reprogramar_vari_diferencial=reprogramar_vari_diferencial,
                    dias_vari_a_reprogramar=dias_vari_a_reprogramar,
                    usar_dias_proceso_diferencial=usar_dias_proceso_diferencial,
                    dias_proceso_a_usar=dias_proceso_a_usar,
                    config=cfg
                )
            
            # --- DEBUG DETALLADO ---
            fecha_sima_original = row.get("fecha_sima_dt")
            fecha_ajustada = payload['fecha_inicial_dt'] != fecha_sima_original if fecha_sima_original else False
            
            print(f"  Modelo: {payload['modelo']}")
            print(f"  Concesionario: {payload['concesionario']} (score {payload['concesionario_score']:.2f})")
            
            fecha_info = f"  Fecha inicial: {payload['fecha_inicial']}"
            if fecha_ajustada:
                fecha_info += f" [AJUSTADA desde {fecha_sima_original}]"
            fecha_info += f"  ->  Fecha reprog: {payload['fecha_reprogramada']} (+{payload['dias']} días)"
            print(fecha_info)
            
            dias_vari = payload.get('dias_retraso_vari', 0)
            agregar_vari_flag = payload.get('procesado_pero_texto_vari_faltante', False)
            vari_diferencial_flag = payload.get('reprogramar_vari_diferencial', False)
            if dias_vari > 0 or agregar_vari_flag or vari_diferencial_flag:
                dias_efectivos = payload.get('dias_vari_efectivos', dias_vari)
                print(f"  Días Vari: {dias_vari} (efectivos: {dias_efectivos}) | Diferencial: {vari_diferencial_flag}")
            
            print(f"  Observaciones: {payload['observaciones']}")
            print(f"  Motivos: {payload['motivos_reprogramacion']}")
            # --- FIN DEBUG ---
            
            # Intentar llenar formulario con retry en caso de error de datepicker
            max_retries = 2
            success = False
            
            for attempt in range(max_retries):
                try:
                    success = fill_form(frame, payload)
                except Exception as e:
                    print(f"Excepción al llenar formulario: {e}")
                    success = False
                
                if success:
                    processed_count += 1
                    # Refrescar página para dejarla lista para el siguiente VIN
                    print("Refrescando página para siguiente VIN...")
                    try:
                        page.reload(timeout=60000)
                        page.wait_for_timeout(2000)
                        frame = get_form_frame(page)
                        if not frame:
                            print("ADVERTENCIA: No se pudo recuperar el iframe después de recargar.")
                    except Exception as e:
                        print(f"Error al refrescar: {e}")
                    break # Salir del retry loop si tuvo exito
                else:
                    print(f"Reintento {attempt+1} fallido para {vin}")
                    if attempt < max_retries - 1:
                        print("Recargando página para limpiar formulario...")
                        try:
                            page.reload(timeout=60000)
                            page.wait_for_timeout(3000) # Esperar carga inicial
                            frame = get_form_frame(page)
                            if not frame:
                                print("Error fatal: No se pudo recuperar el iframe después de recargar.")
                                break
                        except Exception as e:
                            print(f"Error al recargar página: {e}")
                            break
                    else:
                        print(f"Fallo definitivo para {vin}")
            
            if not success:
                skipped_count += 1

        print(f"\nProceso finalizado. {processed_count} registros procesados exitosamente (Vari-diferencial: {vari_diferencial_count}).")
        if skipped_count > 0:
            print(f"{skipped_count} VINs ya estaban procesados (omitidos).")

if __name__ == "__main__":
    run()
