const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/**
 * Evaluate password strength across length and character diversity without blocking
 * backend-valid 8+ character passphrases.
 */
export function evaluatePasswordStrength(password = "") {
  const value = String(password);
  const checks = {
    minLength: value.length >= 8,
    hasLowerAndUpper: /[a-z]/.test(value) && /[A-Z]/.test(value),
    hasNumber: /\d/.test(value),
    hasSymbol: /[^A-Za-z0-9]/.test(value),
  };

  if (!value) {
    return { score: 0, label: "Empty", checks };
  }

  const metCount = Object.values(checks).filter(Boolean).length;
  if (!checks.minLength) {
    return { score: 1, label: "Weak", checks };
  }

  if (metCount <= 2) {
    return { score: 2, label: "Fair", checks };
  }
  if (metCount === 3 && value.length < 12) {
    return { score: 3, label: "Good", checks };
  }
  return { score: 4, label: "Strong", checks };
}

/**
 * Validate registration inputs matching backend constraints plus terms acceptance.
 */
export function validateRegistrationFields({
  fullName = "",
  email = "",
  password = "",
  confirmPassword = "",
  acceptedTerms = false,
} = {}) {
  const cleanedName = String(fullName).trim().replace(/\s+/g, " ");
  const trimmedEmail = String(email).trim();
  const rawPassword = String(password);
  const rawConfirm = String(confirmPassword);

  if (!cleanedName && !trimmedEmail && !rawPassword && !rawConfirm) {
    return {
      valid: false,
      fullName: cleanedName,
      email: trimmedEmail.toLowerCase(),
      errorField: "all",
      errorMessage: "All fields are required to create your account.",
    };
  }

  if (!cleanedName) {
    return {
      valid: false,
      fullName: cleanedName,
      email: trimmedEmail.toLowerCase(),
      errorField: "fullName",
      errorMessage: "Please enter your full name.",
    };
  }

  if (cleanedName.length < 2) {
    return {
      valid: false,
      fullName: cleanedName,
      email: trimmedEmail.toLowerCase(),
      errorField: "fullName",
      errorMessage: "Full name must be at least 2 characters.",
    };
  }

  if (!trimmedEmail) {
    return {
      valid: false,
      fullName: cleanedName,
      email: trimmedEmail.toLowerCase(),
      errorField: "email",
      errorMessage: "Please enter your email address.",
    };
  }

  if (!EMAIL_PATTERN.test(trimmedEmail) || trimmedEmail.length > 255) {
    return {
      valid: false,
      fullName: cleanedName,
      email: trimmedEmail.toLowerCase(),
      errorField: "email",
      errorMessage: "Please enter a valid email address.",
    };
  }

  if (!rawPassword) {
    return {
      valid: false,
      fullName: cleanedName,
      email: trimmedEmail.toLowerCase(),
      errorField: "password",
      errorMessage: "Please create a password.",
    };
  }

  if (rawPassword.length < 8) {
    return {
      valid: false,
      fullName: cleanedName,
      email: trimmedEmail.toLowerCase(),
      errorField: "password",
      errorMessage: "Password must be at least 8 characters long.",
    };
  }

  if (rawPassword.length > 128) {
    return {
      valid: false,
      fullName: cleanedName,
      email: trimmedEmail.toLowerCase(),
      errorField: "password",
      errorMessage: "Password must be 128 characters or fewer.",
    };
  }

  if (rawPassword !== rawConfirm) {
    return {
      valid: false,
      fullName: cleanedName,
      email: trimmedEmail.toLowerCase(),
      errorField: "confirmPassword",
      errorMessage: "Passwords do not match.",
    };
  }

  if (!acceptedTerms) {
    return {
      valid: false,
      fullName: cleanedName,
      email: trimmedEmail.toLowerCase(),
      errorField: "terms",
      errorMessage: "Please agree to the Terms of Service and Privacy Policy to continue.",
    };
  }

  return {
    valid: true,
    fullName: cleanedName,
    email: trimmedEmail.toLowerCase(),
    errorField: null,
    errorMessage: "",
  };
}

function extractReadableAuthError(err) {
  const details = err?.raw?.response?.data?.error?.details;
  if (Array.isArray(details) && details.length > 0 && typeof details[0]?.msg === "string") {
    return details[0].msg;
  }
  return err?.message || "Unable to create account. Please verify your details.";
}

/**
 * Execute registration flow cleanly while preserving AuthContext API contracts
 * and guarding against duplicate concurrent submissions.
 */
export async function submitRegisterFlow({
  fullName,
  email,
  password,
  confirmPassword,
  acceptedTerms,
  locationState,
  inFlightRef,
  registerFn,
  setSubmittingFn,
  setErrorFn,
  setErrorFieldFn,
  navigateFn,
}) {
  if (inFlightRef?.current) {
    return { ok: false, reason: "in_flight" };
  }

  setErrorFn("");
  setErrorFieldFn?.(null);

  const validation = validateRegistrationFields({
    fullName,
    email,
    password,
    confirmPassword,
    acceptedTerms,
  });

  if (!validation.valid) {
    setErrorFieldFn?.(validation.errorField);
    setErrorFn(validation.errorMessage);
    return { ok: false, reason: "validation" };
  }

  if (inFlightRef) {
    inFlightRef.current = true;
  }
  setSubmittingFn(true);
  try {
    await registerFn({
      fullName: validation.fullName,
      email: validation.email,
      password,
    });
    const nextState = {
      registered: true,
      email: validation.email,
      ...(locationState?.from ? { from: locationState.from } : {}),
    };
    navigateFn("/login", {
      replace: true,
      state: nextState,
    });
    return { ok: true, email: validation.email };
  } catch (err) {
    setErrorFn(extractReadableAuthError(err));
    return { ok: false, reason: "api_error" };
  } finally {
    if (inFlightRef) {
      inFlightRef.current = false;
    }
    setSubmittingFn(false);
  }
}
