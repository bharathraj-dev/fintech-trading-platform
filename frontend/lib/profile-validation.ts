/// Client-side mirrors of the user-service rules. They exist to keep an obviously
/// invalid form from becoming a round-trip 422, not to replace the server: every
/// value is validated again by Pydantic before it is stored.

export const MAX_DISPLAY_NAME = 120;
export const MIN_LEGAL_NAME = 2;
export const MIN_DOCUMENT_NUMBER = 4;

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const COUNTRY_PATTERN = /^[A-Za-z]{2}$/;

export type ProfileDraft = { display_name: string; email: string };
export type ProfileErrors = { display_name?: string; email?: string };

export type KycDraft = {
  legal_name: string;
  date_of_birth: string;
  country: string;
  document_number: string;
};
export type KycErrors = {
  legal_name?: string;
  date_of_birth?: string;
  country?: string;
  document_number?: string;
};

export function validateProfile(draft: ProfileDraft): ProfileErrors {
  const errors: ProfileErrors = {};

  if (draft.display_name.trim().length > MAX_DISPLAY_NAME) {
    errors.display_name = `Display name must be ${MAX_DISPLAY_NAME} characters or fewer.`;
  }

  const email = draft.email.trim();
  if (!email) {
    errors.email = "Email is required.";
  } else if (!EMAIL_PATTERN.test(email)) {
    errors.email = "Enter a valid email address.";
  }

  return errors;
}

export function validateKyc(draft: KycDraft, today = new Date()): KycErrors {
  const errors: KycErrors = {};

  if (draft.legal_name.trim().length < MIN_LEGAL_NAME) {
    errors.legal_name = `Legal name must be at least ${MIN_LEGAL_NAME} characters.`;
  }

  if (!draft.date_of_birth) {
    errors.date_of_birth = "Date of birth is required.";
  } else {
    const birth = parseDateOnly(draft.date_of_birth);
    if (!birth) {
      errors.date_of_birth = "Enter a valid date of birth.";
    } else if (birth.getTime() >= startOfToday(today)) {
      errors.date_of_birth = "Date of birth must be in the past.";
    } else if (ageOn(birth, today) < 18) {
      errors.date_of_birth = "You must be at least 18 years old to verify your identity.";
    }
  }

  if (!COUNTRY_PATTERN.test(draft.country.trim())) {
    errors.country = "Enter a two-letter country code.";
  }

  if (draft.document_number.trim().length < MIN_DOCUMENT_NUMBER) {
    errors.document_number = `Document number must be at least ${MIN_DOCUMENT_NUMBER} characters.`;
  }

  return errors;
}

/// An `<input type="date">` value is `YYYY-MM-DD`, which `new Date(value)` parses as
/// midnight UTC and can shift a day in a negative-offset timezone. Parse the parts.
function parseDateOnly(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const date = new Date(Date.UTC(year, month - 1, day));
  if (
    date.getUTCFullYear() !== year ||
    date.getUTCMonth() !== month - 1 ||
    date.getUTCDate() !== day
  ) {
    return null;
  }
  return date;
}

function startOfToday(today: Date): number {
  return Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
}

function ageOn(birth: Date, today: Date): number {
  let age = today.getFullYear() - birth.getUTCFullYear();
  const month = today.getMonth();
  const day = today.getDate();
  if (month < birth.getUTCMonth() || (month === birth.getUTCMonth() && day < birth.getUTCDate())) {
    age -= 1;
  }
  return age;
}
