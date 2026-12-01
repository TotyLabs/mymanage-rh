/**
 * Vista de firma frictionless: /sign/:token
 * Flujo: Token → OTP (SMS/Email) → CUIL + Firma → Éxito
 * NO requiere registro ni login.
 */
import { apiFetch, apiUrl, showError, showToast, confirmAction, esc } from '../common.js?v=149';

function el(id, ctx = document) {
  return (ctx || document).querySelector(`#${id}`);
}

function openModal(id, container) {
  const modal = el(id, container);
  if (!modal) return;
  modal.classList.remove('hidden');
  modal.setAttribute('aria-hidden', 'false');
}

function closeModal(id, container) {
  const modal = el(id, container);
  if (!modal) return;
  modal.classList.add('hidden');
  modal.setAttribute('aria-hidden', 'true');
}

export async function render(container, params) {
  const path = (location.hash || '').replace('#', '');
  const tokenMatch = path.match(/\/sign\/([a-z0-9\-_]+)/i);
  const token = tokenMatch ? tokenMatch[1] : (params && params.get && params.get('token')) || null;
  const redirectToSign = encodeURIComponent(`#${path}`);

  if (!token || token.length < 32) {
    container.innerHTML = `
      <section class="sign-message-shell">
        <div class="sign-message-icon" aria-hidden="true">!</div>
        <p class="section-label">Firma electrónica</p>
        <h1 class="card-title mb-8">Enlace inválido</h1>
        <p class="small-muted mb-24">El enlace no es válido o está incompleto. Usá el enlace que recibiste por correo o solicitá uno nuevo a tu empresa.</p>
        <a class="btn btn-secondary" href="#/select-role">Volver al inicio</a>
      </section>
    `;
    return;
  }

  // GAP-AUTH: Enforce registration/login before signing
  const user = window.__USER_CACHE__; // We check the global cache from router.js
  
  if (!user) {
    container.innerHTML = `
      <section class="sign-message-shell">
        <div class="sign-message-icon" aria-hidden="true">01</div>
        <p class="section-label">Firma electrónica</p>
        <h1 class="card-title mb-12">Iniciá sesión para continuar</h1>
        <p class="small-muted mb-24">Accedé con tu cuenta de empleado. Después volverás automáticamente a este documento para firmarlo.</p>
        <div class="sign-message-actions">
          <a href="#/auth?role=empleado&redirect=${redirectToSign}" class="btn btn-primary">Crear cuenta</a>
          <a href="#/login?role=empleado&redirect=${redirectToSign}" class="btn btn-secondary">Ya tengo cuenta</a>
        </div>
      </section>
    `;
    return;
  }

  // Load token data to verify identity
  let tokenData = null;
  try {
    tokenData = await apiFetch(`/api/signature-requests/${token}/info`);
    
    // Check if user is the correct recipient
    if (user.employee_id && tokenData.employee_id && user.employee_id !== tokenData.employee_id) {
       container.innerHTML = `
        <section class="sign-message-shell">
          <div class="sign-message-icon sign-message-icon--warning" aria-hidden="true">!</div>
          <p class="section-label">Verificación de identidad</p>
          <h1 class="card-title mb-12">Este documento pertenece a otra cuenta</h1>
          <p class="small-muted mb-8">El enlace de firma pertenece a otro empleado. Por seguridad, solo podés firmar tus propios documentos.</p>
          <p class="small-muted mb-24">Sesión iniciada como <strong>${esc(user.full_name)}</strong>.</p>
          <div class="sign-message-actions">
            <button class="btn btn-secondary" onclick="logout()">Cerrar sesión</button>
            <a href="#/empleado/recibos" class="btn btn-primary">Ir a mis recibos</a>
          </div>
        </section>
      `;
      return;
    }
  } catch (e) {
    console.error('Error fetching token info:', e);
    // Fallback: If we can't verify, we'll continue and the API will fail later if needed,
    // but the token info is public enough to check here.
  }

  // ─── Shell ───
  container.innerHTML = `
    <section class="sign-shell-unified" id="signCard">
      <header class="sign-page-header">
        <div>
          <p class="section-label">Firma electrónica segura</p>
          <h1 class="sign-page-title">Revisá y firmá tu documento</h1>
          <p id="signTokenNotice" class="sign-page-subtitle"></p>
        </div>
        <div class="sign-assurance"><span class="sign-assurance-dot"></span> Conexión protegida</div>
      </header>

      <div id="signError" class="hidden sign-feedback" role="alert"></div>

      <!-- STEP 0: OTP Verification (shown first) -->
      <div id="signOtpStep" class="hidden sign-otp-card">
        <div class="sign-section-heading">
          <span class="sign-step-number">1</span>
          <div>
            <h2>Confirmá tu identidad</h2>
            <p class="small-muted" id="otpChannelHint">Enviamos un código de verificación</p>
          </div>
        </div>
        <p class="small-muted sign-otp-destination">Al contacto registrado <strong id="otpDestHint"></strong></p>

        <div class="sign-otp-controls">
          <input id="signOtpCode" type="text" maxlength="6" inputmode="numeric" autocomplete="one-time-code"
                 class="input sign-otp-input" placeholder="000000" aria-label="Código de verificación de seis dígitos" />
          <button id="signVerifyOtp" class="btn btn-primary">Validar código</button>
        </div>

        <div id="otpStatus" class="hidden sign-feedback" role="alert"></div>
        <div class="sign-otp-links">
          <button id="signResendOtp" class="link small" disabled>Reenviar código (<span id="resendTimer">60</span>s)</button>
          <button id="signFallbackChannel" class="link small hidden">Validar por Email</button>
        </div>
        <div id="otpNoContact" class="hidden notice-panel warning mt-16">
          No hay teléfono ni email registrado en tu legajo. Contactá a RRHH para actualizar tus datos.
        </div>
      </div>

      <!-- MAIN CONTENT (unlocked after OTP) -->
      <div id="signContent" class="hidden">
        <div class="sign-grid">

          <!-- Column 1: Document View -->
          <div class="sign-pdf-column">
            <div class="sign-pdf-viewer">
              <div class="sign-pdf-header">
                <div><span class="section-label">Vista previa</span><h2>Documento a firmar</h2></div>
                <div id="signStatus" class="sign-otp-status-badge sign-otp-success">Identidad verificada</div>
              </div>
              <div id="pdfViewerContainer" class="sign-pdf-pages"></div>
              <iframe id="signPdfIframe" class="sign-pdf-iframe-unified hidden" title="Documento a firmar"></iframe>
            </div>
          </div>

          <!-- Column 2: Action Sidebar -->
          <aside class="sign-sidebar-sticky">
            <div id="signInfo" class="sign-info-box"></div>

            <!-- Signature Section (Unlocked) -->
            <div id="signatureSection" class="card sign-action-card sign-canvas-unlocked">
              <div class="sign-section-heading">
                <span class="sign-step-number">2</span>
                <div><h2>Confirmá y firmá</h2><p class="small-muted">La firma se incorpora al documento.</p></div>
              </div>

              <div class="form-group sign-cuil-field">
                <label for="signCuil">Confirmá tu CUIL / ID</label>
                <input id="signCuil" type="text" class="input" placeholder="Ingresá tu número sin guiones" inputmode="numeric" autocomplete="off" />
              </div>

              <div id="storedSigWrap" class="hidden sign-stored-wrap"></div>

              <div id="canvasSection" class="sign-canvas-section">
                <div class="sign-canvas-wrap">
                  <canvas id="signCanvas" width="620" height="200" class="sign-canvas"></canvas>
                </div>
                <div class="sign-canvas-toolbar">
                  <span class="small-muted">Dibujá tu firma en el recuadro</span>
                  <button id="signClear" class="link small">Limpiar</button>
                </div>
              </div>

              <div class="sign-submit-actions">
                <button id="signSubmit" class="btn btn-primary btn-lg w-full">Finalizar y firmar recibo</button>
                <button id="signReject" class="btn btn-ghost text-danger small">Observar recibo</button>
              </div>

              <textarea id="signRejectReason" class="input hidden mt-12" rows="3" placeholder="Contanos el motivo de la observación (mín. 10 caracteres)"></textarea>
            </div>
          </aside>
        </div>
      </div>

      <!-- Finished States -->
      <div id="signAlreadySigned" class="hidden sign-finished-state">
        <div class="card sign-state-card sign-state-card-success">
          <div class="sign-message-icon sign-message-icon--success" aria-hidden="true">✓</div>
          <p class="section-label">Operación completada</p>
          <h2 class="sign-state-title">Firma registrada con éxito</h2>
          <p class="small-muted mb-24">El documento fue firmado digitalmente y archivado en tu legajo.</p>
          <div class="sign-message-actions">
            <button id="signDownload" class="btn btn-primary">Descargar documento</button>
            <a class="btn btn-secondary" href="#/empleado/recibos">Ir a mis recibos</a>
          </div>
        </div>
      </div>

      <div id="signAlreadyRejected" class="hidden sign-finished-state">
        <div class="card sign-state-card">
           <div class="sign-message-icon" aria-hidden="true">i</div>
           <p class="section-label">Documento observado</p>
           <h2 class="sign-state-title">Recibimos tu observación</h2>
           <p class="small-muted">La empresa fue informada y podrá revisar el motivo que enviaste.</p>
           <a class="btn btn-secondary mt-24" href="#/empleado/recibos">Volver a mis recibos</a>
        </div>
      </div>

      <div id="signExpired" class="hidden sign-finished-state">
        <div class="card sign-state-card">
           <div class="sign-message-icon sign-message-icon--warning" aria-hidden="true">!</div>
           <p class="section-label">Firma electrónica</p>
           <h2 class="sign-state-title">Este enlace venció</h2>
           <p class="small-muted mb-24">Este enlace de firma ya no es válido.</p>
           <a class="btn btn-secondary" href="#/empleado/recibos">Volver a mis recibos</a>
        </div>
      </div>
    </section>

    <!-- Signature Required Modal -->
    <div id="sigRequiredModal" class="modal hidden">
      <div class="modal-content modal-sig-required">
        <div class="modal-body p-32 text-center">
          <span class="sign-message-icon" aria-hidden="true">!</span>
          <h2 class="text-h2 mb-12">Configurá tu firma</h2>
          <p class="small-muted mb-24">Para firmar este recibo, primero tenés que configurar tu firma digital en tu panel de control.</p>
          <button id="btnGoToDashboard" class="btn btn-primary w-full">Configurar mi firma ahora</button>
          <button id="btnCancelSigModal" class="btn btn-ghost w-full mt-8">Cerrar</button>
        </div>
      </div>
    </div>
  `;

  // ─── State ───
  let tokenInfo = null;
  let hasDrawn = false;
  let otpVerified = false;
  let resendCountdown = null;
  let otpChannel = 'sms';

  // ─── 1. Fetch Token Info ───
  try {
    tokenInfo = await apiFetch(`/api/signature-requests/${token}/info`);
    if (tokenInfo.status === 'signed') { el('signAlreadySigned', container).classList.remove('hidden'); bindFinalActions(); return; }
    if (tokenInfo.status === 'rejected') { el('signAlreadyRejected', container).classList.remove('hidden'); return; }

    el('signTokenNotice', container).textContent = `Recibo ${tokenInfo.period} · ${tokenInfo.employee}`;
  } catch (err) {
    if (err.status === 404 || err.status === 410) {
      el('signExpired', container).classList.remove('hidden');
    } else {
      showError(el('signError', container), err);
      el('signError', container).classList.remove('hidden');
    }
    return;
  }

  // ─── 2. Soft-Match / Pre-validation Skip (Requirement 11) ───
  if (tokenInfo.requires_verification === false) {
    otpVerified = true;
    el('signOtpStep', container).classList.add('hidden');
    if (tokenInfo.soft_match) {
        showToast('Identidad reconocida ✓ (Conexión segura)', 'success');
    }
    await renderSigningContent("NONE", "SOFT_MATCH");
    return;
  }

  // ─── 3. Show OTP Step ───
  if (!tokenInfo.has_phone && !tokenInfo.has_email) {
    el('signOtpStep', container).classList.remove('hidden');
    el('otpNoContact', container).classList.remove('hidden');
    // Hide the input fields
    el('signOtpCode', container).parentElement.classList.add('hidden');
    el('signResendOtp', container).classList.add('hidden');
    return;
  }

  el('signOtpStep', container).classList.remove('hidden');
  otpChannel = tokenInfo.has_phone ? 'sms' : 'email';

  // Auto-send OTP on page load
  await sendOtp(otpChannel);

  // Show email fallback if phone is primary
  if (tokenInfo.has_phone && tokenInfo.has_email) {
    el('signFallbackChannel', container).classList.remove('hidden');
    el('signFallbackChannel', container).textContent = '📧 ¿Ya no tenés este número? Validar por Email';
  }

  // ─── OTP Handlers ───

  async function sendOtp(channel) {
    otpChannel = channel;
    updateChannelHints(channel);
    startResendCooldown();

    try {
      const res = await apiFetch(`/api/signature-requests/${token}/send-otp`, {
        method: 'POST',
        body: { channel }
      });

      // Update hints with actual destination
      if (res.destination) {
        el('otpDestHint', container).textContent = res.destination;
      }
      if (res.channel !== channel) {
        // Server fell back to a different channel
        updateChannelHints(res.channel);
        otpChannel = res.channel;
      }

      showToast(res.channel === 'sms' ? 'Código enviado por SMS' : 'Código enviado por Email', 'success');
    } catch (err) {
      showError(el('otpStatus', container), err);
      el('otpStatus', container).classList.remove('hidden');
    }
  }

  function updateChannelHints(channel) {
    const hint = el('otpChannelHint', container);
    const dest = el('otpDestHint', container);

    if (channel === 'sms') {
      hint.textContent = '📱 Código enviado por SMS';
      dest.textContent = tokenInfo.employee_phone || '...';
      if (tokenInfo.has_email) {
        el('signFallbackChannel', container).classList.remove('hidden');
        el('signFallbackChannel', container).textContent = '📧 ¿Ya no tenés este número? Validar por Email';
      }
    } else {
      hint.textContent = '📧 Código enviado por Email';
      dest.textContent = 'tu correo registrado';
      el('signFallbackChannel', container).classList.add('hidden');
    }
  }

  function startResendCooldown() {
    const btn = el('signResendOtp', container);
    const timer = el('resendTimer', container);
    btn.disabled = true;
    let seconds = 60;
    timer.textContent = seconds;
    btn.innerHTML = `Reenviar código (<span id="resendTimer">${seconds}</span>s)`;

    if (resendCountdown) clearInterval(resendCountdown);
    resendCountdown = setInterval(() => {
      seconds--;
      const t = el('resendTimer', container) || btn.querySelector('span');
      if (t) t.textContent = seconds;
      if (seconds <= 0) {
        clearInterval(resendCountdown);
        btn.disabled = false;
        btn.textContent = 'Reenviar código';
      }
    }, 1000);
  }

  el('signResendOtp', container).onclick = () => sendOtp(otpChannel);
  el('signFallbackChannel', container).onclick = () => sendOtp('email');

  el('signVerifyOtp', container).onclick = async () => {
    const code = el('signOtpCode', container).value.trim();
    if (!code || code.length < 6) return showToast('Ingresá el código de 6 dígitos', 'warning');

    const btn = el('signVerifyOtp', container);
    btn.disabled = true;
    btn.textContent = 'Verificando...';

    try {
      const res = await apiFetch(`/api/signature-requests/${token}/verify-otp`, {
        method: 'POST',
        body: { code }
      });

      otpVerified = true;
      showToast('Identidad verificada correctamente ✓', 'success');

      // Transition: hide OTP step, show signing content
      el('signOtpStep', container).classList.add('hidden');
      await renderSigningContent(res.otp_channel, res.otp_destination_hash);

    } catch (err) {
      showError(el('otpStatus', container), err);
      el('otpStatus', container).classList.remove('hidden');
    } finally {
      btn.disabled = false;
      btn.textContent = 'Validar';
    }
  };

  // Allow Enter key on OTP input
  el('signOtpCode', container).addEventListener('keydown', (e) => {
    if (e.key === 'Enter') el('signVerifyOtp', container).click();
  });

  // ─── Signing Content (after OTP verified) ───

  async function renderSigningContent(otpChannelUsed, otpDestHash) {
    el('signContent', container).classList.remove('hidden');
    const pdfUrl = apiUrl(`/api/signature-requests/${token}/view`);
    const viewerContainer = el('pdfViewerContainer', container);
    const iframe = el('signPdfIframe', container);

    const totalPages = tokenInfo.page_count || 1;
    viewerContainer.classList.remove('hidden');
    iframe.classList.add('hidden');
    viewerContainer.innerHTML = '';

    for (let pageNum = 0; pageNum < totalPages; pageNum++) {
      const pageDiv = document.createElement('div');
      pageDiv.className = 'sign-document-page';

      const img = document.createElement('img');
      img.src = apiUrl(`/api/signature-requests/${token}/page/${pageNum}`);
      img.alt = `Página ${pageNum + 1}`;
      img.className = 'sign-document-image';

      img.onerror = () => {
        console.error(`Error loading page image ${pageNum}`);
        pageDiv.textContent = `No se pudo cargar la página ${pageNum + 1}. Actualizá la página para volver a intentar.`;
        pageDiv.classList.add('sign-document-page-error');
      };

      pageDiv.appendChild(img);
      viewerContainer.appendChild(pageDiv);
    }

    const softMatchBadge = (otpDestHash === 'SOFT_MATCH') 
        ? '<div class="sign-otp-status-badge sign-otp-success">Seguridad de Red: Verificada ✓</div>'
        : '<div id="signStatus" class="sign-otp-status-badge sign-otp-success">Identidad Verificada ✓</div>';

    el('signStatus', container).outerHTML = softMatchBadge;

    el('signInfo', container).innerHTML = `
      <div class="sign-info-heading"><span class="section-label">Datos del documento</span></div>
      <dl class="sign-info-list">
        <div><dt>Empleado</dt><dd>${esc(tokenInfo.employee)}</dd></div>
        <div><dt>Período</dt><dd>${esc(tokenInfo.period)}</dd></div>
        <div><dt>Organización</dt><dd>${esc(tokenInfo.organization_name)}</dd></div>
      </dl>
    `;

    // ─── Signature options: stored signature or manual canvas ───
const storedSigWrap = el('storedSigWrap', container);
const canvasSection = el('canvasSection', container);

async function configureSignatureOptions() {
  // Estado seguro por defecto:
  // si algo falla, el usuario siempre podrá dibujar una firma nueva.
  storedSigWrap.classList.add('hidden');
  storedSigWrap.innerHTML = '';
  canvasSection.classList.remove('hidden');

  try {
    const sigStatus = await apiFetch('/api/signatures/user/me');

    if (!sigStatus?.has_signature) {
      return;
    }

    /*
     * Se agrega un parámetro para evitar que el navegador reutilice
     * una imagen anterior cuando el empleado actualizó su firma.
     */
    const signatureImageUrl = apiUrl(
      `/api/signatures/user/image?v=${Date.now()}`
    );

    storedSigWrap.innerHTML = `
      <div class="card p-16 bg-slate-50">
        <label
          for="useStored"
          class="flex items-center gap-12 cursor-pointer"
        >
          <input
            type="checkbox"
            id="useStored"
            checked
            class="w-20 h-20"
          />

          <div class="flex-1">
            <strong>Usar mi firma guardada</strong>
            <div class="small-muted mt-4">
              Esta es la firma que se estampará en el documento.
            </div>
          </div>
        </label>

        <div
          id="storedSignaturePreviewWrap"
          class="mt-12 p-12 bg-white rounded border"
          style="
            min-height: 100px;
            display: flex;
            align-items: center;
            justify-content: center;
          "
        >
          <div
            id="storedSignatureLoading"
            class="small-muted"
          >
            Cargando firma guardada...
          </div>

          <img
            id="storedSignaturePreview"
            class="hidden"
            alt="Vista previa de tu firma guardada"
            draggable="false"
            style="
              display: block;
              width: auto;
              max-width: 100%;
              max-height: 120px;
              object-fit: contain;
            "
          />
        </div>

        <div
          id="storedSignatureError"
          class="hidden notice-panel warning mt-12"
        >
          No se pudo cargar la imagen de tu firma guardada.
          Podés dibujar una firma nueva para continuar.
        </div>
      </div>
    `;

    storedSigWrap.classList.remove('hidden');

    const useStoredCheckbox = el('useStored', container);
    const signaturePreview = el('storedSignaturePreview', container);
    const signatureLoading = el('storedSignatureLoading', container);
    const signaturePreviewWrap = el(
      'storedSignaturePreviewWrap',
      container
    );
    const signatureError = el('storedSignatureError', container);

    const enableStoredSignature = () => {
      useStoredCheckbox.checked = true;
      useStoredCheckbox.disabled = false;
      canvasSection.classList.add('hidden');
    };

    const disableStoredSignature = () => {
      useStoredCheckbox.checked = false;
      useStoredCheckbox.disabled = true;

      signatureLoading?.classList.add('hidden');
      signaturePreview?.classList.add('hidden');
      signaturePreviewWrap?.classList.add('hidden');
      signatureError?.classList.remove('hidden');

      canvasSection.classList.remove('hidden');
    };

    useStoredCheckbox.addEventListener('change', (event) => {
      canvasSection.classList.toggle(
        'hidden',
        event.target.checked
      );
    });

    /*
     * Se carga manualmente después de registrar onload/onerror,
     * para no perder eventos si la respuesta llega muy rápido.
     */
    signaturePreview.onload = () => {
      signatureLoading?.classList.add('hidden');
      signaturePreview.classList.remove('hidden');
      signatureError?.classList.add('hidden');

      enableStoredSignature();
    };

    signaturePreview.onerror = () => {
      console.error(
        'No se pudo cargar la firma guardada desde:',
        signatureImageUrl
      );

      disableStoredSignature();

      showToast(
        'No se pudo mostrar tu firma guardada. Podés dibujar una nueva.',
        'warning'
      );
    };

    signaturePreview.src = signatureImageUrl;

  } catch (err) {
    console.error('Error al consultar la firma guardada:', err);

    /*
     * /user/me normalmente no debería devolver 404:
     * devuelve has_signature=false.
     * Por eso cualquier error debe registrarse y no ocultarse.
     */
    storedSigWrap.classList.add('hidden');
    storedSigWrap.innerHTML = '';
    canvasSection.classList.remove('hidden');

    showToast(
      'No se pudo consultar tu firma guardada. Podés dibujar una nueva.',
      'warning'
    );
  }
}

await configureSignatureOptions();

initCanvas();

    // Scroll to signing section
    el('signatureSection', container).scrollIntoView({ behavior: 'smooth', block: 'center' });

    // ─── Submit Signature ───
    el('signSubmit', container).onclick = async () => {
      const useStored = el('useStored', container)?.checked || false;
      if (!useStored && !hasDrawn) return showToast('Por favor, dibujá tu firma en el recuadro', 'warning');

      if (!await confirmAction('¿Estás seguro de que deseas firmar este recibo con validez legal?')) return;

      const btn = el('signSubmit', container);
      btn.disabled = true;
      btn.textContent = 'Firmando...';

      try {
        await apiFetch(`/api/signature-requests/${token}/accept`, {
          method: 'POST',
          body: {
            signature_image: useStored ? 'STORED_SIGNATURE' : el('signCanvas', container).toDataURL(),
            cuil: el('signCuil', container).value
          }
        });
        el('signContent', container).classList.add('hidden');
        el('signAlreadySigned', container).classList.remove('hidden');
        bindFinalActions();
        showToast('Recibo firmado y archivado ✓', 'success');
      } catch (err) {
        if (err.body?.detail === 'signature_required') {
          openModal('sigRequiredModal', container);
        } else {
          showToast(err.body?.detail || 'Error al firmar', 'error');
        }
      } finally {
        btn.disabled = false;
        btn.textContent = 'Finalizar y Firmar Recibo';
      }
    };

    // ─── Reject ───
    el('signReject', container).onclick = () => {
      const reasonEl = el('signRejectReason', container);
      if (reasonEl.classList.contains('hidden')) {
        reasonEl.classList.remove('hidden');
        reasonEl.focus();
        return;
      }
      if (reasonEl.value.length < 10) return showToast('Por favor, detallá el motivo del rechazo (mín. 10 caracteres)', 'warning');

      (async () => {
        try {
          await apiFetch(`/api/signature-requests/${token}/reject`, { method: 'POST', body: { reason: reasonEl.value } });
          el('signContent', container).classList.add('hidden');
          el('signAlreadyRejected', container).classList.remove('hidden');
        } catch (err) {
          showToast('Error al registrar rechazo', 'error');
        }
      })();
    };
  }

  // ─── Canvas Drawing ───
  function initCanvas() {
    const canvas = el('signCanvas', container);
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    ctx.strokeStyle = '#0f172a'; ctx.lineWidth = 3; ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    let drawing = false; let last = { x: 0, y: 0 };
    const getP = (e) => {
      const r = canvas.getBoundingClientRect();
      const x = (e.touches ? e.touches[0].clientX : e.clientX) - r.left;
      const y = (e.touches ? e.touches[0].clientY : e.clientY) - r.top;
      return { x: x * (canvas.width / r.width), y: y * (canvas.height / r.height) };
    };
    canvas.onmousedown = (e) => { drawing = true; last = getP(e); hasDrawn = true; };
    canvas.onmousemove = (e) => { if(!drawing) return; e.preventDefault(); const p = getP(e); ctx.beginPath(); ctx.moveTo(last.x, last.y); ctx.lineTo(p.x, p.y); ctx.stroke(); last = p; };
    window.onmouseup = () => drawing = false;
    canvas.addEventListener('touchstart', (e) => { drawing = true; last = getP(e); hasDrawn = true; }, {passive:false});
    canvas.addEventListener('touchmove', (e) => { if(!drawing) return; e.preventDefault(); const p = getP(e); ctx.beginPath(); ctx.moveTo(last.x, last.y); ctx.lineTo(p.x, p.y); ctx.stroke(); last = p; }, {passive:false});
    el('signClear', container).onclick = () => { ctx.clearRect(0,0, canvas.width, canvas.height); hasDrawn = false; };
  }

  // ─── Final Actions (for already-signed state) ───
  function bindFinalActions() {
    const dl = el('signDownload', container);
    if (dl) dl.onclick = () => {
      const url = apiUrl(`/api/signature-requests/${token}/view`);
      const link = document.createElement('a');
      link.href = url;
      // Provide a nice fallback filename
      const filename = tokenInfo && tokenInfo.period 
          ? `Recibo_${tokenInfo.period.replace(/ /g, '_')}_firmado.pdf` 
          : 'Recibo_Firmado.pdf';
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
    };
  }

  bindFinalActions();

  // Modal handlers
  const goToDash = el('btnGoToDashboard', container);
  if (goToDash) goToDash.onclick = () => { location.hash = '#/empleado/dashboard'; };
  const cancelModal = el('btnCancelSigModal', container);
  if (cancelModal) cancelModal.onclick = () => closeModal('sigRequiredModal', container);
}