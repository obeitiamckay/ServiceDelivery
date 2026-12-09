import { useEffect, useState } from "react";
import {
  CheckCircle2,
  GitFork,
  Network,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import { apiFetch } from "../../lib/api";

interface GroupMember {
  user_id: string;
  upn: string;
  display_name: string;
  is_lead: boolean;
}

interface SupportGroupItem {
  id: string;
  code: string;
  name: string;
  description: string | null;
  support_level: "L1" | "L2" | "L3";
  assignment_mode: "manual" | "round_robin" | "least_loaded";
  supervisor_user_id?: string | null;
  ad_group_dn?: string | null;
  ad_group_name?: string | null;
  members: GroupMember[];
}

interface SearchUserResult {
  id: string;
  upn: string;
  display_name: string;
  email: string;
  department: string | null;
  roles: string[];
}

interface AdDomainOption {
  id: string;
  domain_name: string;
}

interface AdSecurityGroupOption {
  dn: string;
  cn: string;
  description: string | null;
}

interface DetailedUser {
  id: string;
  upn: string;
  display_name: string;
  email: string | null;
  department: string | null;
  is_vip?: boolean;
  is_active: boolean;
  roles: Array<{ assignment_id: string; role_id: string; role_code: string; role_name: string }>;
  groups: Array<{ group_id: string; group_name: string; is_lead: boolean }>;
}

interface RoleOption {
  id: string;
  code: string;
  name: string;
}

interface CategoryOption {
  id: string;
  name: string;
  parent_id: string | null;
}

interface ServiceItemOption {
  id: string;
  name: string;
}

interface AssignmentRuleItem {
  id: string;
  name: string;
  description: string | null;
  apply_order: number;
  is_active: boolean;
  match_ticket_types: string[];
  match_category_ids: string[];
  match_service_item_ids: string[];
  match_locations: string[];
  match_departments: string[];
  match_requester_ids: string[];
  match_vip_only: boolean;
  target_group_id: string | null;
  target_group_name: string | null;
  target_assignee_id: string | null;
  target_assignee_name: string | null;
  assignment_mode_override: "manual" | "round_robin" | "least_loaded" | null;
  auto_transition_on_assign: boolean;
}

interface GroupsAgentsEditorProps {
  catalogId: string;
  token: string;
  onChanged?: () => void;
}

const MODE_LABELS: Record<string, string> = {
  manual: "Manual",
  round_robin: "Round-Robin",
  least_loaded: "Menor carga",
};

export function GroupsAgentsEditor({ catalogId, token, onChanged }: GroupsAgentsEditorProps) {
  const [groups, setGroups] = useState<SupportGroupItem[]>([]);
  const [users, setUsers] = useState<DetailedUser[]>([]);
  const [roles, setRoles] = useState<RoleOption[]>([]);
  const [categories, setCategories] = useState<CategoryOption[]>([]);
  const [services, setServices] = useState<ServiceItemOption[]>([]);
  const [rules, setRules] = useState<AssignmentRuleItem[]>([]);
  const [adDomains, setAdDomains] = useState<AdDomainOption[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Scalable remote member search per group (handles 10,000+ AD accounts)
  const [activeSearchGroupId, setActiveSearchGroupId] = useState<string | null>(null);
  const [memberSearchQuery, setMemberSearchQuery] = useState("");
  const [memberSearchOnlyAgents, setMemberSearchOnlyAgents] = useState(true);
  const [memberSearchResults, setMemberSearchResults] = useState<SearchUserResult[]>([]);
  const [memberSearchTotal, setMemberSearchTotal] = useState(0);
  const [memberSearchLoading, setMemberSearchLoading] = useState(false);

  // AD Security Group linking & read-only sync per support group
  const [adPickerGroupId, setAdPickerGroupId] = useState<string | null>(null);
  const [adGroupQuery, setAdGroupQuery] = useState("");
  const [adGroupResults, setAdGroupResults] = useState<AdSecurityGroupOption[]>([]);
  const [adSearching, setAdSearching] = useState(false);
  const [syncingGroupId, setSyncingGroupId] = useState<string | null>(null);

  // Directory / Agents bottom list filter
  const [dirQuery, setDirQuery] = useState("");
  const [dirOnlyAgents, setDirOnlyAgents] = useState(true);

  // New group
  const [gCode, setGCode] = useState("");
  const [gName, setGName] = useState("");
  const [gLevel, setGLevel] = useState<"L1" | "L2" | "L3">("L1");
  const [gMode, setGMode] = useState<"manual" | "round_robin" | "least_loaded">("manual");

  // New agent
  const [uUpn, setUUpn] = useState("");
  const [uName, setUName] = useState("");
  const [uPass, setUPass] = useState("");
  const [uDept, setUDept] = useState("");
  const [uRoleId, setURoleId] = useState("");
  const [uGroupId, setUGroupId] = useState("");

  // New assignment business rule (Phase 3)
  const [rName, setRName] = useState("");
  const [rOrder, setROrder] = useState("10");
  const [rTicketType, setRTicketType] = useState("");
  const [rCategoryId, setRCategoryId] = useState("");
  const [rServiceId, setRServiceId] = useState("");
  const [rLocations, setRLocations] = useState("");
  const [rDepartments, setRDepartments] = useState("");
  const [rRequesterId, setRRequesterId] = useState("");
  const [rVipOnly, setRVipOnly] = useState(false);
  const [rTargetGroupId, setRTargetGroupId] = useState("");
  const [rTargetAssigneeId, setRTargetAssigneeId] = useState("");
  const [rModeOverride, setRModeOverride] = useState<"" | "manual" | "round_robin" | "least_loaded">(
    ""
  );
  const [rAutoTransition, setRAutoTransition] = useState(false);

  const loadAll = async () => {
    if (!catalogId) return;
    try {
      const [gRows, uRows, rRows, cRows, sRows, arRows, adRows] = await Promise.all([
        apiFetch<SupportGroupItem[]>(`/api/v1/catalogs/${catalogId}/groups`, token),
        apiFetch<DetailedUser[]>(`/api/v1/rbac/users/detailed?catalog_id=${catalogId}`, token),
        apiFetch<RoleOption[]>("/api/v1/rbac/roles", token),
        apiFetch<CategoryOption[]>(`/api/v1/catalogs/${catalogId}/categories`, token).catch(
          () => []
        ),
        apiFetch<ServiceItemOption[]>(`/api/v1/catalogs/${catalogId}/items`, token).catch(() => []),
        apiFetch<AssignmentRuleItem[]>(
          `/api/v1/catalogs/${catalogId}/assignment-rules`,
          token
        ).catch(() => []),
        apiFetch<AdDomainOption[]>("/api/v1/ad/domains", token).catch(() => []),
      ]);
      setGroups(gRows);
      setUsers(uRows);
      setRoles(rRows);
      setCategories(cRows);
      setServices(sRows);
      setRules(arRows);
      setAdDomains(adRows);
      if (!uRoleId && rRows.length > 0) {
        const tech = rRows.find((r) => r.code === "technician") || rRows[0];
        setURoleId(tech.id);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando grupos y agentes");
    }
  };

  useEffect(() => {
    loadAll();
  }, [catalogId, token]);

  useEffect(() => {
    if (!activeSearchGroupId) return;
    const timer = window.setTimeout(() => {
      setMemberSearchLoading(true);
      const params = new URLSearchParams({
        q: memberSearchQuery.trim(),
        catalog_id: catalogId,
        only_agents: String(memberSearchOnlyAgents),
        limit: "20",
      });
      apiFetch<{ total: number; items: SearchUserResult[] }>(
        `/api/v1/rbac/users/search?${params.toString()}`,
        token
      )
        .then((res) => {
          setMemberSearchResults(res.items || []);
          setMemberSearchTotal(res.total || 0);
        })
        .catch(() => {
          setMemberSearchResults([]);
          setMemberSearchTotal(0);
        })
        .finally(() => setMemberSearchLoading(false));
    }, 220);
    return () => window.clearTimeout(timer);
  }, [activeSearchGroupId, memberSearchQuery, memberSearchOnlyAgents, catalogId, token]);

  const handleSearchAdGroups = async () => {
    const domId = adDomains[0]?.id;
    if (!domId) return;
    setAdSearching(true);
    setError(null);
    try {
      const rows = await apiFetch<AdSecurityGroupOption[]>(
        `/api/v1/ad/domains/${domId}/groups?q=${encodeURIComponent(adGroupQuery.trim())}&limit=30`,
        token
      );
      setAdGroupResults(rows);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error buscando grupos de seguridad en AD");
    } finally {
      setAdSearching(false);
    }
  };

  const handleBindAdGroup = async (groupId: string, adGroup: AdSecurityGroupOption) => {
    await handleUpdateGroupField(groupId, {
      ad_group_dn: adGroup.dn,
      ad_group_name: adGroup.cn,
    });
    setAdPickerGroupId(null);
    setAdGroupResults([]);
    setAdGroupQuery("");
  };

  const handleSyncGroupFromAd = async (grp: SupportGroupItem) => {
    setSyncingGroupId(grp.id);
    setError(null);
    setMsg(null);
    try {
      const res = await apiFetch<{ synced_count: number; warnings?: string[] }>(
        `/api/v1/catalogs/${catalogId}/groups/${grp.id}/sync-ad-members`,
        token,
        { method: "POST" }
      );
      await loadAll();
      setMsg(
        `Cola '${grp.name}' sincronizada desde AD (${res.synced_count} agentes).` +
          (res.warnings?.length ? ` Avisos: ${res.warnings.join("; ")}` : "")
      );
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error sincronizando cola desde AD");
    } finally {
      setSyncingGroupId(null);
    }
  };

  const applyDefaults = async () => {
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/groups/apply-defaults`, token, {
        method: "POST",
      });
      await loadAll();
      setMsg("Grupos base (Mesa de Ayuda, Infraestructura, Redes) creados.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error aplicando grupos base");
    }
  };

  const handleCreateGroup = async () => {
    if (!gName.trim()) return;
    setError(null);
    setMsg(null);
    const computedCode =
      (gCode.trim() || gName.trim())
        .toLowerCase()
        .normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "")
        .replace(/[^a-z0-9]+/g, "_")
        .replace(/^_|_$/g, "") || "grupo_soporte";
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/groups`, token, {
        method: "POST",
        body: JSON.stringify({
          code: computedCode,
          name: gName.trim(),
          support_level: gLevel,
          assignment_mode: gMode,
        }),
      });
      setGCode("");
      setGName("");
      await loadAll();
      setMsg("Grupo de soporte creado.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando grupo");
    }
  };

  const handleUpdateGroupField = async (
    groupId: string,
    patch: Partial<{
      assignment_mode: "manual" | "round_robin" | "least_loaded";
      support_level: "L1" | "L2" | "L3";
      supervisor_user_id: string | null;
      ad_group_dn: string | null;
      ad_group_name: string | null;
    }>
  ) => {
    setError(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/groups/${groupId}`, token, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      await loadAll();
      setMsg("Configuración de cola actualizada.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando grupo");
    }
  };

  const handleDeleteGroup = async (groupId: string) => {
    setError(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/groups/${groupId}`, token, {
        method: "DELETE",
      });
      await loadAll();
      setMsg("Grupo eliminado.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando grupo");
    }
  };

  const handleToggleMember = async (grp: SupportGroupItem, userId: string) => {
    const exists = grp.members.some((m) => m.user_id === userId);
    const nextMembers = exists
      ? grp.members
          .filter((m) => m.user_id !== userId)
          .map((m) => ({ user_id: m.user_id, is_lead: m.is_lead }))
      : [
          ...grp.members.map((m) => ({ user_id: m.user_id, is_lead: m.is_lead })),
          { user_id: userId, is_lead: false },
        ];
    try {
      await apiFetch(`/api/v1/groups/${grp.id}/members`, token, {
        method: "PUT",
        body: JSON.stringify({ members: nextMembers }),
      });
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando membresía");
    }
  };

  const handleCreateAgent = async () => {
    if (!uUpn.trim() || !uName.trim() || uPass.length < 8) {
      setError("Completa UPN/correo, nombre y contraseña (mínimo 8 caracteres).");
      return;
    }
    setError(null);
    setMsg(null);
    try {
      await apiFetch("/api/v1/rbac/users", token, {
        method: "POST",
        body: JSON.stringify({
          upn: uUpn.trim(),
          display_name: uName.trim(),
          password: uPass,
          department: uDept.trim() || null,
          role_id: uRoleId || null,
          catalog_id: catalogId,
          group_ids: uGroupId ? [uGroupId] : [],
        }),
      });
      setUUpn("");
      setUName("");
      setUPass("");
      setUDept("");
      await loadAll();
      setMsg("Agente dado de alta correctamente.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando agente");
    }
  };

  const handleToggleVip = async (u: DetailedUser) => {
    setError(null);
    try {
      await apiFetch(`/api/v1/rbac/users/${u.id}`, token, {
        method: "PATCH",
        body: JSON.stringify({ is_vip: !u.is_vip }),
      });
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando estado VIP");
    }
  };

  const handleCreateRule = async () => {
    if (!rName.trim()) {
      setError("Ingresa un nombre para la regla de asignación.");
      return;
    }
    if (!rTargetGroupId && !rTargetAssigneeId) {
      setError("Selecciona al menos un grupo destino o un agente destino.");
      return;
    }
    setError(null);
    setMsg(null);
    const splitCsv = (val: string) =>
      val
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/assignment-rules`, token, {
        method: "POST",
        body: JSON.stringify({
          name: rName.trim(),
          apply_order: Number(rOrder) || 100,
          match_ticket_types: rTicketType ? [rTicketType] : [],
          match_category_ids: rCategoryId ? [rCategoryId] : [],
          match_service_item_ids: rServiceId ? [rServiceId] : [],
          match_locations: splitCsv(rLocations),
          match_departments: splitCsv(rDepartments),
          match_requester_ids: rRequesterId ? [rRequesterId] : [],
          match_vip_only: rVipOnly,
          target_group_id: rTargetGroupId || null,
          target_assignee_id: rTargetAssigneeId || null,
          assignment_mode_override: rModeOverride || null,
          auto_transition_on_assign: rAutoTransition,
        }),
      });
      setRName("");
      setRCategoryId("");
      setRServiceId("");
      setRLocations("");
      setRDepartments("");
      setRRequesterId("");
      setRVipOnly(false);
      setRTargetAssigneeId("");
      setRModeOverride("");
      setRAutoTransition(false);
      await loadAll();
      setMsg("Regla de asignación creada correctamente.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando regla de asignación");
    }
  };

  const handleToggleRuleActive = async (rule: AssignmentRuleItem) => {
    setError(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/assignment-rules/${rule.id}`, token, {
        method: "PATCH",
        body: JSON.stringify({ is_active: !rule.is_active }),
      });
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando regla");
    }
  };

  const handleDeleteRule = async (ruleId: string) => {
    setError(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/assignment-rules/${ruleId}`, token, {
        method: "DELETE",
      });
      await loadAll();
      setMsg("Regla de asignación eliminada.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando regla");
    }
  };

  const catNameMap = new Map(categories.map((c) => [c.id, c.name]));
  const svcNameMap = new Map(services.map((s) => [s.id, s.name]));
  const userNameMap = new Map(users.map((u) => [u.id, u.display_name]));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Users className="h-5 w-5 text-violet-600" />
          <h3 className="text-base font-semibold text-slate-900">
            Grupos de Soporte (Colas), Agentes y Reglas de Asignación
          </h3>
        </div>
        <button
          type="button"
          onClick={applyDefaults}
          className="flex cursor-pointer items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-4 py-1.5 text-xs font-semibold text-violet-800 hover:bg-violet-100"
        >
          <Sparkles className="h-3.5 w-3.5" /> Crear grupos base (Mesa, Infra, Redes)
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
          {error}
        </div>
      )}
      {msg && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-800">
          <CheckCircle2 className="h-4 w-4" /> {msg}
        </div>
      )}

      {/* Groups creation & list */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <h4 className="mb-3 text-xs font-semibold text-slate-800">
          Colas / Grupos de Soporte (estrategia configurable por cola)
        </h4>
        <div className="mb-4 grid gap-2 md:grid-cols-5">
          <input
            value={gName}
            onChange={(e) => setGName(e.target.value)}
            placeholder="Nombre (ej. Mesa de Ayuda)"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs md:col-span-2"
          />
          <input
            value={gCode}
            onChange={(e) => setGCode(e.target.value)}
            placeholder="Código (opcional)"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-mono"
          />
          <div className="flex gap-1.5">
            <select
              value={gLevel}
              onChange={(e) => setGLevel(e.target.value as "L1" | "L2" | "L3")}
              className="w-20 rounded-xl border border-slate-200 bg-white px-2 py-1.5 text-xs"
            >
              <option value="L1">L1</option>
              <option value="L2">L2</option>
              <option value="L3">L3</option>
            </select>
            <select
              value={gMode}
              onChange={(e) =>
                setGMode(e.target.value as "manual" | "round_robin" | "least_loaded")
              }
              className="flex-1 rounded-xl border border-slate-200 bg-white px-2 py-1.5 text-xs"
            >
              <option value="manual">Manual</option>
              <option value="round_robin">Round-Robin</option>
              <option value="least_loaded">Menor carga</option>
            </select>
          </div>
          <button
            type="button"
            onClick={handleCreateGroup}
            className="flex cursor-pointer items-center justify-center gap-1 rounded-xl bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" /> Crear grupo
          </button>
        </div>

        <div className="space-y-3">
          {groups.map((grp) => (
            <div key={grp.id} className="rounded-xl border border-slate-200 bg-slate-50/50 p-3">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={grp.support_level}
                    onChange={(e) =>
                      handleUpdateGroupField(grp.id, {
                        support_level: e.target.value as "L1" | "L2" | "L3",
                      })
                    }
                    className="rounded bg-violet-100 px-1.5 py-0.5 text-[10px] font-bold text-violet-800"
                    title="Nivel de soporte"
                  >
                    <option value="L1">L1</option>
                    <option value="L2">L2</option>
                    <option value="L3">L3</option>
                  </select>
                  <span className="text-xs font-semibold text-slate-900">{grp.name}</span>
                  <select
                    value={grp.assignment_mode}
                    onChange={(e) =>
                      handleUpdateGroupField(grp.id, {
                        assignment_mode: e.target.value as
                          | "manual"
                          | "round_robin"
                          | "least_loaded",
                      })
                    }
                    className="rounded-full border border-slate-200 bg-white px-2.5 py-0.5 text-[10px] font-medium text-slate-700"
                    title="Estrategia de asignación automática de la cola"
                  >
                    <option value="manual">Asignación: Manual</option>
                    <option value="round_robin">Asignación: Round-Robin</option>
                    <option value="least_loaded">Asignación: Menor carga</option>
                  </select>
                  <select
                    value={grp.supervisor_user_id ?? ""}
                    onChange={(e) =>
                      handleUpdateGroupField(grp.id, {
                        supervisor_user_id: e.target.value || null,
                      })
                    }
                    className="rounded-full border border-slate-200 bg-white px-2.5 py-0.5 text-[10px] text-slate-600"
                    title="Supervisor del grupo"
                  >
                    <option value="">Supervisor: ninguno</option>
                    {users
                      .filter((u) =>
                        u.roles.some((r) =>
                          ["admin_global", "supervisor", "technician"].includes(r.role_code)
                        )
                      )
                      .map((u) => (
                        <option key={u.id} value={u.id}>
                          Sup: {u.display_name}
                        </option>
                      ))}
                  </select>
                </div>
                <button
                  type="button"
                  onClick={() => handleDeleteGroup(grp.id)}
                  className="cursor-pointer rounded p-1 text-slate-400 hover:text-red-600"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>

              {/* AD Security Group link + 1-click Read-Only Sync */}
              <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200/80 bg-white px-2.5 py-1.5 text-[11px]">
                <div className="flex items-center gap-1.5 text-slate-600">
                  <Network className="h-3.5 w-3.5 text-violet-600" />
                  {grp.ad_group_dn ? (
                    <span>
                      Grupo AD:{" "}
                      <strong className="text-slate-900">
                        {grp.ad_group_name || grp.ad_group_dn}
                      </strong>
                    </span>
                  ) : (
                    <span className="text-slate-400">Sin grupo de seguridad AD vinculado</span>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  {adDomains.length > 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        setAdPickerGroupId(adPickerGroupId === grp.id ? null : grp.id);
                        setAdGroupResults([]);
                      }}
                      className="cursor-pointer rounded-full border border-slate-200 px-2.5 py-0.5 text-[10px] font-medium text-slate-700 hover:bg-slate-50"
                    >
                      {grp.ad_group_dn ? "Cambiar grupo AD" : "Vincular grupo AD"}
                    </button>
                  )}
                  {grp.ad_group_dn && (
                    <button
                      type="button"
                      disabled={syncingGroupId === grp.id}
                      onClick={() => handleSyncGroupFromAd(grp)}
                      className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-violet-600 px-2.5 py-0.5 text-[10px] font-semibold text-white hover:bg-violet-700 disabled:opacity-50"
                    >
                      <RefreshCw
                        className={`h-3 w-3 ${syncingGroupId === grp.id ? "animate-spin" : ""}`}
                      />
                      Sincronizar desde Grupo de Seguridad AD
                    </button>
                  )}
                </div>
              </div>

              {adPickerGroupId === grp.id && (
                <div className="mb-2.5 space-y-2 rounded-lg border border-violet-200 bg-violet-50/40 p-2.5 text-xs">
                  <div className="flex gap-1.5">
                    <input
                      value={adGroupQuery}
                      onChange={(e) => setAdGroupQuery(e.target.value)}
                      onKeyDown={(e) => e.key === "Enter" && handleSearchAdGroups()}
                      placeholder="Buscar grupo de seguridad en AD (solo lectura)..."
                      className="flex-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs"
                    />
                    <button
                      type="button"
                      disabled={adSearching}
                      onClick={handleSearchAdGroups}
                      className="cursor-pointer rounded-lg bg-slate-900 px-3 py-1 text-[11px] font-semibold text-white"
                    >
                      {adSearching ? "Buscando..." : "Buscar AD"}
                    </button>
                  </div>
                  {adGroupResults.length > 0 && (
                    <div className="max-h-36 space-y-1 overflow-y-auto rounded-lg border border-slate-200 bg-white p-1.5">
                      {adGroupResults.map((ag) => (
                        <button
                          key={ag.dn}
                          type="button"
                          onClick={() => handleBindAdGroup(grp.id, ag)}
                          className="flex w-full cursor-pointer items-center justify-between rounded px-2 py-1 text-left text-[11px] hover:bg-violet-50"
                        >
                          <span className="font-semibold text-slate-800">{ag.cn}</span>
                          <span className="ml-2 truncate text-[10px] text-slate-400">{ag.dn}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Current Members ONLY (clean removable chips) */}
              <div className="mb-2 flex flex-wrap items-center gap-1.5">
                {grp.members.length === 0 ? (
                  <span className="text-[11px] text-slate-400">
                    Sin agentes asignados a esta cola todavía.
                  </span>
                ) : (
                  grp.members.map((m) => (
                    <span
                      key={m.user_id}
                      className="inline-flex items-center gap-1 rounded-full bg-violet-600 px-2.5 py-1 text-[11px] font-medium text-white"
                    >
                      {m.display_name}
                      <button
                        type="button"
                        title="Quitar de la cola"
                        onClick={() => handleToggleMember(grp, m.user_id)}
                        className="cursor-pointer rounded-full p-0.5 hover:bg-violet-800"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  ))
                )}
                <button
                  type="button"
                  onClick={() => {
                    if (activeSearchGroupId === grp.id) {
                      setActiveSearchGroupId(null);
                    } else {
                      setActiveSearchGroupId(grp.id);
                      setMemberSearchQuery("");
                    }
                  }}
                  className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-violet-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-violet-700 hover:bg-violet-50"
                >
                  <Plus className="h-3 w-3" />
                  {activeSearchGroupId === grp.id ? "Cerrar buscador" : "Agregar miembro"}
                </button>
              </div>

              {/* Remote Server-Side Autocomplete Search (10,000+ AD accounts ready) */}
              {activeSearchGroupId === grp.id && (
                <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="flex flex-1 items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1.5">
                      <Search className="h-3.5 w-3.5 text-slate-400" />
                      <input
                        value={memberSearchQuery}
                        onChange={(e) => setMemberSearchQuery(e.target.value)}
                        placeholder="Buscar por nombre, correo o departamento..."
                        className="w-full text-xs outline-none"
                        autoFocus
                      />
                    </div>
                    <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-700">
                      <input
                        type="checkbox"
                        checked={memberSearchOnlyAgents}
                        onChange={(e) => setMemberSearchOnlyAgents(e.target.checked)}
                      />
                      Solo agentes
                    </label>
                    <button
                      type="button"
                      onClick={() => setMemberSearchOnlyAgents(false)}
                      className={`cursor-pointer rounded-full px-2.5 py-1 text-[10px] font-semibold ${
                        !memberSearchOnlyAgents
                          ? "bg-violet-100 text-violet-800"
                          : "border border-slate-200 text-slate-600 hover:bg-slate-50"
                      }`}
                    >
                      Buscar en todo AD
                    </button>
                  </div>
                  <p className="text-[10px] text-slate-400">
                    {memberSearchLoading
                      ? "Buscando en servidor..."
                      : `Mostrando ${memberSearchResults.length} de ${memberSearchTotal} coincidencias`}
                  </p>
                  <div className="max-h-44 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-100">
                    {memberSearchResults.length === 0 ? (
                      <p className="p-2.5 text-center text-[11px] text-slate-400">
                        Sin resultados. Prueba otro nombre o cambia a &ldquo;Buscar en todo AD&rdquo;.
                      </p>
                    ) : (
                      memberSearchResults.map((u) => {
                        const already = grp.members.some((m) => m.user_id === u.id);
                        return (
                          <div
                            key={u.id}
                            className="flex items-center justify-between gap-2 px-2.5 py-1.5 text-xs hover:bg-slate-50"
                          >
                            <div className="min-w-0">
                              <p className="truncate font-semibold text-slate-800">
                                {u.display_name}
                              </p>
                              <p className="truncate text-[10px] text-slate-500">
                                {u.email}
                                {u.department ? ` · ${u.department}` : ""}
                              </p>
                            </div>
                            <button
                              type="button"
                              disabled={already}
                              onClick={() => handleToggleMember(grp, u.id)}
                              className={`shrink-0 cursor-pointer rounded-full px-3 py-1 text-[10px] font-semibold ${
                                already
                                  ? "bg-emerald-50 text-emerald-700"
                                  : "bg-slate-900 text-white hover:bg-violet-700"
                              }`}
                            >
                              {already ? "Ya es miembro" : "+ Agregar"}
                            </button>
                          </div>
                        );
                      })
                    )}
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      </div>

      {/* Business Assignment Rules (Phase 3) */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <div className="mb-3 flex items-center gap-2">
          <GitFork className="h-4 w-4 text-violet-600" />
          <h4 className="text-xs font-semibold text-slate-800">
            Reglas de Negocio de Asignación Automática ({rules.length})
          </h4>
        </div>
        <p className="mb-3 text-[11px] text-slate-500">
          Se evalúan por orden numérico ascendente al crear un ticket. Si coinciden todas las
          condiciones definidas, el ticket se enruta al grupo/agente y aplica su estrategia
          (Round-Robin, Menor carga o Manual).
        </p>

        <div className="mb-4 space-y-2 rounded-xl border border-slate-200 bg-slate-50/60 p-3">
          <div className="grid gap-2 md:grid-cols-4">
            <input
              value={rName}
              onChange={(e) => setRName(e.target.value)}
              placeholder="Nombre de la regla (ej. Red -> Redes L2)"
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs md:col-span-2"
            />
            <input
              type="number"
              value={rOrder}
              onChange={(e) => setROrder(e.target.value)}
              placeholder="Orden (10)"
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
              title="Prioridad de evaluación (menor = primero)"
            />
            <select
              value={rTicketType}
              onChange={(e) => setRTicketType(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">Cualquier tipo</option>
              <option value="incidente">Solo Incidentes</option>
              <option value="solicitud">Solo Solicitudes</option>
            </select>
          </div>

          <div className="grid gap-2 md:grid-cols-3">
            <select
              value={rCategoryId}
              onChange={(e) => setRCategoryId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">Categoría: cualquiera</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.parent_id ? `↳ ${c.name}` : c.name}
                </option>
              ))}
            </select>
            <select
              value={rServiceId}
              onChange={(e) => setRServiceId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">Servicio del catálogo: cualquiera</option>
              {services.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
            <select
              value={rRequesterId}
              onChange={(e) => setRRequesterId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">Solicitante: cualquiera</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.display_name} ({u.upn})
                </option>
              ))}
            </select>
          </div>

          <div className="grid gap-2 md:grid-cols-2">
            <input
              value={rLocations}
              onChange={(e) => setRLocations(e.target.value)}
              placeholder="Sitios / Ubicaciones (separadas por coma, ej. Panamá, Colón)"
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
            />
            <input
              value={rDepartments}
              onChange={(e) => setRDepartments(e.target.value)}
              placeholder="Departamentos (separados por coma, ej. Finanzas, Ventas)"
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
            />
          </div>

          <div className="grid gap-2 md:grid-cols-3">
            <select
              value={rTargetGroupId}
              onChange={(e) => setRTargetGroupId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">→ Grupo destino...</option>
              {groups.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name} ({g.support_level} · {MODE_LABELS[g.assignment_mode]})
                </option>
              ))}
            </select>
            <select
              value={rTargetAssigneeId}
              onChange={(e) => setRTargetAssigneeId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">→ Agente directo (opcional)...</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.display_name}
                </option>
              ))}
            </select>
            <select
              value={rModeOverride}
              onChange={(e) =>
                setRModeOverride(
                  e.target.value as "" | "manual" | "round_robin" | "least_loaded"
                )
              }
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">Modo: heredar del grupo</option>
              <option value="round_robin">Forzar Round-Robin</option>
              <option value="least_loaded">Forzar Menor carga</option>
              <option value="manual">Forzar Manual</option>
            </select>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <div className="flex flex-wrap items-center gap-4 text-[11px] text-slate-700">
              <label className="flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={rVipOnly}
                  onChange={(e) => setRVipOnly(e.target.checked)}
                />
                Solo solicitantes VIP
              </label>
              <label className="flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={rAutoTransition}
                  onChange={(e) => setRAutoTransition(e.target.checked)}
                />
                Pasar automáticamente a &quot;En progreso&quot; al asignar
              </label>
            </div>
            <button
              type="button"
              onClick={handleCreateRule}
              className="flex cursor-pointer items-center gap-1 rounded-full bg-violet-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-violet-700"
            >
              <Plus className="h-3.5 w-3.5" /> Agregar regla
            </button>
          </div>
        </div>

        {rules.length === 0 ? (
          <p className="text-[11px] text-slate-400">
            Sin reglas configuradas. Los tickets nuevos quedarán disponibles para triage manual o
            por cola seleccionada.
          </p>
        ) : (
          <div className="space-y-2">
            {rules.map((rule) => (
              <div
                key={rule.id}
                className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-2.5 text-xs ${
                  rule.is_active
                    ? "border-slate-200 bg-white"
                    : "border-slate-100 bg-slate-50 opacity-60"
                }`}
              >
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                      #{rule.apply_order}
                    </span>
                    <span className="font-semibold text-slate-900">{rule.name}</span>
                    {rule.match_vip_only && (
                      <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800">
                        ★ VIP
                      </span>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-slate-600">
                    {rule.match_ticket_types.length > 0 && (
                      <span className="rounded bg-slate-100 px-1.5 py-0.5">
                        Tipo: {rule.match_ticket_types.join(", ")}
                      </span>
                    )}
                    {rule.match_category_ids.length > 0 && (
                      <span className="rounded bg-slate-100 px-1.5 py-0.5">
                        Categoría:{" "}
                        {rule.match_category_ids
                          .map((id) => catNameMap.get(id) ?? id.slice(0, 8))
                          .join(", ")}
                      </span>
                    )}
                    {rule.match_service_item_ids.length > 0 && (
                      <span className="rounded bg-slate-100 px-1.5 py-0.5">
                        Servicio:{" "}
                        {rule.match_service_item_ids
                          .map((id) => svcNameMap.get(id) ?? id.slice(0, 8))
                          .join(", ")}
                      </span>
                    )}
                    {rule.match_locations.length > 0 && (
                      <span className="rounded bg-slate-100 px-1.5 py-0.5">
                        Sitio: {rule.match_locations.join(", ")}
                      </span>
                    )}
                    {rule.match_departments.length > 0 && (
                      <span className="rounded bg-slate-100 px-1.5 py-0.5">
                        Depto: {rule.match_departments.join(", ")}
                      </span>
                    )}
                    {rule.match_requester_ids.length > 0 && (
                      <span className="rounded bg-slate-100 px-1.5 py-0.5">
                        Solicitante:{" "}
                        {rule.match_requester_ids
                          .map((id) => userNameMap.get(id) ?? id.slice(0, 8))
                          .join(", ")}
                      </span>
                    )}
                    <span className="font-semibold text-violet-700">
                      →{" "}
                      {rule.target_group_name ? `Cola: ${rule.target_group_name}` : ""}
                      {rule.target_group_name && rule.target_assignee_name ? " · " : ""}
                      {rule.target_assignee_name ? `Agente: ${rule.target_assignee_name}` : ""}
                      {rule.assignment_mode_override
                        ? ` (${MODE_LABELS[rule.assignment_mode_override]})`
                        : ""}
                    </span>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => handleToggleRuleActive(rule)}
                    className={`cursor-pointer rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                      rule.is_active
                        ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200"
                        : "bg-slate-100 text-slate-500"
                    }`}
                  >
                    {rule.is_active ? "Activa" : "Inactiva"}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDeleteRule(rule.id)}
                    className="cursor-pointer rounded p-1 text-slate-400 hover:text-red-600"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Create agent */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <div className="mb-3 flex items-center gap-2">
          <UserPlus className="h-4 w-4 text-violet-600" />
          <h4 className="text-xs font-semibold text-slate-800">
            Dar de alta Agente / Usuario ({users.length} registrados)
          </h4>
        </div>
        <div className="grid gap-2 md:grid-cols-3">
          <input
            value={uName}
            onChange={(e) => setUName(e.target.value)}
            placeholder="Nombre completo"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
          />
          <input
            value={uUpn}
            onChange={(e) => setUUpn(e.target.value)}
            placeholder="Correo / UPN (ej. juan@empresa.com)"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
          />
          <input
            type="password"
            value={uPass}
            onChange={(e) => setUPass(e.target.value)}
            placeholder="Contraseña inicial (mín. 8 chars)"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
          />
          <input
            value={uDept}
            onChange={(e) => setUDept(e.target.value)}
            placeholder="Departamento (opcional)"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
          />
          <select
            value={uRoleId}
            onChange={(e) => setURoleId(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">Rol inicial...</option>
            {roles.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
              </option>
            ))}
          </select>
          <select
            value={uGroupId}
            onChange={(e) => setUGroupId(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">Grupo inicial (opcional)...</option>
            {groups.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name} ({g.support_level})
              </option>
            ))}
          </select>
        </div>
        <div className="mt-3 flex justify-end">
          <button
            type="button"
            onClick={handleCreateAgent}
            className="gradient-primary cursor-pointer rounded-full px-5 py-2 text-xs font-semibold text-white"
          >
            Agregar agente
          </button>
        </div>

        <div className="mt-4 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-1 items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-1.5">
              <Search className="h-3.5 w-3.5 text-slate-400" />
              <input
                value={dirQuery}
                onChange={(e) => setDirQuery(e.target.value)}
                placeholder="Filtrar agentes / usuarios por nombre, correo o departamento..."
                className="w-full text-xs outline-none"
              />
            </div>
            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={dirOnlyAgents}
                onChange={(e) => setDirOnlyAgents(e.target.checked)}
              />
              Solo agentes y supervisores
            </label>
          </div>
          {(() => {
            const q = dirQuery.trim().toLowerCase();
            const filtered = users.filter((u) => {
              if (
                dirOnlyAgents &&
                !u.roles.some((r) =>
                  ["admin_global", "supervisor", "technician"].includes(r.role_code)
                )
              ) {
                return false;
              }
              if (!q) return true;
              return (
                u.display_name.toLowerCase().includes(q) ||
                u.upn.toLowerCase().includes(q) ||
                (u.email || "").toLowerCase().includes(q) ||
                (u.department || "").toLowerCase().includes(q)
              );
            });
            const visible = filtered.slice(0, 30);
            return (
              <>
                <p className="text-[11px] text-slate-400">
                  Mostrando {visible.length} de {filtered.length} cuentas (total directorio:{" "}
                  {users.length})
                </p>
                <div className="divide-y divide-slate-100 rounded-xl border border-slate-100">
                  {visible.map((u) => (
                    <div
                      key={u.id}
                      className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs"
                    >
                      <div>
                        <p className="font-semibold text-slate-900">{u.display_name}</p>
                        <p className="text-[11px] text-slate-500">
                          {u.upn}
                          {u.department ? ` · ${u.department}` : ""}
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => handleToggleVip(u)}
                          className={`cursor-pointer rounded-full px-2 py-0.5 text-[10px] font-bold transition ${
                            u.is_vip
                              ? "bg-rose-100 text-rose-800 ring-1 ring-rose-300"
                              : "bg-slate-50 text-slate-400 hover:bg-slate-100"
                          }`}
                          title="Marcar/desmarcar usuario VIP (para políticas SLA VIP)"
                        >
                          {u.is_vip ? "★ VIP" : "+ VIP"}
                        </button>
                        {u.roles.map((r) => (
                          <span
                            key={r.assignment_id}
                            className="rounded-full bg-violet-50 px-2 py-0.5 text-[10px] font-semibold text-violet-800"
                          >
                            {r.role_name}
                          </span>
                        ))}
                        {u.groups.map((g) => (
                          <span
                            key={g.group_id}
                            className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] text-slate-700"
                          >
                            {g.group_name}
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </>
            );
          })()}
        </div>
      </div>
    </div>
  );
}
