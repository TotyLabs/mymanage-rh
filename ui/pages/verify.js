import { apiFetch, esc } from '../common.js?v=149';

function getVerifyId() {
  const match = (window.location.hash || '').match(/^#\/verify\/([^?]+)/);
  return match ? match[1] : null;
}

function renderError(container, message) {
  container.innerHTML = `
    <section class="card verify-card verify-card-invalid mx-auto" style="max-width: 700px; margin-top: 40px;">
      <div class="verify-card-header text-center">
        <h1 class="verify-title">No se pudo validar el documento</h1>
        <p class="verify-subtitle">${esc(message)}</p>
      </div>
    </section>
  `;
}

function renderResult(container, result) {
  const altered = result.integrity_status === 'red';
  const color = altered ? 'var(--error-solid)' : 'var(--success-solid)';
  const documentType = result.document_type === 'legajo' ? 'Legajo' : 'Recibo';
  const title = altered ? 'Documento alterado' : 'El documento es válido';
  const message = altered
    ? 'La verificación detectó una diferencia o inconsistencia en el documento.'
    : 'El documento superó las verificaciones de integridad disponibles.';
  const signedAt = result.signed_at
    ? new Date(result.signed_at).toLocaleString('es-AR')
    : 'No disponible';
  const downloadUrl = result.download_url ? esc(result.download_url) : '';
  const loginUrl = `#/login?redirect=${encodeURIComponent(window.location.hash || '#/')}`;
  const auditButton = result.audit_verification_id
    ? `<a class="btn btn-secondary" href="/api/audit/${encodeURIComponent(result.audit_verification_id)}/pdf">Descargar informe de auditoría</a>`
    : '';
  const supportUrl = '#/soporte';

  container.innerHTML = `
    <section class="card verify-card mx-auto" style="max-width: 760px; margin: 40px auto; overflow: hidden;">
      <header style="padding: 24px; border-bottom: 1px solid var(--slate-200);">
        <div style="display: inline-block; padding: 8px 14px; border-radius: 999px; color: ${color}; border: 1px solid ${color}; font-weight: 700;">
          Verificación de integridad
        </div>
        <h1 class="verify-title mt-16">Verificación del ${esc(documentType.toLowerCase())}</h1>
        <p class="verify-subtitle">
          ${esc(result.organization || 'Organización no disponible')}
          ${signedAt ? ` · ${esc(signedAt)}` : ''}
        </p>
        <p class="text-caption text-muted">Código de verificación: ${esc(result.verification_id || '')}</p>
      </header>

      <div style="padding: 32px 24px;">
        <div style="border-left: 5px solid ${color}; padding: 20px 22px; background: var(--slate-50, #f8fafc);">
          <h2 style="margin: 0 0 8px; color: ${color};">${esc(title)}</h2>
          <p style="margin: 0;">${esc(message)}</p>
        </div>
        <div class="verify-actions mt-24" style="display: flex; flex-wrap: wrap; gap: 12px;">
          ${altered
            ? `<a class="btn btn-primary" href="${supportUrl}">Contactar a soporte</a>`
            : `${downloadUrl ? `<a class="btn btn-primary" href="${downloadUrl}">Descargar ${esc(documentType.toLowerCase())}</a>` : ''}${auditButton}`}
        </div>
        <p class="small-muted mt-12">
          La descarga requiere sesión y permisos sobre el documento.
          <a href="${esc(loginUrl)}">Iniciar sesión</a>
        </p>
      </div>
    </section>
  `;
}

export async function render(container) {
  const publicId = getVerifyId();
  if (!publicId) {
    renderError(container, 'No se proporcionó un identificador de verificación.');
    return;
  }

  container.innerHTML = `
    <section class="verify-shell">
      <div class="verify-loading">Verificando el documento y sus firmas...</div>
    </section>
  `;

  try {
    const result = await apiFetch(`/api/receipts/v/${encodeURIComponent(publicId)}`);
    renderResult(container, result);
  } catch (error) {
    console.error('Public document verification failed', error);
    if (error?.status === 401) {
      renderError(container, 'Iniciá sesión para verificar el documento.');
    } else if (error?.status === 403) {
      renderError(container, 'Este documento no está vinculado a tu cuenta ni a tu empresa.');
    } else {
      renderError(container, 'El identificador no existe o el servidor no pudo completar la verificación.');
    }
  }
}
