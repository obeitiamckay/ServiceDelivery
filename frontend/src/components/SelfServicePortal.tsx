import { useEffect, useState } from "react";
import {
  BookOpen,
  CheckCircle2,
  Inbox,
  LayoutGrid,
  Plus,
  RotateCcw,
  Search,
  Send,
  Star,
  ThumbsUp,
} from "lucide-react";
import { apiFetch } from "../lib/api";
import type { AttachmentPolicy, CurrentUserProfile } from "../App";
import { ServiceCatalogPortal } from "./ServiceCatalogPortal";

interface MyTicketItem {
  id: string;
  ticket_number: string;
  ticket_type: "incidente" | "solicitud";
  title: string;
  description: string;
  status_code: string;
  status_name: string;
  priority_code: string;
  progress_stage: number;
  assignee_name: string | null;
  support_group_name: string | null;
  created_at: string;
}

interface TicketDetailPublic {
  id: string;
  comments: Array<{
    id: string;
    author_name?: string;
    body: string;
    created_at: string;
  }>;
}

interface CsatState {
  config: { enabled: boolean; scale_max: number; question_text: string };
  eligible: boolean;
  response: { score: number; scale_max: number; comment: string | null } | null;
}

interface PublicArticle {
  id: string;
  article_number: string;
  title: string;
  summary: string | null;
  content: string;
  category_name: string | null;
  helpful_count: number;
}

const PROGRESS_LABELS = ["Recibido", "En atención", "En espera", "Resuelto", "Cerrado"];

export function SelfServicePortal({
  catalogId,
  token,
  currentUser,
  showSlaToEndUser = false,
  attachmentPolicy,
}: {
  catalogId: string;
  token: string;
  currentUser?: CurrentUserProfile | null;
  showSlaToEndUser?: boolean;
  attachmentPolicy?: AttachmentPolicy;
}) {
  const [tab, setTab] = useState<"my_tickets" | "catalog" | "kb">("my_tickets");
  const [myTickets, setMyTickets] = useState<MyTicketItem[]>([]);
  const [selected, setSelected] = useState<MyTicketItem | null>(null);
  const [comments, setComments] = useState<TicketDetailPublic["comments"]>([]);
  const [csat, setCsat] = useState<CsatState | null>(null);
  const [csatScore, setCsatScore] = useState(0);
  const [csatComment, setCsatComment] = useState("");
  const [replyText, setReplyText] = useState("");

  // Quick incident form with KB auto-suggest
  const [showQuickCreate, setShowQuickCreate] = useState(false);
  const [qTitle, setQTitle] = useState("");
  const [qDesc, setQDesc] = useState("");
  const [suggestions, setSuggestions] = useState<
    Array<{ id: string; article_number: string; title: string; summary: string }>
  >([]);

  // Public KB search
  const [kbQuery, setKbQuery] = useState("");
  const [kbArticles, setKbArticles] = useState<PublicArticle[]>([]);
  const [activeArticle, setActiveArticle] = useState<PublicArticle | null>(null);

  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadMyTickets = async () => {
    try {
      const rows = await apiFetch<MyTicketItem[]>(
        `/api/v1/catalogs/${catalogId}/portal/my-tickets`,
        token
      );
      setMyTickets(rows);
      if (selected) {
        const still = rows.find((r) => r.id === selected.id);
        setSelected(still ?? rows[0] ?? null);
      } else if (rows.length > 0) {
        setSelected(rows[0]);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando tus tickets");
    }
  };

  const loadSelectedDetail = async (ticketId: string) => {
    try {
      const [detail, csatData] = await Promise.all([
        apiFetch<TicketDetailPublic>(`/api/v1/tickets/${ticketId}`, token),
        apiFetch<CsatState>(`/api/v1/tickets/${ticketId}/csat`, token),
      ]);
      setComments(detail.comments ?? []);
      setCsat(csatData);
    } catch {
      // ignore
    }
  };

  const loadPublicKb = async (q = kbQuery) => {
    try {
      const params = new URLSearchParams({ visibility: "public" });
      if (q.trim()) params.set("q", q.trim());
      const rows = await apiFetch<PublicArticle[]>(
        `/api/v1/catalogs/${catalogId}/kb/articles?${params.toString()}`,
        token
      );
      setKbArticles(rows);
      if (rows.length > 0 && !activeArticle) setActiveArticle(rows[0]);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadMyTickets();
    loadPublicKb("");
  }, [catalogId, token]);

  useEffect(() => {
    if (selected) {
      setCsatScore(0);
      setCsatComment("");
      loadSelectedDetail(selected.id);
    }
  }, [selected?.id]);

  useEffect(() => {
    if (!showQuickCreate || qTitle.trim().length < 3) {
      setSuggestions([]);
      return;
    }
    const timer = window.setTimeout(() => {
      apiFetch<Array<{ id: string; article_number: string; title: string; summary: string }>>(
        `/api/v1/catalogs/${catalogId}/kb/suggest?q=${encodeURIComponent(qTitle.trim())}&limit=3`,
        token
      )
        .then(setSuggestions)
        .catch(() => setSuggestions([]));
    }, 300);
    return () => window.clearTimeout(timer);
  }, [showQuickCreate, qTitle, catalogId, token]);

  const handleQuickCreate = async () => {
    if (!qTitle.trim() || !qDesc.trim()) return;
    setError(null);
    setMsg(null);
    try {
      const created = await apiFetch<MyTicketItem>(
        `/api/v1/catalogs/${catalogId}/tickets`,
        token,
        {
          method: "POST",
          body: JSON.stringify({
            ticket_type: "incidente",
            title: qTitle.trim(),
            description: qDesc.trim(),
          }),
        }
      );
      setQTitle("");
      setQDesc("");
      setShowQuickCreate(false);
      setMsg(`Reporte ${created.ticket_number} creado. Puedes seguir su avance aquí.`);
      await loadMyTickets();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando reporte");
    }
  };

  const handleReply = async () => {
    if (!selected || !replyText.trim()) return;
    await apiFetch(`/api/v1/tickets/${selected.id}/comments`, token, {
      method: "POST",
      body: JSON.stringify({ body: replyText.trim(), is_internal: false }),
    });
    setReplyText("");
    loadSelectedDetail(selected.id);
  };

  const handleResolutionDecision = async (action: "approve_close" | "reject_not_resolved") => {
    if (!selected) return;
    let comment: string | null = null;
    if (action === "reject_not_resolved") {
      const reason = window.prompt("¿Por qué consideras que el caso no quedó resuelto?");
      if (!reason || !reason.trim()) return;
      comment = reason.trim();
    }
    try {
      await apiFetch(`/api/v1/tickets/${selected.id}/resolution-action`, token, {
        method: "POST",
        body: JSON.stringify({ action, comment }),
      });
      setMsg(
        action === "approve_close"
          ? "Ticket cerrado. ¡Gracias por confirmar la solución!"
          : "Ticket reabierto y notificado al equipo de soporte."
      );
      await loadMyTickets();
      await loadSelectedDetail(selected.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo ejecutar la acción");
    }
  };

  const handleSubmitCsat = async () => {
    if (!selected || !csatScore) return;
    try {
      await apiFetch(`/api/v1/tickets/${selected.id}/csat`, token, {
        method: "POST",
        body: JSON.stringify({ score: csatScore, comment: csatComment.trim() || null }),
      });
      setMsg("¡Gracias por evaluar nuestro servicio!");
      loadSelectedDetail(selected.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error enviando calificación");
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">Portal de Autoservicio</h2>
          <p className="text-xs text-slate-500">
            Consulta el estado de tus tickets, solicita servicios del catálogo o resuelve dudas en
            la Base de Conocimiento.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setTab("my_tickets")}
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold ${
              tab === "my_tickets"
                ? "bg-slate-900 text-white"
                : "border border-slate-200 bg-white text-slate-600"
            }`}
          >
            <Inbox className="h-3.5 w-3.5" /> Mis Tickets ({myTickets.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("catalog")}
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold ${
              tab === "catalog"
                ? "bg-slate-900 text-white"
                : "border border-slate-200 bg-white text-slate-600"
            }`}
          >
            <LayoutGrid className="h-3.5 w-3.5" /> Catálogo de Servicios
          </button>
          <button
            type="button"
            onClick={() => setTab("kb")}
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold ${
              tab === "kb"
                ? "bg-slate-900 text-white"
                : "border border-slate-200 bg-white text-slate-600"
            }`}
          >
            <BookOpen className="h-3.5 w-3.5" /> Base de Conocimiento ({kbArticles.length})
          </button>
        </div>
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

      {/* TAB 1: MIS TICKETS */}
      {tab === "my_tickets" && (
        <div className="space-y-4">
          <div className="flex justify-end">
            <button
              type="button"
              onClick={() => setShowQuickCreate(!showQuickCreate)}
              className="gradient-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-2 text-xs font-semibold text-white"
            >
              <Plus className="h-4 w-4" /> Reportar Incidente Rápido
            </button>
          </div>

          {showQuickCreate && (
            <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <h3 className="text-xs font-semibold text-slate-800">¿En qué podemos ayudarte?</h3>
              <input
                value={qTitle}
                onChange={(e) => setQTitle(e.target.value)}
                placeholder="Resume tu problema (ej. No puedo conectarme a la VPN)..."
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
              />
              {suggestions.length > 0 && (
                <div className="space-y-1.5 rounded-xl border border-sky-200 bg-sky-50/70 p-3 text-xs">
                  <p className="font-semibold text-sky-900">
                    ¿Alguno de estos artículos resuelve tu problema?
                  </p>
                  {suggestions.map((s) => (
                    <div key={s.id} className="rounded-lg bg-white px-3 py-2 ring-1 ring-sky-100">
                      <span className="font-mono text-[10px] font-bold text-violet-700">
                        {s.article_number}
                      </span>{" "}
                      <strong>{s.title}</strong>
                      <p className="text-[11px] text-slate-500">{s.summary}</p>
                    </div>
                  ))}
                </div>
              )}
              <textarea
                rows={3}
                value={qDesc}
                onChange={(e) => setQDesc(e.target.value)}
                placeholder="Cuéntanos más detalles para ayudarte más rápido..."
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowQuickCreate(false)}
                  className="cursor-pointer rounded-full border border-slate-200 px-4 py-1.5 text-xs font-semibold text-slate-600"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  onClick={handleQuickCreate}
                  className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 text-xs font-semibold text-white"
                >
                  Enviar Reporte
                </button>
              </div>
            </div>
          )}

          <div className="grid gap-5 lg:grid-cols-5">
            <div className="space-y-2 lg:col-span-2">
              {myTickets.length === 0 ? (
                <div className="rounded-2xl border border-slate-200 bg-white p-6 text-center text-xs text-slate-400">
                  Aún no has creado tickets o solicitudes.
                </div>
              ) : (
                myTickets.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setSelected(t)}
                    className={`w-full cursor-pointer rounded-2xl border p-3.5 text-left transition ${
                      selected?.id === t.id
                        ? "border-violet-500 bg-violet-50/30"
                        : "border-slate-200 bg-white hover:border-slate-300"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-bold text-violet-700">
                        {t.ticket_number}
                      </span>
                      <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[10px] font-semibold text-slate-700">
                        {t.status_name}
                      </span>
                    </div>
                    <p className="mt-1 text-xs font-semibold text-slate-900">{t.title}</p>
                    <p className="mt-1 text-[10px] text-slate-400">
                      {t.assignee_name ? `Atiende: ${t.assignee_name}` : "Pendiente de asignación"}
                    </p>
                  </button>
                ))
              )}
            </div>

            <div className="lg:col-span-3">
              {!selected ? (
                <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-400">
                  Selecciona uno de tus tickets para ver su progreso y conversar con soporte.
                </div>
              ) : (
                <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 text-xs">
                  <div>
                    <span className="font-mono font-bold text-violet-700">
                      {selected.ticket_number}
                    </span>
                    <span className="ml-2 rounded-full bg-violet-100 px-2.5 py-0.5 text-[10px] font-bold text-violet-800">
                      {selected.status_name}
                    </span>
                    <h3 className="mt-1 text-sm font-bold text-slate-900">{selected.title}</h3>
                    <p className="mt-1 text-slate-600">{selected.description}</p>
                  </div>

                  {/* Clear Progress Stepper */}
                  <div className="grid grid-cols-5 gap-1 rounded-xl bg-slate-50 p-2 text-center text-[10px]">
                    {PROGRESS_LABELS.map((lbl, idx) => {
                      const stepNum = idx + 1;
                      const active = stepNum <= selected.progress_stage;
                      return (
                        <div
                          key={lbl}
                          className={`rounded-lg py-1.5 font-semibold ${
                            active ? "bg-violet-600 text-white" : "bg-white text-slate-400"
                          }`}
                        >
                          {lbl}
                        </div>
                      );
                    })}
                  </div>

                  {/* Approve / Reject resolution */}
                  {selected.status_code === "resuelto" && (
                    <div className="flex flex-wrap gap-2 rounded-xl border border-emerald-200 bg-emerald-50/50 p-3">
                      <p className="w-full font-semibold text-emerald-900">
                        Tu ticket fue marcado como resuelto. ¿Confirmas que quedó solucionado?
                      </p>
                      <button
                        type="button"
                        onClick={() => handleResolutionDecision("approve_close")}
                        className="gradient-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold text-white"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" /> Confirmar y Cerrar
                      </button>
                      <button
                        type="button"
                        onClick={() => handleResolutionDecision("reject_not_resolved")}
                        className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-red-200 bg-white px-4 py-1.5 text-xs font-semibold text-red-700"
                      >
                        <RotateCcw className="h-3.5 w-3.5" /> Aún no está resuelto
                      </button>
                    </div>
                  )}

                  {/* Inline CSAT Survey */}
                  {csat?.eligible && !csat.response && (
                    <div className="space-y-2 rounded-xl border border-amber-200 bg-amber-50/60 p-3">
                      <p className="inline-flex items-center gap-1.5 font-semibold text-amber-950">
                        <Star className="h-4 w-4 text-amber-500" /> {csat.config.question_text}
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {Array.from({ length: csat.config.scale_max }, (_, i) => i + 1).map((n) => (
                          <button
                            key={n}
                            type="button"
                            onClick={() => setCsatScore(n)}
                            className={`h-8 w-8 cursor-pointer rounded-full text-xs font-bold ${
                              csatScore === n
                                ? "bg-amber-500 text-white"
                                : "border border-amber-200 bg-white text-slate-700"
                            }`}
                          >
                            {n}
                          </button>
                        ))}
                      </div>
                      <input
                        value={csatComment}
                        onChange={(e) => setCsatComment(e.target.value)}
                        placeholder="Comentarios adicionales (opcional)..."
                        className="w-full rounded-xl border border-amber-200 bg-white px-3 py-1.5 text-xs"
                      />
                      <button
                        type="button"
                        disabled={!csatScore}
                        onClick={handleSubmitCsat}
                        className="gradient-primary cursor-pointer rounded-full px-4 py-1.5 text-xs font-semibold text-white disabled:opacity-40"
                      >
                        Enviar calificación
                      </button>
                    </div>
                  )}
                  {csat?.response && (
                    <div className="rounded-xl bg-emerald-50 px-3 py-2 text-[11px] font-semibold text-emerald-800">
                      Encuesta enviada: {csat.response.score}/{csat.response.scale_max} ★
                    </div>
                  )}

                  {/* Public conversation */}
                  <div className="space-y-2 border-t border-slate-100 pt-3">
                    <p className="font-semibold text-slate-800">
                      Mensajes con soporte ({comments.length})
                    </p>
                    <div className="max-h-40 space-y-1.5 overflow-y-auto">
                      {comments.map((c) => (
                        <div key={c.id} className="rounded-xl bg-slate-50 px-3 py-2 text-[11px]">
                          <p className="text-[10px] font-semibold text-slate-500">
                            {c.author_name ?? "Soporte"} ·{" "}
                            {new Date(c.created_at).toLocaleString("es-PA")}
                          </p>
                          <p className="mt-0.5 text-slate-800">{c.body}</p>
                        </div>
                      ))}
                    </div>
                    <div className="flex gap-2">
                      <input
                        value={replyText}
                        onChange={(e) => setReplyText(e.target.value)}
                        placeholder="Escribe una respuesta al agente..."
                        className="flex-1 rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
                      />
                      <button
                        type="button"
                        onClick={handleReply}
                        className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-slate-900 px-4 py-1.5 text-xs font-semibold text-white"
                      >
                        <Send className="h-3.5 w-3.5" /> Enviar
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: SERVICE CATALOG */}
      {tab === "catalog" && (
        <ServiceCatalogPortal
          catalogId={catalogId}
          token={token}
          currentUser={currentUser}
          canManage={false}
          showSlaBadge={showSlaToEndUser}
          attachmentPolicy={attachmentPolicy}
        />
      )}

      {/* TAB 3: PUBLIC KB */}
      {tab === "kb" && (
        <div className="space-y-4">
          <div className="flex gap-2 rounded-2xl border border-slate-200 bg-white p-3">
            <div className="flex flex-1 items-center gap-2 rounded-xl border border-slate-200 px-3 py-1.5">
              <Search className="h-4 w-4 text-slate-400" />
              <input
                value={kbQuery}
                onChange={(e) => setKbQuery(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && loadPublicKb(kbQuery)}
                placeholder="Buscar guías y soluciones..."
                className="w-full text-xs outline-none"
              />
            </div>
            <button
              type="button"
              onClick={() => loadPublicKb(kbQuery)}
              className="cursor-pointer rounded-full bg-slate-900 px-4 py-1.5 text-xs font-semibold text-white"
            >
              Buscar
            </button>
          </div>

          <div className="grid gap-5 lg:grid-cols-5">
            <div className="space-y-2 lg:col-span-2">
              {kbArticles.length === 0 ? (
                <div className="rounded-2xl border border-slate-200 bg-white p-6 text-center text-xs text-slate-400">
                  No se encontraron artículos públicos.
                </div>
              ) : (
                kbArticles.map((a) => (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() => setActiveArticle(a)}
                    className={`w-full cursor-pointer rounded-2xl border p-3.5 text-left ${
                      activeArticle?.id === a.id
                        ? "border-violet-500 bg-violet-50/30"
                        : "border-slate-200 bg-white"
                    }`}
                  >
                    <span className="font-mono text-[10px] font-bold text-violet-700">
                      {a.article_number}
                    </span>
                    <p className="mt-0.5 text-xs font-semibold text-slate-900">{a.title}</p>
                    <p className="mt-0.5 line-clamp-2 text-[11px] text-slate-500">
                      {a.summary || a.content}
                    </p>
                  </button>
                ))
              )}
            </div>
            <div className="lg:col-span-3">
              {activeArticle && (
                <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5">
                  <h3 className="text-sm font-bold text-slate-900">{activeArticle.title}</h3>
                  <div className="whitespace-pre-wrap rounded-xl bg-slate-50 p-4 text-xs text-slate-800">
                    {activeArticle.content}
                  </div>
                  <button
                    type="button"
                    onClick={async () => {
                      await apiFetch(`/api/v1/kb/articles/${activeArticle.id}/helpful`, token, {
                        method: "POST",
                      });
                      setMsg("¡Gracias por tu valoración!");
                      loadPublicKb(kbQuery);
                    }}
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-4 py-1.5 text-xs font-semibold text-emerald-800"
                  >
                    <ThumbsUp className="h-3.5 w-3.5" /> Me resultó útil (
                    {activeArticle.helpful_count})
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
