import { apiFetch, confirmAction, getApiBase, showError, showToast } from '../common.js?v=149';

function getIdentifier(params) {
  const routePart = decodeURIComponent((location.hash.split('?')[0].split('/').pop() || '').trim());
  return params?.get?.('id') || routePart;
}

function redirectToEmployeeLogin() {
  const returnTo = location.hash || '#/empleado/recibos';
  location.hash = `#/login?role=empleado&redirect=${encodeURIComponent(returnTo)}`;
}

function showLoginPrompt(errorEl) {
  showError(errorEl, 'Tu sesión no está autenticada. Iniciá sesión para continuar con este legajo.');
  errorEl.classList.remove('hidden');
  const loginButton = document.createElement('button');
  loginButton.type = 'button';
  loginButton.className = 'btn btn-secondary mt-8';
  loginButton.textContent = 'Iniciar sesión';
  loginButton.onclick = redirectToEmployeeLogin;
  errorEl.appendChild(loginButton);
}

async function fetchPendingLegajoPdf(identifier) {
  const response = await fetch(
    `${getApiBase()}/api/employee-legajos/pending/${encodeURIComponent(identifier)}/pdf`,
    {
      credentials: 'include',
      headers: { 'X-Requested-With': 'XMLHttpRequest' },
    },
  );

  if (!response.ok) {
    const contentType = response.headers.get('content-type') || '';
    const body = contentType.includes('application/json')
      ? await response.json()
      : await response.text();
    throw {
      status: response.status,
      body,
      detail: body?.detail || body,
    };
  }

  return URL.createObjectURL(await response.blob());
}

export async function render(container, params) {
  const identifier = getIdentifier(params);
  container.innerHTML = `
    <section class="legajo-sign-page">
      <header class="sign-page-header">
        <div>
          <p class="section-label">Firma electrónica segura</p>
          <h1 class="sign-page-title">Revisá y firmá tu legajo</h1>
          <p id="legajoSignInfo" class="sign-page-subtitle">Cargando solicitud...</p>
        </div>
        <div class="sign-assurance"><span class="sign-assurance-dot"></span> Conexión protegida</div>
      </header>
      <div id="legajoSignError" class="hidden sign-feedback" role="alert"></div>
      <div id="legajoSignNoSignature" class="hidden legajo-sign-notice">
        <div>
          <h2>Configurá tu firma guardada</h2>
          <p class="small-muted">Para firmar este legajo, primero registrá tu firma desde Mi Perfil.</p>
        </div>
        <button id="goToSignatureProfile" class="btn btn-primary" type="button">Ir a Mi Perfil</button>
      </div>
      <div id="legajoSignContent" class="hidden">
        <div class="legajo-sign-grid">
          <section class="legajo-sign-document">
            <div class="sign-pdf-header">
              <div><span class="section-label">Vista previa</span><h2>Legajo completo</h2></div>
              <span class="badge neutral">Revisá todas las páginas</span>
            </div>
            <iframe id="legajoSignPdf" title="Legajo pendiente de firma"></iframe>
            <button id="legajoSignRetryPreview" class="btn btn-secondary mt-8 hidden" type="button">Reintentar vista previa</button>
          </section>
          <aside class="card legajo-sign-confirm">
            <div class="sign-section-heading">
              <span class="sign-step-number">1</span>
              <div><h2>Confirmá tus datos</h2><p class="small-muted">La firma se aplicará a todas las páginas.</p></div>
            </div>
            <div class="form-group">
              <label for="legajoSignCuil">Tu CUIL</label>
              <input id="legajoSignCuil" class="input" type="text" inputmode="numeric" autocomplete="off" maxlength="16" placeholder="Ingresá tu CUIL" />
            </div>
            <div class="legajo-sign-actions">
              <button id="legajoSignSubmit" class="btn btn-primary" type="button" disabled>Confirmar y firmar legajo</button>
              <button id="legajoSignBack" class="btn btn-ghost" type="button">Volver a Mis Documentos</button>
            </div>
          </aside>
        </div>
      </div>
    </section>
  `;

  const info = container.querySelector('#legajoSignInfo');
  const errorEl = container.querySelector('#legajoSignError');
  const content = container.querySelector('#legajoSignContent');
  const noSignature = container.querySelector('#legajoSignNoSignature');
  const submit = container.querySelector('#legajoSignSubmit');
  const pdfFrame = container.querySelector('#legajoSignPdf');
  const retryPreview = container.querySelector('#legajoSignRetryPreview');

  container.querySelector('#goToSignatureProfile').onclick = () => {
    location.hash = '#/empleado/perfil';
  };
  container.querySelector('#legajoSignBack').onclick = () => {
    location.hash = '#/empleado/recibos';
  };

  if (!identifier) {
    showError(errorEl, 'No se encontró el identificador de la solicitud.');
    errorEl.classList.remove('hidden');
    info.textContent = '';
    return;
  }

  let legajo;
  try {
    legajo = await apiFetch(`/api/employee-legajos/pending/${encodeURIComponent(identifier)}`);
  } catch (error) {
    const detail = error?.body?.detail;
    if (error?.status === 401 || detail === 'not_authenticated') {
      showLoginPrompt(errorEl);
      info.textContent = '';
      return;
    }
    const messages = {
      cuil_incorrecto: 'El CUIL ingresado no coincide con el registrado para este legajo.',
      signature_required: 'No encontramos una firma guardada. Registrala desde Mi Perfil antes de continuar.',
      solicitud_de_firma_vencida_o_completada: 'La solicitud venció o ya fue firmada.',
      solicitud_de_firma_ya_en_proceso: 'La firma ya está siendo procesada. Esperá un momento y revisá Mis Documentos.',
    };
    showError(errorEl, messages[detail] || error);
    errorEl.classList.remove('hidden');
    info.textContent = '';
    return;
  }

  info.textContent = `${legajo.organization_name} · ${legajo.employee_name} · Solicitud del ${new Date(legajo.created_at).toLocaleString('es-AR')}`;
  if (!legajo.has_signature) {
    noSignature.classList.remove('hidden');
    return;
  }
  content.classList.remove('hidden');

  let previewUrl;
  const revokePreviewUrl = () => {
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
      previewUrl = null;
    }
  };
  let cleanupRegistered = false;
  const loadPreview = async () => {
    retryPreview.disabled = true;
    try {
      const nextPreviewUrl = await fetchPendingLegajoPdf(identifier);
      revokePreviewUrl();
      previewUrl = nextPreviewUrl;
      pdfFrame.src = previewUrl;
      submit.disabled = false;
      errorEl.classList.add('hidden');
      retryPreview.classList.add('hidden');
      if (!cleanupRegistered) {
        window.addEventListener('hashchange', revokePreviewUrl, { once: true });
        window.addEventListener('pagehide', revokePreviewUrl, { once: true });
        cleanupRegistered = true;
      }
    } catch (error) {
      const detail = error?.body?.detail;
      if (error?.status === 401 || detail === 'not_authenticated') {
        showLoginPrompt(errorEl);
        retryPreview.classList.add('hidden');
      } else {
        showError(errorEl, error);
        errorEl.classList.remove('hidden');
        retryPreview.classList.remove('hidden');
      }
    } finally {
      retryPreview.disabled = false;
    }
  };
  retryPreview.onclick = loadPreview;
  await loadPreview();

  submit.onclick = async () => {
    const cuil = container.querySelector('#legajoSignCuil').value.trim();
    if (!cuil) {
      showToast('Ingresá tu CUIL para continuar.', 'warning');
      return;
    }
    if (!await confirmAction('¿Confirmás tu CUIL y la firma electrónica de todas las páginas de este legajo?')) return;
    submit.disabled = true;
    submit.textContent = 'Firmando...';
    try {
      await apiFetch(`/api/employee-legajos/pending/${encodeURIComponent(identifier)}/sign`, {
        method: 'POST',
        body: { cuil },
      });
      showToast('Legajo firmado correctamente.', 'success');
      location.hash = '#/empleado/recibos';
    } catch (error) {
      const detail = error?.body?.detail;
      const messages = {
        cuil_incorrecto: 'El CUIL ingresado no coincide con el registrado para este legajo.',
        signature_required: 'No encontramos una firma guardada. Registrala desde Mi Perfil antes de continuar.',
        solicitud_de_firma_vencida_o_completada: 'La solicitud venció o ya fue firmada.',
        solicitud_de_firma_ya_en_proceso: 'La firma ya está siendo procesada. Esperá un momento y revisá Mis Documentos.',
      };
      showError(errorEl, messages[detail] || error);
      errorEl.classList.remove('hidden');
    } finally {
      submit.disabled = false;
      submit.textContent = 'Confirmar CUIL y firmar legajo';
    }
  };
}
