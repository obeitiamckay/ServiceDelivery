import { useEffect, useState } from "react";
import { Check, Plus, Shield } from "lucide-react";

interface PermissionItem {
  key: string;
  label: string;
  group: string;
}

interface RoleItem {
  id: string;
  code: string;
  name: string;
  description: string | null;
  is_system: boolean;
  is_technician_role: boolean;
  permissions: string[];
}

export function RoleManager({ token }: { token?: string }) {
  const [permissions, setPermissions] = useState<PermissionItem[]>([]);
  const [roles, setRoles] = useState<RoleItem[]>([]);
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [isTech, setIsTech] = useState(true);
  const [selectedPerms, setSelectedPerms] = useState<string[]>([
    "tickets.view_catalog",
    "tickets.work",
  ]);
  const [message, setMessage] = useState<string | null>(null);

  const load = () => {
    fetch("/api/v1/rbac/permissions")
      .then((r) => (r.ok ? r.json() : []))
      .then(setPermissions);
    fetch("/api/v1/rbac/roles")
      .then((r) => (r.ok ? r.json() : []))
      .then(setRoles);
  };

  useEffect(() => {
    load();
  }, []);

  const togglePerm = (key: string) => {
    setSelectedPerms((prev) =>
      prev.includes(key) ? prev.filter((p) => p !== key) : [...prev, key]
    );
  };

  const handleCreate = async () => {
    if (!name.trim() || selectedPerms.length === 0) return;
    const roleCode =
      code.trim() ||
      name
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "_")
        .replace(/^_|_$/g, "");
    const res = await fetch("/api/v1/rbac/roles", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({
        code: roleCode,
        name: name.trim(),
        is_technician_role: isTech,
        permissions: selectedPerms,
      }),
    });
    if (res.ok) {
      setName("");
      setCode("");
      setMessage("Rol intermedio creado correctamente.");
      load();
    } else {
      setMessage("No se pudo crear el rol (verifica permisos de Administrador).");
    }
  };

  const groups = Array.from(new Set(permissions.map((p) => p.group)));

  return (
    <div className="space-y-6">
      <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-2xs">
        <div className="mb-4 flex items-center gap-2">
          <Shield className="h-5 w-5 text-violet-600" />
          <h3 className="text-lg font-semibold text-slate-900">
            Constructor de Roles Intermedios (Checkboxes)
          </h3>
        </div>
        {message && (
          <p className="mb-4 rounded-xl bg-violet-50 px-4 py-2 text-xs font-medium text-violet-800">
            {message}
          </p>
        )}
        <div className="mb-4 grid gap-3 sm:grid-cols-3">
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Nombre del rol (ej. Coordinador Nivel 2)"
            className="rounded-xl border border-slate-200 px-3.5 py-2 text-sm"
          />
          <input
            type="text"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            placeholder="Código (ej. coord_n2)"
            className="rounded-xl border border-slate-200 px-3.5 py-2 text-sm"
          />
          <label className="flex items-center gap-2 rounded-xl border border-slate-200 px-3.5 py-2 text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              checked={isTech}
              onChange={(e) => setIsTech(e.target.checked)}
            />
            Cuenta como Técnico (límite 50/catálogo)
          </label>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          {groups.map((grp) => (
            <div key={grp} className="rounded-2xl border border-slate-200/80 p-4">
              <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                {grp}
              </p>
              <div className="space-y-2">
                {permissions
                  .filter((p) => p.group === grp)
                  .map((p) => {
                    const checked = selectedPerms.includes(p.key);
                    return (
                      <label
                        key={p.key}
                        className="flex cursor-pointer items-center gap-2.5 text-xs text-slate-700"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => togglePerm(p.key)}
                          className="h-4 w-4 rounded border-slate-300 text-violet-600"
                        />
                        <span>{p.label}</span>
                      </label>
                    );
                  })}
              </div>
            </div>
          ))}
        </div>

        <button
          type="button"
          onClick={handleCreate}
          className="gradient-primary mt-5 inline-flex cursor-pointer items-center gap-2 rounded-full px-6 py-2.5 text-sm font-semibold text-white"
        >
          <Plus className="h-4 w-4" />
          Crear Rol Intermedio
        </button>
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        {roles.map((r) => (
          <div key={r.id} className="rounded-2xl border border-slate-200 bg-white p-4">
            <div className="flex items-center justify-between">
              <p className="font-semibold text-slate-900">{r.name}</p>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                {r.is_system ? "Sistema" : "Personalizado"}
              </span>
            </div>
            <p className="mt-1 text-xs text-slate-500">{r.description || r.code}</p>
            <div className="mt-2 flex flex-wrap gap-1">
              {r.permissions.map((perm) => (
                <span
                  key={perm}
                  className="inline-flex items-center gap-1 rounded-full bg-violet-50 px-2 py-0.5 text-[10px] font-medium text-violet-700"
                >
                  <Check className="h-2.5 w-2.5" />
                  {perm}
                </span>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
