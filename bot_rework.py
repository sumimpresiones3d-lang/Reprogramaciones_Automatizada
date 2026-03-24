"""
Bot Rework - Reprogramación simplificada por ubicación/proceso
==============================================================

Lógica:
- GRUPO 1 (Pre-Pintura): Reprogramar por días VARI (o VARI + PROCESO si tiene ambos)

- GRUPO 2 (Proceso): Reprogramar con delta VARI para evitar retroceso de fecha
  · Si tuvo VARI previo:
    - SIMA NO actualizó → VARI + PROCESO (delta VARI)
    - SIMA SÍ actualizó → solo PROCESO
  · Si NO tuvo VARI previo → solo PROCESO (ya se pasó el coche)

- GRUPO 3 (Post-Pintura): Reprogramar 1-2 días + delta VARI si aplica
  · Si tuvo VARI previo:
    - SIMA NO actualizó → dias_vari + (1 o 2)
    - SIMA SÍ actualizó → solo (1 o 2)
  · Si NO tuvo VARI previo → solo (1 o 2) según cercanía

Modos:
- TEST: Rellena formulario, NO envía. Espera confirmación humana.
- AUTO: Rellena, verifica y envía. Solo por endpoint API.
"""

import os
import time
import logging
from datetime import datetime, timedelta
from typing import Optional, Tuple
from dataclasses import dataclass
from enum import Enum

import pandas as pd
import gspread
from google.oauth2.service_account import Credentials
from playwright.sync_api import sync_playwright, Page, Frame
from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import HumanMessage

# Importar funciones reutilizables de bot.py
from bot import (
    load_config,
    load_cookies,
    get_form_frame,
    add_business_days,
    normalize_text,
    VALID_CONCESIONARIOS,
    TEXTO_RETRASO_VARI,
    FERIADOS_NO_HABILES,
    is_feriado,
)
import random

load_dotenv()

# ============================================================================
# CONSTANTES ANTI-CAPTCHA
# ============================================================================
VINS_ANTES_DE_PAUSA = 10  # Cada cuántos VINs hacer pausa anti-captcha
MINUTOS_PAUSA_MIN = 15    # Mínimo de minutos de pausa
MINUTOS_PAUSA_MAX = 20    # Máximo de minutos de pausa

# Configurar logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(message)s',
    datefmt='%H:%M:%S'
)
log = logging.getLogger("bot_rework")

# ============================================================================
# CONSTANTES - GRUPOS DE UBICACIONES
# ============================================================================

class UbicacionGrupo(Enum):
    PRE_PINTURA = "PRE_PINTURA"      # Grupo 1: Días VARI
    PROCESO = "PROCESO"               # Grupo 2: Días PROCESO
    POST_PINTURA = "POST_PINTURA"     # Grupo 3: 1-2 días cercanía
    INVALIDO = "INVALIDO"             # No se procesa

# Días hábiles mínimos para que GROUP 3 NO se reprograme (tiene tiempo de sobra)
DIAS_HABILES_SOBRA_GRUPO3 = 3

# Grupo 1: Pre-Pintura → Reprogramar por días VARI
GRUPO_PRE_PINTURA = {
    "lavado",
    "zona de espera recepción",
    "zona de espera recepcion",
    "recepción",
    "recepcion",
    "zona de espera proceso pdi",
    "proceso pdi",
    "zona de espera de bocamaza",
    "bocamaza",
    "zona de espera de pintura",
    "zona de espera pintura",
    "zona de espera repuestos",
    "zona de espera de repuestos",
}

# Grupo 2: Proceso → Reprogramar por días PROCESO
GRUPO_PROCESO = {
    "pintura",
    "repuestos",
    "glp",
    "zona de espera glp",
}

# Grupo 3: Post-Pintura → Reprogramar 1-2 días máximo
GRUPO_POST_PINTURA = {
    "zona de espera acondicionado",
    "zona de espera de acondicionado",
    "acondicionado",
    "control de calidad",
    "zona de espera control de calidad",
    "zona de espera de control de calidad",
    "listos",
    "listos-revisados",
    "listos - revisado",
    "listos-revisado",
}


def count_business_days_between(start_date, end_date) -> int:
    """
    Cuenta días hábiles entre dos fechas.
    Excluye: Domingos y feriados.
    Incluye: Sábados (son laborables).
    
    Args:
        start_date: Fecha de inicio (hoy) - puede ser date o datetime
        end_date: Fecha final (fecha SIMA) - puede ser date o datetime
    
    Returns:
        Número de días hábiles entre ambas fechas (sin contar start, sí cuenta end)
    """
    # Normalizar a date si es datetime
    if hasattr(start_date, 'date'):
        start_date = start_date.date() if callable(getattr(start_date, 'date')) else start_date
    if hasattr(end_date, 'date'):
        end_date = end_date.date() if callable(getattr(end_date, 'date')) else end_date
    
    if end_date <= start_date:
        return 0
    
    business_days = 0
    current = start_date + timedelta(days=1)  # Empezar desde mañana
    
    while current <= end_date:
        # Domingo = 6
        is_sunday = current.weekday() == 6
        is_holiday = is_feriado(current)
        
        if not is_sunday and not is_holiday:
            business_days += 1
        
        current += timedelta(days=1)
    
    return business_days

# Ubicaciones que se saltan completamente
UBICACIONES_SKIP = {
    "zona de ingreso",
    "ingreso",
    "despacho",
    "-",
    "",
}

# ============================================================================
# ALERTAS VARI - VINs con más de 4 días VARI que requieren revisión
# ============================================================================

ALERTAS_VARI_CSV = "vins_alerta_vari.csv"
ALERTAS_FECHA_VENCIDA_CSV = "vins_alerta_fecha_vencida.csv"
ALERTAS_FECHA_PASADA_CSV = "vins_alerta_fecha_pasada.csv"
VINS_ESPECIFICOS_CSV = "vins_especificos.csv"
FALLOS_VERIFICACION_FECHA_CSV = "vins_fallo_verificacion_fecha.csv"
UMBRAL_DIAS_VARI_ALERTA = 4  # Más de 4 días VARI = alerta


def load_vins_especificos() -> set:
    """Carga VINs del archivo vins_especificos.csv que pueden reprogramarse aunque la fecha pasó."""
    if not os.path.exists(VINS_ESPECIFICOS_CSV):
        return set()
    
    try:
        vins = set()
        with open(VINS_ESPECIFICOS_CSV, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                # Ignorar comentarios y líneas vacías
                if line and not line.startswith('#'):
                    vins.add(line[:17])
        
        if vins:
            log.info(f"📋 Cargados {len(vins)} VINs específicos que pueden reprogramarse")
        return vins
    except Exception as e:
        log.warning(f"Error leyendo vins_especificos.csv: {e}")
        return set()


def add_vin_to_alerta_fecha_pasada(vin: str, modelo: str, color: str, fecha_sima, ubicacion: str, dias_proceso: int, reason: str):
    """Agrega un VIN al archivo de alertas de fecha pasada."""
    import csv
    
    file_exists = os.path.exists(ALERTAS_FECHA_PASADA_CSV)
    
    with open(ALERTAS_FECHA_PASADA_CSV, 'a', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        
        if not file_exists:
            writer.writerow(["vin", "modelo", "color", "fecha_sima", "ubicacion", "dias_proceso", "reason", "fecha_registro"])
        
        writer.writerow([
            vin[:17],
            modelo,
            color,
            fecha_sima.strftime("%Y-%m-%d") if fecha_sima else "N/A",
            ubicacion,
            dias_proceso,
            reason,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ])


def registrar_fallo_verificacion_fecha(vin: str, modelo: str, tipo_fecha: str, fecha_esperada, fecha_obtenida: str, motivo: str):
    """Registra un fallo de verificación de fecha que previno una reprogramación incorrecta.
    
    Args:
        vin: VIN del vehículo
        modelo: Modelo del vehículo
        tipo_fecha: 'FECHA_INICIAL' o 'FECHA_REPROGRAMADA'
        fecha_esperada: Fecha que se esperaba (datetime.date)
        fecha_obtenida: Valor obtenido del campo (str)
        motivo: Descripción del error prevenido
    """
    import csv
    
    file_exists = os.path.exists(FALLOS_VERIFICACION_FECHA_CSV)
    
    try:
        with open(FALLOS_VERIFICACION_FECHA_CSV, 'a', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            
            if not file_exists:
                writer.writerow(["vin", "modelo", "tipo_fecha", "fecha_esperada", "fecha_obtenida", "error_prevenido", "fecha_registro"])
            
            writer.writerow([
                vin[:17],
                modelo,
                tipo_fecha,
                format_fecha(fecha_esperada),
                fecha_obtenida,
                motivo,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            ])
            
        log.info(f"📝 Registrado fallo de verificación en {FALLOS_VERIFICACION_FECHA_CSV}")
    except Exception as e:
        log.error(f"Error escribiendo en {FALLOS_VERIFICACION_FECHA_CSV}: {e}")


def load_vins_alerta() -> set:
    """Carga VINs del archivo de alertas VARI para excluirlos."""
    if not os.path.exists(ALERTAS_VARI_CSV):
        return set()
    
    try:
        df = pd.read_csv(ALERTAS_VARI_CSV)
        vins = set(df["vin"].str[:17].tolist())
        log.info(f"⚠️  Cargados {len(vins)} VINs en alerta VARI (>4 días) - NO se reprogramarán")
        return vins
    except Exception as e:
        log.warning(f"Error leyendo alertas VARI: {e}")
        return set()

def add_vin_to_alerta(vin: str, modelo: str, color: str, dias_vari: int, reason: str):
    """Agrega un VIN al archivo de alertas VARI."""
    import csv
    from datetime import datetime
    
    file_exists = os.path.exists(ALERTAS_VARI_CSV)
    
    with open(ALERTAS_VARI_CSV, 'a', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        
        # Escribir header si es archivo nuevo
        if not file_exists:
            writer.writerow(["vin", "modelo", "color", "dias_vari", "reason", "fecha_registro"])
        
        writer.writerow([vin[:17], modelo, color, dias_vari, reason, datetime.now().strftime("%Y-%m-%d %H:%M:%S")])
    
    log.warning(f"⚠️  VIN {vin[:17]} agregado a alertas: {reason}")

# ============================================================================
# PROMPT MEJORADO DE GEMINI PARA OBSERVACIONES
# ============================================================================

GEMINI_OBSERVACIONES_PROMPT = """Eres un experto en resumir observaciones de vehículos para reprogramación de entrega.

DATOS DE ENTRADA:
CONCATENADO PINTURA: {concat_pintura}
CONCATENADO REPUESTOS: {concat_repuestos}

FORMATO DE ENTRADA:
Cada observación viene en formato: "Área | Descripción | Validación"
Separadas por comas o punto y coma.

INSTRUCCIONES CRÍTICAS:
1. DEBES comenzar SIEMPRE con "Se reprograma por"
2. INCLUYE TODAS las observaciones, no te saltes ninguna
3. Agrupa por tipo si hay varias del mismo tipo
4. Menciona el ÁREA/PIEZA específica afectada
5. Incluye la ACCIÓN cuando es específica (Solicitar garantía, Proveedor externo, Pintar, Reparar)
6. Si la validación es "Revisar", NO la menciones - solo describe la observación
7. Usa lenguaje profesional y directo
8. Máximo 80 palabras pero sin omitir información importante

ESTRUCTURA SUGERIDA:
- Para 1-2 observaciones: Una oración fluida
- Para 3+ observaciones: Lista o agrupación por área

EJEMPLOS:

Input: "Puerta Del LH | Abll pta grumo | Revisar, Techo externo | Moldura manchas | Solicitar garantía"
Output: "Se reprograma por observaciones en puerta delantera izquierda con grumo y moldura de techo con manchas - solicitud de garantía"

Input: "PAÑOS | Capot | Manchas pintura | Revisar, PAÑOS | Puerta trasera RH | Rayón | Pintar, Luna delantera | Sucio | Revisar"
Output: "Se reprograma por observaciones de pintura en capot con manchas, puerta trasera derecha con rayón a pintar y luna delantera"

Input: "Asiento delantero | Rasgado | Proveedor externo, Alfombra | Manchas | Revisar, Cielo raso | Sucio | Revisar"
Output: "Se reprograma por asiento delantero rasgado (proveedor externo), observaciones en alfombra con manchas y cielo raso"

Input: "Luna puerta Del LH | Grumo grande | Proveedor externo"
Output: "Se reprograma por luna de puerta delantera izquierda con grumo - proveedor externo"

RESPONDE SOLO CON EL TEXTO DE OBSERVACIÓN (sin explicaciones):"""


# ============================================================================
# FUNCIONES DE CLASIFICACIÓN
# ============================================================================

def determine_grupo(ubicacion: str) -> UbicacionGrupo:
    """
    Determina el grupo de la ubicación.
    
    Returns:
        UbicacionGrupo: PRE_PINTURA, PROCESO, POST_PINTURA o INVALIDO
    """
    if not ubicacion:
        return UbicacionGrupo.INVALIDO
    
    ubicacion_norm = normalize_text(ubicacion)
    
    # Verificar si está en ubicaciones a saltar
    if ubicacion_norm in UBICACIONES_SKIP:
        return UbicacionGrupo.INVALIDO
    
    # Verificar Grupo 1: Pre-Pintura
    for ubi in GRUPO_PRE_PINTURA:
        if ubi in ubicacion_norm or ubicacion_norm in ubi:
            return UbicacionGrupo.PRE_PINTURA
    
    # Verificar Grupo 2: Proceso
    for ubi in GRUPO_PROCESO:
        if ubi in ubicacion_norm or ubicacion_norm == ubi:
            return UbicacionGrupo.PROCESO
    
    # Verificar Grupo 3: Post-Pintura
    for ubi in GRUPO_POST_PINTURA:
        if ubi in ubicacion_norm or ubicacion_norm in ubi:
            return UbicacionGrupo.POST_PINTURA
    
    # Si no está en ningún grupo conocido, es inválido
    log.warning(f"Ubicación no reconocida: '{ubicacion}' -> INVALIDO")
    return UbicacionGrupo.INVALIDO


@dataclass
class DiasCalculo:
    """Resultado del cálculo de días"""
    dias: int
    motivo: str
    agregar_texto_vari: bool
    usar_dias_totales: bool = False  # True si usar 'dias' del CSV en lugar de proceso


def calculate_dias_by_grupo(
    row: pd.Series, 
    grupo: UbicacionGrupo, 
    historico_vin: Optional[dict] = None
) -> DiasCalculo:
    """
    Calcula días según el grupo de ubicación.
    
    Args:
        row: Fila del DataFrame con datos del VIN
        grupo: Grupo de ubicación determinado
        historico_vin: Info del histórico si existe {tiene_vari, solo_vari, fecha_inicial, nueva_fecha, ...}
    
    Returns:
        DiasCalculo con días, motivo y si agregar texto VARI
    """
    dias_retraso_vari = int(row.get("dias_retraso_vari", 0) or 0)
    dias_retraso_proceso = int(row.get("dias_retraso_proceso", 0) or 0)
    dias_total = int(row.get("dias", 0) or 0)
    fecha_sima_dt = row.get("fecha_sima_dt")
    today = datetime.now().date()
    
    # Info del histórico
    tuvo_vari_previo = False
    fecha_inicial_anterior = None
    if historico_vin:
        tuvo_vari_previo = historico_vin.get("tiene_vari", False) and historico_vin.get("solo_vari", False)
        fecha_inicial_anterior = historico_vin.get("fecha_inicial")
    
    # ========================================
    # GRUPO 1: PRE-PINTURA → Días VARI (o TOTAL si tiene proceso)
    # ========================================
    if grupo == UbicacionGrupo.PRE_PINTURA:
        # Si tiene días de proceso además de VARI, usar el total
        if dias_retraso_proceso > 0:
            # Tiene VARI + PROCESO → usar días totales
            dias_a_usar = dias_total if dias_total > 0 else (dias_retraso_vari + dias_retraso_proceso)
            return DiasCalculo(
                dias=dias_a_usar,
                motivo=f"GRUPO 1 (Pre-Pintura): {dias_a_usar} días (VARI:{dias_retraso_vari} + PROCESO:{dias_retraso_proceso})",
                agregar_texto_vari=True
            )
        
        # Solo VARI
        if dias_retraso_vari <= 0:
            return DiasCalculo(
                dias=0,
                motivo="Sin días VARI pendientes",
                agregar_texto_vari=False
            )
        return DiasCalculo(
            dias=dias_retraso_vari,
            motivo=f"GRUPO 1 (Pre-Pintura): {dias_retraso_vari} días VARI",
            agregar_texto_vari=True
        )
    
    # ========================================
    # GRUPO 2: PROCESO → Días PROCESO (+ delta VARI si aplica)
    # ========================================
    elif grupo == UbicacionGrupo.PROCESO:
        if dias_retraso_proceso <= 0 and dias_total <= 0:
            return DiasCalculo(
                dias=0,
                motivo="Sin días de proceso pendientes",
                agregar_texto_vari=False
            )
        
        # ¿Ya tuvo reprogramación VARI anteriormente?
        if tuvo_vari_previo:
            # ═══════════════════════════════════════════════════════════
            # LÓGICA DELTA VARI: Evitar reprogramar a fecha menor
            # Se vuelve a reprogramar con VARI + PROCESO
            # ═══════════════════════════════════════════════════════════
            
            # Comparar fecha SIMA actual con fecha inicial anterior
            if fecha_sima_dt and fecha_inicial_anterior:
                if fecha_sima_dt == fecha_inicial_anterior:
                    # SIMA NO actualizó → usar VARI + PROCESO (delta VARI)
                    dias_usar = dias_retraso_vari + dias_retraso_proceso
                    return DiasCalculo(
                        dias=dias_usar,
                        motivo=f"GRUPO 2 (Proceso) + VARI previo: SIMA NO actualizó → {dias_usar} días (VARI:{dias_retraso_vari} + PROCESO:{dias_retraso_proceso}) - delta VARI",
                        agregar_texto_vari=True,
                        usar_dias_totales=False
                    )
                else:
                    # SIMA YA actualizó → usar solo días PROCESO (no agregar delta VARI)
                    return DiasCalculo(
                        dias=dias_retraso_proceso,
                        motivo=f"GRUPO 2 (Proceso) + VARI previo: SIMA actualizó ({fecha_inicial_anterior} → {fecha_sima_dt}) → {dias_retraso_proceso} días PROCESO",
                        agregar_texto_vari=True
                    )
            else:
                # Sin datos para comparar, usar VARI + PROCESO por seguridad (delta VARI)
                dias_usar = dias_retraso_vari + dias_retraso_proceso
                return DiasCalculo(
                    dias=dias_usar,
                    motivo=f"GRUPO 2 (Proceso) + VARI previo: Sin datos SIMA → {dias_usar} días (VARI + PROCESO) - delta VARI",
                    agregar_texto_vari=True,
                    usar_dias_totales=False
                )
        else:
            # ═══════════════════════════════════════════════════════════
            # NUNCA tuvo VARI → Solo días PROCESO, SIN texto VARI
            # "Ya se pasó el coche" 🚗💨
            # ═══════════════════════════════════════════════════════════
            return DiasCalculo(
                dias=dias_retraso_proceso,
                motivo=f"GRUPO 2 (Proceso) SIN VARI previo: {dias_retraso_proceso} días PROCESO (ya se pasó el VARI)",
                agregar_texto_vari=False
            )
    
    # ========================================
    # GRUPO 3: POST-PINTURA → 1-2 días (+ delta VARI si aplica)
    # PERO solo si tiene días proceso o observaciones pendientes
    # Si es hoy o mañana → 2 días
    # Si es más adelante → 1 día
    # Si tuvo VARI previo y SIMA no actualizó → dias_vari + 1/2
    # ========================================
    elif grupo == UbicacionGrupo.POST_PINTURA:
        # Verificar si tiene proceso u observaciones pendientes
        panos = int(row.get("panos", 0) or 0)
        revisiones = int(row.get("revisiones", 0) or 0)
        concat_pintura = str(row.get("conca_pintura", "") or "").strip()
        concat_repuestos = str(row.get("conca_repuestos", "") or "").strip()
        
        tiene_proceso = dias_retraso_proceso > 0
        tiene_observaciones = panos >= 2 or revisiones > 0 or concat_pintura or concat_repuestos
        
        # Si NO tiene proceso NI observaciones → NO reprogramar
        if not tiene_proceso and not tiene_observaciones:
            return DiasCalculo(
                dias=0,
                motivo=f"GRUPO 3 (Post-Pintura): Sin proceso ni observaciones → NO reprogramar",
                agregar_texto_vari=False
            )
        
        # SÍ tiene algo → verificar si tiene tiempo de sobra
        if fecha_sima_dt:
            # Calcular días HÁBILES hasta la fecha SIMA (sin domingos ni feriados)
            dias_habiles_hasta_sima = count_business_days_between(today, fecha_sima_dt)
            
            # Si tiene 3+ días hábiles de sobra → NO reprogramar (va a llegar bien)
            if dias_habiles_hasta_sima >= DIAS_HABILES_SOBRA_GRUPO3:
                return DiasCalculo(
                    dias=0,
                    motivo=f"GRUPO 3 (Post-Pintura): Fecha {fecha_sima_dt.strftime('%d/%m')} tiene {dias_habiles_hasta_sima} días hábiles de sobra → NO reprogramar",
                    agregar_texto_vari=False
                )
            
            # Menos de 3 días hábiles → SÍ reprogramar
            # Determinar base: 1 o 2 días según cercanía
            dias_calendario = (fecha_sima_dt - today).days
            dias_base = 2 if dias_calendario <= 1 else 1  # Hoy/mañana=2, después=1
            
            # ═══════════════════════════════════════════════════════════
            # LÓGICA DELTA VARI para GRUPO 3
            # Si tuvo VARI previo y SIMA no actualizó → sumar dias_vari
            # ═══════════════════════════════════════════════════════════
            if tuvo_vari_previo:
                # Comparar fecha SIMA actual con fecha inicial anterior
                if fecha_sima_dt and fecha_inicial_anterior:
                    if fecha_sima_dt == fecha_inicial_anterior:
                        # SIMA NO actualizó → dias_vari + base (1 o 2)
                        dias_usar = dias_retraso_vari + dias_base
                        return DiasCalculo(
                            dias=dias_usar,
                            motivo=f"GRUPO 3 (Post-Pintura) + VARI previo: SIMA NO actualizó → {dias_usar} días (VARI:{dias_retraso_vari} + {dias_base}) - delta VARI",
                            agregar_texto_vari=True
                        )
                    else:
                        # SIMA SÍ actualizó → solo base (1 o 2)
                        return DiasCalculo(
                            dias=dias_base,
                            motivo=f"GRUPO 3 (Post-Pintura) + VARI previo: SIMA actualizó → {dias_base} días (fecha {fecha_sima_dt.strftime('%d/%m')}, {dias_habiles_hasta_sima} días háb)",
                            agregar_texto_vari=False
                        )
                else:
                    # Sin datos para comparar, usar dias_vari + base por seguridad
                    dias_usar = dias_retraso_vari + dias_base
                    return DiasCalculo(
                        dias=dias_usar,
                        motivo=f"GRUPO 3 (Post-Pintura) + VARI previo: Sin datos SIMA → {dias_usar} días (VARI + {dias_base}) - delta VARI",
                        agregar_texto_vari=True
                    )
            else:
                # NO tuvo VARI previo → solo base (1 o 2)
                return DiasCalculo(
                    dias=dias_base,
                    motivo=f"GRUPO 3 (Post-Pintura): Fecha {'cercana' if dias_base == 2 else 'próxima'} ({fecha_sima_dt.strftime('%d/%m')}, {dias_habiles_hasta_sima} días háb) → {dias_base} días",
                    agregar_texto_vari=False
                )
        else:
            # Sin fecha → 2 días por defecto (o +vari si tuvo VARI previo)
            if tuvo_vari_previo:
                dias_usar = dias_retraso_vari + 2
                return DiasCalculo(
                    dias=dias_usar,
                    motivo=f"GRUPO 3 (Post-Pintura) + VARI previo: Sin fecha → {dias_usar} días (VARI + 2) - delta VARI",
                    agregar_texto_vari=True
                )
            else:
                return DiasCalculo(
                    dias=2,
                    motivo="GRUPO 3 (Post-Pintura): Sin fecha → 2 días",
                    agregar_texto_vari=False
                )
    
    # Fallback
    return DiasCalculo(
        dias=0,
        motivo="Grupo no reconocido",
        agregar_texto_vari=False
    )


# ============================================================================
# FUNCIONES DE GEMINI
# ============================================================================

def format_observaciones_gemini_v2(concat_pintura: str, concat_repuestos: str) -> str:
    """
    Usa Gemini con el prompt mejorado para formatear observaciones.
    Incluye TODAS las observaciones sin omitir ninguna.
    """
    try:
        # Si ambos están vacíos, retornar placeholder
        if not (concat_pintura or concat_repuestos):
            return "Reprogramación solicitada"
        
        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            log.warning("No hay GOOGLE_API_KEY configurada")
            return "Reprogramación solicitada"
        
        # Construir prompt
        prompt = GEMINI_OBSERVACIONES_PROMPT.format(
            concat_pintura=concat_pintura if concat_pintura else "N/A",
            concat_repuestos=concat_repuestos if concat_repuestos else "N/A"
        )
        
        llm = ChatGoogleGenerativeAI(
            model="gemini-2.5-flash-lite",
            google_api_key=api_key,
            temperature=0.3
        )
        
        response = llm.invoke([HumanMessage(content=prompt)])
        result = response.content.strip()
        
        # Limitar a 80 palabras por seguridad
        words = result.split()
        if len(words) > 80:
            result = " ".join(words[:80]) + "..."
        
        return result if result else "Reprogramación solicitada"
        
    except Exception as e:
        log.error(f"Error en Gemini observaciones: {e}")
        return "Reprogramación solicitada"



def gemini_smart_select_v2(modelo: str, concesionario_csv: str, observacion: str, valid_concesionarios: list) -> Tuple[str, str, float]:
    """
    OBSOLETO: Usar directamente las funciones de bot.py para mantener consistencia.
    Esta función quedará como wrapper simple por compatibilidad si es necesaria,
    pero la lógica principal se mueve a compute_payload_v2 o se importa directo.
    """
    from bot import gemini_smart_select
    return gemini_smart_select(modelo, concesionario_csv, observacion, valid_concesionarios)


# ============================================================================
# GOOGLE SHEETS - LECTURA DE DATOS
# ============================================================================

MAIN_SHEET_URL = "https://docs.google.com/spreadsheets/d/15nEl-SJ1K6WqgPZikTLwQVaahTTEErZw_V13aLtBB9E/edit?pli=1&gid=256672642#gid=256672642"
MAIN_SHEET_NAME = "REPROGRAMACIONES_CONTANDO_RETRASO_BIRRAK"

PROCESSED_SHEET_URL = "https://docs.google.com/spreadsheets/d/1ZQK3WWW6nWArZcfyoGSXnu1-1J_iry1Ko3pXMuVBgOg/edit?gid=202490678#gid=202490678"


def read_reprogramacion_data() -> Optional[pd.DataFrame]:
    """Lee datos de reprogramación desde Google Sheets."""
    try:
        log.info(f"Descargando datos desde Google Sheets: {MAIN_SHEET_NAME}...")
        
        SCOPES = ['https://www.googleapis.com/auth/spreadsheets.readonly']
        creds = Credentials.from_service_account_file('secrets/sa.json', scopes=SCOPES)
        client = gspread.authorize(creds)
        
        sheet = client.open_by_url(MAIN_SHEET_URL)
        worksheet = None
        
        for ws in sheet.worksheets():
            if MAIN_SHEET_NAME in ws.title:
                worksheet = ws
                break
        
        if not worksheet:
            worksheet = sheet.get_worksheet_by_id(256672642)
        
        if not worksheet:
            log.error(f"No se encontró la hoja {MAIN_SHEET_NAME}")
            return None
        
        records = worksheet.get_all_records()
        if not records:
            log.warning("No hay datos en la hoja")
            return None
        
        df = pd.DataFrame(records)
        log.info(f"Descargados {len(df)} registros")
        
        return df
        
    except Exception as e:
        log.error(f"Error descargando datos: {e}")
        return None


def get_processed_vins_history() -> dict:
    """
    Obtiene historial de VINs ya procesados.
    Retorna dict {vin_17: {tiene_vari, solo_vari, fecha_inicial, nueva_fecha, ...}}
    """
    from bot import get_processed_vins_from_sheets
    import sys
    from io import StringIO
    
    # Capturar stdout para silenciar los logs molestos
    old_stdout = sys.stdout
    sys.stdout = StringIO()
    
    try:
        result = get_processed_vins_from_sheets()
    finally:
        sys.stdout = old_stdout
    
    return result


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


def prepare_dataframe(df: pd.DataFrame, requested_vins=None) -> pd.DataFrame:
    """Prepara el DataFrame con tipos correctos y filtros iniciales."""
    
    # Mapeo de columnas
    column_map = {
        "vin": "vin",
        "marca": "marca",
        "modelo": "modelo",
        "color": "color",
        "concesionario": "concesionario_raw",
        "observación": "observacion",
        "observacion": "observacion",
        "ubicación": "ubicacion",
        "ubicacion": "ubicacion",
        "fecha planificada (sima)": "fecha_sima",
        "días": "dias",
        "dias": "dias",
        "dias-retraso-proceso": "dias_retraso_proceso",
        "dias-retraso-vari": "dias_retraso_vari",
        "status birrak": "status_birrak",
        "cuantos paños por vin": "panos",
        "cuantas revisiones por vin": "revisiones",
        "concatenado repuestos": "conca_repuestos",
        "concatenado pintura": "conca_pintura",
        "importador": "importador",  # NUEVO CAMPO
    }
    
    # Renombrar columnas
    rename_map = {}
    for col in df.columns:
        key = normalize_text(col)
        if key in column_map:
            rename_map[col] = column_map[key]
    df = df.rename(columns=rename_map)
    
    # Asegurar columnas existen
    for col in ["vin", "modelo", "concesionario_raw", "ubicacion", "dias", "dias_retraso_vari", "dias_retraso_proceso"]:
        if col not in df.columns:
            df[col] = "" if col in ["vin", "modelo", "concesionario_raw", "ubicacion"] else 0
    
    # Tipos de datos
    df["vin"] = df["vin"].astype(str).str.strip()
    df["modelo"] = df["modelo"].astype(str).str.strip()
    df["ubicacion"] = df["ubicacion"].fillna("").astype(str).str.strip()
    df["concesionario_raw"] = df["concesionario_raw"].fillna("").astype(str).str.strip()
    df["observacion"] = df["observacion"].fillna("").astype(str) if "observacion" in df.columns else ""
    df["conca_pintura"] = df["conca_pintura"].fillna("").astype(str) if "conca_pintura" in df.columns else ""
    df["conca_repuestos"] = df["conca_repuestos"].fillna("").astype(str) if "conca_repuestos" in df.columns else ""
    
    df["dias"] = pd.to_numeric(df["dias"], errors="coerce").fillna(0).astype(int)
    df["dias_retraso_vari"] = pd.to_numeric(df["dias_retraso_vari"], errors="coerce").fillna(0).astype(int)
    df["dias_retraso_proceso"] = pd.to_numeric(df["dias_retraso_proceso"], errors="coerce").fillna(0).astype(int)
    df["panos"] = pd.to_numeric(df.get("panos", 0), errors="coerce").fillna(0).astype(int)
    df["revisiones"] = pd.to_numeric(df.get("revisiones", 0), errors="coerce").fillna(0).astype(int)
    
    # Parsear fecha SIMA
    if "fecha_sima" in df.columns:
        df["fecha_sima_dt"] = pd.to_datetime(df["fecha_sima"], dayfirst=True, errors="coerce").dt.date
    else:
        df["fecha_sima_dt"] = None
    
    # Filtrar registros válidos
    original_len = len(df)
    
    # VIN no vacío
    df = df[df["vin"].str.len() >= 10]
    
    # ═══════════════════════════════════════════════════════════
    # DEDUPLICAR POR VIN - Tomar solo la primera ocurrencia
    # Esto evita procesar el mismo VIN múltiples veces
    # ═══════════════════════════════════════════════════════════
    vin_key_col = df["vin"].str[:17]  # Usar primeros 17 chars como key
    duplicados_antes = df.duplicated(subset=["vin"], keep='first').sum()
    
    if duplicados_antes > 0:
        log.warning(f"⚠️  DUPLICADOS DETECTADOS: {duplicados_antes} VINs duplicados en origen")
        log.warning(f"   Tomando solo la primera ocurrencia de cada VIN")
        df = df.drop_duplicates(subset=["vin"], keep='first')
    
    # Fecha SIMA válida
    df = df[df["fecha_sima_dt"].notna()]
    
    # Días > 0 (al menos uno de los campos)
    df = df[(df["dias"] > 0) | (df["dias_retraso_vari"] > 0) | (df["dias_retraso_proceso"] > 0)]
    
    # Ubicación válida (excluir vacías, guiones, LISTOS-REVISADO, DESPACHO)
    df = df[~df["ubicacion"].apply(is_bad_ubicacion)]
    
    # Cargar VINs específicos que pueden reprogramarse aunque la fecha pasó
    vins_especificos = load_vins_especificos()
    
    # Fecha SIMA debe ser > HOY (mínimo mañana para reprogramar)
    # EXCEPCIÓN: VINs en vins_especificos.csv o VINs solicitados específicamente
    today = datetime.now().date()
    
    # Identificar VINs con fecha pasada o de hoy
    fecha_pasada_df = df[df["fecha_sima_dt"] <= today]
    
    if len(fecha_pasada_df) > 0:
        # Filtrar los que NO están en vins_especificos ni en requested_vins
        vins_a_excluir = []
        vins_permitidos_especificos = []
        
        for _, row in fecha_pasada_df.iterrows():
            vin = row["vin"][:17]
            esta_en_especificos = vin in vins_especificos
            esta_en_requested = requested_vins and any(vin in rv for rv in requested_vins)
            
            if esta_en_especificos or esta_en_requested:
                vins_permitidos_especificos.append(vin)
            else:
                vins_a_excluir.append(row)
        
        if vins_permitidos_especificos:
            log.info(f"📋 {len(vins_permitidos_especificos)} VINs específicos permitidos aunque fecha pasó")
        
        if vins_a_excluir:
            log.warning(f"⚠️  Excluidos {len(vins_a_excluir)} VINs con fecha SIMA ≤ HOY (se pasó el coche)")
            
            # Registrar en archivo de ALERTAS DE FECHA PASADA
            for row in vins_a_excluir:
                add_vin_to_alerta_fecha_pasada(
                    vin=row["vin"],
                    modelo=row.get("modelo", "N/A"),
                    color=row.get("color", "N/A"),
                    fecha_sima=row["fecha_sima_dt"],
                    ubicacion=row.get("ubicacion", "N/A"),
                    dias_proceso=row.get("dias_retraso_proceso", 0),
                    reason=f"Fecha SIMA {row['fecha_sima_dt']} ≤ HOY - Se pasó el coche"
                )
            
            log.info(f"✅ {len(vins_a_excluir)} VINs agregados a {ALERTAS_FECHA_PASADA_CSV}")
            
            # Excluir del DataFrame (solo los que no son específicos)
            vins_excluir_set = {row["vin"][:17] for row in vins_a_excluir}
            df = df[~df["vin"].str[:17].isin(vins_excluir_set)]
    
    log.info(f"Preparado DataFrame: {original_len} → {len(df)} registros válidos")
    
    return df.reset_index(drop=True)


# ============================================================================
# PAYLOAD Y FORMULARIO
# ============================================================================

# Mapeo de número de mes a abreviatura en ESPAÑOL (formato del datepicker)
MESES_ABREV = {
    1: "Ene", 2: "Feb", 3: "Mar", 4: "Abr", 5: "May", 6: "Jun",
    7: "Jul", 8: "Ago", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dic"
}

def format_fecha(dt_obj) -> str:
    """Formatea fecha para el formulario."""
    return dt_obj.strftime("%d %b %Y")


def obtener_mes_actual_datepicker(widget_frame) -> tuple[int, int]:
    """
    Lee el mes y año actual mostrado en el datepicker de Zebra.
    
    Returns:
        (mes, año) donde mes es 1-12
    """
    try:
        # El caption del datepicker muestra algo como "February 2026" o "Febrero 2026"

        
        # Parsear el texto (ej: "February 2026" o "Febrero 2026")
        parts = caption_text.strip().split()
        mes_texto = parts[0]
        año = int(parts[1])
        
        # Mapeo de nombres de mes en inglés/español a número
        MESES_NOMBRES = {
            "january": 1, "febrero": 2, "february": 2, "march": 3, "marzo": 3,
            "april": 4, "abril": 4, "may": 5, "mayo": 5, "june": 6, "junio": 6,
            "july": 7, "julio": 7, "august": 8, "agosto": 8, "september": 9, "septiembre": 9,
            "october": 10, "octubre": 10, "november": 11, "noviembre": 11, "december": 12, "diciembre": 12,
            "jan": 1, "ene": 1, "feb": 2, "mar": 3, "apr": 4, "abr": 4,
            "jun": 6, "jul": 7, "aug": 8, "ago": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12, "dic": 12
        }
        
        mes = MESES_NOMBRES.get(mes_texto.lower(), 1)
        
        return mes, año
    except Exception as e:
        log.warning(f"Error obteniendo mes del datepicker: {e}. Asumiendo mes actual.")
        hoy = datetime.now()
        return hoy.month, hoy.year


def verificar_fecha_campo(actual_val: str, fecha_esperada) -> bool:
    """
    Verifica que el valor del campo de fecha coincida EXACTAMENTE con la fecha esperada.
    
    Args:
        actual_val: Valor leído del campo (ej: "04 Feb 2026")
        fecha_esperada: datetime.date o datetime con la fecha esperada
    
    Returns:
        True si coincide día, mes Y año. False en caso contrario.
    """
    expected_day = str(fecha_esperada.day).zfill(2)  # "04"
    expected_month = MESES_ABREV.get(fecha_esperada.month, "")  # "Feb"
    expected_year = str(fecha_esperada.year)  # "2026"
    
    # Verificar que los tres componentes estén presentes
    day_ok = expected_day in actual_val
    month_ok = expected_month in actual_val
    year_ok = expected_year in actual_val
    
    return day_ok and month_ok and year_ok


def compute_payload_v2(
    row: pd.Series,
    grupo: UbicacionGrupo,
    dias_calc: DiasCalculo,
    historico_vin: Optional[dict] = None
) -> dict:
    """
    Calcula el payload para el formulario.
    """
    today = datetime.now().date()
    fecha_sima_dt = row["fecha_sima_dt"]
    
    # Fecha inicial: ajustar si es pasada
    if fecha_sima_dt < today:
        fecha_inicial_dt = today
        log.debug(f"Fecha SIMA {fecha_sima_dt} < HOY → usando {today}")
    else:
        fecha_inicial_dt = fecha_sima_dt
    
    # Calcular fecha reprogramada
    dias = dias_calc.dias
    fecha_reprog_dt = add_business_days(fecha_inicial_dt, dias)
    
    # Obtener concesionario e importador
    # ═══════════════════════════════════════════════════════════════════════
    # NUEVA LÓGICA ROBUSTA (Igual a bot.py) + IMPORTADOR POR COLUMNA
    # ═══════════════════════════════════════════════════════════════════════
    from bot import gemini_smart_select, choose_concesionario
    
    # 1. Llamar a Gemini (siempre retorna importador, concesionario, score)
    #    Aunque ignoremos el importador de Gemini si leemos columna, lo usamos para el concesionario
    gemini_result = gemini_smart_select(
        row.get("modelo", ""), 
        row.get("concesionario_raw", ""), 
        row.get("observacion", ""), 
        VALID_CONCESIONARIOS
    )
    
    # 2. Elegir CONCESIONARIO con red de seguridad (Gemini -> Observación -> CSV)
    #    Pasamos el resultado de Gemini para que lo priorice si es bueno
    concesionario, score = choose_concesionario(
        row.get("modelo", ""), 
        row.get("concesionario_raw", ""), 
        row.get("observacion", ""), 
        VALID_CONCESIONARIOS,
        precalc_result=gemini_result
    )
    
    # 3. Elegir IMPORTADOR (Prioridad: Columna -> VIN -> Gemini)
    importador_col = str(row.get("importador", "")).strip()
    
    if importador_col:
        # Prioridad 1: Columna 'IMPORTADOR' del sheet
        importador = importador_col
        log.debug(f"Importador desde columna: {importador}")
    else:
        # Si no hay columna IMPORTADOR, es un error crítico. No adivinar.
        log.error(f"❌ VIN {row.get('vin')} NO tiene IMPORTADOR en el Excel. Saltando.")
        
        # Registrar en CSV de errores
        import csv
        error_file = "vins_error_importador.csv"
        file_exists = os.path.exists(error_file)
        
        try:
            with open(error_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                if not file_exists:
                    writer.writerow(["vin", "modelo", "observacion", "fecha_registro"])
                writer.writerow([
                    row.get("vin"), 
                    row.get("modelo"), 
                    "Falta columna IMPORTADOR", 
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                ])
        except Exception as e:
            log.error(f"Error escribiendo en {error_file}: {e}")
            
        # Retornar payload incompleto o manejar el error arriba
        # Para evitar romper el flujo, retornamos None en importador y lo manejamos en el loop principal
        importador = None
    
    # Generar observaciones
    concat_pintura = row.get("conca_pintura", "") or ""
    concat_repuestos = row.get("conca_repuestos", "") or ""
    
    if grupo == UbicacionGrupo.PRE_PINTURA:
        # Si tiene observaciones de proceso, usar Gemini + VARI
        if concat_pintura or concat_repuestos:
            observaciones = format_observaciones_gemini_v2(concat_pintura, concat_repuestos)
            # Agregar texto VARI
            if observaciones and not observaciones.endswith("."):
                observaciones += ". "
            elif observaciones:
                observaciones += " "
            observaciones += TEXTO_RETRASO_VARI
        else:
            # Solo texto VARI
            observaciones = TEXTO_RETRASO_VARI
    elif grupo == UbicacionGrupo.PROCESO:
        # Gemini + (opcionalmente VARI)
        observaciones = format_observaciones_gemini_v2(concat_pintura, concat_repuestos)
        if dias_calc.agregar_texto_vari:
            if observaciones and not observaciones.endswith("."):
                observaciones += ". "
            elif observaciones:
                observaciones += " "
            observaciones += TEXTO_RETRASO_VARI
    else:
        # Grupo 3: Post-pintura
        if concat_pintura or concat_repuestos:
            observaciones = format_observaciones_gemini_v2(concat_pintura, concat_repuestos)
        else:
            observaciones = "Reprogramación solicitada"
    
    # Motivos de reprogramación (checkboxes)
    motivos = []
    panos = row.get("panos", 0) or 0
    revisiones = row.get("revisiones", 0) or 0
    
    if panos >= 2:
        motivos.append("Pintura")
    if revisiones > 0 or concat_repuestos:
        motivos.append("Repuestos")
    if TEXTO_RETRASO_VARI in observaciones or "Retraso en entrega" in observaciones:
        motivos.append("Demora de Almacén")
    
    return {
        "vin": row["vin"][:17],
        "modelo": row["modelo"],
        "importador": importador,
        "concesionario": concesionario,
        "concesionario_score": score,
        "fecha_inicial_dt": fecha_inicial_dt,
        "fecha_reprog_dt": fecha_reprog_dt,
        "fecha_inicial": format_fecha(fecha_inicial_dt),
        "fecha_reprogramada": format_fecha(fecha_reprog_dt),
        "observaciones": observaciones,
        "motivos_reprogramacion": motivos,
        "dias": dias,
        "grupo": grupo.value,
        "motivo_calculo": dias_calc.motivo,
        "agregar_texto_vari": dias_calc.agregar_texto_vari,
    }


def log_reprogramacion_detalle(vin: str, row: pd.Series, payload: dict, grupo: UbicacionGrupo, dias_calc: DiasCalculo):
    """Loggea información detallada de la reprogramación."""
    obs_truncado = payload['observaciones']
    if len(obs_truncado) > 65:
        obs_truncado = obs_truncado[:65] + "..."
    
    print(f"""
┌──────────────────────────────────────────────────────────────────────────────┐
│ VIN: {vin:<70} │
├──────────────────────────────────────────────────────────────────────────────┤
│ Modelo:           {payload['modelo']:<59} │
│ Concesionario:    {payload['concesionario']:<45} (score: {payload['concesionario_score']:.2f}) │
│ Importador:       {payload['importador']:<59} │
│ Importador (CSV): {str(row.get('importador', 'N/A')):<59} │
│ Ubicación:        {row.get('ubicacion', 'N/A'):<59} │
│ Grupo:            {grupo.value:<59} │
├──────────────────────────────────────────────────────────────────────────────┤
│ 📅 FECHAS:                                                                   │
│   • Fecha SIMA:        {str(row.get('fecha_sima_dt', 'N/A')):<49} │
│   • Fecha Inicial:     {payload['fecha_inicial']:<49} │
│   • Fecha Final:       {payload['fecha_reprogramada']:<49} │
├──────────────────────────────────────────────────────────────────────────────┤
│ 🔢 DÍAS:                                                                     │
│   • Días Vari (CSV):    {row.get('dias_retraso_vari', 0):<48} │
│   • Días Proceso (CSV): {row.get('dias_retraso_proceso', 0):<48} │
│   • Días Total (CSV):   {row.get('dias', 0):<48} │
│   ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━│
│   ▶ Días a usar:       {payload['dias']:<49} │
│   ▶ Agregar VARI:      {'✅ SÍ' if dias_calc.agregar_texto_vari else '❌ NO':<49} │
├──────────────────────────────────────────────────────────────────────────────┤
│ 💡 MOTIVO:                                                                   │
│   {dias_calc.motivo:<74} │
├──────────────────────────────────────────────────────────────────────────────┤
│ 📝 OBSERVACIONES:                                                            │
│   {obs_truncado:<74} │
│                                                                              │
│ 🏷️  MOTIVOS CHECKBOX: {str(payload['motivos_reprogramacion']):<52} │
└──────────────────────────────────────────────────────────────────────────────┘
    """)


# ============================================================================
# LLENADO DE FORMULARIO
# ============================================================================

def fill_form_v2(frame: Frame, payload: dict, submit: bool = False) -> bool:
    """
    Llena el formulario de reprogramación.
    
    Args:
        frame: Frame del formulario Jotform
        payload: Datos a llenar
        submit: Si True, hace click en enviar. Si False, solo rellena.
    
    Returns:
        True si fue exitoso, False si hubo error
    """
    try:
        # 1. VIN
        frame.locator("#input_171").fill(payload["vin"])
        frame.wait_for_timeout(500)
        
        # 2. Modelo
        frame.locator("#input_181").fill(payload["modelo"])
        frame.wait_for_timeout(500)
        
        # 3. Importador
        imp_sel = frame.locator("#input_210")
        if imp_sel.is_visible():
            imp_sel.select_option(label=payload["importador"])
        frame.wait_for_timeout(500)
        
        # 4. Concesionario
        conc_sel = frame.locator("#input_211")
        if conc_sel.is_visible():
            conc_sel.select_option(label=payload["concesionario"])
        frame.wait_for_timeout(500)
        
        # 5. Fechas (widget especial)
        widget_frame = frame.frame_locator("#customFieldFrame_170")
        widget_frame.locator("#date-container").wait_for(state="visible", timeout=5000)
        
        # 5a. Fecha Inicial (CON VERIFICACIÓN Y REINTENTOS)
        fecha_inicial_dt = payload["fecha_inicial_dt"]
        dia_inicial = fecha_inicial_dt.day
        day_selector = "div.Zebra_DatePicker:not(.dp_hidden) table.dp_daypicker td:not(.dp_disabled):not(.dp_not_in_month)"
        
        max_retries_inicial = 3
        fecha_inicial_success = False
        
        for attempt_inicial in range(max_retries_inicial):
            try:
                # Si no es el primer intento, cerrar el datepicker primero para resetear
                if attempt_inicial > 0:
                    frame.page.keyboard.press("Escape")
                    frame.wait_for_timeout(500)
                
                # Determinar desde qué mes se abrirá el datepicker
                if attempt_inicial == 0:
                    # Primer intento: asumimos que se abre en el mes actual del sistema
                    hoy = datetime.now()
                    mes_base = hoy.month
                    año_base = hoy.year
                else:
                    # Reintentos: el datepicker se abre en el mes donde quedó la fecha anterior (feedback)
                    fecha_actual_campo = widget_frame.locator("#check-in").input_value()
                    try:
                        # Parsear la fecha del campo (formato: "03 Mar 2026")
                        parts = fecha_actual_campo.split()
                        mes_texto = parts[1]
                        año_base = int(parts[2])
                        # Convertir mes abreviado a número
                        mes_base = next((num for num, abrev in MESES_ABREV.items() if abrev == mes_texto), hoy.month)
                        log.debug(f"Reintento {attempt_inicial}: campo tiene '{fecha_actual_campo}', datepicker se abrirá en {mes_texto} {año_base}")
                    except:
                        # Si falla el parseo, asumir mes actual del sistema
                        hoy = datetime.now()
                        mes_base = hoy.month
                        año_base = hoy.year
                
                check_in_btn = widget_frame.locator("#check-in").locator("..").locator("button.Zebra_DatePicker_Icon")
                check_in_btn.click()
                frame.wait_for_timeout(1000)
                
                widget_frame.locator("div.Zebra_DatePicker:not(.dp_hidden)").wait_for(state="visible", timeout=5000)
                
                # Calcular cuántos meses navegar desde el mes base
                meses_diferencia = (fecha_inicial_dt.year - año_base) * 12 + (fecha_inicial_dt.month - mes_base)
                
                log.debug(f"Navegando desde {MESES_ABREV.get(mes_base, mes_base)} {año_base}: {meses_diferencia} meses hasta {fecha_inicial_dt.strftime('%b %Y')}")
                
                # Navegar al mes correcto
                if meses_diferencia > 0:
                    for _ in range(meses_diferencia):
                        next_btn = widget_frame.locator("div.Zebra_DatePicker:not(.dp_hidden) .dp_next")
                        next_btn.click()
                        frame.wait_for_timeout(400)
                elif meses_diferencia < 0:
                    for _ in range(abs(meses_diferencia)):
                        prev_btn = widget_frame.locator("div.Zebra_DatePicker:not(.dp_hidden) .dp_previous")
                        prev_btn.click()
                        frame.wait_for_timeout(400)
                
                # Seleccionar día
                days = widget_frame.locator(day_selector).all()
                
                for day in days:
                    if day.inner_text().strip() == str(dia_inicial):
                        day.click()
                        log.debug(f"Click en día {dia_inicial} (fecha inicial)")
                        break
                
                frame.wait_for_timeout(800)
                
                # VERIFICAR FECHA INICIAL (día, mes Y año)
                actual_val_inicial = widget_frame.locator("#check-in").input_value()
                
                if verificar_fecha_campo(actual_val_inicial, fecha_inicial_dt):
                    log.info(f"✓ Fecha inicial verificada: {actual_val_inicial}")
                    fecha_inicial_success = True
                    break
                else:
                    expected_str = format_fecha(fecha_inicial_dt)
                    log.warning(f"Fecha inicial no coincide: esperado {expected_str}, actual: {actual_val_inicial} (intento {attempt_inicial+1})")
                    
            except Exception as e:
                log.warning(f"Error en intento {attempt_inicial+1} de fecha inicial: {e}")
        
        if not fecha_inicial_success:
            log.error("ERROR: No se pudo establecer la fecha inicial correcta")
            
            # Registrar fallo en CSV
            ultima_fecha_obtenida = widget_frame.locator("#check-in").input_value()
            registrar_fallo_verificacion_fecha(
                vin=payload["vin"],
                modelo=payload["modelo"],
                tipo_fecha="FECHA_INICIAL",
                fecha_esperada=fecha_inicial_dt,
                fecha_obtenida=ultima_fecha_obtenida,
                motivo=f"Bot no pudo seleccionar {format_fecha(fecha_inicial_dt)} tras {max_retries_inicial} intentos. Previno reprogramación con fecha inicial incorrecta."
            )
            
            return False
        
        frame.wait_for_timeout(500)
        
        # 5b. Fecha Reprogramada
        fecha_reprog_dt = payload["fecha_reprog_dt"]
        dia_reprog = fecha_reprog_dt.day
        
        max_retries = 3
        date_success = False
        
        for attempt in range(max_retries):
            try:
                # Si no es el primer intento, cerrar el datepicker primero para resetear
                if attempt > 0:
                    frame.page.keyboard.press("Escape")
                    frame.wait_for_timeout(500)
                
                # Determinar desde qué mes se abrirá el datepicker
                if attempt == 0:
                    # Primer intento: el datepicker se abre desde la fecha inicial
                    mes_base = fecha_inicial_dt.month
                    año_base = fecha_inicial_dt.year
                else:
                    # Reintentos: el datepicker se abre en el mes donde quedó la fecha anterior (feedback)
                    fecha_actual_campo = widget_frame.locator("#check-out").input_value()
                    try:
                        # Parsear la fecha del campo (formato: "03 Mar 2026")
                        parts = fecha_actual_campo.split()
                        mes_texto = parts[1]
                        año_base = int(parts[2])
                        # Convertir mes abreviado a número
                        mes_base = next((num for num, abrev in MESES_ABREV.items() if abrev == mes_texto), fecha_inicial_dt.month)
                        log.debug(f"Reintento {attempt}: campo tiene '{fecha_actual_campo}', datepicker se abrirá en {mes_texto} {año_base}")
                    except:
                        # Si falla el parseo, asumir fecha inicial
                        mes_base = fecha_inicial_dt.month
                        año_base = fecha_inicial_dt.year
                
                check_out_btn = widget_frame.locator("#check-out").locator("..").locator("button.Zebra_DatePicker_Icon")
                check_out_btn.click()
                frame.wait_for_timeout(1000)
                
                widget_frame.locator("div.Zebra_DatePicker:not(.dp_hidden)").wait_for(state="visible", timeout=5000)
                
                # Calcular cuántos meses navegar desde el mes base
                meses_diferencia = (fecha_reprog_dt.year - año_base) * 12 + (fecha_reprog_dt.month - mes_base)
                
                log.debug(f"Navegando desde {MESES_ABREV.get(mes_base, mes_base)} {año_base}: {meses_diferencia} meses hasta {fecha_reprog_dt.strftime('%b %Y')}")
                
                # Navegar al mes correcto
                if meses_diferencia > 0:
                    for _ in range(meses_diferencia):
                        next_btn = widget_frame.locator("div.Zebra_DatePicker:not(.dp_hidden) .dp_next")
                        next_btn.click()
                        frame.wait_for_timeout(400)
                elif meses_diferencia < 0:
                    for _ in range(abs(meses_diferencia)):
                        prev_btn = widget_frame.locator("div.Zebra_DatePicker:not(.dp_hidden) .dp_previous")
                        prev_btn.click()
                        frame.wait_for_timeout(400)
                
                # Seleccionar día
                days2 = widget_frame.locator(day_selector).all()
                
                for day in days2:
                    if day.inner_text().strip() == str(dia_reprog):
                        day.click()
                        log.debug(f"Click en día {dia_reprog} (fecha reprogramada)")
                        break
                
                frame.wait_for_timeout(800)
                
                # Verificar fecha reprogramada (día, mes Y año)
                actual_val = widget_frame.locator("#check-out").input_value()
                
                if verificar_fecha_campo(actual_val, fecha_reprog_dt):
                    log.info(f"✓ Fecha reprogramada verificada: {actual_val}")
                    date_success = True
                    break
                else:
                    expected_str = format_fecha(fecha_reprog_dt)
                    log.warning(f"Fecha reprogramada no coincide: esperado {expected_str}, actual: {actual_val} (intento {attempt+1})")
                    
            except Exception as e:
                log.warning(f"Error en intento {attempt+1} de fecha: {e}")
        
        if not date_success:
            log.error("ERROR: No se pudo establecer la fecha reprogramada correcta")
            
            # Registrar fallo en CSV
            ultima_fecha_obtenida = widget_frame.locator("#check-out").input_value()
            registrar_fallo_verificacion_fecha(
                vin=payload["vin"],
                modelo=payload["modelo"],
                tipo_fecha="FECHA_REPROGRAMADA",
                fecha_esperada=fecha_reprog_dt,
                fecha_obtenida=ultima_fecha_obtenida,
                motivo=f"Bot no pudo seleccionar {format_fecha(fecha_reprog_dt)} tras {max_retries} intentos. Previno reprogramación incorrecta (esperaba {format_fecha(fecha_reprog_dt)} pero obtuvo {ultima_fecha_obtenida})."
            )
            
            return False
        
        # 6. Motivos de reprogramación (checkboxes)
        CONCESIONARIOS_CON_MOTIVO = ["REVO MOTORS S.A.", "VW Camacho", "VW Surquillo", "VW San Miguel", "VW San Borja", "Audi Derby", "FLOTAS VW", "Audi Surquillo"]
        
        if payload["concesionario"] in CONCESIONARIOS_CON_MOTIVO:
            try:
                motivo_container = frame.locator("#id_212")
                motivo_container.wait_for(state="visible", timeout=10000)
                motivo_container.scroll_into_view_if_needed()
                frame.wait_for_timeout(500)
                
                motivos = payload.get("motivos_reprogramacion", [])
                
                if "Pintura" in motivos:
                    frame.locator("#label_input_212_1").click(force=True)
                    frame.wait_for_timeout(200)
                
                if "Repuestos" in motivos:
                    frame.locator("#label_input_212_2").click(force=True)
                    frame.wait_for_timeout(200)
                
                if "Demora de Almacén" in motivos:
                    frame.locator("#label_input_212_0").click(force=True)
                    frame.wait_for_timeout(200)
                    
            except Exception as e:
                log.warning(f"No se pudo marcar motivos: {e}")
        
        # 7. Observaciones
        frame.locator("#input_183").fill(payload["observaciones"])
        frame.wait_for_timeout(1000)
        
        # 8. Enviar (solo si submit=True)
        if submit:
            log.info("Enviando formulario...")
            frame.locator("#input_154").click()
            
            # Esperar confirmación
            try:
                confirmacion = "text=/[Hh]emos recibido|registro de [Rr]eprogramación/i"
                frame.locator(confirmacion).first.wait_for(state="visible", timeout=15000)
                log.info(f"✓ Confirmación detectada para {payload['vin']}")
            except Exception as e:
                log.warning(f"No se detectó confirmación, pero continuando: {e}")
            
            frame.wait_for_timeout(1000)
        else:
            log.info("🔵 Modo TEST: Formulario llenado, esperando acción humana...")
        
        return True
        
    except Exception as e:
        log.error(f"Error llenando formulario: {e}")
        import traceback
        traceback.print_exc()
        return False


def wait_for_human_submit(frame: Frame, timeout_seconds: int = 300) -> bool:
    """
    Espera a que el humano envíe el formulario.
    Detecta cuando aparece la pantalla de confirmación.
    
    Args:
        frame: Frame del formulario
        timeout_seconds: Tiempo máximo de espera
    
    Returns:
        True si se detectó confirmación, False si timeout
    """
    log.info(f"⏳ Esperando envío humano (máx {timeout_seconds}s)...")
    log.info("   👉 Revisa el formulario y clickea ENVIAR cuando esté listo")
    
    start_time = time.time()
    check_interval = 1  # Verificar cada segundo
    
    # Primero verificar que NO esté visible el mensaje (limpiar estado previo)
    try:
        confirmacion = frame.locator("text=/[Hh]emos recibido|registro de [Rr]eprogramación/i")
        if confirmacion.count() > 0 and confirmacion.first.is_visible():
            log.warning("⚠️  Mensaje de confirmación ya visible (de envío anterior), esperando que desaparezca...")
            # Esperar a que desaparezca (cuando se recargue la página)
            time.sleep(2)
    except Exception:
        pass
    
    # Ahora sí esperar a que APAREZCA (nuevo envío)
    dots_count = 0
    while (time.time() - start_time) < timeout_seconds:
        try:
            confirmacion = frame.locator("text=/[Hh]emos recibido|registro de [Rr]eprogramación/i")
            
            # Verificar que esté visible Y que el contenido sea correcto
            if confirmacion.count() > 0:
                first_elem = confirmacion.first
                if first_elem.is_visible():
                    text_content = first_elem.text_content()
                    if "recibido" in text_content.lower() or "reprogramación" in text_content.lower():
                        log.info("\n✓ Confirmación detectada - Humano envió el formulario")
                        return True
        except Exception:
            pass
        
        # Mostrar progreso visual
        dots_count += 1
        if dots_count % 5 == 0:
            elapsed = int(time.time() - start_time)
            remaining = timeout_seconds - elapsed
            log.info(f"   ⏳ Esperando... ({elapsed}s / {timeout_seconds}s - {remaining}s restantes)")
        
        time.sleep(check_interval)
    
    log.warning("⏰ Timeout esperando envío humano")
    return False


# ============================================================================
# CICLOS PRINCIPALES
# ============================================================================

def run_test_cycle(marcas: list = None, specific_vins: list = None):
    """
    Ejecuta ciclo en MODO TEST.
    Rellena formularios pero NO envía. Espera confirmación humana.
    """
    log.info("="*60)
    log.info("🧪 MODO TEST - Rellena pero NO envía automáticamente")
    log.info("="*60)
    
    cfg = load_config()
    
    # 1. Leer datos
    df_raw = read_reprogramacion_data()
    if df_raw is None or df_raw.empty:
        log.error("No se pudieron cargar datos")
        return
    
    df = prepare_dataframe(df_raw, requested_vins=specific_vins)
    
    if specific_vins:
        df = df[df["vin"].isin(specific_vins)]
        log.info(f"Filtrado por VINs específicos: {len(df)}")
    
    if marcas:
        log.info(f"Intentando filtrar por marcas: {marcas}")
        
        # Verificar si existe la columna marca
        if "marca" in df.columns:
            # Crear patrón de búsqueda case-insensitive
            # Para "VW Comerciales" y "VW Pasajeros", buscar variantes
            patterns = []
            for m in marcas:
                if "VW" in m.upper():
                    if "COMERCIAL" in m.upper():
                        patterns.append("VW COMERCIALES|VW-COMERCIALES|VWCOMERCIALES")
                    elif "PASAJERO" in m.upper():
                        patterns.append("VW PASAJEROS|VW-PASAJEROS|VWPASAJEROS")
                    else:
                        patterns.append("VW")
                else:
                    patterns.append(m.upper())
            
            pattern = "|".join(patterns)
            df = df[df["marca"].astype(str).str.upper().str.contains(pattern, na=False, regex=True)]
            log.info(f"Filtrado por marcas {marcas}: {len(df)} registros")
        else:
            log.warning("Columna 'marca' no encontrada, usando 'modelo' como fallback")
            # Fallback: buscar en modelo
            pattern = "|".join([m.upper() for m in marcas])
            df = df[df["modelo"].astype(str).str.upper().str.contains(pattern, na=False, regex=True)]
            log.info(f"Filtrado por marcas en modelo: {len(df)} registros")
    
    if df.empty:
        log.warning("No hay registros para procesar")
        return
    
    # 2. Obtener historial
    historico = get_processed_vins_history()
    log.info(f"Historial cargado: {len(historico)} VINs procesados previamente")
    
    # 2.5. Cargar VINs en alerta VARI (no se reprograman)
    vins_en_alerta = load_vins_alerta()
    
    # 3. Pre-filtrar para contar cuántos se procesarán realmente
    vins_a_procesar = []
    vins_omitidos = []
    vins_nuevas_alertas = []  # VINs que se agregarán a alertas
    vins_procesados_sesion = set()  # 🔒 Tracking de VINs procesados en esta sesión
    
    for idx, row in df.iterrows():
        vin = row["vin"]
        vin_key = vin[:17]
        ubicacion = row.get("ubicacion", "")
        
        # 🔒 Verificar si ya se procesó en esta sesión (evitar duplicados)
        if vin_key in vins_procesados_sesion:
            vins_omitidos.append((vin, "Duplicado en esta sesión"))
            continue
        vins_procesados_sesion.add(vin_key)
        
        # Verificar si está en alertas VARI
        if vin_key in vins_en_alerta:
            vins_omitidos.append((vin, "En alerta VARI (>4 días) - requiere revisión manual"))
            continue
        
        # Determinar grupo
        grupo = determine_grupo(ubicacion)
        
        if grupo == UbicacionGrupo.INVALIDO:
            vins_omitidos.append((vin, f"Ubicación inválida: '{ubicacion}'"))
            continue
        
        # Verificar si tiene más de 4 días VARI (nueva alerta)
        dias_vari = int(row.get("dias_retraso_vari", 0) or 0)
        if dias_vari > UMBRAL_DIAS_VARI_ALERTA and grupo in (UbicacionGrupo.PRE_PINTURA, UbicacionGrupo.PROCESO):
            modelo = row.get("modelo", "")
            color = row.get("color", "N/A")
            reason = f"Más de {UMBRAL_DIAS_VARI_ALERTA} días VARI ({dias_vari} días) - ADVERTENCIA"
            vins_nuevas_alertas.append((vin, modelo, color, dias_vari, reason))
            vins_omitidos.append((vin, reason))
            continue
        
        # Verificar historial
        # ═══════════════════════════════════════════════════════════════════════
        # LÓGICA DE REPROGRAMACIÓN:
        # - Si es VIN específico → SALTAR filtro de historial (forzar reprogramación)
        # - Si YA fue reprogramado → solo permitir CICLO 2:
        #   * solo_vari + GRUPO 2 (PROCESO), o
        #   * solo_vari + GRUPO 3 (POST_PINTURA) + tiene observaciones de proceso
        # - Cualquier otro caso de ya reprogramado → omitir
        # ═══════════════════════════════════════════════════════════════════════
        
        # Si es VIN específico, saltar verificación de historial
        es_vin_especifico = specific_vins and any(vin_key in vsp for vsp in specific_vins)
        
        historico_vin = historico.get(vin_key)
        if historico_vin and not es_vin_especifico:
            solo_vari = historico_vin.get("solo_vari", False)
            
            # Verificar si tiene observaciones de proceso
            dias_proceso = int(row.get("dias_retraso_proceso", 0) or 0)
            tiene_proceso = dias_proceso > 0 or row.get("conca_pintura", "") or row.get("conca_repuestos", "")
            
            # Caso 1: solo_vari + GRUPO 2 (PROCESO) → permitir ciclo 2
            if solo_vari and grupo == UbicacionGrupo.PROCESO:
                log.info(f"   ↳ VIN {vin_key}: Ciclo 2 - tuvo VARI, ahora en PROCESO")
                pass  # Permitir
            # Caso 2: solo_vari + GRUPO 3 (POST_PINTURA) + tiene proceso → permitir ciclo 2
            elif solo_vari and grupo == UbicacionGrupo.POST_PINTURA and tiene_proceso:
                log.info(f"   ↳ VIN {vin_key}: Ciclo 2 en GRUPO 3 - tuvo VARI, ahora tiene observaciones PROCESO")
                pass  # Permitir
            else:
                # Ya fue reprogramado y NO es ciclo 2 válido → omitir
                vins_omitidos.append((vin, f"Ya reprogramado (histórico existe, grupo={grupo.value})"))
                continue
        
        if es_vin_especifico:
            log.info(f"   ⚡ VIN {vin_key}: VIN ESPECÍFICO - saltando filtros de historial")
        
        # Calcular días
        dias_calc = calculate_dias_by_grupo(row, grupo, historico_vin)
        
        if dias_calc.dias <= 0:
            vins_omitidos.append((vin, dias_calc.motivo))
            continue
        
        vins_a_procesar.append((vin, grupo, dias_calc))
    
    # Guardar nuevas alertas VARI
    if vins_nuevas_alertas:
        log.warning(f"")
        log.warning(f"🚨 ALERTAS VARI DETECTADAS: {len(vins_nuevas_alertas)} VINs con >{UMBRAL_DIAS_VARI_ALERTA} días VARI")
        for vin, modelo, color, dias_vari, reason in vins_nuevas_alertas:
            add_vin_to_alerta(vin, modelo, color, dias_vari, reason)
    
    log.info("")
    log.info("="*60)
    log.info(f"📊 RESUMEN DE FILTRADO:")
    log.info(f"   Total en CSV:        {len(df)}")
    log.info(f"   ✅ A procesar:       {len(vins_a_procesar)}")
    log.info(f"   ⏭️  Omitidos:         {len(vins_omitidos)}")
    if vins_nuevas_alertas:
        log.info(f"   🚨 Nuevas alertas:   {len(vins_nuevas_alertas)}")
    log.info("="*60)
    log.info("")
    
    if len(vins_a_procesar) == 0:
        log.warning("No hay VINs para procesar después de filtros")
        return
    
    # 4. Iniciar browser
    cookies = load_cookies()
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, args=["--start-maximized"])  # Siempre visible en modo test
        context = browser.new_context(viewport={"width": 1920, "height": 1080})
        
        if cookies:
            context.add_cookies(cookies)
        
        page = context.new_page()
        
        try:
            page.goto("https://form.jotform.com/233097768839678", timeout=60000)
        except Exception as e:
            log.error(f"Error cargando página: {e}")
            return
        
        frame = get_form_frame(page)
        if not frame:
            log.error("No se detectó el iframe del formulario")
            return
        
        processed = 0
        total_a_procesar = len(vins_a_procesar)
        
        for vin_data in vins_a_procesar:
            vin, grupo, dias_calc = vin_data
            
            # Obtener row del DataFrame
            row = df[df["vin"] == vin].iloc[0]
            vin_key = vin[:17]
            historico_vin = historico.get(vin_key)
            
            # Generar payload
            payload = compute_payload_v2(row, grupo, dias_calc, historico_vin)
            
            # Log detallado
            log.info(f"\n{'='*80}")
            log.info(f"📝 PROCESANDO [{processed + 1}/{total_a_procesar}]")
            log.info(f"{'='*80}")
            log_reprogramacion_detalle(vin, row, payload, grupo, dias_calc)
            
            # Llenar formulario (sin enviar)
            success = fill_form_v2(frame, payload, submit=False)
            
            if success:
                # Esperar acción del usuario
                log.info("")
                log.info("👉 OPCIONES:")
                log.info("   [Enter] = Enviar y continuar al siguiente VIN")
                log.info("   [s]     = Saltar este VIN (no enviar)")
                log.info("   [q]     = Salir del programa")
                log.info("")
                
                respuesta = input("→ ").strip().lower()
                
                if respuesta == 'q':
                    log.info("👋 Saliendo del programa...")
                    break
                elif respuesta == 's':
                    log.info(f"⏭️  Saltando VIN {vin} (no enviado)")
                    # Recargar para limpiar formulario
                    page.reload(timeout=60000)
                    page.wait_for_timeout(2000)
                    frame = get_form_frame(page)
                    continue
                else:
                    # Enter = enviar
                    log.info("🔄 Enviando formulario...")
                    try:
                        frame.locator("#input_154").click()
                        frame.wait_for_timeout(1500)
                        
                        # Esperar confirmación
                        confirmacion = "text=/[Hh]emos recibido|registro de [Rr]eprogramación/i"
                        frame.locator(confirmacion).first.wait_for(state="visible", timeout=15000)
                        
                        processed += 1
                        log.info(f"")
                        log.info(f"✅ VIN {vin} completado [{processed}/{total_a_procesar}]")
                        log.info(f"")
                        
                        # ═══════════════════════════════════════════════════════════
                        # ANTI-CAPTCHA: Cada 10 VINs, pausar 5-10 minutos
                        # ═══════════════════════════════════════════════════════════
                        if processed > 0 and processed % VINS_ANTES_DE_PAUSA == 0:
                            minutos_pausa = random.randint(MINUTOS_PAUSA_MIN, MINUTOS_PAUSA_MAX)
                            segundos_pausa = minutos_pausa * 60
                            log.info(f"")
                            log.info(f"⏸️  PAUSA ANTI-CAPTCHA: {minutos_pausa} minutos ({processed} VINs procesados)")
                            log.info(f"   Continuando a las {(datetime.now() + timedelta(minutes=minutos_pausa)).strftime('%H:%M:%S')}")
                            log.info(f"")
                            time.sleep(segundos_pausa)
                            log.info(f"▶️  Reanudando después de pausa...")
                        
                        # Esperar un poco antes de recargar
                        frame.wait_for_timeout(2000)
                        
                    except Exception as e:
                        log.warning(f"⚠️  No se detectó confirmación, pero continuando: {e}")
                        processed += 1
                    
                    # Recargar para siguiente
                    log.info("🔄 Recargando página para siguiente VIN...")
                    page.reload(timeout=60000)
                    page.wait_for_timeout(2000)
                    frame = get_form_frame(page)
                    
                    if not frame:
                        log.error("No se pudo recuperar el iframe después de recargar")
                        break
            else:
                log.error(f"❌ Error llenando formulario para {vin}")
                
                # Recargar para limpiar
                log.info("🔄 Recargando para limpiar formulario...")
                page.reload(timeout=60000)
                page.wait_for_timeout(2000)
                frame = get_form_frame(page)
        
        log.info(f"")
        log.info(f"{'='*80}")
        log.info(f"📊 RESUMEN FINAL MODO TEST")
        log.info(f"{'='*80}")
        log.info(f"   Completados:        {processed}/{total_a_procesar}")
        log.info(f"   Pendientes:         {total_a_procesar - processed}")
        log.info(f"{'='*80}")
        
        browser.close()


def run_auto_cycle(marcas: list = None, specific_vins: list = None, supervised: bool = False):
    """
    Ejecuta ciclo en MODO AUTOMÁTICO.
    Rellena, verifica y envía automáticamente.
    
    Args:
        marcas: Lista de marcas a procesar
        specific_vins: Lista de VINs específicos
        supervised: Si True, espera 15 segundos antes de enviar cada formulario (para revisar)
    """
    modo_texto = "🔍 SUPERVISADO (15s delay)" if supervised else "⚡ SIN SUPERVISIÓN"
    log.info("="*60)
    log.info(f"🤖 MODO AUTOMÁTICO - {modo_texto}")
    log.info("="*60)
    
    cfg = load_config()
    headless = cfg.get("HEADLESS", True) if not supervised else False  # Supervisado = visible
    
    # 1. Leer datos
    df_raw = read_reprogramacion_data()
    if df_raw is None or df_raw.empty:
        log.error("No se pudieron cargar datos")
        return {"status": "error", "message": "No data"}
    
    df = prepare_dataframe(df_raw, requested_vins=specific_vins)
    
    if specific_vins:
        df = df[df["vin"].isin(specific_vins)]
    
    if marcas:
        log.info(f"Intentando filtrar por marcas: {marcas}")
        
        # Verificar si existe la columna marca
        if "marca" in df.columns:
            # Crear patrón de búsqueda case-insensitive
            patterns = []
            for m in marcas:
                if "VW" in m.upper():
                    if "COMERCIAL" in m.upper():
                        patterns.append("VW COMERCIALES|VW-COMERCIALES|VWCOMERCIALES")
                    elif "PASAJERO" in m.upper():
                        patterns.append("VW PASAJEROS|VW-PASAJEROS|VWPASAJEROS")
                    else:
                        patterns.append("VW")
                else:
                    patterns.append(m.upper())
            
            pattern = "|".join(patterns)
            df = df[df["marca"].astype(str).str.upper().str.contains(pattern, na=False, regex=True)]
            log.info(f"Filtrado por marcas {marcas}: {len(df)} registros")
        else:
            log.warning("Columna 'marca' no encontrada, usando 'modelo' como fallback")
            pattern = "|".join([m.upper() for m in marcas])
            df = df[df["modelo"].astype(str).str.upper().str.contains(pattern, na=False, regex=True)]
            log.info(f"Filtrado por marcas en modelo: {len(df)} registros")
    
    if df.empty:
        log.warning("No hay registros para procesar")
        return {"status": "warning", "message": "No records"}
    
    # 2. Obtener historial
    historico = get_processed_vins_history()
    log.info(f"Historial cargado: {len(historico)} VINs procesados previamente")
    
    # 2.5. Cargar VINs en alerta VARI (no se reprograman)
    vins_en_alerta = load_vins_alerta()
    
    # ========================================================================
    # 3. PRE-FILTRAR (igual que modo TEST) para mostrar resumen
    # ========================================================================
    vins_a_procesar = []
    vins_omitidos = []
    vins_nuevas_alertas = []
    vins_procesados_sesion = set()
    
    for idx, row in df.iterrows():
        vin = row["vin"]
        vin_key = vin[:17]
        ubicacion = row.get("ubicacion", "")
        
        # 🔒 Verificar si ya se procesó en esta sesión
        if vin_key in vins_procesados_sesion:
            vins_omitidos.append((vin, "Duplicado en esta sesión"))
            continue
        vins_procesados_sesion.add(vin_key)
        
        # Verificar si está en alertas VARI
        if vin_key in vins_en_alerta:
            vins_omitidos.append((vin, "En alerta VARI (>4 días)"))
            continue
        
        # Determinar grupo
        grupo = determine_grupo(ubicacion)
        
        if grupo == UbicacionGrupo.INVALIDO:
            vins_omitidos.append((vin, f"Ubicación inválida: '{ubicacion}'"))
            continue
        
        # Verificar si tiene más de 4 días VARI (nueva alerta)
        dias_vari = int(row.get("dias_retraso_vari", 0) or 0)
        if dias_vari > UMBRAL_DIAS_VARI_ALERTA and grupo in (UbicacionGrupo.PRE_PINTURA, UbicacionGrupo.PROCESO):
            modelo = row.get("modelo", "")
            color = row.get("color", "N/A")
            reason = f"Más de {UMBRAL_DIAS_VARI_ALERTA} días VARI ({dias_vari} días)"
            vins_nuevas_alertas.append((vin, modelo, color, dias_vari, reason))
            vins_omitidos.append((vin, reason))
            continue
        
        # Verificar historial
        # ═══════════════════════════════════════════════════════════════════════
        # LÓGICA DE REPROGRAMACIÓN:
        # - Si es VIN específico → SALTAR filtro de historial (forzar reprogramación)
        # - Si YA fue reprogramado → solo permitir CICLO 2:
        #   * solo_vari + GRUPO 2 (PROCESO), o
        #   * solo_vari + GRUPO 3 (POST_PINTURA) + tiene observaciones de proceso
        # - Cualquier otro caso de ya reprogramado → omitir
        # ═══════════════════════════════════════════════════════════════════════
        
        # Si es VIN específico, saltar verificación de historial
        es_vin_especifico = specific_vins and any(vin_key in vsp for vsp in specific_vins)
        
        historico_vin = historico.get(vin_key)
        if historico_vin and not es_vin_especifico:
            solo_vari = historico_vin.get("solo_vari", False)
            
            # Verificar si tiene observaciones de proceso
            dias_proceso = int(row.get("dias_retraso_proceso", 0) or 0)
            tiene_proceso = dias_proceso > 0 or row.get("conca_pintura", "") or row.get("conca_repuestos", "")
            
            # Caso 1: solo_vari + GRUPO 2 (PROCESO) → permitir ciclo 2
            if solo_vari and grupo == UbicacionGrupo.PROCESO:
                log.info(f"   ↳ VIN {vin_key}: Ciclo 2 - tuvo VARI, ahora en PROCESO")
                pass  # Permitir
            # Caso 2: solo_vari + GRUPO 3 (POST_PINTURA) + tiene proceso → permitir ciclo 2
            elif solo_vari and grupo == UbicacionGrupo.POST_PINTURA and tiene_proceso:
                log.info(f"   ↳ VIN {vin_key}: Ciclo 2 en GRUPO 3 - tuvo VARI, ahora tiene observaciones PROCESO")
                pass  # Permitir
            else:
                # Ya fue reprogramado y NO es ciclo 2 válido → omitir
                vins_omitidos.append((vin, f"Ya reprogramado (histórico existe, grupo={grupo.value})"))
                continue
        
        if es_vin_especifico:
            log.info(f"   ⚡ VIN {vin_key}: VIN ESPECÍFICO - saltando filtros de historial")
        
        # Calcular días
        dias_calc = calculate_dias_by_grupo(row, grupo, historico_vin)
        
        if dias_calc.dias <= 0:
            vins_omitidos.append((vin, dias_calc.motivo))
            continue
        
        vins_a_procesar.append((vin, grupo, dias_calc, row))
    
    # Guardar nuevas alertas VARI
    if vins_nuevas_alertas:
        log.warning(f"🚨 ALERTAS VARI: {len(vins_nuevas_alertas)} VINs con >{UMBRAL_DIAS_VARI_ALERTA} días")
        for vin, modelo, color, dias_vari, reason in vins_nuevas_alertas:
            add_vin_to_alerta(vin, modelo, color, dias_vari, reason)
    
    log.info("")
    log.info("="*60)
    log.info(f"📊 RESUMEN DE FILTRADO:")
    log.info(f"   Total en CSV:        {len(df)}")
    log.info(f"   ✅ A procesar:       {len(vins_a_procesar)}")
    log.info(f"   ⏭️  Omitidos:         {len(vins_omitidos)}")
    if vins_nuevas_alertas:
        log.info(f"   🚨 Nuevas alertas:   {len(vins_nuevas_alertas)}")
    log.info("="*60)
    log.info("")
    
    if len(vins_a_procesar) == 0:
        log.warning("No hay VINs para procesar después de filtros")
        return {"status": "warning", "message": "No VINs to process"}
    
    # 4. Iniciar browser
    cookies = load_cookies()
    
    results = {"processed": 0, "skipped": 0, "errors": 0, "vins": []}
    total_a_procesar = len(vins_a_procesar)
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, args=["--start-maximized"])
        context = browser.new_context(viewport={"width": 1920, "height": 1080})
        
        if cookies:
            context.add_cookies(cookies)
        
        page = context.new_page()
        
        try:
            page.goto("https://form.jotform.com/233097768839678", timeout=60000)
        except Exception as e:
            log.error(f"Error cargando página: {e}")
            return {"status": "error", "message": str(e)}
        
        frame = get_form_frame(page)
        if not frame:
            log.error("No se detectó el iframe")
            return {"status": "error", "message": "No iframe"}
        
        # Procesar lista pre-filtrada
        for vin_data in vins_a_procesar:
            vin, grupo, dias_calc, row = vin_data
            vin_key = vin[:17]
            historico_vin = historico.get(vin_key)
            
            # Generar payload
            payload = compute_payload_v2(row, grupo, dias_calc, historico_vin)
            
            # Log detallado
            log.info(f"\n{'='*80}")
            log.info(f"📝 PROCESANDO [{results['processed'] + 1}/{total_a_procesar}]")
            log.info(f"{'='*80}")
            log_reprogramacion_detalle(vin, row, payload, grupo, dias_calc)
            
            # Intentar con reintentos
            max_retries = 2
            success = False
            
            for attempt in range(max_retries):
                try:
                    # ═══════════════════════════════════════════════════════
                    # MODO SUPERVISADO: Llenar sin enviar, esperar 15s, luego enviar
                    # ═══════════════════════════════════════════════════════
                    if supervised:
                        # Primero llenar sin enviar
                        fill_ok = fill_form_v2(frame, payload, submit=False)
                        if fill_ok:
                            log.info(f"")
                            log.info(f"👁️  SUPERVISADO: Revisando formulario por 15 segundos...")
                            log.info(f"   (El formulario se enviará automáticamente)")
                            for i in range(15, 0, -1):
                                log.info(f"   ⏱️  Enviando en {i}s...")
                                time.sleep(1)
                            
                            # Ahora enviar
                            log.info(f"🔄 Enviando formulario...")
                            frame.locator("#input_154").click()
                            
                            # Esperar confirmación
                            try:
                                confirmacion = "text=/[Hh]emos recibido|registro de [Rr]eprogramación/i"
                                frame.locator(confirmacion).first.wait_for(state="visible", timeout=15000)
                                log.info(f"✓ Confirmación detectada para {vin}")
                                success = True
                            except Exception as e:
                                log.warning(f"No se detectó confirmación, pero continuando: {e}")
                                success = True
                            
                            frame.wait_for_timeout(1000)
                            break
                    else:
                        # Modo normal: llenar y enviar de una
                        success = fill_form_v2(frame, payload, submit=True)
                        if success:
                            break
                            
                except Exception as e:
                    log.warning(f"Intento {attempt+1} falló: {e}")
                
                # Recargar para reintentar
                page.reload(timeout=60000)
                page.wait_for_timeout(2000)
                frame = get_form_frame(page)
            
            if success:
                results["processed"] += 1
                results["vins"].append(vin)
                log.info(f"✅ VIN {vin} completado [{results['processed']}/{total_a_procesar}]")
                
                # ═══════════════════════════════════════════════════════════
                # ANTI-CAPTCHA: Cada 10 VINs, pausar 5-10 minutos
                # ═══════════════════════════════════════════════════════════
                if results["processed"] > 0 and results["processed"] % VINS_ANTES_DE_PAUSA == 0:
                    minutos_pausa = random.randint(MINUTOS_PAUSA_MIN, MINUTOS_PAUSA_MAX)
                    segundos_pausa = minutos_pausa * 60
                    log.info(f"")
                    log.info(f"⏸️  PAUSA ANTI-CAPTCHA: {minutos_pausa} minutos ({results['processed']} VINs procesados)")
                    log.info(f"   Continuando a las {(datetime.now() + timedelta(minutes=minutos_pausa)).strftime('%H:%M:%S')}")
                    log.info(f"")
                    time.sleep(segundos_pausa)
                    log.info(f"▶️  Reanudando después de pausa...")
                
                # Recargar para siguiente
                page.reload(timeout=60000)
                page.wait_for_timeout(2000)
                frame = get_form_frame(page)
                
                if not frame:
                    log.error("No se pudo recuperar el iframe después de recargar")
                    break
            else:
                results["errors"] += 1
                log.error(f"Error procesando {vin}")
        
        log.info(f"")
        log.info(f"{'='*80}")
        log.info(f"📊 RESUMEN FINAL MODO AUTO")
        log.info(f"{'='*80}")
        log.info(f"   Completados:        {results['processed']}/{total_a_procesar}")
        log.info(f"   Errores:            {results['errors']}")
        log.info(f"{'='*80}")
        
        browser.close()
    
    return {"status": "success", "results": results}


# ============================================================================
# CLI
# ============================================================================

def select_marcas_menu() -> list:
    """Menú interactivo para seleccionar marcas. Retorna lista de marcas seleccionadas."""
    marcas_disponibles = [
        "AUDI",
        "CUPRA",
        "JETOUR",
        "KYC",
        "SOUEAST",
        "VW Comerciales",
        "VW Pasajeros"
    ]
    
    print("\n📋 MARCAS DISPONIBLES:")
    print("=" * 50)
    for idx, marca in enumerate(marcas_disponibles, 1):
        print(f"  {idx}. {marca}")
    print("=" * 50)
    print("💡 Ingrese números separados por coma (ej: 1,3,7)")
    print("   o presione Enter para procesar TODAS las marcas\n")
    
    seleccion = input("→ Marcas a procesar: ").strip()
    
    if not seleccion:
        return marcas_disponibles  # Todas
    
    try:
        indices = [int(i.strip()) for i in seleccion.split(",") if i.strip()]
        marcas_seleccionadas = []
        
        for idx in indices:
            if 1 <= idx <= len(marcas_disponibles):
                marcas_seleccionadas.append(marcas_disponibles[idx - 1])
            else:
                print(f"⚠️  Número {idx} fuera de rango, ignorado")
        
        return marcas_seleccionadas if marcas_seleccionadas else None
    except ValueError:
        print("❌ Formato inválido")
        return None


def main():
    """Punto de entrada CLI."""
    print("""
╔══════════════════════════════════════════════════════════════╗
║           BOT REWORK - REPROGRAMACIÓN v2.0                   ║
╠══════════════════════════════════════════════════════════════╣
║  MODO TEST (rellena, NO envía - espera Enter) 🧪             ║
║    1. TEST - Todos los VINs pendientes                       ║
║    2. TEST - VINs específicos                                ║
║    3. TEST - Filtrar por marca                               ║
║                                                              ║
║  MODO AUTO SUPERVISADO (15s delay para revisar) 👁️           ║
║    4. AUTO SUP - Todos los VINs pendientes                   ║
║    5. AUTO SUP - VINs específicos                            ║
║    6. AUTO SUP - Filtrar por marca                           ║
║                                                              ║
║  MODO AUTO SIN SUPERVISIÓN (envía inmediato) ⚡              ║
║    7. AUTO - Todos los VINs pendientes                       ║
║    8. AUTO - VINs específicos                                ║
║    9. AUTO - Filtrar por marca                               ║
╚══════════════════════════════════════════════════════════════╝
    """)
    
    choice = input("Seleccione opción (1-9): ").strip()
    
    # ========================================================================
    # MODO TEST
    # ========================================================================
    if choice == "1":
        run_test_cycle()
    elif choice == "2":
        vins_input = input("Ingrese VINs separados por coma: ").strip()
        vins = [v.strip() for v in vins_input.split(",") if v.strip()]
        if vins:
            run_test_cycle(specific_vins=vins)
        else:
            print("No se ingresaron VINs")
    elif choice == "3":
        marcas = select_marcas_menu()
        if marcas:
            print(f"✅ Procesando marcas: {', '.join(marcas)}")
            run_test_cycle(marcas=marcas)
        else:
            print("❌ No se seleccionaron marcas válidas")
    
    # ========================================================================
    # MODO AUTO SUPERVISADO (15 segundos delay)
    # ========================================================================
    elif choice == "4":
        print("\n👁️  MODO AUTO SUPERVISADO - 15 segundos para revisar antes de enviar")
        confirm = input("¿Continuar? (s/n): ").strip().lower()
        if confirm == 's':
            run_auto_cycle(supervised=True)
        else:
            print("Cancelado")
    
    elif choice == "5":
        print("\n👁️  MODO AUTO SUPERVISADO - 15 segundos para revisar antes de enviar")
        vins_input = input("Ingrese VINs separados por coma: ").strip()
        vins = [v.strip() for v in vins_input.split(",") if v.strip()]
        if vins:
            confirm = input(f"¿Procesar {len(vins)} VINs? (s/n): ").strip().lower()
            if confirm == 's':
                run_auto_cycle(specific_vins=vins, supervised=True)
            else:
                print("Cancelado")
        else:
            print("No se ingresaron VINs")
    
    elif choice == "6":
        print("\n👁️  MODO AUTO SUPERVISADO - 15 segundos para revisar antes de enviar")
        marcas = select_marcas_menu()
        if marcas:
            confirm = input(f"¿Procesar marcas {', '.join(marcas)}? (s/n): ").strip().lower()
            if confirm == 's':
                run_auto_cycle(marcas=marcas, supervised=True)
            else:
                print("Cancelado")
        else:
            print("❌ No se seleccionaron marcas válidas")
    
    # ========================================================================
    # MODO AUTO SIN SUPERVISIÓN (envío inmediato)
    # ========================================================================
    elif choice == "7":
        print("\n⚠️  MODO AUTO SIN SUPERVISIÓN - Los formularios se ENVIARÁN inmediatamente")
        confirm = input("¿Continuar? (s/n): ").strip().lower()
        if confirm == 's':
            run_auto_cycle(supervised=False)
        else:
            print("Cancelado")
    
    elif choice == "8":
        print("\n⚠️  MODO AUTO SIN SUPERVISIÓN - Los formularios se ENVIARÁN inmediatamente")
        vins_input = input("Ingrese VINs separados por coma: ").strip()
        vins = [v.strip() for v in vins_input.split(",") if v.strip()]
        if vins:
            confirm = input(f"¿Procesar {len(vins)} VINs SIN supervisión? (s/n): ").strip().lower()
            if confirm == 's':
                run_auto_cycle(specific_vins=vins, supervised=False)
            else:
                print("Cancelado")
        else:
            print("No se ingresaron VINs")
    
    elif choice == "9":
        print("\n⚠️  MODO AUTO SIN SUPERVISIÓN - Los formularios se ENVIARÁN inmediatamente")
        marcas = select_marcas_menu()
        if marcas:
            confirm = input(f"¿Procesar marcas {', '.join(marcas)} SIN supervisión? (s/n): ").strip().lower()
            if confirm == 's':
                run_auto_cycle(marcas=marcas, supervised=False)
            else:
                print("Cancelado")
        else:
            print("❌ No se seleccionaron marcas válidas")
    
    else:
        print("Opción no válida")


if __name__ == "__main__":
    main()
