# ServiceDelivery ITSM

Plataforma ITSM modular (FastAPI + PostgreSQL 17 + React/TypeScript + Sidecar de observabilidad) diseñada para operar de forma 100% parametrizable desde la interfaz de administración y desplegarse en **Rocky Linux 10**.

## Arquitectura del repositorio

- `backend/` — API REST FastAPI (Python 3.12+, SQLAlchemy 2.0, `psycopg3`, Alembic, `pytest`).
- `frontend/` — SPA React 19 + TypeScript + Vite 6 + Tailwind CSS v4.
- `sidecar/` — Servicio independiente de monitoreo y mantenimiento en puerto `5000`.
- `deploy/rocky10/` — Scripts de instalación/actualización, Nginx HTTPS, `systemd`, `cron` y bundle offline para Rocky Linux 10.

## Configuración inicial (Fase 0 — Asistente de 10 pasos)

En el primer arranque (`setup_completed = false`), tras crear el administrador inicial, la plataforma abre automáticamente el **Asistente de Configuración Inicial** en español (reanudable si se cierra y con pasos opcionales saltables):

1. **Organización:** nombre, logo corporativo, zona horaria, idioma, formato de fecha/hora, moneda, URL base para enlaces en correos, prefijos/numeración (`INC`/`SOL`/`PRB`/`CHG`) y umbrales del semáforo SLA.
2. **Horario laboral:** días y horas de atención, feriados y modo de reloj SLA predeterminado (horario laboral o 24×7).
3. **Ciclo de vida del ticket:** catálogo editable de estados (incluyendo `reabierto`) y editor visual del grafo de transiciones permitidas (roles y campos obligatorios por transición) con valores ITIL precargables.
4. **Prioridades:** matriz editable Impacto × Urgencia con vista previa en vivo.
5. **Políticas SLA:** políticas configurables con metas de respuesta/resolución por prioridad y reloj laboral o 24×7.
6. **Grupos y agentes:** creación de colas/grupos L1/L2/L3, alta de agentes, roles y membresías.
7. **Categorías y catálogo de servicios:** árbol de categorías/subcategorías, servicios del portal con flujo de aprobación y reglas de triage.
8. **Correo y plantillas:** canales SMTP saliente + IMAP entrante, prueba de conexión integrada y plantillas editables en español.
9. **Directorio AD/LDAP (opcional):** auto-descubrimiento y sincronización de Active Directory.
10. **Resumen final:** revisión consolidada antes de aplicar y opción de cargar datos de ejemplo.

Toda la configuración queda editable en cualquier momento desde **Administración** (`SettingsConsole`) y cada cambio queda registrado en la **Bitácora de Configuración** (`config_audit_logs`: actor, sección, fecha y valores antes/después).

## Ciclo de vida del ticket con reglas (Fase 1)

- **Grafo de transiciones obligatorio (`status_transitions`):** `POST /api/v1/tickets/{id}/transition` valida que el salto `origen → destino` exista y esté activo, que el rol del actor esté autorizado y que se completen todos los campos obligatorios configurados para esa transición (`root_cause` y `solution` al resolver; `cancel_reason` al cancelar; `hold_reason` y `estimated_resume_at` al poner en espera; `reopen_reason` al reabrir).
- **Estado `reabierto` explícito:** incrementa `reopen_count`, guarda `last_reopen_reason` y reanuda el ciclo activo.
- **Pausa real de SLA:** al entrar en estados con `clock_behavior = 'paused'` (`espera_usuario`, `espera_proveedor`), se registra `sla_paused_at` y el tiempo laboral se acumula en `sla_paused_total_seconds` sin consumir SLA ni disparar vencimientos.
- **Auditoría completa de transiciones:** cada cambio se almacena en `ticket_transition_logs` (`GET /api/v1/tickets/{id}/transitions-log`) y se visualiza directamente en el detalle del ticket.

## SLA múltiple y escalamiento L1/L2/L3 (Fase 2)

- **Políticas SLA múltiples (`sla_policies`):** evaluadas en orden de prioridad (`apply_order` ascendente, fallback `is_default`) por usuario VIP (`users.is_vip`), servicio del catálogo, categoría/subcategoría, sitio/cliente o departamento, soportando reloj `business_hours` o `24x7` por política.
- **Reloj dual Respuesta vs Resolución:** cada ticket mide y muestra de forma independiente el **SLA de Respuesta** (detenido en la primera respuesta pública/asignación) y el **SLA de Resolución**, con advertencias configurables (`warning_threshold_pct`) y vencimientos.
- **Escalamiento L1/L2/L3 (`escalation_rules` y `ticket_escalation_logs`):** soporta escalamiento funcional (cambio a otro grupo/nivel L1→L2→L3) y jerárquico (notificación a supervisor), tanto automático (por advertencia/vencimiento de SLA de respuesta/resolución o tiempo en estado) como manual (`POST /api/v1/tickets/{id}/escalate`).

## Colas y asignación automática (Fase 3)

- **Vista de colas por grupo (`GET /api/v1/catalogs/{id}/queues`):** cada grupo/cola muestra tickets abiertos, sin asignar, SLA vencidos y la carga abierta actual de cada agente, con filtros combinables en `GET /api/v1/catalogs/{id}/tickets` (`support_group_id`, `assignee_id`, `only_open`).
- **Asignación automática por cola (`support_groups.assignment_mode`):** configurable en vivo por grupo entre `manual`, `round_robin` (cursor persistente en PostgreSQL con bloqueo `SELECT ... FOR UPDATE`, seguro con múltiples workers) y `least_loaded` (agente activo con menos tickets abiertos). Siempre queda disponible la asignación manual (`POST /api/v1/tickets/{id}/assign`) y la auto-asignación bajo demanda (`POST /api/v1/tickets/{id}/auto-assign`).
- **Reglas de negocio de asignación (`assignment_rules`):** editables desde Administración (`/api/v1/catalogs/{id}/assignment-rules`, con simulador `POST /assignment-rules/test` y bitácora en `config_audit_logs`), evaluadas por orden de prioridad (`apply_order`) según tipo de ticket, categoría/subcategoría (con herencia de categoría padre), servicio del catálogo, sitio/ubicación, departamento, solicitante o bandera VIP → grupo destino y/o agente directo.

## Problemas y cambios con ciclo completo (Fase 4)

- **Gestión de Problemas (`ProblemsBoard` + `/api/v1/problems`):** CRUD completo de lectura/edición y ciclo ITIL `registrado → investigando → causa_raiz_conocida` (con código de Error Conocido `KE-XXXX`, causa raíz y workaround obligatorios) `→ resuelto → cerrado`. Permite vincular/desvincular incidentes y **resolver en masa** todos los incidentes abiertos vinculados al resolver el problema (`POST /api/v1/problems/{id}/resolve-incidents` o checkbox integrado en la transición).
- **Gestión de Cambios (`ChangesBoard` + `/api/v1/changes`):** ciclo completo `borrador → evaluacion → aprobacion` (votos CAB multi-aprobador y rechazo con motivo obligatorio → `rechazado`) `→ aprobado → programado → implementacion → revision_post → cerrado`, con vínculos cambio-ticket y cambio-activo CMDB.
- **Flujos configurables por tipo (`change_type_configs`):** `estandar`, `normal` y `emergencia` se administran desde la UI (**Cambios y CAB**): aprobaciones requeridas, aprobadores/roles CAB, horas mínimas de antelación, exigencia de ventana, anulación de conflictos y revisión post-implementación (PIR).
- **Calendario de cambios y detección de conflictos (`change_windows`):** soporta ventanas de mantenimiento y ventanas de congelamiento (`blackout`), detectando automáticamente solapamientos de horario sobre un mismo activo CMDB (`409 Conflict` / alerta visual en calendario).

## Productividad del agente y encuesta CSAT (Fase 5)

- **Relaciones padre/hijo, tickets relacionados y fusión de duplicados:** `PATCH /api/v1/tickets/{id}/parent` (con prevención de ciclos), `POST /api/v1/tickets/{id}/relations` y `POST /api/v1/tickets/{id}/merge` (enlaza y cierra el duplicado dejando referencia cruzada y excluyéndolo de métricas).
- **Subtareas con bloqueo configurable (`ticket_tasks`):** gestión de tareas con responsable y estado dentro de cada ticket; desde **Administración → Productividad y CSAT** se puede activar `block_resolve_with_open_tasks` para impedir resolver tickets con tareas pendientes.
- **Worklog (`ticket_worklogs`):** registro de minutos trabajados por agente, desglose por agente y totales por ticket (`worklog_total_minutes`).
- **Notas internas privadas vs respuestas públicas:** diferenciación visual clara (tarjetas ámbar con candado vs respuestas públicas) y aislamiento estricto en API (usuarios finales nunca ven ni pueden publicar notas internas).
- **Respuestas predefinidas y plantillas de ticket:** administrables en BD (`canned_responses` y `ticket_templates`, con tareas predefinidas autogeneradas al crear desde plantilla `POST /catalogs/{id}/tickets/from-template/{tpl_id}`).
- **Encuesta CSAT al resolver/cerrar:** escala configurable (1–3, 1–5 o 1–10) y pregunta editable en `csat_survey_configs`, con resultados y distribución integrados en **Analítica** (`GET /api/v1/catalogs/{id}/analytics`).

## Base de conocimiento y CMDB avanzada (Fase 6)

- **Base de Conocimiento propia (`KnowledgeBaseBoard` + `/api/v1/catalogs/{id}/kb`):** artículos numerados (`KB-XXXX`) con categorías, etiquetas, búsqueda, contador de vistas/utilidad y visibilidad **pública** (portal) o **interna** (solo agentes, bloqueada con `403` para usuarios finales).
- **Sugerencias automáticas y generación desde tickets:** `GET /catalogs/{id}/kb/suggest` sugiere artículos en vivo al redactar un ticket (por título/categoría), y `POST /tickets/{id}/create-kb-article` convierte un ticket resuelto/cerrado en artículo KB precargando causa raíz y solución.
- **CMDB con relaciones, impacto y auto-vínculo (`CmdbBoard` + `/api/v1/cmdb`):** relaciones dirigidas entre CIs (`depende_de`, `conecta_con`, `aloja_a`, `respalda_a`), análisis transitivo de **impacto en servicios de negocio** (`GET /cmdb/assets/{id}/impact`), historial de cambios y tickets por CI, y **vínculo automático ticket-CI** al crear un ticket (por nombre de equipo, mención de etiqueta CI o propietario del activo).
- **Gestión de licencias ligada a la CMDB (`cmdb_licenses`):** control de asientos totales/usados/disponibles, alertas de vencimiento (`activa`/`por_vencer`/`vencida`) y asignación/liberación de licencias a usuarios o activos CMDB.

## Motor de reglas de workflow, portal de autoservicio y numeración atómica (Fase 7)

- **Motor de reglas de workflow sin código (`WorkflowRulesEditor` + `/api/v1/catalogs/{id}/rules`):** editable desde **Administración → Motor de Workflow** (con bitácora en `config_audit_logs`), soporta eventos `on_create` y `on_update`, condiciones combinables (tipo, categoría con herencia padre, prioridad, estado, texto en título/descripción, sitio/departamento, VIP) y acciones múltiples (asignar a grupo/agente, cambiar prioridad/estado, notificar por correo/in-app, nota interna automática, etiquetas y `stop_on_match`).
- **Portal de Autoservicio (`SelfServicePortal` + `GET /api/v1/catalogs/{id}/portal/my-tickets`):** experiencia dedicada para el usuario final con **"Mis Tickets"** (barra de progreso visual, mensajes públicos, aprobación/rechazo de solución y encuesta CSAT en línea), **Catálogo de Servicios / Reporte Rápido** (con sugerencias automáticas de KB) y **Base de Conocimiento Pública**.
- **Numeración atómica concurrente (`numbering_service.py`):** toda la numeración (`INC`, `SOL`, `PRB`, `CHG`, `KE`, `KB`) utiliza `INSERT ... ON CONFLICT (catalog_id, ticket_type) DO UPDATE ... RETURNING` en PostgreSQL, eliminando colisiones incluso en creaciones simultáneas sobre tablas vacías y con múltiples workers.

## Despliegue y actualización en Rocky Linux 10

### Instalación limpia en un solo comando (servidor Rocky Linux 10 recién restaurado)
```bash
curl -fsSL https://raw.githubusercontent.com/obeitiamckay/ServiceDelivery/main/deploy/rocky10/scripts/install-rocky10.sh | sudo bash
```
Al ejecutarse de forma interactiva, pregunta automáticamente el **FQDN** (ej. `service.mayszl.com`), el **correo** y el **método SSL/TLS**. También admite ejecución 100% desatendida con flags:
```bash
curl -fsSL https://raw.githubusercontent.com/obeitiamckay/ServiceDelivery/main/deploy/rocky10/scripts/install-rocky10.sh | \
  sudo bash -s -- --non-interactive --domain service.mayszl.com --le-email infraestructura@mayszl.com --ssl-mode dns --dns-provider dns_cf
```
- **SSL/TLS gratuito y auto-renovable ([setup-ssl.sh](deploy/rocky10/scripts/setup-ssl.sh)):** basado en `acme.sh` + Let's Encrypt con `servicedelivery-ssl-renew.timer` (renovación automática diaria cada 60 días y recarga sin caída de Nginx `:443` y Sidecar `:5000`). Soporta **DNS-01** (servidores internos / puerto 443 directo sin puerto 80 público), **HTTP-01** (puerto 80 público) y respaldo automático con certificado local SAN.
El instalador todo-en-uno ([install-rocky10.sh](deploy/rocky10/scripts/install-rocky10.sh)) realiza automáticamente:
- **Validaciones previas (preflight):** usuario `root`, disco libre ≥ 2 GB, puertos `80`/`443` (neutraliza Apache `httpd` si compite), conectividad HTTPS y registro completo en `/var/log/servicedelivery/install_*.log`.
- **Detección dinámica de versiones:** Python ≥ 3.12 (3.12 / 3.13 / 3.14), PostgreSQL nativo o PGDG (16 / 17 / 18+ con `pg_hba.conf` en `scram-sha-256` verificado por TCP) y Node.js ≥ 20 (con descarga automática de Node 22 LTS y symlinks en `/usr/local/bin` si falta o falla `c-ares`).
- **Nginx sin conflictos:** desactiva automáticamente el bloque `server` por defecto de `/etc/nginx/nginx.conf`, genera certificado TLS con SAN y valida con `nginx -t`.
- **Servicios, seguridad y prueba automática:** aplica todas las migraciones Alembic (`0001` → `0024`), instala `PyJWT[crypto]` (`cryptography`) para SSO RS256, valida `sudoers` con `visudo -cf`, configura SELinux persistente (`semanage`/`restorecon`), `firewalld`, `crond`, arranca API + Scheduler + Sidecar + Nginx y ejecuta **smoke tests automáticos** (`/api/v1/health`, HTTPS SPA y `backup-db.sh`).

### Reinstalación limpia desde cero con Autoconfiguración (`--autoconfig`)
Para exportar toda la configuración de producción (FQDN, SSL Cloudflare DNS-01, AD/LDAP + `SG.ServiceDesk`, SSO Microsoft Entra ID, Correo SMTP Relay + Microsoft 365 Graph OAuth2, SLAs, grupos, categorías/catálogo y 13 manuales KB):
```bash
set -a && source /etc/servicedelivery/servicedelivery.env && set +a
cd /opt/servicedelivery/backend
/opt/servicedelivery/venv/bin/python -m app.cli.autoconfig export -o /var/lib/servicedelivery/backups/servicedelivery-autoconfig.json
```
Y para reinstalar en limpio sobre un snapshot de Rocky Linux 10 en **un solo comando**:
```bash
curl -fsSL https://raw.githubusercontent.com/obeitiamckay/ServiceDelivery/main/deploy/rocky10/scripts/install-rocky10.sh -o install-rocky10.sh
sudo bash install-rocky10.sh --autoconfig /ruta/servicedelivery-autoconfig.json
```

### Instalación 100% offline (paquete único `.tar.gz`)
En un equipo con internet:
```bash
bash deploy/rocky10/scripts/build-offline-bundle.sh
```
En el servidor Rocky Linux 10 sin internet:
```bash
mkdir -p /tmp/sd-offline && tar -xzf servicedelivery-offline-rocky10.tar.gz -C /tmp/sd-offline
sudo bash /tmp/sd-offline/INSTALL_OFFLINE.sh
```

### Actualización autosuficiente de todos los componentes (UI o SSH)
Desde la interfaz web (**Administración → Mantenimiento Servidor → Actualización Completa Autosuficiente**) o por SSH:
```bash
sudo bash /opt/servicedelivery/scripts/upgrade-rocky10.sh
```
El actualizador es autosuficiente: respalda PostgreSQL (`backup-db.sh`), actualiza código (`git pull --ff-only`), verifica/instala Node.js ≥ 20, sincroniza scripts, unidades `systemd` (`daemon-reload`), `sudoers` (`visudo -cf`) y Sidecar, actualiza dependencias Python (`backend` + `sidecar` + `PyJWT[crypto]`) con validación de imports, compila frontend (`npm ci || npm install && npm run build`), aplica migraciones (`alembic upgrade head`), agrega manuales KB nuevos sin borrar personalizaciones y reinicia todos los servicios con verificación de salud HTTP/HTTPS y rollback automático ante errores.

### Ejecución de pruebas en Rocky Linux 10 (en base de datos aislada)
```bash
cd /opt/servicedelivery/backend
set -a && source /etc/servicedelivery/servicedelivery.env && set +a
# Ejecutar siempre contra una BD temporal aislada (nunca contra servicedesk en producción)
DATABASE_URL="${DATABASE_URL%/*}/servicedesk_test" /opt/servicedelivery/venv/bin/pytest -v
```
