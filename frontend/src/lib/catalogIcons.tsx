import type { LucideIcon } from "lucide-react";
import {
  AppWindow,
  Calendar,
  Camera,
  CreditCard,
  Database,
  FolderOpen,
  Globe,
  KeyRound,
  Laptop,
  Mail,
  Monitor,
  Package,
  Phone,
  Printer,
  Server,
  ShieldCheck,
  ShoppingBag,
  Smartphone,
  Truck,
  Users,
  Wifi,
  Wrench,
} from "lucide-react";

export interface CatalogVisualPreset {
  icon_name: string;
  label: string;
  accent_color: string;
  Icon: LucideIcon;
  keywords: string[];
}

export const CATALOG_VISUAL_PRESETS: CatalogVisualPreset[] = [
  {
    icon_name: "laptop",
    label: "Laptops y PCs",
    accent_color: "#4f46e5",
    Icon: Laptop,
    keywords: ["laptop", "computador", "pc", "portatil", "hardware", "dell", "equipo", "estacion"],
  },
  {
    icon_name: "printer",
    label: "Impresoras y Zebra",
    accent_color: "#0891b2",
    Icon: Printer,
    keywords: ["impresora", "impresion", "zebra", "etiqueta", "toner", "cartucho", "multifuncional"],
  },
  {
    icon_name: "wifi",
    label: "Redes y Wi-Fi",
    accent_color: "#0284c7",
    Icon: Wifi,
    keywords: ["red", "redes", "wifi", "wi-fi", "internet", "conectividad", "switch", "cableado", "vlan"],
  },
  {
    icon_name: "mail",
    label: "Correo y M365",
    accent_color: "#2563eb",
    Icon: Mail,
    keywords: ["correo", "email", "outlook", "m365", "exchange", "buzon", "firma"],
  },
  {
    icon_name: "key",
    label: "Accesos y Claves",
    accent_color: "#7c3aed",
    Icon: KeyRound,
    keywords: ["acceso", "contrasena", "clave", "password", "active directory", "desbloqueo", "permiso", "cuenta", "mfa"],
  },
  {
    icon_name: "shield",
    label: "Seguridad y VPN",
    accent_color: "#059669",
    Icon: ShieldCheck,
    keywords: ["seguridad", "vpn", "firewall", "antivirus", "remoto", "phishing", "fortinet"],
  },
  {
    icon_name: "phone",
    label: "Telefonía IP",
    accent_color: "#0d9488",
    Icon: Phone,
    keywords: ["telefono", "telefonia", "yealink", "extension", "central", "llamada", "voip"],
  },
  {
    icon_name: "database",
    label: "ERP y Datos",
    accent_color: "#d97706",
    Icon: Database,
    keywords: ["erp", "oracle", "sap", "base de datos", "sql", "sistema", "reporte", "modulo"],
  },
  {
    icon_name: "barcode",
    label: "Bodega y PDT",
    accent_color: "#ea580c",
    Icon: Package,
    keywords: ["bodega", "pdt", "pistola", "escaner", "scanner", "inventario", "logistica", "almacen"],
  },
  {
    icon_name: "monitor",
    label: "Monitores y Salas",
    accent_color: "#6366f1",
    Icon: Monitor,
    keywords: ["monitor", "pantalla", "proyector", "sala", "audio", "video", "teclado", "mouse", "periferico"],
  },
  {
    icon_name: "software",
    label: "Software y Licencias",
    accent_color: "#9333ea",
    Icon: AppWindow,
    keywords: ["software", "aplicacion", "licencia", "instalacion", "office", "excel", "adobe", "programa"],
  },
  {
    icon_name: "server",
    label: "Servidores y Nube",
    accent_color: "#334155",
    Icon: Server,
    keywords: ["servidor", "infraestructura", "vm", "respaldo", "backup", "nube", "azure"],
  },
  {
    icon_name: "camera",
    label: "Cámaras y Acceso",
    accent_color: "#dc2626",
    Icon: Camera,
    keywords: ["camara", "cctv", "biometrico", "marcacion", "carnet", "vigilancia"],
  },
  {
    icon_name: "folder",
    label: "Carpetas y Archivos",
    accent_color: "#ca8a04",
    Icon: FolderOpen,
    keywords: ["carpeta", "sharepoint", "onedrive", "archivo", "documento", "compartida"],
  },
  {
    icon_name: "smartphone",
    label: "Celulares y Móviles",
    accent_color: "#db2777",
    Icon: Smartphone,
    keywords: ["celular", "movil", "tablet", "ipad", "iphone", "android", "sim"],
  },
  {
    icon_name: "shopping",
    label: "Compras e Insumos",
    accent_color: "#16a34a",
    Icon: ShoppingBag,
    keywords: ["compra", "cotizacion", "insumo", "suministro", "adquisicion", "requisicion"],
  },
  {
    icon_name: "users",
    label: "Ingreso y Personal",
    accent_color: "#0284c7",
    Icon: Users,
    keywords: ["onboarding", "ingreso", "colaborador", "empleado", "traslado", "baja", "rrhh"],
  },
  {
    icon_name: "calendar",
    label: "Reuniones y Teams",
    accent_color: "#7c3aed",
    Icon: Calendar,
    keywords: ["teams", "reunion", "calendario", "capacitacion", "videoconferencia"],
  },
  {
    icon_name: "credit_card",
    label: "POS y Facturación",
    accent_color: "#059669",
    Icon: CreditCard,
    keywords: ["pos", "caja", "factura", "facturacion", "fiscal", "pago", "contabilidad"],
  },
  {
    icon_name: "truck",
    label: "Despacho y Flota",
    accent_color: "#d97706",
    Icon: Truck,
    keywords: ["despacho", "transporte", "flota", "envio", "camion", "ruta"],
  },
  {
    icon_name: "globe",
    label: "Web y Portales",
    accent_color: "#2563eb",
    Icon: Globe,
    keywords: ["web", "portal", "navegador", "pagina", "dominio", "intranet"],
  },
  {
    icon_name: "wrench",
    label: "Soporte General",
    accent_color: "#475569",
    Icon: Wrench,
    keywords: ["soporte", "mantenimiento", "reparacion", "falla", "error", "incidente", "ayuda"],
  },
];

export const ACCENT_SWATCHES = [
  "#4f46e5",
  "#2563eb",
  "#0284c7",
  "#0891b2",
  "#0d9488",
  "#059669",
  "#16a34a",
  "#ca8a04",
  "#d97706",
  "#ea580c",
  "#dc2626",
  "#db2777",
  "#9333ea",
  "#7c3aed",
  "#334155",
];

function normalizeEs(str: string): string {
  return (str || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

export function suggestPresetClient(
  name: string,
  categoryName?: string | null,
  parentCategoryName?: string | null
): CatalogVisualPreset {
  const hay = normalizeEs([name, categoryName, parentCategoryName].filter(Boolean).join(" "));
  let best = CATALOG_VISUAL_PRESETS[CATALOG_VISUAL_PRESETS.length - 1];
  let bestScore = 0;

  for (const preset of CATALOG_VISUAL_PRESETS) {
    let score = 0;
    for (const kw of preset.keywords) {
      const k = normalizeEs(kw);
      if (hay.includes(k)) {
        score += k.length >= 4 ? 4 : 2;
      }
    }
    if (score > bestScore) {
      bestScore = score;
      best = preset;
    }
  }
  return bestScore > 0 ? best : CATALOG_VISUAL_PRESETS[0];
}

export function getCatalogPreset(
  iconName?: string | null,
  fallbackName?: string,
  categoryName?: string | null,
  parentCategoryName?: string | null
): CatalogVisualPreset {
  if (iconName && iconName !== "laptop") {
    const found = CATALOG_VISUAL_PRESETS.find((p) => p.icon_name === iconName);
    if (found) return found;
  }
  if (fallbackName) {
    const suggested = suggestPresetClient(fallbackName, categoryName, parentCategoryName);
    if (suggested) return suggested;
  }
  return CATALOG_VISUAL_PRESETS.find((p) => p.icon_name === iconName) || CATALOG_VISUAL_PRESETS[0];
}

export function CatalogVisualTile({
  iconName,
  imageUrl,
  accentColor,
  fallbackName,
  categoryName,
  parentCategoryName,
  size = "md",
}: {
  iconName?: string | null;
  imageUrl?: string | null;
  accentColor?: string | null;
  fallbackName?: string;
  categoryName?: string | null;
  parentCategoryName?: string | null;
  size?: "sm" | "md" | "lg";
}) {
  const preset = getCatalogPreset(iconName, fallbackName, categoryName, parentCategoryName);
  const color = accentColor || preset.accent_color;
  const Icon = preset.Icon;

  const boxClass =
    size === "sm"
      ? "h-8 w-8 rounded-lg"
      : size === "lg"
      ? "h-12 w-12 rounded-2xl"
      : "h-11 w-11 rounded-xl";
  const imgClass =
    size === "sm" ? "h-5 w-5" : size === "lg" ? "h-8 w-8" : "h-7 w-7";
  const iconClass =
    size === "sm" ? "h-4 w-4" : size === "lg" ? "h-6 w-6" : "h-5 w-5";

  return (
    <div
      className={`flex shrink-0 items-center justify-center border transition-transform duration-150 group-hover:scale-105 ${boxClass}`}
      style={{
        backgroundColor: `${color}15`,
        borderColor: `${color}30`,
        color,
      }}
    >
      {imageUrl ? (
        <img
          src={imageUrl}
          alt={fallbackName || preset.label}
          className={`${imgClass} rounded-md object-contain`}
          loading="lazy"
        />
      ) : (
        <Icon className={iconClass} />
      )}
    </div>
  );
}
