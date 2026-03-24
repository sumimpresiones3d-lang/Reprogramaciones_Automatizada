# 📚 DOCUMENTACIÓN LÓGICA - BOT REWORK

## 🎯 OBJETIVO GENERAL
Reprogramar automáticamente fechas de entrega de vehículos según su ubicación en proceso y tipo de retraso, evitando reprogramar fechas incorrectas o innecesariamente.

---

## � REQUISITOS PREVIOS - COOKIES

### Obtención de Cookies de Sesión

**El bot requiere cookies válidas para autenticarse en el sistema DBI.**

#### Pasos para obtener las cookies:

1. **Iniciar sesión como usuario de Matías**:
   - Usar cuenta de **Google** de Matías
   - Ir al link: `https://dbi.euroconnect.com.pe/dashboard/382`
   - Completar el login con Google

2. **Exportar cookies con extensión**:
   - Instalar extensión: **Get cookies.txt LOCALLY**
   - Una vez autenticado, abrir la extensión
   - Click en **"Export All Cookies"**
   - Guardar el archivo de cookies

3. **Guardar cookies en el proyecto**:
   - Archivo: `matias_cookies.txt`
   - Ubicación: Raíz del proyecto
   - Formato: Netscape cookies format

**⚠️ IMPORTANTE**: 
- Las cookies expiran después de cierto tiempo
- Si el bot falla con errores de autenticación, renovar las cookies
- Mantener las cookies seguras y no compartirlas

---

## �📊 FUENTE DE DATOS

### Google Sheets Principal
- **Sheet**: `REPROGRAMACIONES_CONTANDO_RETRASO_BIRRAK`
- **URL**: `https://docs.google.com/spreadsheets/d/15nEl-SJ1K6WqgPZikTLwQVaahTTEErZw_V13aLtBB9E/edit`

### Columnas Críticas:
| Columna | Descripción |
|---------|-------------|
| `vin` | Identificador único del vehículo (17 caracteres) |
| `marca` | Marca del vehículo (AUDI, VW, CUPRA, etc.) |
| `modelo` | Modelo del vehículo |
| `color` | Color del vehículo |
| `ubicacion` | Ubicación actual en proceso (determina el GRUPO) |
| `fecha_sima` | Fecha planificada actual de entrega |
| `dias` | Días totales de retraso (VARI + PROCESO) |
| `dias_retraso_vari` | Días de retraso por almacén/VARI |
| `dias_retraso_proceso` | Días de retraso por proceso (pintura/repuestos) |
| `importador` | Importador del vehículo |
| `concesionario` | Concesionario destino |
| `conca_pintura` | Observaciones concatenadas de pintura |
| `conca_repuestos` | Observaciones concatenadas de repuestos |
| `panos` | Cantidad de paños (observaciones pintura) |
| `revisiones` | Cantidad de revisiones (observaciones repuestos) |

### Histórico de Reprogramaciones
- **Sheet**: Hoja de procesados
- **URL**: `https://docs.google.com/spreadsheets/d/1ZQK3WWW6nWArZcfyoGSXnu1-1J_iry1Ko3pXMuVBgOg/edit?gid=202490678#gid=202490678`
- **Propósito**: Evitar reprogramar el mismo VIN múltiples veces
- **Campos clave**:
  - `tiene_vari`: Si la reprogramación anterior fue por VARI
  - `solo_vari`: Si SOLO fue por VARI (sin proceso)
  - `fecha_inicial`: Fecha SIMA en la reprogramación anterior

---

## 🏗️ CLASIFICACIÓN POR GRUPOS

El sistema clasifica cada VIN en 3 grupos según su **ubicación actual** en proceso:

### 🔹 GRUPO 1: PRE-PINTURA
**Ubicaciones**:
- Lavado
- Recepción / Zona de espera recepción
- Proceso PDI / Zona de espera PDI
- Bocamaza / Zona de espera bocamaza
- Zona de espera pintura
- Zona de espera repuestos

**Lógica de días**:
- Si tiene **solo VARI** → usar `dias_retraso_vari`
- Si tiene **VARI + PROCESO** → usar `dias` (suma total)
- Siempre agregar texto: `"Retraso en entrega de almacén VARI"`

**Motivo**: El vehículo está en etapa temprana, el retraso principal es del almacén.

---

### 🔹 GRUPO 2: PROCESO
**Ubicaciones**:
- Pintura
- Repuestos
- GLP / Zona de espera GLP

**Lógica de días - DELTA VARI**:

#### Caso A: SIN VARI Previo (nunca fue reprogramado por VARI)
- Usar **solo `dias_retraso_proceso`**
- **NO** agregar texto VARI
- Motivo: "Ya se pasó el VARI" (el vehículo ya está en proceso)

#### Caso B: CON VARI Previo (fue reprogramado anteriormente solo por VARI)
**Sub-caso B1**: SIMA **NO** actualizó la fecha
- Comparación: `fecha_sima_actual == fecha_inicial_anterior`
- Usar **`dias_retraso_vari + dias_retraso_proceso`** (DELTA VARI)
- Agregar texto VARI
- Motivo: Evitar retroceso de fecha (SIMA no movió la fecha después del primer retraso)

**Sub-caso B2**: SIMA **SÍ** actualizó la fecha
- Comparación: `fecha_sima_actual != fecha_inicial_anterior`
- Usar **solo `dias_retraso_proceso`**
- Agregar texto VARI
- Motivo: SIMA ya movió la fecha por el VARI previo

**Propósito del DELTA VARI**: Evitar que la nueva fecha sea menor a la anterior cuando SIMA no actualizó.

---

### 🔹 GRUPO 3: POST-PINTURA
**Ubicaciones**:
- Acondicionado / Zona de espera acondicionado
- Control de Calidad / Zona de espera CC
- Listos (pero **NO** "LISTOS-REVISADO")

**Filtros previos**:
1. ¿Tiene proceso u observaciones? → Si NO → **NO reprogramar**
2. ¿Fecha SIMA tiene 3+ días hábiles? → Si SÍ → **NO reprogramar** (tiene tiempo de sobra)

**Lógica de días**:

#### Sin VARI previo:
- **Fecha cercana** (hoy o mañana) → **2 días**
- **Fecha más adelante** → **1 día**

#### Con VARI previo:
**Sub-caso A**: SIMA **NO** actualizó
- Usar **`dias_retraso_vari + (1 o 2)`** (DELTA VARI)
- Agregar texto VARI

**Sub-caso B**: SIMA **SÍ** actualizó
- Usar **solo (1 o 2)**
- NO agregar texto VARI

**Motivo**: Vehículos casi listos, solo necesitan ajuste mínimo si tienen observaciones pendientes.

---

## 🚫 UBICACIONES EXCLUIDAS

**NO se procesan VINs en**:
- Zona de ingreso / Ingreso
- Despacho
- LISTOS-REVISADO / LISTOS - REVISADO
- Ubicaciones vacías o con guión (`-`)

---

## 📅 CÁLCULO DE FECHAS

### Fecha Inicial
```
fecha_inicial = fecha_sima (la actual del sistema)
```

### Fecha Reprogramada
```
fecha_reprogramada = add_business_days(fecha_inicial, dias_calculados)
```

**`add_business_days()` cuenta**:
- ✅ Lunes a Sábado (hábiles)
- ❌ Domingos (NO hábiles)
- ❌ Feriados peruanos (NO hábiles)

---

## ⚠️ SISTEMA DE ALERTAS

### 1. Alertas VARI (>4 días)
**Archivo**: `vins_alerta_vari.csv`

Si un VIN tiene más de 4 días VARI:
- Se registra en alertas
- **NO se reprograma** automáticamente
- Requiere revisión manual

**Razón**: Retrasos grandes necesitan investigación.

### 2. Alertas Fecha Pasada
**Archivo**: `vins_alerta_fecha_pasada.csv`

Si `fecha_sima <= HOY`:
- Se registra en alertas
- **NO se reprograma**
- **Excepción**: VINs en `vins_especificos.csv` o solicitados explícitamente

### 3. Alertas Fecha Vencida
**Archivo**: `vins_alerta_fecha_vencida.csv`

VINs cuya fecha ya venció pero tienen observaciones pendientes.

### 4. Fallos de Verificación
**Archivo**: `vins_fallo_verificacion_fecha.csv`

Registra casos donde el bot **previno** una reprogramación incorrecta:
- Fecha inicial no coincidió tras 3 intentos
- Fecha reprogramada no coincidió tras 3 intentos

---

## 🔄 LÓGICA DE CICLOS (REPROGRAMACIÓN MÚLTIPLE)

### Ciclo 1: Primera Reprogramación
Cualquier VIN nuevo puede ser reprogramado.

### Ciclo 2: Segunda Reprogramación (Casos Especiales)

**Se permite SOLO si**:
1. **Ciclo 1 fue `solo_vari` (solo VARI, sin proceso)**
   
   **Y**
   
2. **Ahora tiene observaciones de proceso**:
   - GRUPO 2 (PROCESO): Pintura, Repuestos, GLP
   - GRUPO 3 (POST-PINTURA): Con observaciones pendientes

**Casos NO permitidos**:
- Ya fue reprogramado con proceso → **NO** se vuelve a reprogramar
- Ya está en GRUPO 3 sin observaciones → **NO** reprogramar

**Razón**: Evitar reprogramaciones infinitas. Solo permitir si el retraso cambió de naturaleza (VARI → PROCESO).

---

## 📝 GENERACIÓN DE OBSERVACIONES

### Fuentes:
- `conca_pintura`: Observaciones concatenadas de pintura
- `conca_repuestos`: Observaciones concatenadas de repuestos

### Proceso:
1. **Gemini 2.5 Flash Lite** procesa las observaciones
2. Resume en máximo 80 palabras
3. Formato: "Se reprograma por [observaciones específicas]"
4. Incluye área/pieza afectada y acción

### Lógica por Grupo:

**GRUPO 1 (PRE-PINTURA)**:
- Si hay observaciones → Gemini + texto VARI
- Si NO hay observaciones → Solo texto VARI

**GRUPO 2 (PROCESO)**:
- Siempre Gemini
- + Texto VARI si `agregar_texto_vari == True`

**GRUPO 3 (POST-PINTURA)**:
- Gemini si hay observaciones
- "Reprogramación solicitada" si no hay

**Texto VARI estándar**:
```
"Retraso en entrega de almacén VARI"
```

---

## ✅ CHECKBOXES DE MOTIVOS

El formulario tiene checkboxes para motivos:

**Se marca "Pintura"** si:
- `panos >= 2`

**Se marca "Repuestos"** si:
- `revisiones > 0` O
- `conca_repuestos` tiene contenido

**Se marca "Demora de Almacén"** si:
- Observaciones contienen "Retraso en entrega de almacén VARI"

---

## 🎛️ SELECCIÓN DE CONCESIONARIO E IMPORTADOR

### Importador
**Prioridad 1**: Columna `importador` del Excel
- Si existe → usar directamente
- Si **NO** existe → **ERROR CRÍTICO** → saltar VIN

**NO se adivina importador**, es dato obligatorio.

### Concesionario
**Método en cascada**:

1. **Gemini Smart Select** (analiza modelo + observación)
2. Si falla Gemini → buscar en **observación**
3. Si falla → usar **CSV** (columna concesionario)
4. Normalización y matching con `VALID_CONCESIONARIOS`

**Score**: Confianza del matching (0.0 - 1.0)

---

## 🔍 FILTROS DE PROCESAMIENTO

### Filtros Obligatorios:
1. ✅ VIN tiene al menos 10 caracteres
2. ✅ Fecha SIMA válida y parseada
3. ✅ Días totales > 0
4. ✅ Ubicación NO está en lista de exclusión
5. ✅ Fecha SIMA > HOY (mínimo mañana)
6. ✅ Grupo determinado ≠ INVALIDO
7. ✅ Días calculados > 0
8. ✅ NO está en alerta VARI (>4 días)

### Deduplicación:
- Si un VIN aparece múltiples veces → tomar **solo la primera ocurrencia**
- Evita procesar el mismo VIN varias veces

---

## 🤖 PROCESO DE LLENADO DEL FORMULARIO

### 1. Campos de Texto
- VIN (17 caracteres)
- Modelo
- Observaciones

### 2. Selectores (Dropdown)
- Importador
- Concesionario

### 3. Fechas (Datepicker Zebra)

#### Fecha Inicial:
- Click en botón calendario
- Esperar a que se abra
- Navegar al mes correcto (desde hoy)
- Click en día
- **Verificar** que el campo tiene la fecha correcta
- Si falla → reintentar (máx 3 intentos)

#### Fecha Reprogramada:
**Intento 1**:
- Datepicker se abre en el mes de la **fecha inicial**
- Calcular cuántos meses navegar
- Navegar y seleccionar día
- Verificar

**Intentos 2-3** (si falla):
- Leer fecha actual del campo (feedback)
- Datepicker se abre en el mes donde **quedó la fecha anterior**
- Calcular diferencia desde ese mes
- **Puede retroceder** si es necesario
- Navegar y seleccionar

**Razón del feedback**: Si el datepicker se abrió en mes incorrecto (ej: Marzo en lugar de Febrero), el campo queda con esa fecha. Al reintento, sabemos que se abrirá en Marzo, así que retrocedemos.

### 4. Checkboxes
- Pintura
- Repuestos
- Demora de Almacén

### 5. Verificación de Fechas

**Formato esperado**: `"DD MMM YYYY"` (ej: `"03 Feb 2026"`)

**Verificación estricta**:
- Día coincide (con ceros: `"03"`)
- Mes coincide (abreviado español: `"Feb"`)
- Año coincide (`"2026"`)

Si **alguno** no coincide → fecha incorrecta → reintentar

**Máximo 3 intentos por fecha**

Si tras 3 intentos falla:
- Registrar en `vins_fallo_verificacion_fecha.csv`
- **NO enviar** el formulario (prevenir error)
- Saltar al siguiente VIN

---

## 🚀 MODOS DE OPERACIÓN

### 🧪 MODO TEST
- Rellena el formulario
- **NO envía**
- Espera `Enter` para continuar al siguiente
- Navegador **visible**
- Propósito: Verificación humana

### 👁️ MODO AUTO SUPERVISADO
- Rellena el formulario
- Espera **15 segundos** (tiempo para revisar)
- **Envía automáticamente**
- Navegador **visible**
- Propósito: Supervisión rápida

### ⚡ MODO AUTO SIN SUPERVISIÓN
- Rellena el formulario
- **Envía inmediatamente** (sin delay)
- Navegador puede ser **headless** (invisible)
- Propósito: Procesamiento masivo vía API

---

## 🛡️ SISTEMA ANTI-CAPTCHA

**Pausa preventiva cada 10 VINs**:
- Rango: 15-20 minutos aleatorios
- Evita detección como bot
- Log visible del tiempo de espera

---

## 📂 ARCHIVOS DE SALIDA

| Archivo | Contenido |
|---------|-----------|
| `vins_alerta_vari.csv` | VINs con >4 días VARI |
| `vins_alerta_fecha_pasada.csv` | VINs con fecha SIMA ≤ HOY |
| `vins_alerta_fecha_vencida.csv` | VINs con fecha vencida |
| `vins_especificos.csv` | VINs que pueden reprogramarse aunque la fecha pasó |
| `vins_fallo_verificacion_fecha.csv` | Errores de verificación prevenidos |
| `vins_error_importador.csv` | VINs sin columna importador |

---

## 📊 FLUJO GENERAL

```
1. Descargar datos de Google Sheets
   ↓
2. Preparar DataFrame (tipos, filtros, deduplicación)
   ↓
3. Para cada VIN:
   a. Determinar GRUPO (ubicación)
   b. Verificar si está en alertas
   c. Verificar histórico (ciclos)
   d. Calcular días (lógica según grupo + delta VARI)
   e. Si días > 0 → agregar a lista de procesamiento
   ↓
4. Abrir navegador
   ↓
5. Para cada VIN a procesar:
   a. Generar payload (fechas, observaciones, motivos)
   b. Llenar formulario
   c. Verificar fechas (3 intentos c/u)
   d. Si fechas OK:
      - MODO TEST → esperar Enter
      - MODO AUTO SUP → esperar 15s
      - MODO AUTO → enviar inmediato
   e. Si fechas FALLAN → registrar error, saltar
   ↓
6. Pausa anti-captcha cada 10 VINs
   ↓
7. Cerrar navegador
```

---

## 🎯 CASOS DE USO

### Caso 1: VIN en PRE-PINTURA con 3 días VARI
- Grupo: PRE-PINTURA
- Días: 3 días VARI
- Observaciones: "Retraso en entrega de almacén VARI"
- Checkbox: Demora de Almacén

### Caso 2: VIN en PROCESO (Pintura) sin VARI previo
- Grupo: PROCESO
- Días: 5 días PROCESO (solo)
- Observaciones: Gemini resume observaciones de pintura
- Checkbox: Pintura
- **NO** texto VARI (ya se pasó el VARI)

### Caso 3: VIN en PROCESO con VARI previo + SIMA no actualizó
- Grupo: PROCESO
- Histórico: tuvo 2 días VARI anterior, fecha SIMA igual
- Días: 2 VARI + 3 PROCESO = **5 días** (DELTA VARI)
- Observaciones: Gemini + texto VARI
- Checkboxes: Pintura + Demora de Almacén

### Caso 4: VIN en POST-PINTURA con observaciones, fecha cercana
- Grupo: POST-PINTURA
- Fecha SIMA: Mañana (1 día calendario, <3 hábiles)
- Días: **2 días** (fecha cercana)
- Observaciones: Gemini resume observaciones
- Checkbox: Según tipo

### Caso 5: VIN en POST-PINTURA sin observaciones
- Grupo: POST-PINTURA
- Observaciones: Ninguna
- Días calculados: **0**
- Resultado: **NO se reprograma** (se omite)

---

## ⚙️ VARIABLES CRÍTICAS

```python
UMBRAL_DIAS_VARI_ALERTA = 4          # >4 días VARI → alerta
DIAS_HABILES_SOBRA_GRUPO3 = 3        # >=3 días hábiles → no reprogramar G3
VINS_ANTES_DE_PAUSA = 10             # Cada cuántos VINs pausar
MINUTOS_PAUSA_MIN = 15               # Pausa mínima anti-captcha
MINUTOS_PAUSA_MAX = 20               # Pausa máxima anti-captcha
```

---

## 🔧 DEPENDENCIAS CLAVE

- **Playwright**: Automatización del navegador
- **Google Sheets API**: Lectura de datos
- **Gemini 2.5 Flash Lite**: Generación de observaciones
- **Pandas**: Procesamiento de datos
- **LangChain**: Wrapper de Gemini

---

## ✨ CARACTERÍSTICAS ESPECIALES

### 1. Delta VARI
Evita que fechas reprogramadas sean menores a las anteriores cuando SIMA no actualiza.

### 2. Verificación Estricta de Fechas
3 intentos con verificación día/mes/año exactos. Previene errores de reprogramación.

### 3. Deduplicación Automática
Si un VIN aparece múltiples veces en el Excel, solo se procesa una vez.

### 4. Sistema de Ciclos
Permite segunda reprogramación solo si el tipo de retraso cambió (VARI → PROCESO).

### 5. Anti-Captcha
Pausas aleatorias para evitar detección.

### 6. Feedback de Datepicker
Usa la fecha del campo como referencia para saber en qué mes se abrirá el datepicker.

---

## 📌 NOTAS IMPORTANTES

1. **Importador es obligatorio**: Si no está en el Excel, el VIN se salta
2. **Sábados son hábiles**: Se cuentan como días laborables
3. **Domingos y feriados NO son hábiles**: No se cuentan
4. **Formato de fecha del datepicker**: Español, abreviado (Ene, Feb, Mar...)
5. **Navegación del datepicker**: Puede ir hacia adelante Y hacia atrás
6. **VINs específicos**: Pueden forzar reprogramación aunque fallen filtros normales

---

**Versión**: 2.0  
**Fecha**: Enero 2026  
**Autor**: Sistema de Reprogramación Automática
