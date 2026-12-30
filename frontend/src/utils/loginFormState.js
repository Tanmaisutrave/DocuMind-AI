const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/**
 * Validate login form inputs cleanly before invoking the authentication API.
 * Returns normalized email plus a user-facing error and field identifier when invalid.
 */
export function validateLoginCredentials({ email = "", password = "" } = {}) {
  const trimmedEmail = String(email).trim();
  const rawPassword = String(password);

  if (!trimmedEmail && !rawPassword) {
    return {
      valid: false,
      email: trimmedEmail,
      errorField: "both",
      errorMessage: "Please enter both your email address and password.",
    };
  }

  if (!trimmedEmail) {
    return {
      valid: false,
      email: trimmedEmail,
      errorField: "email",
      errorMessage: "Please enter your email address.",
    };
  }

  if (!EMAIL_PATTERN.test(trimmedEmail)) {
    return {
      valid: false,
      email: trimmedEmail,
      errorField: "email",
      errorMessage: "Please enter a valid email address.",
    };
  }

  if (!rawPassword) {
    return {
      valid: false,
      email: trimmedEmail,
      errorField: "password",
      errorMessage: "Please enter your password.",
    };
  }

  return {
    valid: true,
    email: trimmedEmail,
    errorField: null,
    errorMessage: "",
  };
}

/**
 * Resolve post-login destination while preserving protected redirect targets.
 */
export function resolveLoginRedirectTarget(locationState) {
  if (locationState?.from?.pathname) {
    return `${locationState.from.pathname}${locationState.from.search || ""}`;
  }
  return "/dashboard";
}

/**
 * Execute login submission cleanly with loading, success redirect, and error callbacks.
 */
export async function submitLoginFlow({
  email,
  password,
  locationState,
  loginFn,
  clearSessionExpiredFn,
  setSubmittingFn,
  setErrorFn,
  setErrorFieldFn,
  navigateFn,
}) {
  setErrorFn("");
  setErrorFieldFn?.(null);
  clearSessionExpiredFn?.();

  const validation = validateLoginCredentials({ email, password });
  if (!validation.valid) {
    setErrorFieldFn?.(validation.errorField);
    setErrorFn(validation.errorMessage);
    return { ok: false, reason: "validation" };
  }

  setSubmittingFn(true);
  try {
    await loginFn({ email: validation.email, password });
    const target = resolveLoginRedirectTarget(locationState);
    navigateFn(target, { replace: true });
    return { ok: true, target };
  } catch (err) {
    setErrorFn(
      err?.message || "Invalid email address or password. Please try again."
    );
    return { ok: false, reason: "auth_error" };
  } finally {
    setSubmittingFn(false);
  }
}
