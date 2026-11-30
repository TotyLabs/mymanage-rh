function getApiBase() {
  return window.__API_BASE__ || '';
}

if (typeof window !== 'undefined') {
  try {
    window.localStorage.removeItem('token');
  } catch (error) {
    console.warn('Unable to clear legacy browser session token.', error);
  }
}

function apiUrl(path) {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${getApiBase()}${normalizedPath}`;
}

function esc(value) {
  if (value === null || value === undefined) return '';
  const div = document.createElement('div');
  div.textContent = String(value);
  return div.innerHTML;
}

/**
 * Display-side null guard. Prevents undefined, null, [object Object], 
 * and empty values from showing in UI. Returns fallback text.
 */
function safePrint(value, fallback = 'No disponible') {
  if (value === null || value === undefined) return fallback;
  // Catch raw objects/arrays that would stringify to [object Object]
  if (typeof value === 'object') return fallback;
  const s = String(value).trim();
  if (!s || s === 'undefined' || s === 'null' || s === 'NaN' || s === 'None') return fallback;
  return esc(s);
}

/**
 * Formats a date string consistently for display.
 */
function formatDate(dateStr, fallback = 'Sin fecha') {
  if (!dateStr) return fallback;
  try {
    const d = new Date(dateStr);
    if (isNaN(d.getTime())) return fallback;
    return d.toLocaleDateString('es-AR', { year: 'numeric', month: '2-digit', day: '2-digit' });
  } catch {
    return fallback;
  }
}

/**
 * Global input sanitizer: trims, strips control chars, normalizes encoding.
 */
function sanitizeInput(value) {
  if (value === null || value === undefined) return '';
  return String(value)
    .replace(/[\u0000-\u001F\u007F]/g, '')  // Strip control chars
    .replace(/\uFEFF/g, '')                  // Strip BOM
    .trim();
}

function escAttr(value) {
  if (value === null || value === undefined) return '';
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

async function safeJson(response) {
  const contentType = response.headers.get('content-type') || '';

  try {
    if (contentType.includes('application/json')) {
      return await response.json();
    }
    return await response.text();
  } catch (error) {
    return await response.text();
  }
}

function normalizeError(error, url = '') {
  if (error instanceof TypeError && error.message === 'Failed to fetch') {
    return {
      type: 'network_error',
      message: 'No pudimos conectar con el servidor. Revisá tu conexión e intentá nuevamente.',
      url,
    };
  }

  if (error && typeof error === 'object') {
    if (!error.url && url) error.url = url;
    return error;
  }

  return {
    type: 'unknown_error',
    message: typeof error === 'string' ? error : 'Ocurrió un error inesperado.',
    url,
  };
}

const API_ERROR_MESSAGES = {
  invalid_credentials: 'El usuario o la contraseña no son correctos.',
  credenciales_invalidas: 'El usuario o la contraseña no son correctos.',
  identificador_requerido: 'Ingresá tu email, DNI o usuario para continuar.',
  identificador_ambiguo_seleccione_email_unico: 'Encontramos más de una cuenta. Ingresá con tu email.',
  cuenta_desactivada: 'Esta cuenta está desactivada. Contactá al administrador de tu empresa.',
  cuenta_no_verificada: 'Verificá tu cuenta desde el enlace que enviamos a tu correo.',
  invalid_tos_content_hash: 'No pudimos validar la versión de los términos. Actualizá la página e intentá otra vez.',
  tos_content_outdated: 'Los términos se actualizaron. Revisalos y aceptalos para continuar.',
  tos_version_outdated: 'Los términos se actualizaron. Revisalos y aceptalos para continuar.',
  invitacion_invalida_o_expirada: 'La invitación no es válida o venció. Pedile a tu empresa que te envíe una nueva.',
  registro_no_permitido_o_invitacion_invalida: 'No se pudo completar el registro. Revisá la invitación o contactá a tu empresa.',
  email_previamente_registrado_requerido: 'Ingresá el email que tu empresa registró para vos.',
  email_no_coincide_con_invitacion: 'El email no coincide con la invitación.',
  email_ya_registrado: 'Ese email ya está registrado. Iniciá sesión o recuperá tu contraseña.',
  email_o_cuil_ya_registrado: 'El email o CUIL ya está asociado a una cuenta.',
  email_already_registered: 'Ese email ya está registrado. Iniciá sesión o recuperá tu contraseña.',
  empleado_preinscripto_no_encontrado: 'No encontramos una preinscripción para tus datos. Contactá a tu empresa.',
  network_error: 'No pudimos conectar con el servidor. Revisá tu conexión e intentá nuevamente.',
  unknown_error: 'Ocurrió un error inesperado. Intentá nuevamente.',
};

const HTTP_ERROR_MESSAGES = {
  400: 'Revisá los datos ingresados e intentá nuevamente.',
  401: 'Tu sesión venció o los datos de acceso no son correctos. Iniciá sesión nuevamente.',
  403: 'No tenés permiso para realizar esta acción.',
  404: 'No encontramos la información solicitada.',
  409: 'No se pudo completar porque la información cambió o ya existe. Actualizá la página e intentá nuevamente.',
  410: 'Este enlace ya venció o dejó de estar disponible.',
  413: 'El archivo supera el tamaño permitido.',
  415: 'El formato del archivo no es compatible.',
  422: 'Revisá los campos indicados e intentá nuevamente.',
  429: 'Hiciste varios intentos seguidos. Esperá un momento y volvé a probar.',
  500: 'Tuvimos un problema al procesar tu solicitud. Intentá más tarde.',
  502: 'El servicio está temporalmente no disponible. Intentá nuevamente en unos minutos.',
  503: 'El servicio está temporalmente no disponible. Intentá nuevamente en unos minutos.',
  504: 'La solicitud tardó demasiado. Intentá nuevamente.',
};

const VALIDATION_FIELD_LABELS = {
  clave: 'La clave de acceso',
  username: 'El usuario',
  email: 'El email',
  password: 'La contraseña',
  otp: 'El código de verificación',
  cuil: 'El CUIL',
  dni: 'El DNI',
  phone: 'El teléfono',
  file: 'El archivo',
};

function getValidationMessage(errors) {
  if (!Array.isArray(errors) || errors.length === 0) return null;

  const firstError = errors[0];
  if (!firstError || typeof firstError !== 'object') return null;

  const location = Array.isArray(firstError.loc) ? firstError.loc : [];
  const field = [...location].reverse().find((part) => typeof part === 'string');
  const label = VALIDATION_FIELD_LABELS[field];
  const type = String(firstError.type || '');

  if (type === 'string_too_short' && field === 'clave') {
    return 'La clave de acceso debe tener al menos 8 caracteres.';
  }
  if (type === 'missing' && label) {
    return `${label} es obligatorio.`;
  }
  if (type === 'string_too_short' && label) {
    return `${label} es demasiado corto. Revisá el valor e intentá nuevamente.`;
  }
  if (type === 'string_too_long' && label) {
    return `${label} supera la longitud permitida.`;
  }
  if ((type === 'string_pattern_mismatch' || type === 'value_error') && label) {
    return `Revisá el formato de ${label.toLowerCase().replace(/^el /, '')}.`;
  }
  if (type === 'int_parsing' || type === 'float_parsing') {
    return 'Ingresá un valor numérico válido.';
  }

  return 'Revisá los campos ingresados e intentá nuevamente.';
}

function formatErrorMessage(error, fallback = 'No se pudo completar la operación. Intentá nuevamente.') {
  let detail = error;
  const status = Number(error?.status);

  if (error && typeof error === 'object' && !(error instanceof Error)) {
    detail = error.body?.detail ?? error.detail ?? error.body?.message ?? error.message;
  } else if (error instanceof Error) {
    detail = error.message;
  }

  if (typeof detail === 'string') {
    const trimmed = detail.trim();
    if (trimmed.startsWith('[') || trimmed.startsWith('{')) {
      try {
        detail = JSON.parse(trimmed);
      } catch {
        detail = trimmed;
      }
    }
  }

  if (Array.isArray(detail)) {
    return getValidationMessage(detail) || HTTP_ERROR_MESSAGES[status] || fallback;
  }

  if (detail && typeof detail === 'object') {
    const validationMessage = getValidationMessage(detail.detail);
    if (validationMessage) return validationMessage;
    detail = detail.code ?? detail.error ?? detail.message;
  }

  if (typeof detail === 'string') {
    const code = detail.trim();
    if (API_ERROR_MESSAGES[code]) return API_ERROR_MESSAGES[code];
    const embeddedCode = Object.keys(API_ERROR_MESSAGES).find(
      (knownCode) => !['network_error', 'unknown_error'].includes(knownCode) && code.includes(knownCode),
    );
    if (embeddedCode) return API_ERROR_MESSAGES[embeddedCode];
    if (/^[a-z][a-z0-9_]{2,}$/i.test(code)) {
      return HTTP_ERROR_MESSAGES[status] || fallback;
    }
    if (
      /^(?:typeerror|referenceerror|syntaxerror|error:|failed to fetch|internal server error|bad gateway|service unavailable)/i.test(code) ||
      /<(?:!doctype|html|head|body)\b/i.test(code) ||
      /https?:\/\/\S+|(?:^|\s)(?:URL:\s*)?\/api\/\S*/i.test(code) ||
      /(?:^|[\s:])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?:$|[\s.,])/i.test(code)
    ) {
      return HTTP_ERROR_MESSAGES[status] || fallback;
    }
    if (code) return code;
  }

  return HTTP_ERROR_MESSAGES[status] || fallback;
}

async function apiFetch(path, options = {}) {
  const url = apiUrl(path);

  const config = {
    credentials: 'include',
    headers: {
      'X-Requested-With': 'XMLHttpRequest',
      'ngrok-skip-browser-warning': 'true',
      ...(options.headers || {}),
    },
    ...options,
  };

  if (config.body && typeof config.body === 'object' && !(config.body instanceof FormData)) {
    config.headers['Content-Type'] = 'application/json';
    config.body = JSON.stringify(config.body);
  }

  try {
    const response = await fetch(url, config);

    if (!response.ok) {
      const body = await safeJson(response);
      throw {
        status: response.status,
        body,
        url,
        type: 'api_error',
        detail: body?.detail || body
      };
    }

    return await safeJson(response);
  } catch (error) {
    throw normalizeError(error, url);
  }
}

function showError(targetEl, error) {
  if (!targetEl) return;

  console.error('API Error:', error);

  const wrapper = document.createElement('div');
  wrapper.className = 'error';
  wrapper.setAttribute('role', 'alert');

  const message = document.createElement('div');
  message.textContent = formatErrorMessage(error);
  wrapper.appendChild(message);

  targetEl.innerHTML = '';
  targetEl.appendChild(wrapper);
}

function showSuccess(targetEl, message) {
  if (!targetEl) return;

  const wrapper = document.createElement('div');
  wrapper.className = 'success';
  wrapper.setAttribute('role', 'status');
  wrapper.innerText = message;

  targetEl.innerHTML = '';
  targetEl.appendChild(wrapper);
}

function withLoader(fn) {
  return async function (event) {
    let button = event?.target?.tagName === 'BUTTON' ? event.target : null;
    
    // GAP-015: Robust button detection for form submissions
    if (!button && event?.target?.tagName === 'FORM') {
      button = event.target.querySelector('button[type="submit"]');
    }

    let loader = null;

    if (button) {
      button.disabled = true;
      loader = document.createElement('span');
      loader.className = 'loader-small';
      button.prepend(loader);
    }

    try {
      return await fn(event);
    } finally {
      if (button) {
        button.disabled = false;
        loader?.remove();
      }
    }
  };
}

async function getMe() {
  return apiFetch('/api/auth/me');
}

async function logoutSession() {
  const response = await fetch(apiUrl('/api/auth/logout'), {
    method: 'POST',
    credentials: 'include',
    headers: {
      'X-Requested-With': 'XMLHttpRequest',
    },
  });

  if (!response.ok) {
    throw new Error(`logout_failed_${response.status}`);
  }

  window.localStorage.removeItem('token');
  window.__USER_CACHE__ = null;
}

/* ==========================================================================
   Avisos (toasts)
   - Un solo contenedor (#toasts, aria-live) para todo el producto.
   - Los errores se anuncian como alerta, quedan más tiempo en pantalla y se
     pueden cerrar; el temporizador se pausa con el mouse o el foco encima.
   - Los errores de formulario NO dependen solo de este aviso: se muestran
     también junto al campo (ver .form-error-msg).
   ========================================================================== */

const TOAST_ICONS = {
  success: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle><path d="M8 12.5l2.7 2.7L16 9.8"></path></svg>',
  error: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle><path d="M12 7.5v5.5"></path><path d="M12 16.5h.01"></path></svg>',
  warning: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5l9.5 16.5h-19z"></path><path d="M12 10v4.5"></path><path d="M12 17.5h.01"></path></svg>',
  info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle><path d="M12 11v5.5"></path><path d="M12 7.5h.01"></path></svg>',
  close: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12"></path><path d="M18 6L6 18"></path></svg>',
};

const MAX_VISIBLE_TOASTS = 4;

function showToast(message, type = 'info', timeout = 4000) {
  try {
    const container = document.getElementById('toasts');
    if (!container) return;

    const kind = TOAST_ICONS[type] && type !== 'close' ? type : 'info';
    const isError = kind === 'error';
    // Los errores se quedan al menos 8 s: hay que poder leerlos.
    const duration = isError ? Math.max(timeout, 8000) : timeout;

    const toast = document.createElement('div');
    toast.className = `toast ${kind}`;
    toast.setAttribute('role', isError ? 'alert' : 'status');

    const icon = document.createElement('span');
    icon.className = 'toast-icon';
    icon.innerHTML = TOAST_ICONS[kind];

    const text = document.createElement('span');
    text.className = 'toast-msg';
    text.textContent = kind === 'error'
      ? formatErrorMessage(message)
      : String(message ?? '');

    const close = document.createElement('button');
    close.type = 'button';
    close.className = 'toast-close';
    close.setAttribute('aria-label', 'Cerrar aviso');
    close.innerHTML = TOAST_ICONS.close;

    toast.append(icon, text, close);

    // Evita pilas interminables: se descartan los más viejos.
    while (container.children.length >= MAX_VISIBLE_TOASTS) {
      container.firstElementChild.remove();
    }
    container.appendChild(toast);

    let timer = null;
    let removed = false;

    const dismiss = () => {
      if (removed) return;
      removed = true;
      clearTimeout(timer);
      toast.classList.add('fade-out');
      setTimeout(() => toast.remove(), 200);
    };
    const start = () => {
      clearTimeout(timer);
      timer = setTimeout(dismiss, duration);
    };
    const pause = () => clearTimeout(timer);

    close.addEventListener('click', dismiss);
    toast.addEventListener('mouseenter', pause);
    toast.addEventListener('mouseleave', start);
    toast.addEventListener('focusin', pause);
    toast.addEventListener('focusout', start);

    start();
  } catch (error) {
    console.error('Error al mostrar aviso:', error);
  }
}

/* ==========================================================================
   Diálogo de confirmación (#confirmModal, definido en layout.js)
   Compatible con la firma anterior: confirmAction(message).
   Opciones: { title, confirmLabel, cancelLabel, danger }
   Maneja foco (inicial en "Cancelar", atrapado dentro del diálogo y devuelto
   al disparador), Escape y clic sobre el fondo.
   ========================================================================== */

function confirmAction(message, options = {}) {
  return new Promise((resolve) => {
    const modal = document.getElementById('confirmModal');

    if (!modal) {
      resolve(window.confirm(message));
      return;
    }

    const titleEl = modal.querySelector('#confirmTitle');
    const msgEl = modal.querySelector('#confirmMsg');
    const okBtn = modal.querySelector('#confirmOk');
    const cancelBtn = modal.querySelector('#confirmCancel');
    const previouslyFocused = document.activeElement;

    if (titleEl) titleEl.textContent = options.title || 'Confirmar acción';
    msgEl.textContent = message || '¿Confirmar?';
    okBtn.textContent = options.confirmLabel || 'Confirmar';
    cancelBtn.textContent = options.cancelLabel || 'Cancelar';
    okBtn.classList.toggle('btn-danger', Boolean(options.danger));
    okBtn.classList.toggle('btn-primary', !options.danger);

    modal.classList.remove('hidden');
    modal.setAttribute('aria-hidden', 'false');
    document.body.classList.add('modal-open');
    cancelBtn.focus();

    function cleanup(result) {
      modal.classList.add('hidden');
      modal.setAttribute('aria-hidden', 'true');
      document.body.classList.remove('modal-open');
      okBtn.removeEventListener('click', onOk);
      cancelBtn.removeEventListener('click', onCancel);
      modal.removeEventListener('keydown', onKey);
      modal.removeEventListener('mousedown', onBackdrop);
      if (previouslyFocused && typeof previouslyFocused.focus === 'function') {
        previouslyFocused.focus({ preventScroll: true });
      }
      resolve(result);
    }

    function onOk() {
      cleanup(true);
    }

    function onCancel() {
      cleanup(false);
    }

    function onKey(event) {
      if (event.key === 'Escape') {
        event.preventDefault();
        cleanup(false);
        return;
      }
      if (event.key !== 'Tab') return;
      // Foco atrapado entre los dos botones del diálogo.
      const first = cancelBtn;
      const last = okBtn;
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }

    function onBackdrop(event) {
      if (event.target === modal) cleanup(false);
    }

    okBtn.addEventListener('click', onOk);
    cancelBtn.addEventListener('click', onCancel);
    modal.addEventListener('keydown', onKey);
    modal.addEventListener('mousedown', onBackdrop);
  });
}

function el(id, ctx = document) {
  return (ctx || document).querySelector(`#${id}`);
}

export {
  apiFetch,
  apiUrl,
  showError,
  formatErrorMessage,
  getApiBase,
  showSuccess,
  withLoader,
  getMe,
  logoutSession,
  showToast,
  confirmAction,
  esc,
  escAttr,
  safePrint,
  formatDate,
  sanitizeInput,
  el,
};
