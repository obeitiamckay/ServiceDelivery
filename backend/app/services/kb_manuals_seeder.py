"""Bloque 3: 12 editable step-by-step Spanish KB manuals (11 internal + 1 public portal guide)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import KbArticle
from app.services.problem_change_service import next_entity_number

MANUAL_TAG_PREFIX = "manual_sistema:"

SYSTEM_KB_MANUALS: list[dict[str, Any]] = [
    {
        "slug": "01_organizacion_numeracion",
        "visibility": "internal",
        "category_name": "Manuales de Configuración",
        "title": "01. Organización, Branding, Numeración y Política de Adjuntos",
        "summary": "Guía paso a paso para configurar datos de la empresa, URL base HTTPS, numeración INC/SOL/PRB/CHG, visibilidad de SLA al usuario final y seguridad de archivos adjuntos.",
        "tags": ["manual", "configuracion", "organizacion", "numeracion", "adjuntos"],
        "content": """# 01. Organización, Branding, Numeración y Política de Adjuntos

## Propósito
Centralizar la identidad de la empresa, la URL base usada en los correos de aprobación/cierre, los prefijos de numeración atómica y los límites de seguridad para evidencias adjuntas sin tocar código.

## Ruta en la aplicación
**Administración → Organización y Branding**

## Paso a paso
1. **Datos generales de la organización:**
   - Ingresa el **Nombre de la organización** (ej. *Mays Zona Libre*).
   - Selecciona la **Zona horaria por defecto** (`America/Panama`), formato de fecha (`DD/MM/YYYY`), formato de hora (`24h`) y moneda (`USD`).
   - Verifica la **URL Base para enlaces en correos**: debe apuntar a tu dominio HTTPS productivo (ej. `https://service.mayszl.com`, sin puertos de desarrollo como `:5173`).
2. **Logo y apariencia:**
   - Sube el logotipo corporativo (PNG/JPG/WebP) para que aparezca en el encabezado y reportes.
3. **Numeración atómica de registros:**
   - Ajusta los prefijos y relleno numérico para:
     - **Incidentes:** `INC` (ej. `INC-0001`)
     - **Solicitudes:** `SOL` (ej. `SOL-0001`)
     - **Problemas:** `PRB` (ej. `PRB-0001`)
     - **Cambios:** `CHG` (ej. `CHG-0001`)
   - La numeración utiliza secuencias transaccionales en PostgreSQL para evitar colisiones ante creaciones simultáneas.
4. **Visibilidad de SLA al usuario final:**
   - Mantén desactivada la opción **"Mostrar SLA en el catálogo al usuario final"** (`false` por defecto) para mantener el portal limpio y evitar confusiones.
5. **Política de Seguridad de Adjuntos:**
   - Define el **tamaño máximo por archivo** (por defecto `10 MB`) y la **cantidad máxima por solicitud** (por defecto `5 archivos`).
   - Revisa la lista de extensiones permitidas (`png, jpg, jpeg, webp, gif, pdf, txt, csv, docx, xlsx, mp4, webm`).
   - Los archivos ejecutables y scripts peligrosos (`exe, msi, bat, ps1, sh, js, html, svg, php`, etc.) están bloqueados tanto en el navegador como en el servidor.
6. Haz clic en **Guardar configuración**. Todo cambio queda registrado en **Administración → Bitácora de Cambios**.
""",
    },
    {
        "slug": "02_horario_base_75h",
        "visibility": "internal",
        "category_name": "Manuales de Configuración",
        "title": "02. Horario Laboral, Feriados y Base Operativa de 7.5 Horas",
        "summary": "Cómo configurar días hábiles, horarios de atención, feriados oficiales en America/Panama y la jornada diaria de 7.5 h usada en Utilización y Carga de Trabajo.",
        "tags": ["manual", "horario", "feriados", "panama", "7.5h", "kpi"],
        "content": """# 02. Horario Laboral, Feriados y Base Operativa de 7.5 Horas

## Propósito
Definir cuándo corren los relojes de SLA (en políticas de horario laboral) y establecer la base diaria de **7.5 horas/día** utilizada para calcular los KPIs de Utilización, Carga de Trabajo y Efectividad.

## Ruta en la aplicación
**Administración → Horario Laboral y Feriados**

## Paso a paso
1. **Zona horaria del catálogo:**
   - Confirma que la zona horaria sea **`America/Panama`** (`UTC-5`). Todas las consultas de fechas en Analítica y Reportes a Medida respetan esta zona horaria para que 1 día calendario (ej. `09/12` a `09/12`) equivalga exactamente a **1 día laborable = 7.5 h**.
2. **Jornada base diaria para KPIs:**
   - Verifica el campo **Horas laborables efectivas por día** = **`7.5`**.
   - Este valor se multiplica por el número de días hábiles del rango filtrado en Analítica (`días × 7.5 h`).
3. **Horario semanal:**
   - Activa los días de atención (ej. Lunes a Viernes) e indica hora de inicio y cierre (ej. `08:00` a `17:00`).
   - Fuera de este horario el reloj de tickets en modo *Horario laboral* se detiene automáticamente y muestra `◷ Fuera de horario laboral`.
4. **Calendario de feriados:**
   - Agrega los días feriados nacionales/corporativos con fecha `YYYY-MM-DD` y descripción (ej. `2026-11-03 · Separación de Panamá de Colombia`).
   - Los feriados se excluyen automáticamente tanto del cálculo de SLA como del conteo de días laborables en KPIs.
5. Pulsa **Guardar horario**.

## Notas operativas
- Si un servicio crítico requiere atención 24×7, no modifiques el horario laboral general: crea una **Política SLA en modo 24×7** en **Administración → Políticas SLA**.
""",
    },
    {
        "slug": "03_ciclo_vida_transiciones",
        "visibility": "internal",
        "category_name": "Manuales de Configuración",
        "title": "03. Ciclo de Vida del Ticket, Transiciones Permitidas y Pausas SLA",
        "summary": "Cómo parametrizar estados, el grafo de transiciones permitidas, campos obligatorios por transición, reaperturas controladas y pausas reales de SLA.",
        "tags": ["manual", "ciclo-vida", "estados", "transiciones", "pausa-sla"],
        "content": """# 03. Ciclo de Vida del Ticket, Transiciones Permitidas y Pausas SLA

## Propósito
Garantizar un flujo ITIL disciplinado donde ningún ticket salte estados indebidamente, se capturen los campos obligatorios (causa, solución, motivo de espera o cancelación) y el SLA se pause de verdad cuando depende del usuario o de un proveedor.

## Ruta en la aplicación
**Administración → Ciclo de Vida y Transiciones**

## Paso a paso
1. **Catálogo de estados:**
   - Revisa los estados base y su comportamiento de reloj:
     - `nuevo` (*Inicial*, reloj `running`, mide `time_to_assign`).
     - `en_progreso` (reloj `running`, mide `active_handling`).
     - `espera_usuario` (reloj `paused`, mide `wait_user`, dispara seguimiento a las 3 h hábiles).
     - `espera_proveedor` (reloj `paused`, mide `wait_vendor`, dispara seguimiento a las 8 h hábiles).
     - `resuelto` (reloj `stopped`, espera cierre del usuario o auto-cierre a las 48 h).
     - `reabierto` (marca `is_reopen_status`, reloj `running`, mide `active_handling`, incrementa `reopen_count`).
     - `cerrado` / `cancelado` (terminales; `cancelado` excluido de estadísticas).
   - **Regla de integridad:** el sistema impide marcar `reabierto` o estados terminales como estado inicial.
2. **Grafo de transiciones permitidas:**
   - Cada regla define **Estado Origen → Estado Destino**, **Roles autorizados** y **Campos obligatorios**:
     - Al pasar a **Resuelto**: exige *Causa raíz* y *Solución*.
     - Al pasar a **En Espera**: exige *Motivo de espera* y *Fecha estimada de reanudación*.
     - Al pasar a **Cancelado**: exige *Motivo de cancelación*.
     - Al pasar a **Reabierto**: exige *Motivo de reapertura*.
3. **Cierre por el usuario y auto-cierre 48 h:**
   - Los agentes resuelven el ticket; el usuario final confirma el cierre o lo rechaza (reabriendo el caso). Si no responde en 48 h, el programador lo cierra automáticamente.
4. **Auditoría:**
   - Cada transición queda registrada en la pestaña **Historial** del ticket con autor, fecha/hora, estado previo, estado nuevo, tiempo laboral transcurrido y valores capturados.
""",
    },
    {
        "slug": "04_matriz_prioridades",
        "visibility": "internal",
        "category_name": "Manuales de Configuración",
        "title": "04. Matriz de Impacto × Urgencia y Prioridades",
        "summary": "Cómo ajustar los niveles de prioridad y la matriz 3×3 (Impacto × Urgencia) para calcular prioridad y metas SLA durante el triage.",
        "tags": ["manual", "prioridades", "matriz", "impacto", "urgencia", "triage"],
        "content": """# 04. Matriz de Impacto × Urgencia y Prioridades

## Propósito
Estandarizar la clasificación de tickets durante el triage para que la prioridad no dependa del criterio subjetivo del solicitante, sino de una matriz objetiva **Impacto × Urgencia**.

## Ruta en la aplicación
**Administración → Prioridades y Matriz**

## Paso a paso
1. **Niveles de prioridad:**
   - Revisa las prioridades configuradas (`critica`, `alta`, `media`, `baja`), su color identificativo y sus metas base de **Respuesta (min)** y **Resolución (min)**.
2. **Edición de la Matriz 3×3:**
   - Cruza **Impacto** (*Alto, Medio, Bajo*) contra **Urgencia** (*Crítica, Moderada, Nula*).
   - En cada celda define:
     - **Prioridad resultante** (ej. Alto × Crítica → `critica`).
     - **SLA de Respuesta (min)** y **SLA de Resolución (min)**.
   - Si necesitas restaurar los valores ITIL recomendados, pulsa **Aplicar matriz recomendada**.
3. **Aplicación en operación diaria (Triage):**
   - Cuando el agente abre un ticket en la pestaña **Detalles y Triage**, selecciona Categoría, Impacto y Urgencia y pulsa **Aplicar Triage**.
   - El sistema recalcula automáticamente la prioridad, las metas SLA y la carga neta del ticket.
""",
    },
    {
        "slug": "05_sla_escalamiento",
        "visibility": "internal",
        "category_name": "Manuales de Configuración",
        "title": "05. Políticas SLA (Respuesta/Resolución) y Escalamiento L1/L2/L3",
        "summary": "Cómo configurar múltiples políticas SLA (por servicio, categoría, departamento o VIP), relojes duales y reglas de escalamiento funcional y jerárquico.",
        "tags": ["manual", "sla", "escalamiento", "l1", "l2", "l3", "vip"],
        "content": """# 05. Políticas SLA (Respuesta/Resolución) y Escalamiento L1/L2/L3

## Propósito
Gestionar múltiples acuerdos de nivel de servicio (SLA) con relojes independientes de **Respuesta** y **Resolución**, advertencias preventivas y escalamientos automáticos o manuales entre niveles L1, L2 y L3.

## Ruta en la aplicación
**Administración → Políticas SLA y Escalamiento**

## Paso a paso
1. **Crear Políticas SLA específicas:**
   - Haz clic en **Nueva Política SLA** y define:
     - **Orden de evaluación (`apply_order`):** las políticas específicas se evalúan primero y la política por defecto al final.
     - **Modo de reloj:** `Horario laboral` o `24×7`.
     - **Umbral de advertencia (%):** por ejemplo `75%` para disparar alertas antes del vencimiento.
     - **Condiciones de aplicación:** solo usuarios VIP, categorías específicas, servicios del catálogo, departamentos o sedes.
     - **Metas por prioridad:** minutos de **Respuesta** y minutos de **Resolución** para `critica`, `alta`, `media` y `baja`.
2. **Relojes duales en cada ticket:**
   - **SLA de Respuesta:** corre desde la creación hasta la primera respuesta pública o toma en progreso por un agente.
   - **SLA de Resolución:** corre en estados activos, se pausa en *Espera Usuario / Proveedor* y se detiene al resolver.
3. **Reglas de Escalamiento:**
   - **Funcional (L1 → L2 → L3):** transfiere automáticamente el ticket a otra cola (ej. de *Mesa de Ayuda* a *Infraestructura* o *Redes*) cuando el SLA alcanza un porcentaje o tras X minutos en un estado.
   - **Jerárquico:** notifica a un supervisor o gerente por correo y alerta interna ante riesgo o vencimiento de SLA.
4. **Escalamiento manual:**
   - Desde cualquier ticket (pestaña **Detalles y Triage → Escalar Ticket**), un agente puede escalar funcional o jerárquicamente registrando el motivo en el historial.
""",
    },
    {
        "slug": "06_grupos_colas_asignacion",
        "visibility": "internal",
        "category_name": "Manuales de Configuración",
        "title": "06. Grupos/Colas de Soporte, Miembros AD y Asignación Automática",
        "summary": "Cómo crear colas L1/L2/L3, vincularlas a grupos de seguridad AD (SG.ITSM.*), buscar cuentas en directorios grandes y configurar asignación Round-Robin o por carga.",
        "tags": ["manual", "grupos", "colas", "asignacion", "round-robin", "ad"],
        "content": """# 06. Grupos/Colas de Soporte, Miembros AD y Asignación Automática

## Propósito
Organizar el equipo de TI en colas especializadas (*Mesa de Ayuda*, *Infraestructura*, *Redes*), sincronizar sus integrantes desde Active Directory y automatizar el reparto de tickets.

## Ruta en la aplicación
**Administración → Grupos, Agentes y Asignación**

## Paso a paso
1. **Crear o editar una cola de soporte:**
   - Define **Nombre**, **Código**, **Nivel** (`L1`, `L2`, `L3`) y **Modo de asignación automática**:
     - `manual`: los supervisores/agentes asignan manualmente.
     - `round_robin`: reparte los tickets por turnos equitativos.
     - `least_loaded`: asigna al agente con menor cantidad de tickets abiertos.
2. **Vincular un Grupo de Seguridad AD (recomendado):**
   - Dentro de la tarjeta de la cola, usa el buscador de grupos AD (ej. `SG.ITSM.MesaAyuda`, `SG.ITSM.Infraestructura`, `SG.ITSM.Redes`).
   - Selecciona el grupo y pulsa **Sincronizar desde AD**.
   - El sistema consulta AD en **solo lectura**, añade a los miembros a la cola y garantiza que tengan rol de técnico autorizado.
3. **Agregar o quitar miembros manualmente (escalable a +10,000 cuentas):**
   - Los miembros actuales se muestran como chips removibles.
   - El buscador remoto consulta en servidor por nombre, correo o departamento; por defecto filtra **"Solo agentes"**, con opción de marcar **"Buscar en todo AD"**.
4. **Reglas de negocio de asignación:**
   - Define reglas condicionales (*si Categoría = Redes → enviar a cola Redes y auto-asignar*) y pruébalas en el simulador antes de activarlas.
5. **Seguridad en asignación y Auto-asignar:**
   - Tanto el selector manual de ingeniero como el botón **Auto-asignar** solo permiten asignar usuarios con rol de soporte autorizado (Agente, Supervisor o Administrador).
""",
    },
    {
        "slug": "07_categorias_catalogo",
        "visibility": "internal",
        "category_name": "Manuales de Configuración",
        "title": "07. Categorías, Subcategorías y Publicación en el Catálogo de Servicios",
        "summary": "Cómo usar la vista unificada para parametrizar INC/SOL, SLA y cola destino por subcategoría y publicar servicios amigables en el Portal con aprobación del Manager.",
        "tags": ["manual", "categorias", "subcategorias", "catalogo", "aprobacion"],
        "content": """# 07. Categorías, Subcategorías y Publicación en el Catálogo de Servicios

## Propósito
Mantener un único punto de verdad entre la taxonomía interna de TI (Categorías/Subcategorías, tipo INC/SOL, SLA y Cola) y los servicios amigables que ven los usuarios finales en el Portal.

## Ruta en la aplicación
**Administración → Categorías y Catálogo**

## Paso a paso
1. **Crear Categoría raíz y Subcategorías:**
   - Completa el formulario superior indicando:
     - **Nombre** (ej. *VPN Corporativa*).
     - **Categoría padre** (raíz o hija de otra categoría).
     - **Tipo de ticket:** `INC` (Incidente) o `SOL` (Solicitud).
     - **Prioridad por defecto:** `critica`, `alta`, `media` o `baja`.
     - **Cola destino:** grupo que recibirá automáticamente los tickets de esta subcategoría.
     - **Política SLA / Override (min):** opcionalmente especifica minutos exactos de Respuesta y Resolución para esa subcategoría.
2. **Publicar en el Catálogo del Portal (1 clic):**
   - En la fila de la subcategoría, haz clic en **Publicar en Catálogo**.
   - El modal muestra las reglas heredadas automáticamente (*Tipo INC/SOL, Prioridad, SLA y Cola*).
   - Redacta un **Nombre amigable** y una **Descripción clara** pensada para el usuario final.
   - Si el servicio requiere autorización previa, activa **Requiere aprobación antes de atender** y elige **Manager / Jefe directo (AD)** o **Supervisor**.
   - Pulsa **Guardar y Publicar**.
3. **Vínculo bidireccional:**
   - En la tabla de Categorías verás la columna **Publicada en Portal** con el nombre del servicio.
   - En la vista **Catálogo de Servicios**, los administradores y agentes ven el badge de vínculo (`INC/SOL · Categoría › Subcategoría · Cola`), mientras que el usuario final ve una tarjeta limpia sin SLA ni controles administrativos.
4. **Reglas de Triage obligatorio:**
   - Al final de la pantalla define qué campos son obligatorios (Categoría, Agente, Prioridad) antes de pasar un ticket a *En Progreso* o *Resuelto*.
""",
    },
    {
        "slug": "08_correo_smtp_imap",
        "visibility": "internal",
        "category_name": "Manuales de Configuración",
        "title": "08. Correo Bidireccional SMTP/IMAP y Plantillas de Notificación",
        "summary": "Cómo configurar correo saliente SMTP, buzón entrante IMAP (correo → ticket), probar la conexión y personalizar plantillas de notificación en español.",
        "tags": ["manual", "correo", "smtp", "imap", "plantillas", "notificaciones"],
        "content": """# 08. Correo Bidireccional SMTP/IMAP y Plantillas de Notificación

## Propósito
Automatizar las notificaciones por correo (creación de ticket, aprobaciones del Manager con 1 clic, advertencias SLA, cierre y encuestas CSAT) y permitir que los correos recibidos en el buzón de soporte generen o actualicen tickets automáticamente.

## Ruta en la aplicación
**Administración → Correo y Plantillas**

## Paso a paso
1. **Configurar canal SMTP (saliente):**
   - Ingresa **Servidor SMTP**, **Puerto** (`587` STARTTLS o `25` relay interno), **Usuario**, **Contraseña** y **Correo remitente** (ej. `servicedesk@mayszl.com`).
   - Usa el botón **Probar SMTP** para verificar conectividad antes de guardar.
2. **Configurar canal IMAP (entrante: buzón → ticket):**
   - Ingresa **Servidor IMAP**, **Puerto** (`993` SSL), **Usuario**, **Contraseña** y **Carpeta** (`INBOX`).
   - Pulsa **Probar IMAP** para confirmar lectura del buzón.
   - Si un correo entrante contiene `[INC-0001]` o `[SOL-0001]` en el asunto, se añade como comentario al ticket existente; de lo contrario crea un ticket nuevo.
3. **Personalizar plantillas en español:**
   - Selecciona cada plantilla (*Ticket creado, Aprobación de Manager, Advertencia SLA, Resolución y cierre, Encuesta CSAT*).
   - Edita el **Asunto** y el **Cuerpo** usando variables dinámicas como `{{ticket_number}}`, `{{requester_name}}`, `{{approve_url}}`, `{{organization_name}}`.
   - Guarda los cambios; aplican de inmediato sin reiniciar el servidor.
4. **Verificación del servicio programado:**
   - El temporizador `servicedelivery-scheduler.timer` procesa la cola saliente (`email_outbox`) y el sondeo IMAP automáticamente en segundo plano.
""",
    },
    {
        "slug": "09_integracion_ad_ldap",
        "visibility": "internal",
        "category_name": "Manuales de Configuración",
        "title": "09. Integración Active Directory / LDAP (Solo Lectura, Roles y SG.ServiceDesk)",
        "summary": "Cómo conectar Active Directory en solo lectura, sincronizar atributos corporativos (departamento, teléfono IP, manager, oficina, PC/IP), mapear roles y restringir acceso con SG.ServiceDesk.",
        "tags": ["manual", "ad", "ldap", "seguridad", "grupos", "sg.servicedesk"],
        "content": """# 09. Integración Active Directory / LDAP (Solo Lectura, Roles y SG.ServiceDesk)

## Propósito
Autenticar usuarios por UPN (`usuario@mayszl.com`), enriquecer automáticamente tickets y reportes con atributos corporativos de Active Directory y controlar accesos y roles exclusivamente mediante Grupos de Seguridad de AD en modo **solo lectura**.

## Ruta en la aplicación
**Administración → Directorio AD/LDAP**

## Paso a paso
1. **Registrar y probar el dominio AD:**
   - Ingresa el nombre del dominio (ej. `mayszl.mayszl.com`) y la IP del Controlador de Dominio (ej. `10.10.105.141`).
   - Usa **Autodescubrir Base DN** para detectar automáticamente `DC=mayszl,DC=mayszl,DC=com`.
   - Ingresa la cuenta de servicio de **solo lectura** (`Bind DN` y contraseña; nunca se muestran ni exponen en la interfaz) y pulsa **Probar conexión**.
2. **Restringir el acceso al Portal y creación de tickets (`SG.ServiceDesk`):**
   - En la sección **Grupos de Seguridad AD**, busca **`SG.ServiceDesk`**, selecciónalo y haz clic en **"Usar como Acceso al Portal"**.
   - A partir de ese momento, solo los usuarios que pertenezcan a `SG.ServiceDesk` (o a un grupo de soporte/admin mapeado, soportando grupos anidados) podrán iniciar sesión, ver el catálogo o crear tickets. Quien no pertenezca recibirá acceso denegado (HTTP 403).
3. **Mapear Grupos de Seguridad AD a Roles ITSM:**
   - Busca tus grupos de TI (ej. `SG.ITSM`) y vincula:
     - `SG.ITSM.Admin` → **Administrador Global**
     - `SG.ITSM.Supervisores` → **Supervisor**
     - `SG.ITSM.Agentes` → **Técnico / Agente**
4. **Sincronizar dominio (Solo Lectura):**
   - Haz clic en **Sincronizar** sobre el dominio activo.
   - Se importan en solo lectura: **Correo (`mail`), Departamento (`department`), Oficina (`physicalDeliveryOfficeName`), Teléfono IP (`ipPhone`/`telephoneNumber`), Manager (`manager`), y Equipos/PC (`dNSHostName`, `managedBy`, IP)**.
   - Estos datos aparecen automáticamente en el detalle de cada ticket (**Datos del Solicitante**) y están disponibles como dimensiones en **Reportes a Medida**.
""",
    },
    {
        "slug": "10_problemas_cambios_cmdb_workflow",
        "visibility": "internal",
        "category_name": "Manuales de Operación ITSM",
        "title": "10. Problemas, Cambios (CAB), CMDB y Motor de Reglas Workflow",
        "summary": "Guía operativa para investigar causas raíz (PRB), gestionar cambios con aprobación CAB y ventanas sin conflictos (CHG), relacionar CIs/licencias en la CMDB y crear reglas de automatización.",
        "tags": ["manual", "problemas", "cambios", "cab", "cmdb", "workflow"],
        "content": """# 10. Problemas, Cambios (CAB), CMDB y Motor de Reglas Workflow

## Propósito
Coordinar los procesos ITIL avanzados alrededor de los incidentes para eliminar causas raíz recurrentes, controlar cambios en infraestructura y automatizar acciones sin código.

## 1. Gestión de Problemas (**Módulo Problemas**)
- Crea un registro `PRB-XXXX` cuando múltiples incidentes compartan el mismo síntoma.
- Avanza por el ciclo: `Registrado` → `Investigando` → `Causa Raíz Conocida` (documenta *Workaround* y código de Error Conocido) → `Resuelto` → `Cerrado`.
- Vincula los incidentes afectados; al resolver el problema, usa **Resolver incidentes vinculados en masa** para cerrarlos con la misma solución documentada.

## 2. Gestión de Cambios (**Módulo Cambios**)
- Cada tipo de cambio (`Estándar`, `Normal`, `Emergencia`) sigue reglas configurables en **Administración → Flujo de Cambios**.
- Ciclo completo: `Borrador` → `Evaluación (riesgo/impacto)` → `Aprobación CAB` (permite aprobar o rechazar con motivo) → `Programado en Calendario` → `Implementación` → `Revisión Post-Implementación (PIR)` → `Cerrado`.
- El calendario valida ventanas de mantenimiento/congelamiento (*blackout*) y detecta automáticamente conflictos cuando dos cambios tocan el mismo activo (CI) en horarios superpuestos.

## 3. CMDB, Relaciones y Licencias (**Módulo CMDB**)
- Registra activos (servidores, switches, laptops, aplicaciones) vinculados a equipos de AD.
- Define relaciones entre CIs (`depende de`, `conecta con`, `aloja`) para consultar el análisis de impacto en servicios y el historial de cambios por CI.
- Controla licencias de software con fechas de vencimiento y alertas de expiración a 30 días.

## 4. Motor de Reglas Workflow (**Administración → Reglas de Workflow**)
- Crea reglas **Si… Entonces…** en eventos `Al crear` o `Al actualizar` un ticket:
  - *Condiciones:* categoría, tipo (`INC`/`SOL`), prioridad, departamento, palabras clave en título.
  - *Acciones:* asignar cola/agente, cambiar prioridad o estado, agregar etiqueta o enviar notificación.
""",
    },
    {
        "slug": "11_analitica_kpis_reportes_medida",
        "visibility": "internal",
        "category_name": "Manuales de Operación ITSM",
        "title": "11. Analítica Ejecutiva, Fórmulas KPI y Reportes a Medida",
        "summary": "Explicación detallada de los KPIs en vivo por ticket, las fórmulas de Utilización, Carga y Efectividad sobre base 7.5 h y cómo construir, exportar y programar Reportes a Medida 1D/2D.",
        "tags": ["manual", "analitica", "kpi", "reportes", "excel", "pdf", "carga"],
        "content": """# 11. Analítica Ejecutiva, Fórmulas KPI y Reportes a Medida

## Propósito
Medir objetivamente el rendimiento del equipo de soporte, visualizar los relojes en vivo por ticket y generar reportes cruzados (tablas dinámicas) exportables a Excel/PDF o programados por correo.

## 1. KPIs en Vivo dentro de cada Ticket (**Cola de Tickets**)
Al abrir cualquier ticket verás en la cabecera la barra **KPIs en Vivo del Ticket** (con base `7.5 h/día` en `America/Panama`):
- **Estado del reloj:** indica si está midiendo *Tiempo de Asignación* (`nuevo`), *Tiempo de Trabajo Activo* (`en_progreso`/`reabierto`), *Pausa SLA* (*Espera Usuario/Proveedor*), *Fuera de horario laboral* o *Detenido*.
- **T. Asignación (`time_to_assign`):** tiempo laboral transcurrido desde creación hasta asignación/atención.
- **T. Trabajo Activo (`active_handling`):** tiempo laboral efectivo trabajado por el agente.
- **Utilización (%):** `(T. Trabajo / 7.5 h) × 100`.
- **Carga Neta:** `max(0, SLA asignado − T. Asignación)` en horas y en `%` sobre `7.5 h`.
- **Efectividad (%):** `(Carga Neta / T. Trabajo) × 100`.

## 2. Dashboard Ejecutivo (**Módulo Analítica y Reportes**)
Conserva las 4 pestañas operativas (*Operación y SLA*, *Equipos y Agentes*, *Problemas/Cambios/KB/CMDB*, *Reportes Programados*) aplicando las fórmulas exactas sobre los días laborables del periodo (`días × 7.5 h` en `America/Panama`, donde un mismo día `DD/MM` a `DD/MM` = `1 día = 7.5 h`):
- **Tiempo de Trabajo:** `Σ(active_handling)`
- **Utilización (%):** `(Σ active_handling / (días_laborables × 7.5 h)) × 100`
- **Carga de Trabajo (%):** `(Σ(SLA asignado − tiempo_de_asignación) / (días_laborables × 7.5 h)) × 100`
- **Efectividad / Productividad (%):** `(Carga de Trabajo / Σ active_handling) × 100`

## 3. Reportes a Medida (**Analítica → pestaña Reportes a Medida**)
1. Elige **Dimensión 1** (ej. *Departamento*, *Manager*, *Agente*, *Cola*, *Categoría*, *Subcategoría*, *Tipo*, *Prioridad*, *Estado*, *Equipo/PC*, *Día*, *Semana*, *Mes*).
2. Opcionalmente elige **Dimensión 2** para ver una **Matriz de Cruce 2D** (con alternador a tabla plana).
3. Activa las **Métricas** deseadas (*Total, Abiertos, Resueltos, Carga h/%, SLA Respuesta %, SLA Resolución %, MTTR h, Reaperturas, CSAT*).
4. Aplica filtros (fechas locales, departamento AD, manager AD, cola, agente, categoría, equipo/PC) y pulsa **Ejecutar Reporte**.
5. Usa **Guardar plantilla** para reutilizar el reporte, **Excel / PDF** para descargarlo (el Excel incluye una hoja de detalle completo con atributos AD) o **Programar correo** para enviarlo periódica y automáticamente con los mismos filtros.
""",
    },
    {
        "slug": "12_guia_rapida_usuario_final",
        "visibility": "public",
        "category_name": "Guía de Usuario",
        "title": "Guía Rápida para Usuarios Finales: Portal, Catálogo y Mis Tickets",
        "summary": "Aprende en 2 minutos cómo solicitar un servicio o reportar un problema, adjuntar capturas de pantalla, seguir el estado de tus tickets y confirmar el cierre.",
        "tags": ["guia", "usuario", "portal", "catalogo", "tickets", "ayuda"],
        "content": """# Guía Rápida para Usuarios Finales

¡Bienvenido al Portal de Autoservicio de **ServiceDelivery**! Aquí puedes solicitar servicios de TI, reportar fallas y dar seguimiento a tus casos en pocos clics.

## 1. ¿Cómo iniciar sesión?
- Ingresa a `https://service.mayszl.com` con tu **correo corporativo (UPN)** y tu **contraseña de red (Windows / Active Directory)**.
- Si el sistema indica acceso restringido, solicita a TI verificar tu membresía en el grupo autorizado (`SG.ServiceDesk`).

## 2. ¿Cómo solicitar un servicio o reportar un incidente?
1. En el menú superior, entra al **Catálogo de Servicios**.
2. Selecciona la tarjeta que mejor describa lo que necesitas (por ejemplo: *Acceso VPN*, *Computadora*, *Impresora*, *Internet*, *Restablecer contraseña*).
3. Haz clic en **Solicitar Servicio**.
4. Verás tus datos corporativos prellenados automáticamente (nombre, correo, departamento, oficina, teléfono IP).
5. **Describe claramente tu solicitud o problema** (qué ocurre, desde cuándo, mensaje de error si aparece).
6. **Adjunta fotos o evidencias (opcional, muy recomendado):**
   - Puedes **seleccionar archivos**, **arrastrarlos** al recuadro o simplemente tomar una captura de pantalla y **pegarla con `Ctrl + V` / `Cmd + V`**.
   - Se permiten imágenes (`PNG, JPG, WebP, GIF`), documentos (`PDF, DOCX, XLSX, TXT, CSV`) y videos cortos (`MP4, WebM`) de hasta **10 MB** cada uno (máximo 5 archivos por solicitud).
7. Pulsa **Enviar Solicitud**. Recibirás inmediatamente tu número de ticket (ej. `INC-0045` o `SOL-0018`).
   - Si el servicio requiere autorización de tu jefe directo, el sistema enviará automáticamente un correo de aprobación a tu Manager.

## 3. ¿Cómo dar seguimiento a tus tickets?
- Entra a **Mis Tickets** para ver todos tus casos con su barra de progreso (*Nuevo → En Atención → En Espera → Resuelto → Cerrado*).
- Puedes abrir cualquier ticket para leer las respuestas del técnico, responder comentarios o adjuntar evidencia adicional.

## 4. ¿Cómo confirmar o reabrir un ticket resuelto?
- Cuando el técnico marque tu ticket como **Resuelto**, recibirás un correo y verás dos botones en tu ticket:
  - **Confirmar y Cerrar:** si tu problema quedó solucionado (y podrás calificar brevemente la atención).
  - **No está resuelto (Reabrir):** si el problema persiste; indica el motivo para que el ingeniero retome tu caso de inmediato.
- Si no respondes en **48 horas**, el ticket se cerrará automáticamente.
""",
    },
]


def seed_or_regenerate_kb_manuals(
    db: Session,
    catalog_id: uuid.UUID,
    *,
    author_id: uuid.UUID | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Seeds or regenerates the 12 editable Spanish KB manuals (11 internal + 1 public) for a catalog."""
    existing_articles = list(
        db.scalars(select(KbArticle).where(KbArticle.catalog_id == catalog_id))
    )
    by_slug: dict[str, KbArticle] = {}
    for art in existing_articles:
        for tag in art.tags or []:
            if isinstance(tag, str) and tag.startswith(MANUAL_TAG_PREFIX):
                by_slug[tag[len(MANUAL_TAG_PREFIX) :]] = art
                break

    created = 0
    updated = 0
    skipped = 0
    touched: list[dict[str, Any]] = []

    for spec in SYSTEM_KB_MANUALS:
        slug = spec["slug"]
        sys_tag = f"{MANUAL_TAG_PREFIX}{slug}"
        tags = [sys_tag, *[t for t in spec["tags"] if t != sys_tag]]
        existing = by_slug.get(slug)

        if existing is None:
            number = next_entity_number(db, catalog_id, "kb_article")
            if number.startswith("REC-"):
                number = number.replace("REC-", "KB-", 1)
            art = KbArticle(
                catalog_id=catalog_id,
                article_number=number,
                title=spec["title"],
                summary=spec["summary"],
                content=spec["content"].strip(),
                category_name=spec["category_name"],
                tags=tags,
                visibility=spec["visibility"],
                status="publicado",
                author_id=author_id,
            )
            db.add(art)
            db.flush()
            created += 1
            touched.append(
                {
                    "id": str(art.id),
                    "article_number": art.article_number,
                    "title": art.title,
                    "visibility": art.visibility,
                    "action": "created",
                }
            )
        elif overwrite:
            existing.title = spec["title"]
            existing.summary = spec["summary"]
            existing.content = spec["content"].strip()
            existing.category_name = spec["category_name"]
            existing.tags = tags
            existing.visibility = spec["visibility"]
            existing.status = "publicado"
            db.flush()
            updated += 1
            touched.append(
                {
                    "id": str(existing.id),
                    "article_number": existing.article_number,
                    "title": existing.title,
                    "visibility": existing.visibility,
                    "action": "updated",
                }
            )
        else:
            skipped += 1
            touched.append(
                {
                    "id": str(existing.id),
                    "article_number": existing.article_number,
                    "title": existing.title,
                    "visibility": existing.visibility,
                    "action": "skipped",
                }
            )

    return {
        "total_manuals": len(SYSTEM_KB_MANUALS),
        "internal_count": sum(1 for m in SYSTEM_KB_MANUALS if m["visibility"] == "internal"),
        "public_count": sum(1 for m in SYSTEM_KB_MANUALS if m["visibility"] == "public"),
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "articles": touched,
    }
