
from datetime import date, timedelta

FERIADOS_NO_HABILES = [
    (24, 12),  # Navidad
    (25, 12),  # Navidad
    (31, 12),  # Fin de año
    (1, 1),    # Año Nuevo
    (2, 1),    # 2 de Enero
    (28, 7),   # Fiestas Patrias
    (29, 7),   # Fiestas Patrias
]

def is_feriado(fecha):
    return (fecha.day, fecha.month) in FERIADOS_NO_HABILES

def add_business_days(start_date, days_to_add):
    print(f"Calculando: Inicio {start_date}, Sumar {days_to_add} días")
    if days_to_add <= 0:
        return start_date
    
    current_date = start_date
    days_added = 0
    
    while days_added < days_to_add:
        current_date += timedelta(days=1)
        es_domingo = current_date.weekday() == 6
        es_festivo = is_feriado(current_date)
        
        estado = "HÁBIL"
        if es_domingo: estado = "DOMINGO"
        elif es_festivo: estado = "FERIADO"
        
        print(f"  -> {current_date} ({est_weekday(current_date)}): {estado}")
        
        if not es_domingo and not es_festivo:
            days_added += 1
            
    return current_date

def est_weekday(d):
    days = ["Lun", "Mar", "Mie", "Jue", "Vie", "Sab", "Dom"]
    return days[d.weekday()]

if __name__ == "__main__":
    # Caso 1: 31 Dic + 1 dia (Debería ser 2 Enero? No, 2 es feriado. 3 Enero (sabado)?)
    # Feriados: 31 (miercoles, feriado), 1 (jueves, feriado), 2 (viernes, feriado)
    # 3 Enero es Sabado (habil)
    
    inicio = date(2025, 12, 31)
    
    print("\n--- TEST 1: 1 día ---")
    fin1 = add_business_days(inicio, 1)
    print(f"Resultado Test 1: {fin1}")
    
    print("\n--- TEST 2: 2 días ---")
    fin2 = add_business_days(inicio, 2)
    print(f"Resultado Test 2: {fin2}")

    # Caso extremo: ¿Y si inicio era otra fecha?
