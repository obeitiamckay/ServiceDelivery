import { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  Inbox,
  ShieldAlert,
  UserCheck,
  Users,
} from "lucide-react";

interface PriorityTicket {
  id: string;
  ticket_number: string;
  ticket_type: "incidente" | "solicitud";
  title: string;
  status_code: string;
  priority_code: string;
  assignee_name: string | null;
  requester_name: string | null;
  support_group_name: string | null;
  sla_flag: {
    percent: number;
    flag: "green" | "yellow" | "orange" | "red";
    label: string;
  };
  created_at: string;
}

interface PendingApproval {
  approval_id: string;
  ticket_id: string;
  ticket_number: string;
  title: string;
  approver_email: string;
  created_at: string;
}

interface InboxSummary {
  counts: {
    total_open: number;
    my_open: number;
    my_queues_unassigned: number;
    total_unassigned: number;
    sla_warning_or_breached: number;
    sla_breached: number;
    waiting_user_or_vendor: number;
    pending_approvals: number;
  };
  my_groups: Array<{ id: string; name: string; support_level: string }>;
  priority_tickets: PriorityTicket[];
  pending_approvals: PendingApproval[];
}

const FLAG_STYLES: Record<string, string> = {
  green: "bg-emerald-50 text-emerald-700 border-emerald-200",
  yellow: "bg-amber-50 text-amber-700 border-amber-200",
  orange: "bg-orange-50 text-orange-700 border-orange-200",
  red: "bg-rose-50 text-rose-700 border-rose-200",
};

const PRIO_STYLES: Record<string, string> = {
  critica: "bg-rose-100 text-rose-800",
  alta: "bg-orange-100 text-orange-800",
  media: "bg-violet-100 text-violet-800",
  baja: "bg-slate-100 text-slate-700",
};

const STATUS_LABELS: Record<string, string> = {
  nuevo: "Nuevo",
  en_progreso: "En Progreso",
  espera_usuario: "Espera Usuario",
  espera_proveedor: "Espera Proveedor",
  resuelto: "Resuelto",
  reabierto: "Reabierto",
  cerrado: "Cerrado",
  cancelado: "Cancelado",
};

export function OperationalInbox({
  catalogId,
  token,
  onOpenTicket,
  onGoToTickets,
}: {
  catalogId: string;
  token: string;
  onOpenTicket: (ticketId: string) => void;
  onGoToTickets: () => void;
}) {
  const [summary, setSummary] = useState<InboxSummary | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!catalogId) return;
    setLoading(true);
    fetch(`/api/v1/catalogs/${catalogId}/inbox/summary`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((r) => (r.ok ? r.json() : null))
      .then(setSummary)
      .finally(() => setLoading(false));
  }, [catalogId, token]);

  if (loading && !summary) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        Cargando resumen operativo de la bandeja...
      </div>
    );
  }

  if (!summary) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        No fue posible cargar la bandeja operativa.
      </div>
    );
  }

  const c = summary.counts;

  return (
    <div className="space-y-6">
      {/* Header & Quick CTA */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
            <Inbox className="h-5 w-5 text-violet-600" />
            Bandeja Operativa · Resumen del Día
          </h2>
          <p className="text-xs text-slate-500">
            {summary.my_groups.length > 0
              ? `Tus colas activas: ${summary.my_groups.map((g) => `${g.name} (${g.support_level})`).join(" · ")}`
              : "Vista consolidada del catálogo seleccionado"}
          </p>
        </div>
        <button
          type="button"
          onClick={onGoToTickets}
          className="gradient-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-2 text-xs font-semibold text-white shadow-xs"
        >
          Ir a Cola de Tickets <ArrowRight className="h-3.5 w-3.5" />
        </button>
      </div>

      {/* 5 Actionable Operational Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <div className="rounded-2xl border border-violet-200 bg-gradient-to-br from-violet-50/70 to-white p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-violet-700">Mis Tickets Abiertos</span>
            <UserCheck className="h-4 w-4 text-violet-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900">{c.my_open}</p>
          <p className="mt-0.5 text-[11px] text-slate-500">Total abiertos catálogo: {c.total_open}</p>
        </div>

        <div className="rounded-2xl border border-blue-200 bg-gradient-to-br from-blue-50/70 to-white p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-blue-700">Sin Asignar en Mis Colas</span>
            <Users className="h-4 w-4 text-blue-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900">{c.my_queues_unassigned}</p>
          <p className="mt-0.5 text-[11px] text-slate-500">Total sin asignar: {c.total_unassigned}</p>
        </div>

        <div
          className={`rounded-2xl border p-4 ${
            c.sla_warning_or_breached > 0
              ? "border-rose-200 bg-gradient-to-br from-rose-50/80 to-white"
              : "border-emerald-200 bg-gradient-to-br from-emerald-50/60 to-white"
          }`}
        >
          <div className="flex items-center justify-between">
            <span
              className={`text-xs font-semibold ${
                c.sla_warning_or_breached > 0 ? "text-rose-700" : "text-emerald-700"
              }`}
            >
              SLA Por Vencer / Vencidos
            </span>
            {c.sla_warning_or_breached > 0 ? (
              <ShieldAlert className="h-4 w-4 text-rose-600" />
            ) : (
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            )}
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900">{c.sla_warning_or_breached}</p>
          <p className="mt-0.5 text-[11px] text-slate-500">Vencidos en rojo: {c.sla_breached}</p>
        </div>

        <div className="rounded-2xl border border-amber-200 bg-gradient-to-br from-amber-50/60 to-white p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-amber-800">En Espera</span>
            <Clock className="h-4 w-4 text-amber-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900">{c.waiting_user_or_vendor}</p>
          <p className="mt-0.5 text-[11px] text-slate-500">Usuario o proveedor (SLA pausado)</p>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-700">Aprobaciones Pendientes</span>
            <AlertTriangle className="h-4 w-4 text-orange-500" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900">{c.pending_approvals}</p>
          <p className="mt-0.5 text-[11px] text-slate-500">Solicitudes esperando manager</p>
        </div>
      </div>

      {/* Main Grid: Priority Tickets + Pending Approvals */}
      <div className="grid gap-5 lg:grid-cols-3">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 lg:col-span-2">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-900">
              Tickets Prioritarios y Próximos a Vencer
            </h3>
            <span className="text-[11px] text-slate-500">
              Haz clic en cualquier ticket para atenderlo
            </span>
          </div>
          {summary.priority_tickets.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-200 py-8 text-center text-xs text-slate-400">
              ¡Sin tickets abiertos pendientes en este catálogo!
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-100 text-[11px] font-semibold text-slate-500">
                    <th className="py-2 pr-3">Ticket</th>
                    <th className="py-2 pr-3">Asunto</th>
                    <th className="py-2 pr-3">Estado</th>
                    <th className="py-2 pr-3">Cola / Agente</th>
                    <th className="py-2 text-right">SLA</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {summary.priority_tickets.map((t) => (
                    <tr
                      key={t.id}
                      onClick={() => onOpenTicket(t.id)}
                      className="cursor-pointer transition hover:bg-violet-50/50"
                    >
                      <td className="py-2.5 pr-3 whitespace-nowrap">
                        <span className="font-mono font-semibold text-violet-700">
                          {t.ticket_number}
                        </span>
                        <span
                          className={`ml-1.5 rounded-full px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                            PRIO_STYLES[t.priority_code] || "bg-slate-100 text-slate-700"
                          }`}
                        >
                          {t.priority_code}
                        </span>
                      </td>
                      <td className="max-w-[260px] truncate py-2.5 pr-3 font-medium text-slate-900">
                        {t.title}
                        {t.requester_name && (
                          <span className="block truncate text-[10px] font-normal text-slate-400">
                            Solicitante: {t.requester_name}
                          </span>
                        )}
                      </td>
                      <td className="py-2.5 pr-3 whitespace-nowrap">
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                          {STATUS_LABELS[t.status_code] || t.status_code}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 text-[11px] text-slate-600">
                        <span className="block font-medium text-slate-800">
                          {t.assignee_name || "Sin asignar"}
                        </span>
                        <span className="text-[10px] text-slate-400">
                          {t.support_group_name || "Sin cola"}
                        </span>
                      </td>
                      <td className="py-2.5 text-right whitespace-nowrap">
                        <span
                          className={`inline-block rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                            FLAG_STYLES[t.sla_flag.flag] || FLAG_STYLES.green
                          }`}
                        >
                          {t.sla_flag.label} ({t.sla_flag.percent}%)
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Pending Approvals */}
        <div className="rounded-2xl border border-slate-200 bg-white p-5">
          <h3 className="mb-3 text-sm font-semibold text-slate-900">Aprobaciones Pendientes</h3>
          {summary.pending_approvals.length === 0 ? (
            <p className="rounded-xl border border-dashed border-slate-200 py-8 text-center text-xs text-slate-400">
              No hay solicitudes esperando aprobación de manager.
            </p>
          ) : (
            <div className="space-y-2.5">
              {summary.pending_approvals.map((a) => (
                <button
                  key={a.approval_id}
                  type="button"
                  onClick={() => onOpenTicket(a.ticket_id)}
                  className="w-full cursor-pointer rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-left transition hover:border-violet-300 hover:bg-violet-50/40"
                >
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-mono font-semibold text-violet-700">
                      {a.ticket_number}
                    </span>
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-800">
                      Pendiente
                    </span>
                  </div>
                  <p className="mt-1 truncate text-xs font-medium text-slate-900">{a.title}</p>
                  <p className="mt-0.5 truncate text-[11px] text-slate-500">
                    Aprobador: {a.approver_email}
                  </p>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
