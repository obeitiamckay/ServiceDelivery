import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Copy,
  Database,
  Download,
  FileSpreadsheet,
  GitBranch,
  KeyRound,
  Plus,
  RefreshCw,
  Search,
  Server,
  ShieldCheck,
  Trash2,
  Upload,
  UserCheck,
  Wrench,
  X,
} from "lucide-react";
import { apiFetch } from "../lib/api";

interface AssetSummary {
  id: string;
  asset_tag: string;
  name: string;
  asset_type_code: string;
  status: "activo" | "mantenimiento" | "retirado";
  criticality: "baja" | "media" | "alta" | "critica";
  is_business_service: boolean;
  serial_number?: string | null;
  erp_external_id?: string | null;
  vendor?: string | null;
  location?: string | null;
  owner_user_id?: string | null;
  owner_name?: string | null;
  owner_email?: string | null;
  purchase_date?: string | null;
  warranty_expires_at?: string | null;
  notes?: string | null;
  attributes?: Record<string, unknown> | null;
}

interface AssetDetail extends AssetSummary {
  serial_number: string | null;
  owner_name: string | null;
  notes: string | null;
  attributes?: Record<string, unknown>;
  outgoing_relations: Array<{
    id: string;
    relation_type: string;
    asset_id: string;
    asset_tag: string;
    asset_name: string;
  }>;
  incoming_relations: Array<{
    id: string;
    relation_type: string;
    asset_id: string;
    asset_tag: string;
    asset_name: string;
  }>;
  impact: {
    total_impacted_cis: number;
    total_impacted_services: number;
    impacted_services: Array<{ id: string; asset_tag: string; name: string; depth: number }>;
    impacted_cis: Array<{
      id: string;
      asset_tag: string;
      name: string;
      depth: number;
      via_relation: string;
      is_business_service: boolean;
    }>;
  };
  change_history: Array<{
    id: string;
    change_number: string;
    title: string;
    status: string;
    scheduled_start: string | null;
  }>;
  linked_tickets: Array<{
    id: string;
    ticket_number: string;
    title: string;
    status_code: string;
  }>;
}

interface LicenseItem {
  id: string;
  name: string;
  vendor: string | null;
  license_type: string;
  total_seats: number;
  used_seats: number;
  available_seats: number;
  expires_at: string | null;
  status: string;
  assignments: Array<{
    id: string;
    user_name: string | null;
    asset_tag: string | null;
    notes: string | null;
  }>;
}

interface OracleConnectorSummary {
  id: string;
  name: string;
  is_active: boolean;
  last_sync_at: string | null;
}

interface ExcelPreviewResult {
  total_valid: number;
  will_create: number;
  will_update: number;
  error_count: number;
  errors: Array<{ row: number; error: string }>;
  sample: Array<{
    row: number;
    action: string;
    asset_tag: string;
    name: string;
    tipo: string;
    estado: string;
    serial_number: string | null;
    location: string | null;
    responsable: string | null;
  }>;
}

type SortKey =
  | "asset_tag"
  | "name"
  | "asset_type_code"
  | "serial_number"
  | "mac"
  | "status"
  | "assignee"
  | "location"
  | "purchase_date";

const REL_LABELS: Record<string, string> = {
  depende_de: "Depende de",
  conecta_con: "Conecta con",
  aloja_a: "Aloja a",
  respalda_a: "Respalda a",
};

const ATTR_LABELS: Record<string, string> = {
  source: "Origen",
  oracle_config: "Conector Oracle",
  clase: "Clase ERP",
  subtipo: "Subtipo / Categoría",
  marca: "Marca",
  modelo: "Modelo",
  mac_address: "MAC / Ref. Física",
  ip_address: "Dirección IP",
  responsable_oracle: "Responsable ERP",
  owner_email_oracle: "Correo ERP",
  owner_username_oracle: "Usuario ERP",
  responsable_excel: "Responsable Excel",
  factura: "No. Factura",
  referencias: "Referencias",
  entregado: "Entregado (ERP)",
  fecha_entregado: "Fecha Entrega",
  costo: "Costo",
  activo_padre: "No. Activo Padre",
  reparaciones_count: "Reparaciones ERP",
  ultima_reparacion_fecha: "Última Reparación",
  ind_sol_baja: "Solicitud de Baja",
};

function formatDateShort(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleDateString("es-PA", { year: "numeric", month: "short", day: "2-digit" });
}

function getWarrantyState(iso?: string | null): "valid" | "expired" | "none" {
  if (!iso) return "none";
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return "none";
  return t >= Date.now() ? "valid" : "expired";
}

function getAttrStr(a: AssetSummary, key: string): string {
  const v = a.attributes?.[key];
  if (v === null || v === undefined) return "";
  return String(v).trim();
}

function getAssigneeDisplay(a: AssetSummary): string {
  return (
    a.owner_name ||
    getAttrStr(a, "responsable_oracle") ||
    getAttrStr(a, "responsable_excel") ||
    ""
  );
}

export function CmdbBoard({ catalogId, token }: { catalogId: string; token: string }) {
  const [tab, setTab] = useState<"assets" | "licenses">("assets");
  const [assets, setAssets] = useState<AssetSummary[]>([]);
  const [selected, setSelected] = useState<AssetDetail | null>(null);
  const [drawerTab, setDrawerTab] = useState<"details" | "relations" | "history">("details");
  const [drawerLoading, setDrawerLoading] = useState(false);
  const [copiedSerial, setCopiedSerial] = useState(false);

  const [licenses, setLicenses] = useState<LicenseItem[]>([]);
  const [users, setUsers] = useState<Array<{ id: string; display_name: string }>>([]);
  const [oracleConfigs, setOracleConfigs] = useState<OracleConnectorSummary[]>([]);
  const [syncingOracle, setSyncingOracle] = useState(false);
  const [exportingExcel, setExportingExcel] = useState(false);

  // Filters, sorting & real pagination
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [typeFilter, setTypeFilter] = useState<string>("all");
  const [locationFilter, setLocationFilter] = useState<string>("all");
  const [yearFilter, setYearFilter] = useState<string>("all");
  const [onlyWithMac, setOnlyWithMac] = useState(false);
  const [warrantyFilter, setWarrantyFilter] = useState<"all" | "valid" | "expired">("all");
  const [adFilter, setAdFilter] = useState<"all" | "linked">("all");
  const [onlyWithRepairs, setOnlyWithRepairs] = useState(false);

  const [sortKey, setSortKey] = useState<SortKey>("purchase_date");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);

  // Bulk Excel import panel
  const [showExcelPanel, setShowExcelPanel] = useState(false);
  const [excelFile, setExcelFile] = useState<File | null>(null);
  const [excelPreview, setExcelPreview] = useState<ExcelPreviewResult | null>(null);
  const [excelLoading, setExcelLoading] = useState(false);
  const excelInputRef = useRef<HTMLInputElement | null>(null);

  // New Asset form
  const [showCreateAsset, setShowCreateAsset] = useState(false);
  const [aTag, setATag] = useState("");
  const [aName, setAName] = useState("");
  const [aType, setAType] = useState("red");
  const [aCrit, setACrit] = useState<"baja" | "media" | "alta" | "critica">("media");
  const [aService, setAService] = useState(false);
  const [aVendor, setAVendor] = useState("");
  const [aOwnerId, setAOwnerId] = useState("");

  // New CI Relation
  const [relSearch, setRelSearch] = useState("");
  const [relTargetId, setRelTargetId] = useState("");
  const [relType, setRelType] = useState<"depende_de" | "conecta_con" | "aloja_a" | "respalda_a">(
    "depende_de"
  );

  // New License form
  const [lName, setLName] = useState("");
  const [lVendor, setLVendor] = useState("");
  const [lSeats, setLSeats] = useState("10");
  const [lExpires, setLExpires] = useState("");
  const [lAssetId, setLAssetId] = useState("");
  const [assignUserId, setAssignUserId] = useState("");

  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAssetDetail = async (id: string) => {
    setDrawerLoading(true);
    try {
      const detail = await apiFetch<AssetDetail>(`/api/v1/cmdb/assets/${id}`, token);
      setSelected(detail);
      setDrawerTab("details");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando detalle del CI");
    } finally {
      setDrawerLoading(false);
    }
  };

  const loadAll = async () => {
    try {
      const [aRows, lRows] = await Promise.all([
        apiFetch<AssetSummary[]>(`/api/v1/catalogs/${catalogId}/cmdb/assets`, token),
        apiFetch<LicenseItem[]>(`/api/v1/catalogs/${catalogId}/cmdb/licenses`, token),
      ]);
      setAssets(aRows);
      setLicenses(lRows);
      if (selected) {
        const still = aRows.find((a) => a.id === selected.id);
        if (still) loadAssetDetail(still.id);
        else setSelected(null);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando CMDB");
    }
  };

  useEffect(() => {
    loadAll();
    apiFetch<Array<{ id: string; display_name: string }>>("/api/v1/rbac/users", token)
      .then(setUsers)
      .catch(() => null);
    apiFetch<OracleConnectorSummary[]>(`/api/v1/catalogs/${catalogId}/cmdb/oracle-db`, token)
      .then((rows) => setOracleConfigs(rows.filter((r) => r.is_active)))
      .catch(() => setOracleConfigs([]));
  }, [catalogId, token]);

  // Derived filter option lists & KPI counters
  const { assetTypes, locations, years, kpis } = useMemo(() => {
    const typeCounts = new Map<string, number>();
    const locCounts = new Map<string, number>();
    const yearSet = new Set<number>();
    let activeCount = 0;
    let maintCount = 0;
    let macCount = 0;
    let validWarrCount = 0;
    let expiredWarrCount = 0;
    let adLinkedCount = 0;
    let withRepairsCount = 0;

    for (const a of assets) {
      typeCounts.set(a.asset_type_code, (typeCounts.get(a.asset_type_code) || 0) + 1);
      if (a.location) locCounts.set(a.location, (locCounts.get(a.location) || 0) + 1);
      if (a.purchase_date) {
        const y = new Date(a.purchase_date).getFullYear();
        if (!Number.isNaN(y) && y > 1990) yearSet.add(y);
      }
      if (a.status === "activo") activeCount++;
      else if (a.status === "mantenimiento") maintCount++;
      if (getAttrStr(a, "mac_address")) macCount++;
      const ws = getWarrantyState(a.warranty_expires_at);
      if (ws === "valid") validWarrCount++;
      else if (ws === "expired") expiredWarrCount++;
      if (a.owner_user_id) adLinkedCount++;
      if (Number(a.attributes?.reparaciones_count || 0) > 0) withRepairsCount++;
    }

    return {
      assetTypes: Array.from(typeCounts.entries()).sort((a, b) => b[1] - a[1]),
      locations: Array.from(locCounts.entries()).sort((a, b) => a[0].localeCompare(b[0])),
      years: Array.from(yearSet).sort((a, b) => b - a),
      kpis: {
        total: assets.length,
        activeCount,
        maintCount,
        macCount,
        validWarrCount,
        expiredWarrCount,
        adLinkedCount,
        withRepairsCount,
      },
    };
  }, [assets]);

  const filteredAndSorted = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = assets.filter((a) => {
      if (statusFilter !== "all" && a.status !== statusFilter) return false;
      if (typeFilter !== "all" && a.asset_type_code !== typeFilter) return false;
      if (locationFilter !== "all" && (a.location || "") !== locationFilter) return false;
      if (yearFilter !== "all") {
        const y = a.purchase_date ? String(new Date(a.purchase_date).getFullYear()) : "";
        if (y !== yearFilter) return false;
      }
      if (onlyWithMac && !getAttrStr(a, "mac_address")) return false;
      if (warrantyFilter !== "all" && getWarrantyState(a.warranty_expires_at) !== warrantyFilter)
        return false;
      if (adFilter === "linked" && !a.owner_user_id) return false;
      if (onlyWithRepairs && Number(a.attributes?.reparaciones_count || 0) <= 0) return false;

      if (!q) return true;
      const haystack = [
        a.asset_tag,
        a.name,
        a.serial_number || "",
        a.location || "",
        a.vendor || "",
        a.asset_type_code,
        a.owner_name || "",
        getAttrStr(a, "marca"),
        getAttrStr(a, "modelo"),
        getAttrStr(a, "mac_address"),
        getAttrStr(a, "factura"),
        getAttrStr(a, "referencias"),
        getAttrStr(a, "clase"),
        getAttrStr(a, "subtipo"),
        getAttrStr(a, "responsable_oracle"),
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });

    const dir = sortDir === "asc" ? 1 : -1;
    list.sort((a, b) => {
      let va = "";
      let vb = "";
      switch (sortKey) {
        case "asset_tag": {
          const na = Number(a.asset_tag);
          const nb = Number(b.asset_tag);
          if (!Number.isNaN(na) && !Number.isNaN(nb)) return (na - nb) * dir;
          va = a.asset_tag;
          vb = b.asset_tag;
          break;
        }
        case "name":
          va = a.name;
          vb = b.name;
          break;
        case "asset_type_code":
          va = a.asset_type_code;
          vb = b.asset_type_code;
          break;
        case "serial_number":
          va = a.serial_number || "";
          vb = b.serial_number || "";
          break;
        case "mac":
          va = getAttrStr(a, "mac_address");
          vb = getAttrStr(b, "mac_address");
          break;
        case "status":
          va = a.status;
          vb = b.status;
          break;
        case "assignee":
          va = getAssigneeDisplay(a);
          vb = getAssigneeDisplay(b);
          break;
        case "location":
          va = a.location || "";
          vb = b.location || "";
          break;
        case "purchase_date":
          va = a.purchase_date || "";
          vb = b.purchase_date || "";
          break;
      }
      return va.localeCompare(vb, "es", { sensitivity: "base" }) * dir;
    });
    return list;
  }, [
    assets,
    searchQuery,
    statusFilter,
    typeFilter,
    locationFilter,
    yearFilter,
    onlyWithMac,
    warrantyFilter,
    adFilter,
    onlyWithRepairs,
    sortKey,
    sortDir,
  ]);

  const totalPages = Math.max(1, Math.ceil(filteredAndSorted.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const pageStart = (safePage - 1) * pageSize;
  const pageRows = useMemo(
    () => filteredAndSorted.slice(pageStart, pageStart + pageSize),
    [filteredAndSorted, pageStart, pageSize]
  );

  const hasActiveFilters =
    searchQuery.trim() !== "" ||
    statusFilter !== "all" ||
    typeFilter !== "all" ||
    locationFilter !== "all" ||
    yearFilter !== "all" ||
    onlyWithMac ||
    warrantyFilter !== "all" ||
    adFilter !== "all" ||
    onlyWithRepairs;

  const resetAllFilters = () => {
    setSearchQuery("");
    setStatusFilter("all");
    setTypeFilter("all");
    setLocationFilter("all");
    setYearFilter("all");
    setOnlyWithMac(false);
    setWarrantyFilter("all");
    setAdFilter("all");
    setOnlyWithRepairs(false);
    setPage(1);
  };

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(key === "purchase_date" ? "desc" : "asc");
    }
    setPage(1);
  };

  const renderSortIcon = (key: SortKey) => {
    if (sortKey !== key) return <ArrowUpDown className="h-3 w-3 text-slate-300" />;
    return sortDir === "asc" ? (
      <ArrowUp className="h-3 w-3 text-violet-600" />
    ) : (
      <ArrowDown className="h-3 w-3 text-violet-600" />
    );
  };

  const relationCandidateAssets = useMemo(() => {
    const q = relSearch.trim().toLowerCase();
    return assets
      .filter((a) => a.id !== selected?.id)
      .filter(
        (a) =>
          !q ||
          a.asset_tag.toLowerCase().includes(q) ||
          a.name.toLowerCase().includes(q) ||
          (a.serial_number || "").toLowerCase().includes(q)
      )
      .slice(0, 80);
  }, [assets, selected?.id, relSearch]);

  const handleExportExcel = async () => {
    setExportingExcel(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (searchQuery.trim()) params.set("q", searchQuery.trim());
      if (statusFilter !== "all") params.set("status", statusFilter);
      if (typeFilter !== "all") params.set("asset_type_code", typeFilter);
      if (locationFilter !== "all") params.set("location", locationFilter);
      if (yearFilter !== "all") params.set("year", yearFilter);
      if (onlyWithMac) params.set("only_with_mac", "true");
      const res = await fetch(
        `/api/v1/catalogs/${catalogId}/cmdb/excel/export?${params.toString()}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (!res.ok) throw new Error("No se pudo exportar el inventario CMDB a Excel");
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "inventario_cmdb.xlsx";
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error exportando inventario Excel");
    } finally {
      setExportingExcel(false);
    }
  };

  const handleDownloadTemplate = async () => {
    setError(null);
    try {
      const res = await fetch(`/api/v1/catalogs/${catalogId}/cmdb/excel/template`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error("No se pudo descargar la plantilla Excel");
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "plantilla_cmdb_activos.xlsx";
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error descargando plantilla Excel");
    }
  };

  const handleSelectExcel = async (file: File | null) => {
    setExcelFile(file);
    setExcelPreview(null);
    if (!file) return;
    setExcelLoading(true);
    setError(null);
    setMsg(null);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await fetch(`/api/v1/catalogs/${catalogId}/cmdb/excel/preview`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: formData,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "No se pudo analizar el archivo Excel");
      setExcelPreview(data as ExcelPreviewResult);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error validando Excel");
    } finally {
      setExcelLoading(false);
    }
  };

  const handleConfirmExcelImport = async () => {
    if (!excelFile) return;
    setExcelLoading(true);
    setError(null);
    setMsg(null);
    try {
      const formData = new FormData();
      formData.append("file", excelFile);
      const res = await fetch(`/api/v1/catalogs/${catalogId}/cmdb/excel/import`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: formData,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "Error importando activos desde Excel");
      setMsg(
        `Importación Excel completada: ${data.created} activo(s) creado(s), ${data.updated} actualizado(s)` +
          (data.error_count ? `, ${data.error_count} fila(s) omitida(s).` : ".")
      );
      setExcelFile(null);
      setExcelPreview(null);
      setShowExcelPanel(false);
      if (excelInputRef.current) excelInputRef.current.value = "";
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error importando Excel");
    } finally {
      setExcelLoading(false);
    }
  };

  const handleQuickOracleSync = async (cfg: OracleConnectorSummary) => {
    setSyncingOracle(true);
    setError(null);
    setMsg(null);
    try {
      const res = await apiFetch<{
        config_name: string;
        total_rows: number;
        created: number;
        updated: number;
        skipped: number;
      }>(`/api/v1/cmdb/oracle-db/${cfg.id}/sync`, token, { method: "POST" });
      setMsg(
        `Sincronización Oracle '${res.config_name}' completada: ${res.total_rows} leídos (${res.created} creados, ${res.updated} actualizados, ${res.skipped} omitidos).`
      );
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error sincronizando desde Oracle DB");
    } finally {
      setSyncingOracle(false);
    }
  };

  const handleCopySerial = (val: string) => {
    navigator.clipboard?.writeText(val).catch(() => null);
    setCopiedSerial(true);
    setTimeout(() => setCopiedSerial(false), 1800);
  };

  const handleCreateAsset = async () => {
    if (!aTag.trim() || !aName.trim()) return;
    setError(null);
    setMsg(null);
    try {
      const created = await apiFetch<{ id: string }>(
        `/api/v1/catalogs/${catalogId}/cmdb/assets`,
        token,
        {
          method: "POST",
          body: JSON.stringify({
            asset_tag: aTag.trim().toUpperCase(),
            name: aName.trim(),
            asset_type_code: aType,
            criticality: aCrit,
            is_business_service: aService,
            vendor: aVendor.trim() || null,
            owner_user_id: aOwnerId || null,
          }),
        }
      );
      setATag("");
      setAName("");
      setAVendor("");
      setAService(false);
      setShowCreateAsset(false);
      setMsg("Activo CI registrado en la CMDB.");
      await loadAll();
      await loadAssetDetail(created.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando activo CI");
    }
  };

  const handleAddRelation = async () => {
    if (!selected || !relTargetId) return;
    setError(null);
    try {
      const updated = await apiFetch<AssetDetail>(
        `/api/v1/cmdb/assets/${selected.id}/relations`,
        token,
        {
          method: "POST",
          body: JSON.stringify({ target_asset_id: relTargetId, relation_type: relType }),
        }
      );
      setSelected(updated);
      setRelTargetId("");
      setMsg("Relación entre CIs agregada.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error agregando relación CMDB");
    }
  };

  const handleDeleteRelation = async (relId: string) => {
    if (!selected) return;
    await apiFetch(`/api/v1/cmdb/relations/${relId}`, token, { method: "DELETE" });
    loadAssetDetail(selected.id);
  };

  const handleCreateLicense = async () => {
    if (!lName.trim()) return;
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/cmdb/licenses`, token, {
        method: "POST",
        body: JSON.stringify({
          name: lName.trim(),
          vendor: lVendor.trim() || null,
          total_seats: Number(lSeats) || 1,
          expires_at: lExpires ? new Date(lExpires).toISOString() : null,
          linked_asset_id: lAssetId || null,
        }),
      });
      setLName("");
      setLVendor("");
      setLExpires("");
      setMsg("Licencia registrada en CMDB.");
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando licencia");
    }
  };

  const handleAssignSeat = async (licId: string) => {
    if (!assignUserId) return;
    setError(null);
    try {
      await apiFetch(`/api/v1/cmdb/licenses/${licId}/assign`, token, {
        method: "POST",
        body: JSON.stringify({ user_id: assignUserId }),
      });
      setMsg("Asiento de licencia asignado.");
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo asignar la licencia");
    }
  };

  const handleReleaseSeat = async (licId: string, assignId: string) => {
    await apiFetch(`/api/v1/cmdb/licenses/${licId}/assignments/${assignId}`, token, {
      method: "DELETE",
    });
    await loadAll();
  };

  return (
    <div className="space-y-4">
      {/* Header & Main Actions */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            CMDB: Inventario de Activos, Garantías y Licencias
          </h2>
          <p className="text-xs text-slate-500">
            Sincronización solo lectura con Oracle ERP y carga masiva Excel (.xlsx). Haz clic en
            cualquier fila para ver la ficha completa, garantías, reparaciones y relaciones.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setTab("assets")}
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold ${
              tab === "assets"
                ? "bg-slate-900 text-white"
                : "border border-slate-200 bg-white text-slate-600"
            }`}
          >
            <Server className="h-3.5 w-3.5" /> Activos ({assets.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("licenses")}
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold ${
              tab === "licenses"
                ? "bg-slate-900 text-white"
                : "border border-slate-200 bg-white text-slate-600"
            }`}
          >
            <KeyRound className="h-3.5 w-3.5" /> Licencias ({licenses.length})
          </button>
          {tab === "assets" && (
            <>
              <button
                type="button"
                disabled={exportingExcel}
                onClick={handleExportExcel}
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                title="Descargar en Excel (.xlsx) los activos actualmente filtrados"
              >
                <Download className="h-3.5 w-3.5 text-slate-500" />
                {exportingExcel ? "Exportando..." : "Exportar Excel"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setShowExcelPanel(!showExcelPanel);
                  setShowCreateAsset(false);
                }}
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3.5 py-1.5 text-xs font-semibold text-emerald-800 hover:bg-emerald-100"
              >
                <FileSpreadsheet className="h-3.5 w-3.5" /> Importar Excel
              </button>
              {oracleConfigs.length > 0 && (
                <button
                  type="button"
                  disabled={syncingOracle}
                  onClick={() => handleQuickOracleSync(oracleConfigs[0])}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-3.5 py-1.5 text-xs font-semibold text-violet-800 hover:bg-violet-100 disabled:opacity-50"
                  title={`Sincronizar ahora desde ${oracleConfigs[0].name} (solo lectura)`}
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${syncingOracle ? "animate-spin" : ""}`} />
                  {syncingOracle ? "Sincronizando..." : "Sincronizar Oracle"}
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  setShowCreateAsset(!showCreateAsset);
                  setShowExcelPanel(false);
                }}
                className="gradient-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold text-white"
              >
                <Plus className="h-3.5 w-3.5" /> Nuevo CI
              </button>
            </>
          )}
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
          {error}
        </div>
      )}
      {msg && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" /> {msg}
        </div>
      )}

      {tab === "assets" && (
        <>
          {/* Clickable Quick-Filter KPI Strip */}
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 lg:grid-cols-7">
            <button
              type="button"
              onClick={resetAllFilters}
              className={`cursor-pointer rounded-2xl border p-3 text-left transition ${
                !hasActiveFilters
                  ? "border-violet-400 bg-violet-50/50 ring-1 ring-violet-200"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                Total Activos
              </span>
              <p className="mt-0.5 text-lg font-bold text-slate-900">{kpis.total}</p>
            </button>

            <button
              type="button"
              onClick={() => {
                setStatusFilter(statusFilter === "activo" ? "all" : "activo");
                setPage(1);
              }}
              className={`cursor-pointer rounded-2xl border p-3 text-left transition ${
                statusFilter === "activo"
                  ? "border-emerald-400 bg-emerald-50 ring-1 ring-emerald-200"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <span className="text-[10px] font-semibold uppercase tracking-wide text-emerald-600">
                Activos
              </span>
              <p className="mt-0.5 text-lg font-bold text-emerald-700">{kpis.activeCount}</p>
            </button>

            <button
              type="button"
              onClick={() => {
                setStatusFilter(statusFilter === "mantenimiento" ? "all" : "mantenimiento");
                setPage(1);
              }}
              className={`cursor-pointer rounded-2xl border p-3 text-left transition ${
                statusFilter === "mantenimiento"
                  ? "border-amber-400 bg-amber-50 ring-1 ring-amber-200"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <span className="text-[10px] font-semibold uppercase tracking-wide text-amber-600">
                En Reparación
              </span>
              <p className="mt-0.5 text-lg font-bold text-amber-700">{kpis.maintCount}</p>
            </button>

            <button
              type="button"
              onClick={() => {
                setOnlyWithMac(!onlyWithMac);
                setPage(1);
              }}
              className={`cursor-pointer rounded-2xl border p-3 text-left transition ${
                onlyWithMac
                  ? "border-indigo-400 bg-indigo-50 ring-1 ring-indigo-200"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <span className="text-[10px] font-semibold uppercase tracking-wide text-indigo-600">
                Con MAC / Ref.
              </span>
              <p className="mt-0.5 text-lg font-bold text-indigo-700">{kpis.macCount}</p>
            </button>

            <button
              type="button"
              onClick={() => {
                setWarrantyFilter(warrantyFilter === "valid" ? "all" : "valid");
                setPage(1);
              }}
              className={`cursor-pointer rounded-2xl border p-3 text-left transition ${
                warrantyFilter === "valid"
                  ? "border-teal-400 bg-teal-50 ring-1 ring-teal-200"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <span className="text-[10px] font-semibold uppercase tracking-wide text-teal-600">
                En Garantía
              </span>
              <p className="mt-0.5 text-lg font-bold text-teal-700">{kpis.validWarrCount}</p>
            </button>

            <button
              type="button"
              onClick={() => {
                setAdFilter(adFilter === "linked" ? "all" : "linked");
                setPage(1);
              }}
              className={`cursor-pointer rounded-2xl border p-3 text-left transition ${
                adFilter === "linked"
                  ? "border-sky-400 bg-sky-50 ring-1 ring-sky-200"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <span className="text-[10px] font-semibold uppercase tracking-wide text-sky-600">
                Enlazados AD
              </span>
              <p className="mt-0.5 text-lg font-bold text-sky-700">{kpis.adLinkedCount}</p>
            </button>

            <button
              type="button"
              onClick={() => {
                setOnlyWithRepairs(!onlyWithRepairs);
                setPage(1);
              }}
              className={`cursor-pointer rounded-2xl border p-3 text-left transition ${
                onlyWithRepairs
                  ? "border-rose-400 bg-rose-50 ring-1 ring-rose-200"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <span className="text-[10px] font-semibold uppercase tracking-wide text-rose-600">
                Con Hist. Rep.
              </span>
              <p className="mt-0.5 text-lg font-bold text-rose-700">{kpis.withRepairsCount}</p>
            </button>
          </div>

          {/* Bulk Excel Import Panel */}
          {showExcelPanel && (
            <div className="space-y-3 rounded-2xl border border-emerald-200 bg-emerald-50/40 p-4 text-xs shadow-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <FileSpreadsheet className="h-4 w-4 text-emerald-700" />
                  <h3 className="font-semibold text-emerald-950">
                    Carga Masiva de Activos CMDB desde Excel (.xlsx)
                  </h3>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleDownloadTemplate}
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-emerald-300 bg-white px-3 py-1 font-semibold text-emerald-800 hover:bg-emerald-50"
                  >
                    <Download className="h-3.5 w-3.5" /> Descargar Plantilla (.xlsx)
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowExcelPanel(false)}
                    className="cursor-pointer rounded-full p-1 text-slate-400 hover:text-slate-700"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
              </div>
              <p className="text-[11px] text-slate-600">
                Columnas obligatorias: <code>asset_tag</code> (o <code>codigo</code>) y{" "}
                <code>name</code> (o <code>nombre</code>). Si un activo ya existe, se actualiza sin
                duplicados. Columnas adicionales (<code>marca</code>, <code>modelo</code>,{" "}
                <code>mac_address</code>, <code>ip_address</code>) se guardan en atributos.
              </p>

              <div className="flex flex-wrap items-center gap-3">
                <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-dashed border-emerald-400 bg-white px-4 py-2 font-semibold text-emerald-900 hover:bg-emerald-50">
                  <Upload className="h-4 w-4 text-emerald-600" />
                  <span>{excelFile ? excelFile.name : "Seleccionar archivo Excel (.xlsx)..."}</span>
                  <input
                    ref={excelInputRef}
                    type="file"
                    accept=".xlsx"
                    className="hidden"
                    onChange={(e) => handleSelectExcel(e.target.files?.[0] || null)}
                  />
                </label>
                {excelLoading && (
                  <span className="text-[11px] font-medium text-emerald-800">
                    Procesando archivo Excel...
                  </span>
                )}
              </div>

              {excelPreview && (
                <div className="space-y-2.5 rounded-xl border border-slate-200 bg-white p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2 text-[11px]">
                      <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-semibold text-slate-800">
                        Válidos: {excelPreview.total_valid}
                      </span>
                      <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 font-semibold text-emerald-800">
                        Se crearán: {excelPreview.will_create}
                      </span>
                      <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 font-semibold text-indigo-800">
                        Se actualizarán: {excelPreview.will_update}
                      </span>
                      {excelPreview.error_count > 0 && (
                        <span className="rounded-full bg-amber-100 px-2.5 py-0.5 font-semibold text-amber-800">
                          Filas con error: {excelPreview.error_count}
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      disabled={excelLoading || excelPreview.total_valid === 0}
                      onClick={handleConfirmExcelImport}
                      className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
                    >
                      Confirmar e Importar ({excelPreview.total_valid})
                    </button>
                  </div>

                  {excelPreview.errors.length > 0 && (
                    <div className="max-h-28 overflow-auto rounded-lg border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-900">
                      {excelPreview.errors.map((err, i) => (
                        <div key={i}>
                          Fila {err.row}: {err.error}
                        </div>
                      ))}
                    </div>
                  )}

                  {excelPreview.sample.length > 0 && (
                    <div className="max-h-56 overflow-auto rounded-lg border border-slate-200">
                      <table className="w-full text-left text-[11px]">
                        <thead className="bg-slate-50 text-slate-600">
                          <tr>
                            <th className="px-2 py-1.5">Acción</th>
                            <th className="px-2 py-1.5"># Activo</th>
                            <th className="px-2 py-1.5">Nombre</th>
                            <th className="px-2 py-1.5">Tipo</th>
                            <th className="px-2 py-1.5">Serial / Tag</th>
                            <th className="px-2 py-1.5">Ubicación</th>
                            <th className="px-2 py-1.5">Estado</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {excelPreview.sample.map((r) => (
                            <tr key={`${r.row}-${r.asset_tag}`}>
                              <td className="px-2 py-1">
                                <span
                                  className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                                    r.action === "crear"
                                      ? "bg-emerald-100 text-emerald-800"
                                      : "bg-indigo-100 text-indigo-800"
                                  }`}
                                >
                                  {r.action}
                                </span>
                              </td>
                              <td className="px-2 py-1 font-mono font-semibold text-indigo-700">
                                {r.asset_tag}
                              </td>
                              <td className="px-2 py-1 text-slate-800">{r.name}</td>
                              <td className="px-2 py-1 text-slate-600">{r.tipo}</td>
                              <td className="px-2 py-1 font-mono text-slate-600">
                                {r.serial_number || "—"}
                              </td>
                              <td className="px-2 py-1 text-slate-600">{r.location || "—"}</td>
                              <td className="px-2 py-1 uppercase text-slate-600">{r.estado}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* Create Asset Form */}
          {showCreateAsset && (
            <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 text-xs shadow-xs">
              <div className="grid gap-2 md:grid-cols-4">
                <input
                  value={aTag}
                  onChange={(e) => setATag(e.target.value)}
                  placeholder="No. Activo (ej. 9950 o SRV-01) *"
                  className="rounded-xl border border-slate-200 px-3 py-1.5 font-mono"
                />
                <input
                  value={aName}
                  onChange={(e) => setAName(e.target.value)}
                  placeholder="Nombre del activo / servicio *"
                  className="rounded-xl border border-slate-200 px-3 py-1.5 md:col-span-2"
                />
                <select
                  value={aCrit}
                  onChange={(e) =>
                    setACrit(e.target.value as "baja" | "media" | "alta" | "critica")
                  }
                  className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
                >
                  <option value="baja">Criticidad: Baja</option>
                  <option value="media">Criticidad: Media</option>
                  <option value="alta">Criticidad: Alta</option>
                  <option value="critica">Criticidad: Crítica</option>
                </select>
              </div>
              <div className="grid gap-2 md:grid-cols-4">
                <input
                  value={aType}
                  onChange={(e) => setAType(e.target.value)}
                  placeholder="Tipo (cpu, laptop, switch, servicio)"
                  className="rounded-xl border border-slate-200 px-3 py-1.5"
                />
                <input
                  value={aVendor}
                  onChange={(e) => setAVendor(e.target.value)}
                  placeholder="Proveedor (opcional)"
                  className="rounded-xl border border-slate-200 px-3 py-1.5"
                />
                <select
                  value={aOwnerId}
                  onChange={(e) => setAOwnerId(e.target.value)}
                  className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
                >
                  <option value="">Propietario (para auto-vínculo ticket-CI)</option>
                  {users.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.display_name}
                    </option>
                  ))}
                </select>
                <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 px-3 py-1.5">
                  <input
                    type="checkbox"
                    checked={aService}
                    onChange={(e) => setAService(e.target.checked)}
                  />
                  <span>Es servicio de negocio</span>
                </label>
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowCreateAsset(false)}
                  className="cursor-pointer rounded-full border border-slate-200 px-4 py-1.5 font-semibold text-slate-600"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  onClick={handleCreateAsset}
                  className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 font-semibold text-white"
                >
                  Registrar CI
                </button>
              </div>
            </div>
          )}

          {/* Filter & Search Toolbar */}
          <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-slate-200 bg-white p-3 text-xs">
            <div className="relative min-w-[240px] flex-1">
              <Search className="pointer-events-none absolute left-3 top-2 h-3.5 w-3.5 text-slate-400" />
              <input
                value={searchQuery}
                onChange={(e) => {
                  setSearchQuery(e.target.value);
                  setPage(1);
                }}
                placeholder="Buscar por # Activo, Serial/Service Tag, MAC, equipo, marca, modelo, empleado o factura..."
                className="w-full rounded-xl border border-slate-200 py-1.5 pl-8 pr-3 text-xs focus:border-violet-400 focus:outline-none"
              />
            </div>
            <select
              value={typeFilter}
              onChange={(e) => {
                setTypeFilter(e.target.value);
                setPage(1);
              }}
              className="max-w-[175px] rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="all">Tipo: Todos ({assetTypes.length})</option>
              {assetTypes.map(([code, count]) => (
                <option key={code} value={code}>
                  {code} ({count})
                </option>
              ))}
            </select>
            <select
              value={locationFilter}
              onChange={(e) => {
                setLocationFilter(e.target.value);
                setPage(1);
              }}
              className="max-w-[185px] rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="all">Depto: Todos ({locations.length})</option>
              {locations.map(([loc, count]) => (
                <option key={loc} value={loc}>
                  {loc} ({count})
                </option>
              ))}
            </select>
            <select
              value={yearFilter}
              onChange={(e) => {
                setYearFilter(e.target.value);
                setPage(1);
              }}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="all">Año: Todos</option>
              {years.map((y) => (
                <option key={y} value={String(y)}>
                  {y}
                </option>
              ))}
            </select>
            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="all">Estado: Todos</option>
              <option value="activo">Activo</option>
              <option value="mantenimiento">En Reparación</option>
              <option value="retirado">Retirado</option>
            </select>
            {hasActiveFilters && (
              <button
                type="button"
                onClick={resetAllFilters}
                className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-slate-100 px-3 py-1.5 text-[11px] font-semibold text-slate-600 hover:bg-slate-200"
              >
                <X className="h-3 w-3" /> Limpiar
              </button>
            )}
          </div>

          {/* Full-Width Paginated Table */}
          <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50/60 px-4 py-2 text-[11px] text-slate-600">
              <span>
                Mostrando{" "}
                <strong>
                  {filteredAndSorted.length === 0 ? 0 : pageStart + 1}–
                  {Math.min(pageStart + pageSize, filteredAndSorted.length)}
                </strong>{" "}
                de <strong>{filteredAndSorted.length}</strong> activo(s)
                {filteredAndSorted.length !== assets.length && ` (filtrados de ${assets.length})`}
              </span>
              <div className="flex items-center gap-2">
                <span>Filas:</span>
                <select
                  value={pageSize}
                  onChange={(e) => {
                    setPageSize(Number(e.target.value));
                    setPage(1);
                  }}
                  className="rounded-lg border border-slate-200 bg-white px-2 py-0.5 text-[11px]"
                >
                  <option value={25}>25</option>
                  <option value={50}>50</option>
                  <option value={100}>100</option>
                </select>
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold text-slate-600">
                  <tr>
                    <th className="whitespace-nowrap px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => toggleSort("asset_tag")}
                        className="inline-flex cursor-pointer items-center gap-1 hover:text-slate-900"
                      >
                        # Activo {renderSortIcon("asset_tag")}
                      </button>
                    </th>
                    <th className="px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => toggleSort("name")}
                        className="inline-flex cursor-pointer items-center gap-1 hover:text-slate-900"
                      >
                        Equipo / Marca y Modelo {renderSortIcon("name")}
                      </button>
                    </th>
                    <th className="whitespace-nowrap px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => toggleSort("asset_type_code")}
                        className="inline-flex cursor-pointer items-center gap-1 hover:text-slate-900"
                      >
                        Tipo {renderSortIcon("asset_type_code")}
                      </button>
                    </th>
                    <th className="whitespace-nowrap px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => toggleSort("serial_number")}
                        className="inline-flex cursor-pointer items-center gap-1 hover:text-slate-900"
                      >
                        Serial / Service Tag {renderSortIcon("serial_number")}
                      </button>
                    </th>
                    <th className="whitespace-nowrap px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => toggleSort("mac")}
                        className="inline-flex cursor-pointer items-center gap-1 hover:text-slate-900"
                      >
                        MAC / Ref. Física {renderSortIcon("mac")}
                      </button>
                    </th>
                    <th className="whitespace-nowrap px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => toggleSort("status")}
                        className="inline-flex cursor-pointer items-center gap-1 hover:text-slate-900"
                      >
                        Estado {renderSortIcon("status")}
                      </button>
                    </th>
                    <th className="px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => toggleSort("assignee")}
                        className="inline-flex cursor-pointer items-center gap-1 hover:text-slate-900"
                      >
                        Asignado a {renderSortIcon("assignee")}
                      </button>
                    </th>
                    <th className="px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => toggleSort("location")}
                        className="inline-flex cursor-pointer items-center gap-1 hover:text-slate-900"
                      >
                        Departamento {renderSortIcon("location")}
                      </button>
                    </th>
                    <th className="whitespace-nowrap px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => toggleSort("purchase_date")}
                        className="inline-flex cursor-pointer items-center gap-1 hover:text-slate-900"
                      >
                        Compra / Garantía {renderSortIcon("purchase_date")}
                      </button>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {pageRows.length === 0 ? (
                    <tr>
                      <td colSpan={9} className="px-4 py-10 text-center text-xs text-slate-400">
                        No se encontraron activos con los filtros seleccionados.
                      </td>
                    </tr>
                  ) : (
                    pageRows.map((a) => {
                      const marca = getAttrStr(a, "marca");
                      const modelo = getAttrStr(a, "modelo");
                      const mac = getAttrStr(a, "mac_address");
                      const assignee = getAssigneeDisplay(a);
                      const repCount = Number(a.attributes?.reparaciones_count || 0);
                      const wState = getWarrantyState(a.warranty_expires_at);
                      const isRowSelected = selected?.id === a.id;

                      return (
                        <tr
                          key={a.id}
                          onClick={() => loadAssetDetail(a.id)}
                          className={`cursor-pointer transition ${
                            isRowSelected ? "bg-violet-50/70" : "hover:bg-slate-50"
                          }`}
                        >
                          <td className="whitespace-nowrap px-3 py-2.5 font-mono text-xs font-bold text-indigo-700">
                            {a.asset_tag}
                          </td>
                          <td className="max-w-[260px] px-3 py-2.5">
                            <p className="truncate font-semibold text-slate-900" title={a.name}>
                              {a.name}
                            </p>
                            {(marca || modelo) && (
                              <p className="truncate text-[10px] text-slate-500">
                                {[marca, modelo].filter(Boolean).join(" · ")}
                              </p>
                            )}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5">
                            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-700">
                              {a.asset_type_code}
                            </span>
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[11px] font-medium text-slate-800">
                            {a.serial_number || <span className="text-slate-300">—</span>}
                          </td>
                          <td className="max-w-[160px] px-3 py-2.5">
                            {mac ? (
                              <span
                                className="block truncate font-mono text-[11px] text-indigo-800"
                                title={mac}
                              >
                                {mac}
                              </span>
                            ) : (
                              <span className="text-slate-300">—</span>
                            )}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5">
                            <div className="flex items-center gap-1">
                              <span
                                className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                                  a.status === "activo"
                                    ? "bg-emerald-50 text-emerald-700"
                                    : a.status === "mantenimiento"
                                    ? "bg-amber-50 text-amber-800"
                                    : "bg-slate-100 text-slate-500"
                                }`}
                              >
                                {a.status === "mantenimiento" ? "Reparación" : a.status}
                              </span>
                              {repCount > 0 && (
                                <span
                                  className="inline-flex items-center gap-0.5 rounded-full bg-rose-50 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700"
                                  title={`${repCount} reparación(es) registradas en Oracle ERP`}
                                >
                                  <Wrench className="h-2.5 w-2.5" /> {repCount}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="max-w-[190px] px-3 py-2.5">
                            {assignee ? (
                              <div className="flex items-center gap-1">
                                {a.owner_user_id && (
                                  <span
                                    title="Vinculado a cuenta de Active Directory"
                                    className="inline-flex shrink-0 items-center rounded-full bg-sky-100 px-1.5 py-0.5 text-[9px] font-bold text-sky-800"
                                  >
                                    AD
                                  </span>
                                )}
                                <span className="truncate text-[11px] text-slate-800" title={assignee}>
                                  {assignee}
                                </span>
                              </div>
                            ) : (
                              <span className="text-[11px] text-slate-300">Sin asignar</span>
                            )}
                          </td>
                          <td className="max-w-[155px] px-3 py-2.5">
                            <span
                              className="block truncate text-[11px] text-slate-600"
                              title={a.location || ""}
                            >
                              {a.location || "—"}
                            </span>
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5">
                            <div className="text-[11px] font-medium text-slate-800">
                              {formatDateShort(a.purchase_date)}
                            </div>
                            {wState === "valid" && (
                              <span className="inline-flex items-center gap-0.5 text-[10px] font-semibold text-teal-700">
                                <ShieldCheck className="h-2.5 w-2.5" /> Garantía vigente
                              </span>
                            )}
                            {wState === "expired" && (
                              <span className="text-[10px] text-slate-400">Garantía vencida</span>
                            )}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            {/* Pagination Footer */}
            {filteredAndSorted.length > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 bg-slate-50/50 px-4 py-2.5 text-xs">
                <span className="text-[11px] text-slate-500">
                  Página <strong>{safePage}</strong> de <strong>{totalPages}</strong>
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={safePage <= 1}
                    onClick={() => setPage(1)}
                    className="cursor-pointer rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    Primera
                  </button>
                  <button
                    type="button"
                    disabled={safePage <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <ChevronLeft className="h-3.5 w-3.5" /> Anterior
                  </button>
                  <button
                    type="button"
                    disabled={safePage >= totalPages}
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    Siguiente <ChevronRight className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    disabled={safePage >= totalPages}
                    onClick={() => setPage(totalPages)}
                    className="cursor-pointer rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    Última
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Slide-Over Detail Drawer */}
          {(selected || drawerLoading) && (
            <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/35 backdrop-blur-[1px]">
              <div className="flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl">
                {drawerLoading || !selected ? (
                  <div className="flex flex-1 items-center justify-center text-xs text-slate-500">
                    Cargando ficha del activo...
                  </div>
                ) : (
                  <>
                    {/* Drawer Header */}
                    <div className="border-b border-slate-200 bg-slate-50/80 px-5 py-4">
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="rounded-lg bg-indigo-100 px-2 py-0.5 font-mono text-xs font-bold text-indigo-800">
                              # {selected.asset_tag}
                            </span>
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                                selected.status === "activo"
                                  ? "bg-emerald-100 text-emerald-800"
                                  : selected.status === "mantenimiento"
                                  ? "bg-amber-100 text-amber-800"
                                  : "bg-slate-200 text-slate-600"
                              }`}
                            >
                              {selected.status === "mantenimiento"
                                ? "En Reparación"
                                : selected.status}
                            </span>
                            <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-medium text-slate-600 ring-1 ring-slate-200">
                              {selected.asset_type_code}
                            </span>
                            {selected.is_business_service && (
                              <span className="rounded-full bg-violet-100 px-2 py-0.5 text-[10px] font-bold text-violet-800">
                                Servicio de Negocio
                              </span>
                            )}
                          </div>
                          <h3 className="mt-1.5 text-base font-bold text-slate-900">
                            {selected.name}
                          </h3>
                        </div>
                        <button
                          type="button"
                          onClick={() => setSelected(null)}
                          className="cursor-pointer rounded-full p-1.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
                          title="Cerrar panel"
                        >
                          <X className="h-5 w-5" />
                        </button>
                      </div>

                      {/* Drawer Internal Tabs */}
                      <div className="mt-3 flex gap-2">
                        {[
                          { key: "details" as const, label: "Ficha Técnica y ERP" },
                          {
                            key: "relations" as const,
                            label: `Relaciones e Impacto (${
                              selected.outgoing_relations.length +
                              selected.incoming_relations.length
                            })`,
                          },
                          {
                            key: "history" as const,
                            label: `Tickets y Cambios (${
                              selected.linked_tickets.length + selected.change_history.length
                            })`,
                          },
                        ].map((t) => (
                          <button
                            key={t.key}
                            type="button"
                            onClick={() => setDrawerTab(t.key)}
                            className={`cursor-pointer rounded-full px-3 py-1 text-xs font-semibold transition ${
                              drawerTab === t.key
                                ? "bg-slate-900 text-white"
                                : "bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100"
                            }`}
                          >
                            {t.label}
                          </button>
                        ))}
                      </div>
                    </div>

                    {/* Drawer Body */}
                    <div className="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
                      {drawerTab === "details" && (
                        <>
                          {/* Warranty & Service Tag Highlight Card */}
                          <div className="rounded-2xl border border-indigo-200 bg-indigo-50/50 p-3.5">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div>
                                <span className="text-[10px] font-semibold uppercase tracking-wide text-indigo-700">
                                  Serial / Service Tag (Garantía)
                                </span>
                                <div className="mt-0.5 flex items-center gap-2">
                                  <span className="font-mono text-sm font-bold text-slate-900">
                                    {selected.serial_number || "No registrado"}
                                  </span>
                                  {selected.serial_number && (
                                    <button
                                      type="button"
                                      onClick={() => handleCopySerial(selected.serial_number!)}
                                      className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-white px-2.5 py-0.5 text-[10px] font-semibold text-indigo-700 ring-1 ring-indigo-200 hover:bg-indigo-50"
                                    >
                                      <Copy className="h-3 w-3" />
                                      {copiedSerial ? "¡Copiado!" : "Copiar"}
                                    </button>
                                  )}
                                </div>
                              </div>
                              <div className="text-right">
                                <span className="text-[10px] text-slate-500">
                                  Compra: <strong>{formatDateShort(selected.purchase_date)}</strong>
                                </span>
                                <p className="text-[11px] font-semibold text-slate-800">
                                  Fin Garantía:{" "}
                                  <span
                                    className={
                                      getWarrantyState(selected.warranty_expires_at) === "valid"
                                        ? "text-teal-700"
                                        : "text-slate-600"
                                    }
                                  >
                                    {formatDateShort(selected.warranty_expires_at)}
                                  </span>
                                </p>
                              </div>
                            </div>
                          </div>

                          {/* Core Identification & Assignment Grid */}
                          <div className="grid gap-3 rounded-2xl border border-slate-200 bg-slate-50/60 p-4 sm:grid-cols-2">
                            <div>
                              <span className="text-[10px] font-semibold uppercase text-slate-400">
                                MAC Address / Ref. Física
                              </span>
                              <p className="mt-0.5 font-mono font-semibold text-slate-900">
                                {getAttrStr(selected, "mac_address") || "—"}
                              </p>
                            </div>
                            <div>
                              <span className="text-[10px] font-semibold uppercase text-slate-400">
                                Marca / Modelo
                              </span>
                              <p className="mt-0.5 font-semibold text-slate-900">
                                {[getAttrStr(selected, "marca"), getAttrStr(selected, "modelo")]
                                  .filter(Boolean)
                                  .join(" · ") || "—"}
                              </p>
                            </div>
                            <div>
                              <span className="text-[10px] font-semibold uppercase text-slate-400">
                                Asignado a (Active Directory)
                              </span>
                              <p className="mt-0.5 flex items-center gap-1 font-semibold text-slate-900">
                                {selected.owner_name ? (
                                  <>
                                    <UserCheck className="h-3.5 w-3.5 text-sky-600" />
                                    {selected.owner_name}
                                  </>
                                ) : (
                                  <span className="font-normal text-slate-400">
                                    Sin vínculo directo AD
                                  </span>
                                )}
                              </p>
                            </div>
                            <div>
                              <span className="text-[10px] font-semibold uppercase text-slate-400">
                                Responsable ERP (Oracle)
                              </span>
                              <p className="mt-0.5 font-semibold text-slate-900">
                                {getAttrStr(selected, "responsable_oracle") || "—"}
                              </p>
                              {getAttrStr(selected, "owner_email_oracle") && (
                                <p className="text-[10px] text-slate-500">
                                  {getAttrStr(selected, "owner_email_oracle")}
                                </p>
                              )}
                            </div>
                            <div>
                              <span className="text-[10px] font-semibold uppercase text-slate-400">
                                Departamento / Ubicación
                              </span>
                              <p className="mt-0.5 font-semibold text-slate-900">
                                {selected.location || "—"}
                              </p>
                            </div>
                            <div>
                              <span className="text-[10px] font-semibold uppercase text-slate-400">
                                Proveedor / Factura
                              </span>
                              <p className="mt-0.5 font-semibold text-slate-900">
                                {selected.vendor || "—"}
                                {getAttrStr(selected, "factura")
                                  ? ` · Fact. ${getAttrStr(selected, "factura")}`
                                  : ""}
                              </p>
                            </div>
                          </div>

                          {/* ERP Repairs Highlight */}
                          {Number(selected.attributes?.reparaciones_count || 0) > 0 && (
                            <div className="flex items-center justify-between rounded-xl border border-rose-200 bg-rose-50/60 px-3.5 py-2.5 text-rose-900">
                              <div className="flex items-center gap-2">
                                <Wrench className="h-4 w-4 text-rose-600" />
                                <span>
                                  <strong>{String(selected.attributes?.reparaciones_count)}</strong>{" "}
                                  orden(es) de reparación registradas en Oracle ERP
                                </span>
                              </div>
                              <span className="text-[11px] font-semibold">
                                Última:{" "}
                                {formatDateShort(
                                  String(selected.attributes?.ultima_reparacion_fecha || "")
                                )}
                              </span>
                            </div>
                          )}

                          {/* All ERP / Extra Attributes */}
                          {selected.attributes && Object.keys(selected.attributes).length > 0 && (
                            <div className="space-y-2">
                              <p className="font-semibold text-slate-800">
                                Atributos Completos del ERP / CMDB
                              </p>
                              <div className="grid gap-1.5 sm:grid-cols-2">
                                {Object.entries(selected.attributes)
                                  .filter(
                                    ([, v]) =>
                                      v !== null && v !== undefined && String(v).trim() !== ""
                                  )
                                  .map(([k, v]) => (
                                    <div
                                      key={k}
                                      className="flex items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 px-2.5 py-1.5 text-[11px]"
                                    >
                                      <span className="text-slate-500">
                                        {ATTR_LABELS[k] || k}
                                      </span>
                                      <strong className="truncate text-right text-slate-900">
                                        {k.includes("fecha") ? formatDateShort(String(v)) : String(v)}
                                      </strong>
                                    </div>
                                  ))}
                              </div>
                            </div>
                          )}

                          {selected.notes && (
                            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-[11px] text-slate-700">
                              <strong>Notas:</strong> {selected.notes}
                            </div>
                          )}
                        </>
                      )}

                      {drawerTab === "relations" && (
                        <div className="space-y-4">
                          <div className="space-y-1.5 rounded-xl border border-amber-200 bg-amber-50/50 p-3">
                            <div className="flex items-center gap-1.5 font-semibold text-amber-950">
                              <AlertTriangle className="h-4 w-4 text-amber-600" />
                              Análisis de Impacto: {selected.impact.total_impacted_services}{" "}
                              servicio(s) de negocio · {selected.impact.total_impacted_cis} CI(s)
                              afectados
                            </div>
                            {selected.impact.impacted_services.length > 0 && (
                              <div className="flex flex-wrap gap-1.5 pt-1">
                                {selected.impact.impacted_services.map((svc) => (
                                  <span
                                    key={svc.id}
                                    className="rounded-full bg-rose-100 px-2.5 py-0.5 text-[10px] font-bold text-rose-800"
                                  >
                                    Servicio impactado: {svc.name} (salto {svc.depth})
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>

                          <div className="space-y-2">
                            <div className="flex items-center gap-1.5 font-semibold text-slate-800">
                              <GitBranch className="h-3.5 w-3.5 text-violet-600" />
                              Agregar relación con otro CI
                            </div>
                            <div className="flex flex-wrap gap-1.5">
                              <select
                                value={relType}
                                onChange={(e) =>
                                  setRelType(
                                    e.target.value as
                                      | "depende_de"
                                      | "conecta_con"
                                      | "aloja_a"
                                      | "respalda_a"
                                  )
                                }
                                className="rounded-xl border border-slate-200 bg-white px-2.5 py-1 text-[11px]"
                              >
                                <option value="depende_de">Depende de</option>
                                <option value="conecta_con">Conecta con</option>
                                <option value="aloja_a">Aloja a</option>
                                <option value="respalda_a">Respalda a</option>
                              </select>
                              <input
                                value={relSearch}
                                onChange={(e) => setRelSearch(e.target.value)}
                                placeholder="Filtrar CI..."
                                className="w-28 rounded-xl border border-slate-200 px-2.5 py-1 text-[11px]"
                              />
                              <select
                                value={relTargetId}
                                onChange={(e) => setRelTargetId(e.target.value)}
                                className="flex-1 rounded-xl border border-slate-200 bg-white px-2.5 py-1 text-[11px]"
                              >
                                <option value="">Seleccionar CI destino...</option>
                                {relationCandidateAssets.map((a) => (
                                  <option key={a.id} value={a.id}>
                                    {a.asset_tag} — {a.name}
                                  </option>
                                ))}
                              </select>
                              <button
                                type="button"
                                onClick={handleAddRelation}
                                className="cursor-pointer rounded-full bg-slate-900 px-3 py-1 text-[11px] font-semibold text-white"
                              >
                                Relacionar
                              </button>
                            </div>

                            <div className="space-y-1 pt-2">
                              {selected.outgoing_relations.length === 0 &&
                                selected.incoming_relations.length === 0 && (
                                  <p className="text-[11px] text-slate-400">
                                    Sin relaciones configuradas para este CI.
                                  </p>
                                )}
                              {selected.outgoing_relations.map((r) => (
                                <div
                                  key={r.id}
                                  className="flex items-center justify-between rounded-lg bg-slate-50 px-2.5 py-1.5 text-[11px]"
                                >
                                  <span>
                                    Este CI{" "}
                                    <strong>{REL_LABELS[r.relation_type] ?? r.relation_type}</strong>{" "}
                                    <span className="font-mono text-indigo-700">{r.asset_tag}</span>{" "}
                                    ({r.asset_name})
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() => handleDeleteRelation(r.id)}
                                    className="cursor-pointer text-slate-400 hover:text-red-600"
                                  >
                                    <Trash2 className="h-3 w-3" />
                                  </button>
                                </div>
                              ))}
                              {selected.incoming_relations.map((r) => (
                                <div
                                  key={r.id}
                                  className="flex items-center justify-between rounded-lg bg-violet-50/50 px-2.5 py-1.5 text-[11px]"
                                >
                                  <span>
                                    <span className="font-mono text-indigo-700">{r.asset_tag}</span>{" "}
                                    ({r.asset_name}){" "}
                                    <strong>{REL_LABELS[r.relation_type] ?? r.relation_type}</strong>{" "}
                                    este CI
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() => handleDeleteRelation(r.id)}
                                    className="cursor-pointer text-slate-400 hover:text-red-600"
                                  >
                                    <Trash2 className="h-3 w-3" />
                                  </button>
                                </div>
                              ))}
                            </div>
                          </div>
                        </div>
                      )}

                      {drawerTab === "history" && (
                        <div className="space-y-4">
                          <div>
                            <p className="mb-2 font-semibold text-slate-800">
                              Tickets Vinculados ({selected.linked_tickets.length})
                            </p>
                            {selected.linked_tickets.length === 0 ? (
                              <p className="rounded-xl border border-slate-100 bg-slate-50 p-3 text-[11px] text-slate-400">
                                Sin incidentes ni solicitudes vinculadas a este activo.
                              </p>
                            ) : (
                              <div className="space-y-1.5">
                                {selected.linked_tickets.map((t) => (
                                  <div
                                    key={t.id}
                                    className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-2 text-[11px]"
                                  >
                                    <strong className="font-mono text-violet-700">
                                      {t.ticket_number}
                                    </strong>{" "}
                                    {t.title}{" "}
                                    <span className="ml-1 rounded-full bg-white px-2 py-0.5 text-[10px] uppercase text-slate-500">
                                      {t.status_code}
                                    </span>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>

                          <div>
                            <p className="mb-2 font-semibold text-slate-800">
                              Historial de Cambios CAB ({selected.change_history.length})
                            </p>
                            {selected.change_history.length === 0 ? (
                              <p className="rounded-xl border border-slate-100 bg-slate-50 p-3 text-[11px] text-slate-400">
                                Sin cambios registrados para este activo.
                              </p>
                            ) : (
                              <div className="space-y-1.5">
                                {selected.change_history.map((c) => (
                                  <div
                                    key={c.id}
                                    className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-2 text-[11px]"
                                  >
                                    <strong className="font-mono text-violet-700">
                                      {c.change_number}
                                    </strong>{" "}
                                    {c.title}{" "}
                                    <span className="ml-1 rounded-full bg-white px-2 py-0.5 text-[10px] uppercase text-slate-500">
                                      {c.status}
                                    </span>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  </>
                )}
              </div>
            </div>
          )}
        </>
      )}

      {tab === "licenses" && (
        <div className="space-y-4">
          <div className="space-y-2 rounded-2xl border border-slate-200 bg-white p-4 text-xs">
            <h3 className="font-semibold text-slate-800">Registrar Pool de Licencias</h3>
            <div className="grid gap-2 md:grid-cols-5">
              <input
                value={lName}
                onChange={(e) => setLName(e.target.value)}
                placeholder="Nombre (ej. Microsoft 365 E3) *"
                className="rounded-xl border border-slate-200 px-3 py-1.5 md:col-span-2"
              />
              <input
                value={lVendor}
                onChange={(e) => setLVendor(e.target.value)}
                placeholder="Fabricante"
                className="rounded-xl border border-slate-200 px-3 py-1.5"
              />
              <input
                type="number"
                min={1}
                value={lSeats}
                onChange={(e) => setLSeats(e.target.value)}
                placeholder="Asientos"
                className="rounded-xl border border-slate-200 px-3 py-1.5"
              />
              <input
                type="date"
                value={lExpires}
                onChange={(e) => setLExpires(e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-1.5"
                title="Fecha de vencimiento"
              />
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <select
                value={lAssetId}
                onChange={(e) => setLAssetId(e.target.value)}
                className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
              >
                <option value="">Activo CMDB asociado (opcional)</option>
                {assets.slice(0, 150).map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.asset_tag} — {a.name}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={handleCreateLicense}
                className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 font-semibold text-white"
              >
                Agregar Licencia
              </button>
            </div>
          </div>

          <div className="space-y-3">
            {licenses.length === 0 ? (
              <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-400">
                <Database className="mx-auto mb-2 h-6 w-6 text-slate-300" />
                No hay pools de licencias registrados aún.
              </div>
            ) : (
              licenses.map((lic) => (
                <div
                  key={lic.id}
                  className="space-y-2 rounded-2xl border border-slate-200 bg-white p-4 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <span className="font-bold text-slate-900">{lic.name}</span>
                      {lic.vendor && <span className="ml-2 text-slate-500">· {lic.vendor}</span>}
                      <span
                        className={`ml-2 rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                          lic.status === "vencida"
                            ? "bg-red-100 text-red-800"
                            : lic.status === "por_vencer"
                            ? "bg-amber-100 text-amber-800"
                            : "bg-emerald-100 text-emerald-800"
                        }`}
                      >
                        {lic.status}
                      </span>
                    </div>
                    <span className="font-semibold text-violet-700">
                      Asientos: {lic.used_seats} / {lic.total_seats} ({lic.available_seats}{" "}
                      disponibles)
                    </span>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <select
                      value={assignUserId}
                      onChange={(e) => setAssignUserId(e.target.value)}
                      className="rounded-xl border border-slate-200 bg-white px-2.5 py-1 text-[11px]"
                    >
                      <option value="">Asignar asiento a usuario...</option>
                      {users.map((u) => (
                        <option key={u.id} value={u.id}>
                          {u.display_name}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      onClick={() => handleAssignSeat(lic.id)}
                      className="cursor-pointer rounded-full bg-slate-900 px-3 py-1 text-[11px] font-semibold text-white"
                    >
                      Asignar asiento
                    </button>
                  </div>

                  {lic.assignments.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {lic.assignments.map((a) => (
                        <span
                          key={a.id}
                          className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] text-slate-700"
                        >
                          {a.user_name || a.asset_tag}
                          <button
                            type="button"
                            onClick={() => handleReleaseSeat(lic.id, a.id)}
                            className="cursor-pointer text-slate-400 hover:text-red-600"
                            title="Liberar asiento"
                          >
                            ×
                          </button>
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
