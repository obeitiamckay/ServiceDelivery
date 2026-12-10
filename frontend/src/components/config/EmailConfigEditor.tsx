import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Edit3,
  Inbox,
  Mail,
  Plug,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { apiFetch } from "../../lib/api";

type InboundProtocol = "none" | "imap" | "m365_graph";

interface EmailChannelItem {
  id: string;
  catalog_id: string | null;
  name: string;
  smtp_host: string;
  smtp_port: number;
  smtp_use_tls: boolean;
  smtp_username: string;
  has_smtp_password?: boolean;
  from_address: string;
  inbound_protocol?: InboundProtocol;
  imap_host: string | null;
  imap_port: number;
  imap_use_ssl: boolean;
  imap_username: string | null;
  has_imap_password?: boolean;
  imap_folder: string;
  oauth_tenant_id?: string | null;
  oauth_client_id?: string | null;
  has_oauth_client_secret?: boolean;
  oauth_mailbox?: string | null;
  is_active: boolean;
  last_polled_at?: string | null;
}

interface EmailTemplateItem {
  id: string;
  template_code: string;
  name: string;
  event_trigger: string;
  subject_template: string;
  body_template: string;
  available_variables: string[];
  is_active: boolean;
}

interface TestResult {
  ok: boolean;
  smtp: { ok: boolean; error: string | null };
  imap: { tested: boolean; ok: boolean | null; error: string | null };
  inbound?: {
    protocol: InboundProtocol;
    tested: boolean;
    ok: boolean | null;
    error: string | null;
    details?: {
      mailbox?: string;
      folder?: string;
      unread_count?: number;
      total_count?: number;
    } | null;
  };
}

interface PollResult {
  protocol?: string;
  mailbox?: string;
  processed: number;
  results: Array<{ action?: string; ticket_number?: string }>;
}

interface EmailConfigEditorProps {
  catalogId: string;
  token: string;
  onChanged?: () => void;
}

export function EmailConfigEditor({ catalogId, token, onChanged }: EmailConfigEditorProps) {
  const [channels, setChannels] = useState<EmailChannelItem[]>([]);
  const [templates, setTemplates] = useState<EmailTemplateItem[]>([]);
  const [selectedTmpl, setSelectedTmpl] = useState<EmailTemplateItem | null>(null);
  const [editSubject, setEditSubject] = useState("");
  const [editBody, setEditBody] = useState("");

  // Channel form (create or edit)
  const [editingId, setEditingId] = useState<string | null>(null);
  const [hasSavedSmtpPass, setHasSavedSmtpPass] = useState(false);
  const [hasSavedImapPass, setHasSavedImapPass] = useState(false);
  const [hasSavedOauthSecret, setHasSavedOauthSecret] = useState(false);

  const [name, setName] = useState("Buzón Mesa de Ayuda");
  const [smtpHost, setSmtpHost] = useState("");
  const [smtpPort, setSmtpPort] = useState(587);
  const [smtpTls, setSmtpTls] = useState(true);
  const [smtpUser, setSmtpUser] = useState("");
  const [smtpPass, setSmtpPass] = useState("");
  const [fromAddr, setFromAddr] = useState("");

  const [inboundProtocol, setInboundProtocol] = useState<InboundProtocol>("m365_graph");
  const [imapHost, setImapHost] = useState("");
  const [imapPort, setImapPort] = useState(993);
  const [imapSsl, setImapSsl] = useState(true);
  const [imapUser, setImapUser] = useState("");
  const [imapPass, setImapPass] = useState("");
  const [imapFolder, setImapFolder] = useState("INBOX");

  const [oauthTenantId, setOauthTenantId] = useState("");
  const [oauthClientId, setOauthClientId] = useState("");
  const [oauthClientSecret, setOauthClientSecret] = useState("");
  const [oauthMailbox, setOauthMailbox] = useState("");

  const [testing, setTesting] = useState(false);
  const [pollingId, setPollingId] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<TestResult | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const resetForm = () => {
    setEditingId(null);
    setHasSavedSmtpPass(false);
    setHasSavedImapPass(false);
    setHasSavedOauthSecret(false);
    setName("Buzón Mesa de Ayuda");
    setSmtpHost("");
    setSmtpPort(587);
    setSmtpTls(true);
    setSmtpUser("");
    setSmtpPass("");
    setFromAddr("");
    setInboundProtocol("m365_graph");
    setImapHost("");
    setImapPort(993);
    setImapSsl(true);
    setImapUser("");
    setImapPass("");
    setImapFolder("INBOX");
    setOauthTenantId("");
    setOauthClientId("");
    setOauthClientSecret("");
    setOauthMailbox("");
    setTestResult(null);
  };

  const loadChannelForEdit = (ch: EmailChannelItem) => {
    setEditingId(ch.id);
    setName(ch.name);
    setSmtpHost(ch.smtp_host);
    setSmtpPort(ch.smtp_port);
    setSmtpTls(ch.smtp_use_tls);
    setSmtpUser(ch.smtp_username || "");
    setSmtpPass("");
    setHasSavedSmtpPass(Boolean(ch.has_smtp_password));
    setFromAddr(ch.from_address);

    const detectedProto: InboundProtocol =
      ch.inbound_protocol === "m365_graph"
        ? "m365_graph"
        : ch.inbound_protocol === "none"
          ? "none"
          : ch.oauth_tenant_id || ch.oauth_client_id
            ? "m365_graph"
            : ch.imap_host
              ? "imap"
              : "none";
    setInboundProtocol(detectedProto);
    setImapHost(ch.imap_host || "");
    setImapPort(ch.imap_port || 993);
    setImapSsl(ch.imap_use_ssl);
    setImapUser(ch.imap_username || "");
    setImapPass("");
    setHasSavedImapPass(Boolean(ch.has_imap_password));
    setImapFolder(ch.imap_folder || "INBOX");

    setOauthTenantId(ch.oauth_tenant_id || "");
    setOauthClientId(ch.oauth_client_id || "");
    setOauthClientSecret("");
    setHasSavedOauthSecret(Boolean(ch.has_oauth_client_secret));
    setOauthMailbox(ch.oauth_mailbox || ch.from_address || "");
    setTestResult(null);
    setError(null);
    setMsg(`Editando canal "${ch.name}". Los secretos guardados se conservan si los dejas en blanco.`);
  };

  const loadAll = async () => {
    try {
      const [chRows, tmplRows] = await Promise.all([
        apiFetch<EmailChannelItem[]>("/api/v1/email/channels/detailed", token),
        apiFetch<EmailTemplateItem[]>("/api/v1/email/templates", token),
      ]);
      setChannels(chRows);
      setTemplates(tmplRows);
      if (tmplRows.length > 0 && !selectedTmpl) {
        setSelectedTmpl(tmplRows[0]);
        setEditSubject(tmplRows[0].subject_template);
        setEditBody(tmplRows[0].body_template);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando configuración de correo");
    }
  };

  useEffect(() => {
    loadAll();
  }, [token]);

  const handleTestConnection = async () => {
    if (!smtpHost.trim()) {
      setError("Ingresa el servidor SMTP para probar la conexión.");
      return;
    }
    setTesting(true);
    setError(null);
    setTestResult(null);
    try {
      const res = await apiFetch<TestResult>("/api/v1/email/channels/test", token, {
        method: "POST",
        body: JSON.stringify({
          channel_id: editingId,
          smtp_host: smtpHost.trim(),
          smtp_port: smtpPort,
          smtp_use_tls: smtpTls,
          smtp_username: smtpUser.trim(),
          smtp_password: smtpPass,
          from_address: fromAddr.trim() || "soporte@empresa.local",
          inbound_protocol: inboundProtocol,
          imap_host: inboundProtocol === "imap" ? imapHost.trim() || null : null,
          imap_port: imapPort,
          imap_use_ssl: imapSsl,
          imap_username: inboundProtocol === "imap" ? imapUser.trim() || null : null,
          imap_password: inboundProtocol === "imap" ? imapPass || null : null,
          imap_folder: imapFolder.trim() || "INBOX",
          oauth_tenant_id:
            inboundProtocol === "m365_graph" ? oauthTenantId.trim() || null : null,
          oauth_client_id:
            inboundProtocol === "m365_graph" ? oauthClientId.trim() || null : null,
          oauth_client_secret:
            inboundProtocol === "m365_graph" ? oauthClientSecret.trim() || null : null,
          oauth_mailbox:
            inboundProtocol === "m365_graph"
              ? (oauthMailbox.trim() || fromAddr.trim() || null)
              : null,
        }),
      });
      setTestResult(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error ejecutando prueba de correo");
    } finally {
      setTesting(false);
    }
  };

  const handleTestSavedChannel = async (ch: EmailChannelItem) => {
    setTesting(true);
    setError(null);
    setMsg(null);
    setTestResult(null);
    try {
      const res = await apiFetch<TestResult>("/api/v1/email/channels/test", token, {
        method: "POST",
        body: JSON.stringify({ channel_id: ch.id }),
      });
      setTestResult(res);
      if (res.ok) {
        setMsg(`Prueba exitosa en el canal "${ch.name}".`);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error probando canal guardado");
    } finally {
      setTesting(false);
    }
  };

  const handlePollChannel = async (ch: EmailChannelItem) => {
    setPollingId(ch.id);
    setError(null);
    setMsg(null);
    try {
      const res = await apiFetch<PollResult>(`/api/v1/email/channels/${ch.id}/poll`, token, {
        method: "POST",
      });
      const created = res.results.filter((r) => r.action === "ticket_created").length;
      const commented = res.results.filter((r) => r.action === "comment_added").length;
      setMsg(
        `Lectura completada en "${ch.name}": ${res.processed} correo(s) procesado(s)` +
          (created || commented
            ? ` (${created} ticket(s) nuevo(s), ${commented} respuesta(s) agregada(s)).`
            : ".")
      );
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error leyendo buzón entrante");
    } finally {
      setPollingId(null);
    }
  };

  const handleSaveChannel = async () => {
    if (!smtpHost.trim() || !fromAddr.trim()) {
      setError("Servidor SMTP y dirección remitente son obligatorios.");
      return;
    }
    if (inboundProtocol === "m365_graph") {
      if (!oauthTenantId.trim() || !oauthClientId.trim()) {
        setError("Para Microsoft 365 Graph API debes indicar Tenant ID y Client ID.");
        return;
      }
      if (!editingId && !oauthClientSecret.trim()) {
        setError("Para crear un canal Microsoft 365 Graph API debes ingresar el Client Secret.");
        return;
      }
    }
    setError(null);
    setMsg(null);
    const body = {
      catalog_id: catalogId || null,
      name: name.trim() || "Canal de Correo",
      smtp_host: smtpHost.trim(),
      smtp_port: smtpPort,
      smtp_use_tls: smtpTls,
      smtp_username: smtpUser.trim(),
      smtp_password: smtpPass,
      from_address: fromAddr.trim(),
      inbound_protocol: inboundProtocol,
      imap_host: inboundProtocol === "imap" ? imapHost.trim() || null : null,
      imap_port: imapPort,
      imap_use_ssl: imapSsl,
      imap_username: inboundProtocol === "imap" ? imapUser.trim() || null : null,
      imap_password: inboundProtocol === "imap" ? imapPass : null,
      imap_folder: imapFolder.trim() || "INBOX",
      oauth_tenant_id: inboundProtocol === "m365_graph" ? oauthTenantId.trim() || null : null,
      oauth_client_id: inboundProtocol === "m365_graph" ? oauthClientId.trim() || null : null,
      oauth_client_secret:
        inboundProtocol === "m365_graph" ? oauthClientSecret.trim() : null,
      oauth_mailbox:
        inboundProtocol === "m365_graph"
          ? oauthMailbox.trim() || fromAddr.trim() || null
          : null,
    };

    try {
      if (editingId) {
        await apiFetch(`/api/v1/email/channels/${editingId}`, token, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
        setMsg(`Canal "${body.name}" actualizado correctamente.`);
      } else {
        await apiFetch("/api/v1/email/channels", token, {
          method: "POST",
          body: JSON.stringify(body),
        });
        setMsg("Canal de correo guardado correctamente.");
      }
      resetForm();
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando canal de correo");
    }
  };

  const handleDeleteChannel = async (id: string) => {
    try {
      await apiFetch(`/api/v1/email/channels/${id}`, token, { method: "DELETE" });
      if (editingId === id) {
        resetForm();
      }
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando canal");
    }
  };

  const handleSeedTemplates = async () => {
    setError(null);
    try {
      const rows = await apiFetch<EmailTemplateItem[]>(
        "/api/v1/email/templates/apply-defaults",
        token,
        { method: "POST" }
      );
      setTemplates(rows);
      if (rows.length > 0) {
        setSelectedTmpl(rows[0]);
        setEditSubject(rows[0].subject_template);
        setEditBody(rows[0].body_template);
      }
      setMsg("Plantillas de notificación en español precargadas.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando plantillas");
    }
  };

  const handleSaveTemplate = async () => {
    if (!selectedTmpl) return;
    setError(null);
    try {
      const updated = await apiFetch<EmailTemplateItem>(
        `/api/v1/email/templates/${selectedTmpl.id}`,
        token,
        {
          method: "PATCH",
          body: JSON.stringify({
            subject_template: editSubject,
            body_template: editBody,
          }),
        }
      );
      setTemplates((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
      setSelectedTmpl(updated);
      setMsg(`Plantilla '${updated.name}' guardada.`);
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando plantilla");
    }
  };

  const inboundProtocolLabel = (ch: EmailChannelItem) => {
    if (ch.inbound_protocol === "m365_graph") {
      return `M365 Graph OAuth2 (${ch.oauth_mailbox || ch.from_address})`;
    }
    if (ch.inbound_protocol !== "none" && ch.imap_host) {
      return `IMAP ${ch.imap_host}:${ch.imap_port}`;
    }
    return "Solo SMTP saliente";
  };

  const hasInboundConfigured = (ch: EmailChannelItem) =>
    ch.inbound_protocol === "m365_graph" || (ch.inbound_protocol !== "none" && Boolean(ch.imap_host));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Mail className="h-5 w-5 text-violet-600" />
          <h3 className="text-base font-semibold text-slate-900">
            Correo Saliente (SMTP), Buzón Entrante (Microsoft 365 / IMAP) y Plantillas
          </h3>
        </div>
        <button
          type="button"
          onClick={handleSeedTemplates}
          className="flex cursor-pointer items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-4 py-1.5 text-xs font-semibold text-violet-800 hover:bg-violet-100"
        >
          <Sparkles className="h-3.5 w-3.5" /> Cargar plantillas en español
        </button>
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

      {/* Channel creation / edition & connection test */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-xs font-semibold text-slate-800">
            {editingId ? "Editar Canal de Correo" : "Configurar Canal de Correo"}
          </h4>
          {editingId && (
            <button
              type="button"
              onClick={resetForm}
              className="flex cursor-pointer items-center gap-1 rounded-full border border-slate-200 px-3 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50"
            >
              <X className="h-3 w-3" /> Cancelar edición
            </button>
          )}
        </div>

        <div className="grid gap-3 md:grid-cols-2">
          {/* Outbound SMTP */}
          <div className="space-y-2 rounded-xl border border-slate-100 bg-slate-50/70 p-3">
            <p className="text-[11px] font-semibold text-slate-700">
              SMTP Saliente (Notificaciones y Relay)
            </p>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Nombre del canal"
              className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            />
            <div className="flex gap-2">
              <input
                value={smtpHost}
                onChange={(e) => setSmtpHost(e.target.value)}
                placeholder="maysvmsmtp01.mayszl.mayszl.com"
                className="flex-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
              />
              <input
                type="number"
                value={smtpPort}
                onChange={(e) => setSmtpPort(Number(e.target.value) || 25)}
                className="w-20 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
              />
            </div>
            <input
              value={fromAddr}
              onChange={(e) => setFromAddr(e.target.value)}
              placeholder="Remitente (ej. hdesk1@mayszl.com)"
              className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            />
            <div className="grid grid-cols-2 gap-2">
              <input
                value={smtpUser}
                onChange={(e) => setSmtpUser(e.target.value)}
                placeholder="Usuario SMTP (vacío si es relay)"
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
              />
              <input
                type="password"
                value={smtpPass}
                onChange={(e) => setSmtpPass(e.target.value)}
                placeholder={
                  hasSavedSmtpPass
                    ? "Contraseña guardada (dejar vacío)"
                    : "Contraseña SMTP (opcional)"
                }
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
              />
            </div>
            <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={smtpTls}
                onChange={(e) => setSmtpTls(e.target.checked)}
              />
              Usar STARTTLS
            </label>
          </div>

          {/* Inbound Mail (M365 Graph OAuth2 / IMAP / None) */}
          <div className="space-y-2 rounded-xl border border-slate-100 bg-slate-50/70 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-[11px] font-semibold text-slate-700">
                Buzón Entrante (Correo → Ticket automático)
              </p>
              <select
                value={inboundProtocol}
                onChange={(e) => setInboundProtocol(e.target.value as InboundProtocol)}
                className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-700"
              >
                <option value="m365_graph">Microsoft 365 (Graph API / OAuth2)</option>
                <option value="imap">IMAP tradicional (SSL/TLS)</option>
                <option value="none">Sin buzón entrante (solo SMTP)</option>
              </select>
            </div>

            {inboundProtocol === "m365_graph" && (
              <div className="space-y-2">
                <div className="flex items-start gap-2 rounded-lg border border-violet-200 bg-violet-50/70 px-2.5 py-1.5 text-[11px] text-violet-900">
                  <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-violet-600" />
                  <span>
                    Usa Autenticación Moderna (OAuth2) de <strong>Microsoft Entra ID</strong> con
                    permiso de aplicación <code className="font-mono">Mail.ReadWrite</code>. No
                    requiere contraseña del buzón.
                  </span>
                </div>
                <div className="flex gap-2">
                  <input
                    value={oauthMailbox}
                    onChange={(e) => setOauthMailbox(e.target.value)}
                    placeholder="Buzón M365 (ej. hdesk1@mayszl.com)"
                    className="flex-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                  />
                  <input
                    value={imapFolder}
                    onChange={(e) => setImapFolder(e.target.value)}
                    placeholder="INBOX"
                    className="w-28 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                  />
                </div>
                <input
                  value={oauthTenantId}
                  onChange={(e) => setOauthTenantId(e.target.value)}
                  placeholder="Tenant ID (ID de directorio / inquilino)"
                  className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs"
                />
                <input
                  value={oauthClientId}
                  onChange={(e) => setOauthClientId(e.target.value)}
                  placeholder="Client ID (ID de aplicación)"
                  className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs"
                />
                <input
                  type="password"
                  value={oauthClientSecret}
                  onChange={(e) => setOauthClientSecret(e.target.value)}
                  placeholder={
                    hasSavedOauthSecret
                      ? "Client Secret guardado (dejar vacío para conservar)"
                      : "Client Secret (Valor del secreto de cliente)"
                  }
                  className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs"
                />
              </div>
            )}

            {inboundProtocol === "imap" && (
              <div className="space-y-2">
                <div className="flex gap-2">
                  <input
                    value={imapHost}
                    onChange={(e) => setImapHost(e.target.value)}
                    placeholder="imap.midominio.com"
                    className="flex-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                  />
                  <input
                    type="number"
                    value={imapPort}
                    onChange={(e) => setImapPort(Number(e.target.value) || 993)}
                    className="w-20 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    value={imapUser}
                    onChange={(e) => setImapUser(e.target.value)}
                    placeholder="Usuario IMAP"
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                  />
                  <input
                    type="password"
                    value={imapPass}
                    onChange={(e) => setImapPass(e.target.value)}
                    placeholder={
                      hasSavedImapPass ? "Contraseña guardada (vacío)" : "Contraseña IMAP"
                    }
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                  />
                </div>
                <div className="flex items-center gap-3">
                  <input
                    value={imapFolder}
                    onChange={(e) => setImapFolder(e.target.value)}
                    placeholder="INBOX"
                    className="w-32 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                  />
                  <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-600">
                    <input
                      type="checkbox"
                      checked={imapSsl}
                      onChange={(e) => setImapSsl(e.target.checked)}
                    />
                    SSL/TLS (993)
                  </label>
                </div>
              </div>
            )}

            {inboundProtocol === "none" && (
              <p className="rounded-lg border border-slate-200 bg-white px-3 py-4 text-xs text-slate-500">
                Este canal solo enviará notificaciones salientes vía SMTP. No leerá correos
                entrantes.
              </p>
            )}
          </div>
        </div>

        {testResult && (
          <div
            className={`mt-3 rounded-xl border px-3 py-2 text-xs ${
              testResult.ok
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : "border-amber-200 bg-amber-50 text-amber-900"
            }`}
          >
            <p className="font-semibold">
              Resultado de prueba:{" "}
              {testResult.ok ? "Conexión exitosa" : "Falló alguna conexión"}
            </p>
            <p>
              SMTP: {testResult.smtp.ok ? "OK" : `Error — ${testResult.smtp.error}`}
            </p>
            {(testResult.inbound?.tested || testResult.imap.tested) && (
              <p>
                {testResult.inbound?.protocol === "m365_graph"
                  ? "Microsoft 365 Graph OAuth2"
                  : "IMAP"}
                :{" "}
                {(testResult.inbound?.ok ?? testResult.imap.ok)
                  ? `OK${
                      testResult.inbound?.details
                        ? ` — Buzón ${testResult.inbound.details.mailbox} (${testResult.inbound.details.folder}: ${testResult.inbound.details.unread_count} sin leer / ${testResult.inbound.details.total_count} total)`
                        : ""
                    }`
                  : `Error — ${testResult.inbound?.error || testResult.imap.error}`}
              </p>
            )}
          </div>
        )}

        <div className="mt-3 flex flex-wrap justify-end gap-2">
          <button
            type="button"
            disabled={testing}
            onClick={handleTestConnection}
            className="flex cursor-pointer items-center gap-1.5 rounded-full border border-slate-200 bg-white px-4 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Plug className="h-3.5 w-3.5 text-violet-600" />
            {testing ? "Probando..." : "Probar conexión"}
          </button>
          <button
            type="button"
            onClick={handleSaveChannel}
            className="flex cursor-pointer items-center gap-1.5 rounded-full bg-slate-900 px-5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" />{" "}
            {editingId ? "Actualizar canal" : "Guardar canal"}
          </button>
        </div>

        {channels.length > 0 && (
          <div className="mt-4 space-y-2 border-t border-slate-100 pt-3">
            <p className="text-[11px] font-semibold text-slate-500">Canales registrados</p>
            {channels.map((ch) => (
              <div
                key={ch.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-xs"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="font-semibold text-slate-900">{ch.name}</p>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                        ch.inbound_protocol === "m365_graph"
                          ? "bg-violet-100 text-violet-800"
                          : ch.imap_host
                            ? "bg-sky-100 text-sky-800"
                            : "bg-slate-100 text-slate-600"
                      }`}
                    >
                      {inboundProtocolLabel(ch)}
                    </span>
                  </div>
                  <p className="mt-0.5 text-[11px] text-slate-500">
                    SMTP: {ch.smtp_host}:{ch.smtp_port} ({ch.from_address})
                    {ch.last_polled_at
                      ? ` · Última lectura: ${new Date(ch.last_polled_at).toLocaleString("es-PA")}`
                      : ""}
                  </p>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => loadChannelForEdit(ch)}
                    className="flex cursor-pointer items-center gap-1 rounded-full border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                    title="Editar canal"
                  >
                    <Edit3 className="h-3 w-3" /> Editar
                  </button>
                  <button
                    type="button"
                    disabled={testing}
                    onClick={() => handleTestSavedChannel(ch)}
                    className="flex cursor-pointer items-center gap-1 rounded-full border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                    title="Probar conexión"
                  >
                    <Plug className="h-3 w-3 text-violet-600" /> Probar
                  </button>
                  {hasInboundConfigured(ch) && (
                    <button
                      type="button"
                      disabled={pollingId === ch.id}
                      onClick={() => handlePollChannel(ch)}
                      className="flex cursor-pointer items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-[11px] font-medium text-violet-800 hover:bg-violet-100"
                      title="Leer correos nuevos ahora"
                    >
                      {pollingId === ch.id ? (
                        <RefreshCw className="h-3 w-3 animate-spin" />
                      ) : (
                        <Inbox className="h-3 w-3" />
                      )}
                      Leer buzón
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => handleDeleteChannel(ch.id)}
                    className="cursor-pointer p-1 text-slate-400 hover:text-red-600"
                    title="Eliminar canal"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Email templates editor */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <h4 className="mb-3 text-xs font-semibold text-slate-800">
          Plantillas de Notificación Editables ({templates.length})
        </h4>
        {templates.length === 0 ? (
          <p className="text-xs text-slate-400">
            Haz clic en “Cargar plantillas en español” para generar las plantillas base.
          </p>
        ) : (
          <div className="grid gap-4 md:grid-cols-3">
            <div className="space-y-1.5">
              {templates.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => {
                    setSelectedTmpl(t);
                    setEditSubject(t.subject_template);
                    setEditBody(t.body_template);
                  }}
                  className={`w-full cursor-pointer rounded-xl border px-3 py-2 text-left text-xs transition ${
                    selectedTmpl?.id === t.id
                      ? "border-violet-400 bg-violet-50 font-semibold text-violet-900"
                      : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  <p>{t.name}</p>
                  <p className="font-mono text-[10px] text-slate-400">{t.template_code}</p>
                </button>
              ))}
            </div>
            {selectedTmpl && (
              <div className="space-y-3 md:col-span-2">
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-slate-600">
                    Asunto del correo
                  </label>
                  <input
                    value={editSubject}
                    onChange={(e) => setEditSubject(e.target.value)}
                    className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-slate-600">
                    Cuerpo del mensaje
                  </label>
                  <textarea
                    rows={6}
                    value={editBody}
                    onChange={(e) => setEditBody(e.target.value)}
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 font-mono text-xs"
                  />
                </div>
                {selectedTmpl.available_variables.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] text-slate-500">Variables:</span>
                    {selectedTmpl.available_variables.map((v) => (
                      <button
                        key={v}
                        type="button"
                        onClick={() => setEditBody((prev) => `${prev}{{${v}}}`)}
                        className="cursor-pointer rounded-full bg-slate-100 px-2 py-0.5 font-mono text-[10px] text-violet-700 hover:bg-violet-100"
                      >
                        {`{{${v}}}`}
                      </button>
                    ))}
                  </div>
                )}
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={handleSaveTemplate}
                    className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 text-xs font-semibold text-white"
                  >
                    Guardar plantilla
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
