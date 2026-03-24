import os
from typing import List
from fastapi import FastAPI, BackgroundTasks
from pydantic import BaseModel
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv

# Ya NO importamos bot.py (v1), usamos bot_rework (v2)

# Cargar variables de entorno
load_dotenv()

app = FastAPI(title="Reprogramacion Bot API")

class ReprogrammingRequest(BaseModel):
    marcas: List[str] = []
    vins: List[str] = []  # VINs específicos a procesar (opcional)
    supervised: bool = False  # True = 15s delay para revisar antes de enviar

# Configuración del Scheduler
scheduler = BackgroundScheduler()
JOB_ID = "vw_reprogramming_job"

def get_scheduled_time():
    """Parsea SCHEDULED_TIME del .env (formato HH:MM)"""
    time_str = os.getenv("SCHEDULED_TIME", "15:00")
    try:
        hour, minute = map(int, time_str.split(":"))
        return hour, minute
    except:
        return 15, 00

def get_scheduled_marcas():
    """Parsea SCHEDULED_MARCAS del .env (separadas por coma)"""
    marcas_str = os.getenv("SCHEDULED_MARCAS", "")
    if not marcas_str:
        return None  # Procesar todas las marcas
    return [m.strip() for m in marcas_str.split(",") if m.strip()]

def run_scheduled_reprogramming():
    """Wrapper para el job programado - Usa bot_rework (v2)"""
    from bot_rework import run_auto_cycle
    marcas = get_scheduled_marcas()
    print(f"\n--- EJECUTANDO JOB PROGRAMADO ---")
    print(f"    Marcas: {marcas if marcas else 'TODAS'}")
    run_auto_cycle(marcas=marcas)

# Iniciar scheduler si está habilitado
if os.getenv("JOB_ENABLED", "true").lower() == "true":
    hour, minute = get_scheduled_time()
    scheduler.add_job(
        run_scheduled_reprogramming,
        'cron',
        hour=hour,
        minute=minute,
        id=JOB_ID
    )
    marcas_config = get_scheduled_marcas()
    print(f"Scheduler iniciado. Job programado para las {hour:02d}:{minute:02d}")
    print(f"  Marcas: {marcas_config if marcas_config else 'TODAS'}")
    scheduler.start()

@app.get("/")
def read_root():
    return {"status": "online", "service": "Reprogramacion Bot API"}

@app.post("/api/reprogramar")
async def trigger_reprogramming(request: ReprogrammingRequest, background_tasks: BackgroundTasks):
    """
    ⚠️ DEPRECADO - Usar /api/v2/reprogramar/auto en su lugar.
    Este endpoint redirige a la v2 por compatibilidad.
    """
    from bot_rework import run_auto_cycle
    specific_vins = request.vins if request.vins else None
    marcas = request.marcas if request.marcas else None
    background_tasks.add_task(run_auto_cycle, marcas=marcas, specific_vins=specific_vins)
    return {"status": "started", "marcas": marcas, "vins": len(request.vins) if request.vins else 0, "message": "Redirigido a v2"}

@app.post("/api/job/enable")
async def enable_job():
    """Activa el job programado (usa bot_rework v2)"""
    if not scheduler.get_job(JOB_ID):
        hour, minute = get_scheduled_time()
        scheduler.add_job(
            run_scheduled_reprogramming,
            'cron',
            hour=hour,
            minute=minute,
            id=JOB_ID
        )
        if not scheduler.running:
            scheduler.start()
        marcas = get_scheduled_marcas()
        return {"status": "enabled", "schedule": f"{hour:02d}:{minute:02d}", "marcas": marcas if marcas else "TODAS"}
    return {"status": "already_enabled"}

@app.post("/api/job/disable")
async def disable_job():
    """Desactiva el job programado"""
    if scheduler.get_job(JOB_ID):
        scheduler.remove_job(JOB_ID)
        return {"status": "disabled"}
    return {"status": "already_disabled"}

@app.get("/api/job/status")
async def job_status():
    """Verifica el estado del job programado"""
    job = scheduler.get_job(JOB_ID)
    return {
        "enabled": job is not None,
        "next_run": str(job.next_run_time) if job else None,
        "scheduler_running": scheduler.running
    }


# ============================================================================
# ENDPOINTS v2 - BOT REWORK
# ============================================================================

@app.post("/api/v2/reprogramar/auto")
async def trigger_auto_reprogramming_v2(request: ReprogrammingRequest, background_tasks: BackgroundTasks):
    """
    🤖 MODO AUTOMÁTICO - Rellena, verifica y envía automáticamente.
    
    Body JSON ejemplos:
    - Por marcas: {"marcas": ["VW", "AUDI"]}
    - VINs específicos: {"vins": ["ABC123...", "DEF456..."]}
    - Supervisado (15s delay): {"supervised": true}
    - Combinado: {"marcas": ["VW"], "vins": ["ABC123..."], "supervised": true}
    - Sin filtros (todos): {}
    """
    from bot_rework import run_auto_cycle
    
    specific_vins = request.vins if request.vins else None
    marcas = request.marcas if request.marcas else None
    
    background_tasks.add_task(run_auto_cycle, marcas=marcas, specific_vins=specific_vins, supervised=request.supervised)
    return {
        "status": "started",
        "mode": "SUPERVISED" if request.supervised else "AUTO",
        "marcas": marcas,
        "vins_especificos": len(request.vins) if request.vins else 0,
        "supervised": request.supervised,
        "message": "Ciclo automático iniciado. " + ("15s de delay para revisar cada formulario." if request.supervised else "Envío inmediato.")
    }


@app.get("/api/v2/reprogramar/test-info")
async def test_mode_info():
    """
    🧪 Info sobre modo TEST.
    
    El modo TEST solo está disponible via CLI porque requiere:
    - Browser visible (no headless)
    - Interacción humana para enviar cada formulario
    
    Ejecutar: python bot_rework.py
    """
    return {
        "mode": "TEST",
        "available_via": "CLI only",
        "command": "python bot_rework.py",
        "description": "Rellena formularios pero NO envía. Espera confirmación humana para cada VIN."
    }


@app.get("/api/v2/status")
async def status_v2():
    """Estado del bot v2"""
    return {
        "version": "2.0",
        "bot_rework": "available",
        "modes": {
            "test": "CLI only (python bot_rework.py)",
            "auto": "POST /api/v2/reprogramar/auto"
        },
        "grupos": {
            "PRE_PINTURA": "Días VARI",
            "PROCESO": "Días PROCESO (+ delta SIMA si tuvo VARI)",
            "POST_PINTURA": "1-2 días cercanía"
        }
    }
