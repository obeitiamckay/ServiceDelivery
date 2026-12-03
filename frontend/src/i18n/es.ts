export const es = {
  appName: "ServiceDelivery",
  subtitle: "Mesa de Servicio Empresarial",
  nav: {
    inbox: "Bandeja",
    tickets: "Tickets",
    wizard: "Asistente de Configuración",
    slaShifts: "SLAs y Turnos",
    activeDirectory: "Active Directory",
    analytics: "Analítica y KPIs",
    settings: "Parámetros",
  },
  actions: {
    newTicket: "+ Nuevo Ticket",
    launchWizard: "Iniciar Asistente de Configuración",
    reportIncident: "+ Reportar Incidente",
    browseServices: "Explorar Servicios",
  },
  status: {
    systemReady: "Sistema conectado a PostgreSQL 17",
    setupPending: "Configuración inicial pendiente",
    catalogLimit: "Hasta 5 catálogos departamentales",
  },
} as const;
