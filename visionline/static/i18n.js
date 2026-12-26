"use strict";

(function initVisionLineI18n() {
  const STORAGE_KEY = "visionline.lang";
  const VALID_LANGS = new Set(["en", "es"]);

  const DICT = {
    en: {
      "selector.language": "Language",
      "selector.language.aria": "Interface language",
      "selector.theme": "Theme",
      "selector.theme.aria": "Color theme",
      "theme.system": "System",
      "theme.light": "Light",
      "theme.dark": "Dark",
      "nav.station": "Station",
      "nav.plant": "Plant & recipes",
      "nav.replays": "Replay history",
      "nav.review": "Exception review",
      "cluster.checking": "Local cluster",
      "cluster.ready": "Cluster ready",
      "cluster.degraded": "Cluster degraded",
      "cluster.offline": "Cluster offline",
      "db.unavailable.eyebrow": "Cluster connection required",
      "db.unavailable.heading": "PostgreSQL cluster unavailable",
      "db.unavailable.message": "VisionLine could not reach its configured PostgreSQL database. Open the VisionLine desktop launcher or system tray menu to inspect cluster diagnostics, start the managed local cluster, or switch connection profiles.",
      "db.unavailable.retry": "Retry connection",
      "db.unavailable.health": "View health JSON",
      "db.unavailable.footer": "HTTP 503 Service Unavailable",
    },
    es: {
      "selector.language": "Idioma",
      "selector.language.aria": "Idioma de la interfaz",
      "selector.theme": "Tema",
      "selector.theme.aria": "Tema de color",
      "theme.system": "Sistema",
      "theme.light": "Claro",
      "theme.dark": "Oscuro",
      "nav.station": "Estación",
      "nav.plant": "Planta y recetas",
      "nav.replays": "Historial de reproducciones",
      "nav.review": "Revisión de excepciones",
      "cluster.checking": "Clúster local",
      "cluster.ready": "Clúster listo",
      "cluster.degraded": "Clúster degradado",
      "cluster.offline": "Clúster sin conexión",
      "db.unavailable.eyebrow": "Se requiere conexión al clúster",
      "db.unavailable.heading": "Clúster PostgreSQL no disponible",
      "db.unavailable.message": "VisionLine no pudo conectar con su base de datos PostgreSQL configurada. Abre el lanzador de escritorio de VisionLine o el menú de bandeja del sistema para revisar el diagnóstico del clúster, iniciar el clúster local administrado o cambiar los perfiles de conexión.",
      "db.unavailable.retry": "Reintentar conexión",
      "db.unavailable.health": "Ver estado JSON",
      "db.unavailable.footer": "HTTP 503 Servicio no disponible",
    },
  };

  // English -> Spanish phrase map covering all templates, HMI, plant studio, reviews, replays, JS notices, and errors.
  const PHRASE_MAP = {
    // Chrome, navigation & common
    "Skip to main content": "Saltar al contenido principal",
    "Primary navigation": "Navegación principal",
    "VisionLine Edge QA home": "Inicio de VisionLine Edge QA",
    "Station": "Estación",
    "Plant & recipes": "Planta y recetas",
    "Replay history": "Historial de reproducciones",
    "Exception review": "Revisión de excepciones",
    "Local cluster": "Clúster local",
    "Cluster ready": "Clúster listo",
    "Cluster degraded": "Clúster degradado",
    "Cluster offline": "Clúster sin conexión",
    "Local workstation": "Estación local",
    "Controller outputs remain simulated": "Las salidas del controlador permanecen simuladas",
    "Language": "Idioma",
    "Interface language": "Idioma de la interfaz",
    "Theme": "Tema",
    "Color theme": "Tema de color",
    "System": "Sistema",
    "Light": "Claro",
    "Dark": "Oscuro",
    "Pages": "Páginas",
    "Previous": "Anterior",
    "Next": "Siguiente",
    "Loading": "Cargando",
    "None": "Ninguno",
    "Remove": "Eliminar",
    "Activate": "Activar",
    "Duplicate": "Duplicar",
    "Deploy": "Desplegar",
    "Active": "Activo",
    "Monitor": "Monitorear",
    "View review": "Ver revisión",

    // Station HMI (station.html & station.js)
    "VisionLine Edge QA inspection station": "Estación de inspección VisionLine Edge QA",
    "Single-station vision inspection": "Inspección por visión de estación única",
    "Inspection station": "Estación de inspección",
    "Run a replay, inspect a single capture, and review the latest machine decision.":
      "Ejecuta una reproducción, inspecciona una captura individual y revisa la última decisión de la máquina.",
    "Station connection state": "Estado de conexión de la estación",
    "Connecting": "Conectando",
    "Unavailable": "No disponible",
    "Active plant recipe": "Receta de planta activa",
    "Plant": "Planta",
    "Recipe": "Receta",
    "Model": "Modelo",
    "Drift": "Deriva",
    "Configure plant": "Configurar planta",
    "01 Run control": "01 Control de ejecución",
    "02 Latest result": "02 Último resultado",
    "03 Decision": "03 Decisión",
    "04 Traceability": "04 Trazabilidad",
    "Replay control": "Control de reproducción",
    "Start replay": "Iniciar reproducción",
    "Stop replay": "Detener reproducción",
    "Controller scenario": "Escenario del controlador",
    "Normal ACK": "ACK normal",
    "Delayed ACK": "ACK retrasado",
    "ACK timeout": "Tiempo de espera ACK",
    "Duplicate delivery": "Entrega duplicada",
    "Replay progress": "Progreso de reproducción",
    "Station clock": "Reloj de la estación",
    "Or upload your own PNG / JPEG image (EXIF stripped)": "O sube tu propia imagen PNG / JPEG (sin metadatos EXIF)",
    "Upload label (optional)": "Etiqueta de carga (opcional)",
    "e.g. WEB-001": "ej. WEB-001",
    "Inspect uploaded file": "Inspeccionar archivo subido",
    "Quick start guide (3 steps)": "Guía rápida de uso (3 pasos)",
    "Public demo sandbox — avoid uploading confidential production images.":
      "Sandbox público de demostración: evita subir imágenes confidenciales de producción.",
    "Show guide": "Ver guía",
    "Click Start replay to run a live lot of synthetic industrial captures with real-time PASS/FAIL scoring.":
      "Haz clic en Iniciar reproducción para ejecutar un lote de capturas industriales sintéticas con evaluación CONFORME/FALLA en tiempo real.",
    "Open Inspect one image to test a catalog capture or upload your own PNG/JPEG file (EXIF metadata is stripped).":
      "Abre Inspeccionar una imagen para probar una captura del catálogo o subir tu propio archivo PNG/JPEG (se eliminan metadatos EXIF).",
    "Click any row in Recent inspections to inspect the anomaly heatmap overlay, photometric telemetry, and CSV/JSONL export.":
      "Haz clic en cualquier fila de Inspecciones recientes para revisar el mapa de calor de anomalías, telemetría fotométrica y exportación CSV/JSONL.",
    "Station state": "Estado de la estación",
    "Process clock": "Reloj de proceso",
    "Browser clock": "Reloj del navegador",
    "The station clock continues in the background when the process worker is active.":
      "El reloj de la estación continúa en segundo plano cuando el proceso trabajador está activo.",
    "Inspection totals": "Totales de inspección",
    "PASS": "CONFORME",
    "FAIL": "FALLA",
    "ERROR": "ERROR",
    "FAIL and ERROR": "FALLA y ERROR",
    "Inspect one image": "Inspeccionar una imagen",
    "Run a single capture without starting a replay lot.":
      "Ejecuta una captura individual sin iniciar un lote de reproducción.",
    "Open inspection form": "Abrir formulario de inspección",
    "Part ID": "ID de pieza",
    "e.g. PART-001": "ej. PART-001",
    "Source image": "Imagen de origen",
    "Inspect image": "Inspeccionar imagen",
    "Submit single image": "Enviar imagen individual",
    "Inspect": "Inspeccionar",
    "Inspecting…": "Inspeccionando…",
    "Open inspection record": "Abrir registro de inspección",
    "No source images available.": "No hay imágenes de origen disponibles.",
    "The latest inspection preview will appear here.": "La vista previa de la última inspección aparecerá aquí.",
    "No image available": "No hay imagen disponible",
    "Inspection result": "Resultado de inspección",
    "Machine decision": "Decisión de máquina",
    "Part": "Pieza",
    "Inspection ID": "ID de inspección",
    "Score": "Puntaje",
    "Score / threshold": "Puntaje / umbral",
    "Inspection latency": "Latencia de inspección",
    "Controller delivery": "Entrega al controlador",
    "Delivery": "Entrega",
    "Processing error": "Error de procesamiento",
    "Inspection evidence": "Evidencia de inspección",
    "Recent inspections": "Inspecciones recientes",
    "Recent inspections table": "Tabla de inspecciones recientes",
    "Recent inspections by part, machine decision, score, latency, and controller delivery":
      "Inspecciones recientes por pieza, decisión de máquina, puntaje, latencia y entrega al controlador",
    "No inspections yet": "Todavía no hay inspecciones",
    "No inspections yet.": "Todavía no hay inspecciones.",

    // Plant Studio (plant_studio.html & plant.js)
    "VisionLine Edge QA — Plant & recipes": "VisionLine Edge QA — Planta y recetas",
    "Industrial engineering console": "Consola de ingeniería industrial",
    "Configure plant hierarchy, camera sources, visual inspection zones, validated model versions, and drift monitoring without editing code.":
      "Configura la jerarquía de planta, fuentes de cámara, zonas visuales de inspección, versiones validadas de modelos y monitoreo de deriva sin editar código.",
    "Active recipe": "Receta activa",
    "Active recipe state": "Estado de receta activa",
    "01 Plant & camera": "01 Planta y cámara",
    "02 Recipes": "02 Recetas",
    "03 Visual zones": "03 Zonas visuales",
    "04 Model lifecycle": "04 Ciclo de vida del modelo",
    "05 Drift & quality": "05 Deriva y calidad",
    "Plant hierarchy & capture source": "Jerarquía de planta y fuente de captura",
    "Area": "Área",
    "Production line": "Línea de producción",
    "Equipment": "Equipo",
    "Camera": "Cámara",
    "Capture source type": "Tipo de fuente de captura",
    "Source path or URI": "Ruta de origen o URI",
    "Default replay directory when empty": "Directorio de reproducción predeterminado si está vacío",
    "Checking capture source...": "Verificando fuente de captura...",
    "Source not verified": "Fuente no verificada",
    "Save plant profile": "Guardar perfil de planta",
    "New plant profile": "Nuevo perfil de planta",
    "Inspection recipes": "Recetas de inspección",
    "Inspection recipes table": "Tabla de recetas de inspección",
    "Configured inspection recipes by name, SKU, risk profile, zones, and status":
      "Recetas de inspección configuradas por nombre, SKU, perfil de riesgo, zonas y estado",
    "Loading recipes": "Cargando recetas",
    "No recipes configured": "No hay recetas configuradas",
    "Recipe name": "Nombre de receta",
    "e.g. Bottle Neck QA": "ej. Control Cuello Botella",
    "Product code (SKU)": "Código de producto (SKU)",
    "e.g. BTL-500-CLR": "ej. BTL-500-CLR",
    "Inspection type": "Tipo de inspección",
    "Risk profile": "Perfil de riesgo",
    "Risk": "Riesgo",
    "Zones": "Zonas",
    "Action": "Acción",
    "Actions": "Acciones",
    "Advanced recipe parameters": "Parámetros avanzados de receta",
    "Manual threshold override": "Anulación manual de umbral",
    "Auto calibrated": "Calibración automática",
    "Keep PLC outputs in safe dry-run simulation": "Mantener salidas PLC en simulación segura (dry-run)",
    "Create recipe": "Crear receta",
    "Inspection ROI & exclusion masks": "ROI de inspección y máscaras de exclusión",
    "Interactive visual ROI and exclusion mask canvas": "Lienzo interactivo de ROI y máscaras de exclusión",
    "Reference capture preview": "Vista previa de captura de referencia",
    "Normalized coordinates [0.0 – 1.0] stay aligned across image resolution changes.":
      "Las coordenadas normalizadas [0.0 – 1.0] se mantienen alineadas ante cambios de resolución.",
    "Draw mode": "Modo de dibujo",
    "Include ROI (inspect)": "Incluir ROI (inspeccionar)",
    "Exclude mask (ignore)": "Máscara de exclusión (ignorar)",
    "Include ROI": "Incluir ROI",
    "Exclude mask": "Máscara de exclusión",
    "Zone name": "Nombre de zona",
    "e.g. Label mask": "ej. Máscara de etiqueta",
    "Type": "Tipo",
    "Width": "Ancho",
    "Height": "Alto",
    "Add normalized zone": "Agregar zona normalizada",
    "Configured zones": "Zonas configuradas",
    "Full frame active (no custom ROI or exclusion masks)":
      "Cuadro completo activo (sin ROI personalizada ni máscaras de exclusión)",
    "Save zones": "Guardar zonas",
    "Clear zones": "Limpiar zonas",
    "Train, validate, deploy & rollback": "Entrenar, validar, desplegar y revertir",
    "Authorized dataset directory": "Directorio de conjunto de datos autorizado",
    "Detector protocol": "Protocolo del detector",
    "Photometric Multiscale + Gradient (v2)": "Fotométrico multiescala + gradiente (v2)",
    "Legacy RGB Patch Baseline (v1)": "Línea base heredada de parches RGB (v1)",
    "Version tag": "Etiqueta de versión",
    "Auto": "Automático",
    "Validation gate thresholds": "Umbrales de compuerta de validación",
    "Min F1": "F1 mínimo",
    "Min Recall": "Recall mínimo",
    "Max FPR": "FPR máximo",
    "Train & validate model": "Entrenar y validar modelo",
    "Rollback to previous": "Revertir a versión anterior",
    "Model versions table": "Tabla de versiones de modelo",
    "Trained model versions with validation gate status, metrics, and deployment controls":
      "Versiones de modelo entrenadas con estado de compuerta de validación, métricas y controles de despliegue",
    "Version": "Versión",
    "Gate": "Compuerta",
    "F1 / Recall / FPR": "F1 / Recall / FPR",
    "No trained versions yet": "Todavía no hay versiones entrenadas",
    "PASSED": "APROBADO",
    "REJECTED": "RECHAZADO",
    "Model drift & borderline review": "Deriva del modelo y revisión limítrofe",
    "Drift status": "Estado de deriva",
    "Luminance shift (z-score)": "Desviación de luminancia (z-score)",
    "Contrast shift (z-score)": "Desviación de contraste (z-score)",
    "Recent fail rate": "Tasa de fallas reciente",
    "Confirmed false-reject rate": "Tasa confirmada de falsos rechazos",
    "Auto-retraining": "Reentrenamiento automático",
    "Disabled (human validation required)": "Deshabilitado (se requiere validación humana)",
    "No reviews yet": "Aún sin revisiones",
    "Borderline samples for human review": "Muestras limítrofes para revisión humana",
    "Borderline samples table": "Tabla de muestras limítrofes",
    "Recent inspections near the decision threshold requiring human verification":
      "Inspecciones recientes cercanas al umbral de decisión que requieren verificación humana",
    "Margin": "Margen",
    "Review": "Revisión",
    "No borderline captures in window": "No hay capturas limítrofes en la ventana",
    "Active recipe switched without restarting the station.":
      "Receta activa cambiada sin reiniciar la estación.",
    "Recipe duplicated.": "Receta duplicada.",
    "Validated model deployed to active recipe.": "Modelo validado desplegado en la receta activa.",
    "Plant profile saved.": "Perfil de planta guardado.",
    "Inspection recipe created.": "Receta de inspección creada.",
    "Inspection zones saved to active recipe.": "Zonas de inspección guardadas en la receta activa.",

    // Replay history & detail
    "Replay history for VisionLine Edge QA": "Historial de reproducciones — VisionLine Edge QA",
    "Replay run traceability": "Trazabilidad de ejecuciones de reproducción",
    "Review each lot, its planned inputs, processing progress, and controller delivery outcomes.":
      "Revisa cada lote, sus entradas planificadas, el progreso de procesamiento y los resultados de entrega al controlador.",
    "Go to station": "Ir a la estación",
    "Saved runs": "Ejecuciones guardadas",
    "Recorded replays": "Reproducciones registradas",
    "Recorded replay runs table": "Tabla de ejecuciones de reproducción registradas",
    "Recorded replay runs, start and end times, state, and planned input count":
      "Ejecuciones registradas, horas de inicio y fin, estado y cantidad de entradas planificadas",
    "Run": "Ejecución",
    "State": "Estado",
    "Planned": "Planificadas",
    "Started (UTC)": "Inicio (UTC)",
    "Ended (UTC)": "Fin (UTC)",
    "No replay runs yet": "Todavía no hay ejecuciones de reproducción",
    "Start a replay from the station to create the first traceable run.":
      "Inicia una reproducción desde la estación para crear la primera ejecución trazable.",
    "Replay history is retained in the local PostgreSQL database.":
      "El historial de reproducciones se conserva en la base de datos PostgreSQL local.",
    "Replay run details for VisionLine Edge QA": "Detalles de ejecución — VisionLine Edge QA",
    "Replay run details": "Detalles de la ejecución de reproducción",
    "Review the lot summary, inspection decisions, and simulated controller delivery.":
      "Revisa el resumen del lote, las decisiones de inspección y la entrega simulada al controlador.",
    "Back to replay history": "Volver al historial de reproducciones",
    "Run summary": "Resumen de ejecución",
    "Run information": "Información de ejecución",
    "Run ID": "ID de ejecución",
    "Processed / planned": "Procesadas / planificadas",
    "Planned source files": "Archivos de origen planificados",
    "Run contents": "Contenido de la ejecución",
    "Run inspections": "Inspecciones de la ejecución",
    "Outcomes per planned image": "Resultados por imagen planificada",
    "Inspections in this replay run table": "Tabla de inspecciones en esta ejecución",
    "Inspections recorded in this replay run, with decision and delivery evidence":
      "Inspecciones registradas en esta ejecución, con evidencia de decisión y entrega",
    "Source": "Origen",
    "Evidence": "Evidencia",
    "No inspections in this run": "Sin inspecciones en esta ejecución",
    "No images have been processed for this replay yet.":
      "Todavía no se han procesado imágenes en esta reproducción.",
    "Delivery trace": "Traza de entrega",
    "Controller deliveries": "Entregas al controlador",
    "Machine decisions and delivery outcomes are recorded separately.":
      "Las decisiones de máquina y los resultados de entrega se registran por separado.",
    "Replay run": "Ejecución de reproducción",

    // Exception review queue & detail
    "Exception review for VisionLine Edge QA": "Revisión de excepciones — VisionLine Edge QA",
    "Human exception review": "Revisión humana de excepciones",
    "Investigate failed or unprocessed inspections while preserving the original machine decision.":
      "Investiga inspecciones fallidas o no procesadas preservando la decisión original de la máquina.",
    "Queue filters": "Filtros de bandeja",
    "Queue pages": "Páginas de la bandeja",
    "Refine results": "Refinar resultados",
    "Review state": "Estado de revisión",
    "All states": "Todos los estados",
    "Open": "Abiertas",
    "Reviewed": "Revisadas",
    "Station decision": "Decisión de estación",
    "Apply filters": "Aplicar filtros",
    "Review queue": "Bandeja de revisión",
    "Inspection exceptions": "Excepciones de inspección",
    "Inspection exception queue table": "Tabla de bandeja de excepciones de inspección",
    "Inspection exceptions and their machine decision, delivery, and human review state":
      "Excepciones de inspección y su decisión de máquina, entrega y estado de revisión humana",
    "Inspected (UTC)": "Inspeccionado (UTC)",
    "No exceptions match these filters": "Ninguna excepción coincide con estos filtros",
    "Try another review state or station decision. The original inspection records remain unchanged.":
      "Prueba otro estado de revisión o decisión de estación. Los registros originales permanecen sin cambios.",
    "Human review is stored separately from the automated decision.":
      "La revisión humana se guarda por separado de la decisión automatizada.",
    "Newest": "Más recientes",
    "Older": "Anteriores",
    "Back to review queue": "Volver a la bandeja de revisión",
    "Assess the saved evidence and record a human disposition without changing the machine result.":
      "Evalúa la evidencia guardada y registra una disposición humana sin alterar el resultado de la máquina.",
    "Inspection evidence for human review": "Evidencia de inspección para revisión humana",
    "The source could not be decoded for this record.": "No se pudo decodificar la imagen de origen para este registro.",
    "Original result": "Resultado original",
    "Model SHA-256": "SHA-256 del modelo",
    "Source SHA-256": "SHA-256 del origen",
    "Message ID": "ID de mensaje",
    "Human assessment": "Evaluación humana",
    "Record disposition": "Registrar disposición",
    "Record the reviewer's conclusion and a short rationale. The automated result remains unchanged.":
      "Registra la conclusión del revisor y una breve justificación. El resultado automatizado permanece sin cambios.",
    "Disposition": "Disposición",
    "Rationale": "Justificación",
    "Review saved": "Revisión guardada",
    "Recorded by": "Registrado por",
    "Recorded (UTC)": "Registrado (UTC)",
    "A different disposition has already been recorded for this inspection.":
      "Ya se ha registrado una disposición diferente para esta inspección.",
    "Human disposition supplements the machine decision; it does not overwrite it.":
      "La disposición humana complementa la decisión de máquina; no la sobrescribe.",

    // Live anomaly heatmap, inspection drawer, export & operator shortcuts
    "Anomaly heatmap overlay controls": "Controles de mapa de calor de anomalías",
    "Heatmap": "Mapa de calor",
    "Toggle anomaly heatmap (H)": "Alternar mapa de calor de anomalías (H)",
    "Heatmap opacity": "Opacidad del mapa de calor",
    "Export inspection audit": "Exportar auditoría de inspecciones",
    "Export CSV": "Exportar CSV",
    "Export JSONL": "Exportar JSONL",
    "Keyboard shortcuts": "Atajos de teclado",
    "Space": "Espacio",
    "Start / stop replay": "Iniciar / detener replay",
    "Toggle heatmap": "Alternar mapa de calor",
    "Switch views": "Cambiar vista",
    "Click any row to inspect details": "Haz clic en cualquier fila para inspeccionar detalles",
    "Inspection detail": "Detalle de inspección",
    "Close": "Cerrar",
    "Close inspection detail": "Cerrar detalle de inspección",
    "No preview stored": "Sin vista previa guardada",
    "Inference / total": "Inferencia / total",
    "Photometric (luma / std)": "Fotométrica (luma / desv.)",
    "Model / protocol": "Modelo / protocolo",
    "Raw JSON": "JSON sin procesar",

    // Remote auth, DB unavailable & HTTP error pages
    "Remote Access Sign In for VisionLine Edge QA": "Acceso remoto — VisionLine Edge QA",
    "Protected remote session": "Sesión remota protegida",
    "Remote access sign in": "Inicio de sesión de acceso remoto",
    "Enter the 256-bit remote access credential generated by the VisionLine desktop launcher on your host workstation.":
      "Ingresa la credencial de acceso remoto de 256 bits generada por el lanzador de escritorio de VisionLine en tu estación principal.",
    "VisionLine remote access credential": "Credencial de acceso remoto de VisionLine",
    "Paste the credential from the launcher": "Pega la credencial del lanzador",
    "Unlock workstation": "Desbloquear estación",
    "This credential belongs exclusively to VisionLine and is verified in constant time. Close the Cloudflare tunnel from the desktop tray menu to revoke remote access immediately.":
      "Esta credencial pertenece exclusivamente a VisionLine y se verifica en tiempo constante. Cierra el túnel de Cloudflare desde el menú de bandeja para revocar el acceso remoto de inmediato.",
    "HTTPS protected remote access": "Acceso remoto protegido por HTTPS",
    "Remote Access Verification": "Verificación de acceso remoto",
    "Remote access verification": "Verificación de acceso remoto",
    "Enter Access Key": "Introduce la clave de acceso",
    "Access key": "Clave de acceso",
    "Sign in": "Iniciar sesión",
    "Continue": "Continuar",
    "Cluster Unavailable for VisionLine Edge QA": "Clúster no disponible — VisionLine Edge QA",
    "Cluster connection required": "Se requiere conexión al clúster",
    "PostgreSQL cluster unavailable": "Clúster PostgreSQL no disponible",
    "VisionLine could not reach its configured PostgreSQL database. Open the VisionLine desktop launcher or system tray menu to inspect cluster diagnostics, start the managed local cluster, or switch connection profiles.":
      "VisionLine no pudo conectar con su base de datos PostgreSQL configurada. Abre el lanzador de escritorio de VisionLine o el menú de bandeja del sistema para revisar el diagnóstico del clúster, iniciar el clúster local administrado o cambiar los perfiles de conexión.",
    "Retry connection": "Reintentar conexión",
    "View health JSON": "Ver estado JSON",
    "HTTP 503 Service Unavailable": "HTTP 503 Servicio no disponible",
    "Access denied — VisionLine Edge QA": "Acceso denegado — VisionLine Edge QA",
    "Access denied": "Acceso denegado",
    "You do not have permission to access this station resource.":
      "No tienes permisos para acceder a este recurso de la estación.",
    "Page not found — VisionLine Edge QA": "Página no encontrada — VisionLine Edge QA",
    "Page not found": "Página no encontrada",
    "The requested station page or inspection record does not exist.":
      "La página de estación o el registro de inspección solicitado no existe.",
    "Server error — VisionLine Edge QA": "Error del servidor — VisionLine Edge QA",
    "Unexpected server error": "Error inesperado del servidor",
    "VisionLine encountered an internal error while processing your request. Open the server logs from the tray menu for technical details.":
      "VisionLine encontró un error interno al procesar tu solicitud. Abre los registros del servidor desde el menú de bandeja para ver los detalles técnicos.",

    // Status enums, labels & backend messages
    "Reset": "Restablecer",
    "Refresh": "Actualizar",
    "Status": "Estado",
    "Running": "En ejecución",
    "running": "en ejecución",
    "Idle": "En reposo",
    "idle": "en reposo",
    "Stopped": "Detenido",
    "stopped": "detenido",
    "Completed": "Completado",
    "completed": "completado",
    "Connected": "Conectado",
    "Disconnected": "Desconectado",
    "Pending": "Pendiente",
    "pending": "pendiente",
    "Acknowledged": "Confirmado",
    "acknowledged": "confirmado",
    "Failed": "Fallido",
    "failed": "fallido",
    "Timeout": "Tiempo agotado",
    "timeout": "tiempo agotado",
    "duplicate": "duplicado",
    "healthy": "saludable",
    "warning": "advertencia",
    "critical": "crítico",
    "deployed": "desplegado",
    "validated": "validado",
    "rejected": "rechazado",
    "Pass": "Conforme",
    "Reject": "Rechazo",
    "Error": "Error",
    "Confidence": "Confianza",
    "Latency": "Latencia",
    "Decision": "Decisión",
    "Replay runs": "Ejecuciones de reproducción",
    "No replay runs recorded yet.": "Todavía no hay ejecuciones registradas.",
    "Exception queue": "Bandeja de excepciones",
    "No exceptions pending review.": "No hay excepciones pendientes de revisión.",
    "Review decision": "Decisión de revisión",
    "Confirm reject": "Confirmar rechazo",
    "False reject": "Falso rechazo",
    "Save review": "Guardar revisión",
    "Back to queue": "Volver a la bandeja",
    "Back to station": "Volver a la estación",
    "Back to history": "Volver al historial",
    "Details": "Detalles",
    "Notes": "Notas",
    "Reviewer": "Revisor",
    "Filter": "Filtrar",
    "All": "Todos",
    "Invalid access key.": "Clave de acceso no válida.",
    "Invalid remote access credential. Copy the active key from the VisionLine launcher.":
      "Credencial de acceso remoto no válida. Copia la clave activa desde el lanzador de VisionLine.",
    "Too many attempts. Please try again later.": "Demasiados intentos. Inténtalo más tarde.",
    "Configured as offline media source. Use directory replay for batch execution.":
      "Configurado como fuente multimedia sin conexión. Usa la reproducción de directorio para lotes.",
    "Expected application/json": "Se esperaba application/json",
    "Expected a JSON object": "Se esperaba un objeto JSON",
    "The replay directory could not be read": "No se pudo leer el directorio de reproducción",
    "Invalid command": "Comando no válido",
    "Invalid part ID": "ID de pieza no válido",
    "Invalid image name": "Nombre de imagen no válido",
    "A request UUID is required": "Se requiere un UUID de solicitud",
    "Invalid camera source type": "Tipo de fuente de cámara no válido",
    "Invalid inspection_type": "Tipo de inspección no válido",
    "Invalid risk_profile": "Perfil de riesgo no válido",
    "Recipe not found": "Receta no encontrada",
    "Model version not found": "Versión de modelo no encontrada",
    "Recipe or model version not found": "Receta o versión de modelo no encontrada",
    "Path cannot be empty": "La ruta no puede estar vacía",
    "Path must stay inside the VisionLine workspace or configured data directories":
      "La ruta debe permanecer dentro del espacio de trabajo de VisionLine o directorios de datos configurados",
    "Symbolic links are not allowed": "No se permiten enlaces simbólicos",
    "Directory does not exist": "El directorio no existe",
    "File does not exist": "El archivo no existe",
    "Directory replay (recorded images)": "Reproducción de directorio (imágenes grabadas)",
    "Static image file": "Archivo de imagen estática",
    "Recorded video file": "Archivo de video grabado",
    "USB camera (UVC)": "Cámara USB (UVC)",
    "RTSP camera stream": "Flujo de cámara RTSP",
    "GigE Vision industrial camera": "Cámara industrial GigE Vision",
    "Surface & anomaly detection": "Detección de superficie y anomalías",
    "Presence / absence check": "Verificación de presencia / ausencia",
    "High recall (minimize missed defects)": "Alto recall (minimizar defectos omitidos)",
    "Balanced (calibrated threshold)": "Equilibrado (umbral calibrado)",
    "Low false reject (minimize false alarms)": "Bajo falso rechazo (minimizar falsas alarmas)",
    "balanced": "equilibrado",
    "high_recall": "alto recall",
    "low_fpr": "bajo falso rechazo",
    "Not verified from recorded image files.": "No verificado desde archivos de imagen grabados.",
  };

  const REGEX_RULES = [
    [/^Page (\d+) of (\d+)$/, (_, a, b) => `Página ${a} de ${b}`],
    [/^(\d+) of (\d+)$/, (_, a, b) => `${a} de ${b}`],
    [/^(\d+) of (\d+) images processed$/, (_, a, b) => `${a} de ${b} imágenes procesadas`],
    [/^Attempts: (\d+)$/, (_, n) => `Intentos: ${n}`],
    [/^Image for (.+)$/, (_, id) => `Imagen de ${id}`],
    [/^Review (.+)$/, (_, id) => `Revisar ${id}`],
    [/^(.+) exception review$/, (_, id) => `Revisión de excepción ${id}`],
    [/^(.+) \(Active\)$/, (_, name) => `${name} (Activa)`],
    [
      /^Inspection (.+?) was recorded as ([A-Z]+) using source image (.+?)\.(.*)$/,
      (_, pid, dec, img, tail) =>
        `La inspección ${pid} se registró como ${PHRASE_MAP[dec] || dec} usando la imagen ${img}.${tail.replace(" Processing error:", " Error de procesamiento:")}`,
    ],
    [
      /^Model (.+?) passed validation gate and is ready to deploy\.$/,
      (_, tag) => `El modelo ${tag} aprobó la compuerta de validación y está listo para desplegar.`,
    ],
    [
      /^Model (.+?) rejected by validation gate: (.+)$/,
      (_, tag, reasons) => `Modelo ${tag} rechazado por la compuerta de validación: ${reasons}`,
    ],
    [
      /^Rolled back active recipe to validated model (.+?)\.$/,
      (_, tag) => `Receta activa revertida al modelo validado ${tag}.`,
    ],
    [
      /^Station returned an unreadable response \(HTTP (\d+)\)\. Retry or check the local server\.$/,
      (_, code) => `La estación devolvió una respuesta ilegible (HTTP ${code}). Reintenta o revisa el servidor local.`,
    ],
    [
      /^Station request failed \(HTTP (\d+)\)\.$/,
      (_, code) => `Error en la solicitud de la estación (HTTP ${code}).`,
    ],
    [
      /^Request failed \(HTTP (\d+)\)$/,
      (_, code) => `Solicitud fallida (HTTP ${code})`,
    ],
    [
      /^Verified local replay directory \((\d+) images\)\.$/,
      (_, n) => `Directorio local de reproducción verificado (${n} imágenes).`,
    ],
  ];

  const originalText = new WeakMap();
  const originalAttrs = new WeakMap();
  let originalTitle = null;
  const ATTRS = ["title", "aria-label", "placeholder"];
  let currentLang = "en";
  let applying = false;
  let observer = null;

  function getCsrfToken() {
    const meta = document.querySelector && document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.getAttribute("content") && meta.getAttribute("content") !== "NOTPROVIDED") {
      return meta.getAttribute("content");
    }
    const m = (document.cookie || "").match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  function syncLangToServer(lang) {
    if (typeof window.fetch !== "function") return;
    const token = getCsrfToken();
    if (!token) return;
    try {
      window.fetch("/api/v1/ui-preferences/", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": token,
        },
        body: JSON.stringify({ language: lang }),
      }).catch(() => {});
    } catch { /* ignore */ }
  }

  function loadLang() {
    const ds = document.documentElement ? document.documentElement.dataset || {} : {};
    if (ds.prefsPersisted === "1" && VALID_LANGS.has(ds.defaultLang)) {
      return ds.defaultLang;
    }
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (VALID_LANGS.has(saved)) return saved;
    } catch { /* ignore */ }
    const m = (document.cookie || "").match(/(?:^|;\s*)visionline_lang=([^;]+)/);
    if (m && VALID_LANGS.has(decodeURIComponent(m[1]))) return decodeURIComponent(m[1]);
    if (VALID_LANGS.has(ds.defaultLang)) return ds.defaultLang;
    try {
      const nav = (window.navigator && window.navigator.language) || "";
      if (nav.toLowerCase().startsWith("es")) return "es";
    } catch { /* ignore */ }
    return "en";
  }

  function saveLang(lang, syncServer) {
    try { localStorage.setItem(STORAGE_KEY, lang); } catch { /* ignore */ }
    try { document.cookie = "visionline_lang=" + encodeURIComponent(lang) + "; Path=/; Max-Age=31536000; SameSite=Lax"; } catch { /* ignore */ }
    if (syncServer !== false) {
      syncLangToServer(lang);
    }
  }

  function t(key, fallback) {
    const table = DICT[currentLang] || DICT.en;
    if (Object.prototype.hasOwnProperty.call(table, key)) return table[key];
    if (Object.prototype.hasOwnProperty.call(DICT.en, key)) return DICT.en[key];
    return fallback !== undefined ? fallback : key;
  }

  function translateText(raw, lang) {
    if (lang !== "es" || !raw) return raw;
    const trimmed = raw.trim();
    if (!trimmed) return raw;
    const normalized = trimmed.replace(/\s+/g, " ");
    let out = PHRASE_MAP[trimmed] || PHRASE_MAP[normalized];
    if (!out) {
      for (const [rx, repl] of REGEX_RULES) {
        if (rx.test(normalized)) {
          out = normalized.replace(rx, repl);
          break;
        }
      }
    }
    if (!out) return raw;
    const lead = raw.match(/^\s*/)[0];
    const trail = raw.match(/\s*$/)[0];
    return lead + out + trail;
  }

  function translateAttrs(el, lang) {
    if (!(el instanceof Element)) return;
    let saved = originalAttrs.get(el);
    if (!saved) {
      saved = {};
      originalAttrs.set(el, saved);
    }
    for (const attr of ATTRS) {
      if (!el.hasAttribute(attr)) continue;
      if (saved[attr] === undefined) saved[attr] = el.getAttribute(attr);
      const next = lang === "en" ? saved[attr] : translateText(saved[attr], lang);
      if (el.getAttribute(attr) !== next) el.setAttribute(attr, next);
    }
  }

  function applyExplicit(root) {
    if (!root || !root.querySelectorAll) return;
    for (const node of root.querySelectorAll("[data-i18n]")) {
      const val = t(node.getAttribute("data-i18n"));
      if (val && node.textContent !== val) node.textContent = val;
    }
    for (const node of root.querySelectorAll("[data-i18n-aria-label]")) {
      const val = t(node.getAttribute("data-i18n-aria-label"));
      if (val && node.getAttribute("aria-label") !== val) node.setAttribute("aria-label", val);
    }
  }

  function walk(root, lang) {
    if (!root) return;
    const skip = new Set(["SCRIPT", "STYLE", "CODE", "PRE"]);
    if (root instanceof Element && skip.has(root.tagName)) return;
    if (root instanceof Element) translateAttrs(root, lang);
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    let node = walker.nextNode();
    while (node) {
      if (node.nodeType === Node.ELEMENT_NODE) {
        if (!skip.has(node.tagName)) translateAttrs(node, lang);
      } else if (node.nodeType === Node.TEXT_NODE) {
        const p = node.parentElement;
        if (p && !skip.has(p.tagName) && !p.hasAttribute("data-i18n") && !p.hasAttribute("data-i18n-ignore")) {
          if (!originalText.has(node)) originalText.set(node, node.nodeValue);
          const base = originalText.get(node);
          const next = lang === "en" ? base : translateText(base, lang);
          if (node.nodeValue !== next) node.nodeValue = next;
        }
      }
      node = walker.nextNode();
    }
  }

  function applyLanguage(lang, persist, syncServer) {
    const normalized = VALID_LANGS.has(lang) ? lang : "en";
    currentLang = normalized;
    document.documentElement.lang = normalized;
    document.documentElement.dataset.lang = normalized;
    if (persist) saveLang(normalized, syncServer);
    if (typeof document.title === "string") {
      if (originalTitle === null) {
        originalTitle = document.title === "Clúster no disponible — VisionLine Edge QA"
          ? "Cluster Unavailable for VisionLine Edge QA"
          : document.title;
      }
      document.title = normalized === "en" ? originalTitle : translateText(originalTitle, normalized);
    }
    const select = document.getElementById("lang-select");
    if (select && select.value !== normalized) select.value = normalized;
    if (document.body) {
      applying = true;
      try {
        applyExplicit(document);
        walk(document.body, normalized);
      } finally {
        applying = false;
      }
    }
    document.dispatchEvent(new CustomEvent("visionline:langchange", { detail: { lang: normalized } }));
  }

  function startObserver() {
    if (observer || !document.body || typeof MutationObserver !== "function") return;
    observer = new MutationObserver((mutations) => {
      if (applying) return;
      applying = true;
      try {
        for (const m of mutations) {
          if (m.type === "characterData") {
            const p = m.target.parentElement;
            if (p && !["SCRIPT", "STYLE", "CODE", "PRE"].includes(p.tagName) && !p.hasAttribute("data-i18n")) {
              originalText.set(m.target, m.target.nodeValue);
              if (currentLang === "es") {
                const next = translateText(m.target.nodeValue, "es");
                if (m.target.nodeValue !== next) m.target.nodeValue = next;
              }
            }
          } else if (m.type === "childList") {
            for (const added of m.addedNodes) {
              if (added.nodeType === Node.TEXT_NODE) {
                const p = added.parentElement;
                if (p && !["SCRIPT", "STYLE", "CODE", "PRE"].includes(p.tagName) && !p.hasAttribute("data-i18n")) {
                  originalText.set(added, added.nodeValue);
                  if (currentLang === "es") {
                    const next = translateText(added.nodeValue, "es");
                    if (added.nodeValue !== next) added.nodeValue = next;
                  }
                }
              } else if (added.nodeType === Node.ELEMENT_NODE) {
                applyExplicit(added);
                if (currentLang === "es") walk(added, "es");
              }
            }
          }
        }
      } finally {
        applying = false;
      }
    });
    observer.observe(document.body, { childList: true, characterData: true, subtree: true });
  }

  currentLang = loadLang();
  document.documentElement.lang = currentLang;
  document.documentElement.dataset.lang = currentLang;

  window.VisionLineI18n = {
    DICT,
    PHRASE_MAP,
    translateText,
    getLanguage: () => currentLang,
    setLanguage: (lang, syncServer) => applyLanguage(lang, true, syncServer !== false),
    t,
  };

  document.addEventListener("DOMContentLoaded", () => {
    const select = document.getElementById("lang-select");
    if (select) {
      select.value = currentLang;
      select.addEventListener("change", () => {
        if (!VALID_LANGS.has(select.value)) {
          select.value = currentLang;
          return;
        }
        applyLanguage(select.value, true, true);
      });
    }
    applyLanguage(currentLang, false, false);
    startObserver();
  });
})();
