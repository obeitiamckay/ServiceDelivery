import { useEffect, useState } from "react";
import { CheckCircle2, Mail, Plug, Plus, Sparkles, Trash2 } from "lucide-react";
import { apiFetch } from "../../lib/api";

interface EmailChannelItem {
  id: string;
  catalog_id: string | null;
  name: string;
  smtp_host: string;
  smtp_port: number;
  smtp_use_tls: boolean;
  smtp_username: string;
  from_address: string;
  imap_host: string | null;
  imap_port: number;
  imap_use_ssl: boolean;
  imap_username: string | null;
  imap_folder: string;
  is_active: boolean;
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

  // Channel form
  const [name, setName] = useState("Buzón Mesa de Ayuda");
  const [smtpHost, setSmtpHost] = useState("");
  const [smtpPort, setSmtpPort] = useState(587);
  const [smtpTls, setSmtpTls] = useState(true);
  const [smtpUser, setSmtpUser] = useState("");
  const [smtpPass, setSmtpPass] = useState("");
  const [fromAddr, setFromAddr] = useState("");

  const [imapHost, setImapHost] = useState("");
  const [imapPort, setImapPort] = useState(993);
  const [imapSsl, setImapSsl] = useState(true);
  const [imapUser, setImapUser] = useState("");
  const [imapPass, setImapPass] = useState("");
  const [imapFolder, setImapFolder] = useState("INBOX");

  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<TestResult | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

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
          smtp_host: smtpHost.trim(),
          smtp_port: smtpPort,
          smtp_use_tls: smtpTls,
          smtp_username: smtpUser.trim(),
          smtp_password: smtpPass,
          from_address: fromAddr.trim() || "soporte@empresa.local",
          imap_host: imapHost.trim() || null,
          imap_port: imapPort,
          imap_use_ssl: imapSsl,
          imap_username: imapUser.trim() || null,
          imap_password: imapPass || null,
          imap_folder: imapFolder.trim() || "INBOX",
        }),
      });
      setTestResult(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error ejecutando prueba de correo");
    } finally {
      setTesting(false);
    }
  };

  const handleCreateChannel = async () => {
    if (!smtpHost.trim() || !fromAddr.trim()) {
      setError("Servidor SMTP y dirección remitente son obligatorios.");
      return;
    }
    setError(null);
    setMsg(null);
    try {
      await apiFetch("/api/v1/email/channels", token, {
        method: "POST",
        body: JSON.stringify({
          catalog_id: catalogId || null,
          name: name.trim() || "Canal de Correo",
          smtp_host: smtpHost.trim(),
          smtp_port: smtpPort,
          smtp_use_tls: smtpTls,
          smtp_username: smtpUser.trim(),
          smtp_password: smtpPass,
          from_address: fromAddr.trim(),
          imap_host: imapHost.trim() || null,
          imap_port: imapPort,
          imap_use_ssl: imapSsl,
          imap_username: imapUser.trim() || null,
          imap_password: imapPass || null,
        }),
      });
      setMsg("Canal SMTP/IMAP guardado correctamente.");
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando canal de correo");
    }
  };

  const handleDeleteChannel = async (id: string) => {
    try {
      await apiFetch(`/api/v1/email/channels/${id}`, token, { method: "DELETE" });
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando canal");
    }
  };

  const handleSeedTemplates = async () => {
    setError(null);
    try {
      const rows = await apiFetch<EmailTemplateItem[]>("/api/v1/email/templates/apply-defaults", token, {
        method: "POST",
      });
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

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Mail className="h-5 w-5 text-violet-600" />
          <h3 className="text-base font-semibold text-slate-900">
            Correo Saliente (SMTP), Buzón Entrante (IMAP) y Plantillas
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
          <CheckCircle2 className="h-4 w-4" /> {msg}
        </div>
      )}

      {/* Channel creation & connection test */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <h4 className="mb-3 text-xs font-semibold text-slate-800">Configurar Canal SMTP / IMAP</h4>
        <div className="grid gap-3 md:grid-cols-2">
          <div className="space-y-2 rounded-xl border border-slate-100 bg-slate-50/70 p-3">
            <p className="text-[11px] font-semibold text-slate-700">SMTP Saliente (Notificaciones)</p>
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
                placeholder="smtp.office365.com"
                className="flex-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
              />
              <input
                type="number"
                value={smtpPort}
                onChange={(e) => setSmtpPort(Number(e.target.value) || 587)}
                className="w-20 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
              />
            </div>
            <input
              value={fromAddr}
              onChange={(e) => setFromAddr(e.target.value)}
              placeholder="Remitente (ej. soporte@miempresa.com)"
              className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            />
            <div className="grid grid-cols-2 gap-2">
              <input
                value={smtpUser}
                onChange={(e) => setSmtpUser(e.target.value)}
                placeholder="Usuario SMTP (opcional)"
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
              />
              <input
                type="password"
                value={smtpPass}
                onChange={(e) => setSmtpPass(e.target.value)}
                placeholder="Contraseña SMTP"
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

          <div className="space-y-2 rounded-xl border border-slate-100 bg-slate-50/70 p-3">
            <p className="text-[11px] font-semibold text-slate-700">
              IMAP Entrante (Buzón → Ticket automático, opcional)
            </p>
            <div className="flex gap-2">
              <input
                value={imapHost}
                onChange={(e) => setImapHost(e.target.value)}
                placeholder="outlook.office365.com"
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
                placeholder="Contraseña IMAP"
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
              Resultado de prueba: {testResult.ok ? "Conexión exitosa" : "Falló alguna conexión"}
            </p>
            <p>
              SMTP: {testResult.smtp.ok ? "OK" : `Error — ${testResult.smtp.error}`}
            </p>
            {testResult.imap.tested && (
              <p>
                IMAP: {testResult.imap.ok ? "OK" : `Error — ${testResult.imap.error}`}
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
            onClick={handleCreateChannel}
            className="flex cursor-pointer items-center gap-1.5 rounded-full bg-slate-900 px-5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" /> Guardar canal
          </button>
        </div>

        {channels.length > 0 && (
          <div className="mt-4 space-y-2 border-t border-slate-100 pt-3">
            <p className="text-[11px] font-semibold text-slate-500">Canales registrados</p>
            {channels.map((ch) => (
              <div
                key={ch.id}
                className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
              >
                <div>
                  <p className="font-semibold text-slate-900">{ch.name}</p>
                  <p className="text-[11px] text-slate-500">
                    SMTP: {ch.smtp_host}:{ch.smtp_port} ({ch.from_address})
                    {ch.imap_host ? ` · IMAP: ${ch.imap_host}:${ch.imap_port}` : ""}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => handleDeleteChannel(ch.id)}
                  className="cursor-pointer text-slate-400 hover:text-red-600"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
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
