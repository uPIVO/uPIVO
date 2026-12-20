import { ApiError } from '../api/client';

export type LoginField = 'email' | 'password';

export interface LoginErrorPayload {
  field?: LoginField;
  message: string;
}

export interface LoginFieldErrors {
  email?: string;
  password?: string;
}

interface PydanticErrorItem {
  loc?: Array<string | number>;
  msg?: string;
  type?: string;
}

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export const MIN_PASSWORD_LENGTH = 8;
export const MAX_PASSWORD_LENGTH = 128;

export interface RegisterFieldErrors {
  email?: string;
  password?: string;
  confirmPassword?: string;
  acceptedTerms?: string;
  acceptedPrivacy?: string;
}

export interface ChangePasswordFieldErrors {
  currentPassword?: string;
  newPassword?: string;
  confirmPassword?: string;
}

export function validateRegisterForm(values: {
  email: string;
  password: string;
  confirmPassword: string;
  acceptedTerms: boolean;
  acceptedPrivacy: boolean;
}): RegisterFieldErrors {
  const errors: RegisterFieldErrors = {};
  const trimmedEmail = values.email.trim();

  if (!trimmedEmail) {
    errors.email = 'Введите электронную почту';
  } else if (!EMAIL_PATTERN.test(trimmedEmail)) {
    errors.email = 'Введите корректный адрес электронной почты';
  }

  if (!values.password) {
    errors.password = 'Введите пароль';
  } else if (values.password.length < MIN_PASSWORD_LENGTH) {
    errors.password = `Пароль должен быть не короче ${MIN_PASSWORD_LENGTH} символов`;
  } else if (values.password.length > MAX_PASSWORD_LENGTH) {
    errors.password = `Пароль должен быть не длиннее ${MAX_PASSWORD_LENGTH} символов`;
  }

  if (!values.confirmPassword) {
    errors.confirmPassword = 'Повторите пароль';
  } else if (values.password !== values.confirmPassword) {
    errors.confirmPassword = 'Пароли не совпадают';
  }

  if (!values.acceptedTerms) {
    errors.acceptedTerms = 'Необходимо принять условия сервиса';
  }

  if (!values.acceptedPrivacy) {
    errors.acceptedPrivacy =
      'Необходимо дать согласие на обработку персональных данных';
  }

  return errors;
}

export function validateChangePasswordForm(values: {
  currentPassword: string;
  newPassword: string;
  confirmPassword: string;
}): ChangePasswordFieldErrors {
  const errors: ChangePasswordFieldErrors = {};

  if (!values.currentPassword) {
    errors.currentPassword = 'Введите текущий пароль';
  }

  if (!values.newPassword) {
    errors.newPassword = 'Введите новый пароль';
  } else if (values.newPassword.length < MIN_PASSWORD_LENGTH) {
    errors.newPassword = `Пароль должен быть не короче ${MIN_PASSWORD_LENGTH} символов`;
  } else if (values.newPassword.length > MAX_PASSWORD_LENGTH) {
    errors.newPassword = `Пароль должен быть не длиннее ${MAX_PASSWORD_LENGTH} символов`;
  } else if (
    values.currentPassword &&
    values.newPassword === values.currentPassword
  ) {
    errors.newPassword = 'Новый пароль должен отличаться от текущего';
  }

  if (!values.confirmPassword) {
    errors.confirmPassword = 'Повторите новый пароль';
  } else if (values.newPassword !== values.confirmPassword) {
    errors.confirmPassword = 'Пароли не совпадают';
  }

  return errors;
}

export function validateLoginForm(
  email: string,
  password: string,
): LoginFieldErrors {
  const errors: LoginFieldErrors = {};
  const trimmedEmail = email.trim();

  if (!trimmedEmail) {
    errors.email = 'Введите электронную почту';
  } else if (!EMAIL_PATTERN.test(trimmedEmail)) {
    errors.email = 'Введите корректный адрес электронной почты';
  }

  if (!password) {
    errors.password = 'Введите пароль';
  }

  return errors;
}

function mapValidationItem(item: PydanticErrorItem): LoginErrorPayload | null {
  const locParts = (item.loc ?? []).map((part) => String(part).toLowerCase());
  const msg = (item.msg ?? '').toLowerCase();
  const type = (item.type ?? '').toLowerCase();

  const isEmailField =
    locParts.includes('email') ||
    msg.includes('email') ||
    msg.includes('@-sign') ||
    msg.includes('not a valid email');

  if (isEmailField) {
    if (type.includes('missing') || type.includes('too_short')) {
      return { field: 'email', message: 'Введите электронную почту' };
    }
    return {
      field: 'email',
      message: 'Введите корректный адрес электронной почты',
    };
  }

  const isPasswordField =
    locParts.includes('password') || msg.includes('password');

  if (isPasswordField) {
    if (type.includes('missing') || type.includes('too_short')) {
      return { field: 'password', message: 'Введите пароль' };
    }
    return { field: 'password', message: 'Проверьте правильность пароля' };
  }

  return null;
}

export function mapLoginError(err: unknown): LoginErrorPayload {
  if (!(err instanceof ApiError)) {
    return { message: 'Не удалось войти. Попробуйте ещё раз.' };
  }

  const detailLower = err.detail.toLowerCase();

  if (err.status === 0) {
    return {
      message: 'Нет связи с сервером. Проверьте подключение и попробуйте снова.',
    };
  }

  if (err.status === 401 || detailLower.includes('invalid credentials')) {
    return { message: 'Неверная почта или пароль' };
  }

  if (err.status === 422) {
    if (Array.isArray(err.rawDetail)) {
      for (const rawItem of err.rawDetail) {
        if (rawItem && typeof rawItem === 'object') {
          const mapped = mapValidationItem(rawItem as PydanticErrorItem);
          if (mapped) {
            return mapped;
          }
        }
      }
    }

    const mappedFromDetail = mapValidationItem({ msg: err.detail });
    if (mappedFromDetail) {
      return mappedFromDetail;
    }

    return { message: 'Проверьте правильность введённых данных' };
  }

  if (err.status === 429) {
    return { message: 'Слишком много попыток входа. Попробуйте позже.' };
  }

  if (
    err.status === 503 ||
    detailLower.includes('not configured') ||
    detailLower.includes('authentication is not configured')
  ) {
    return {
      message: 'Сервис авторизации временно недоступен. Попробуйте позже.',
    };
  }

  if (err.status >= 500) {
    return { message: 'Ошибка сервера. Попробуйте войти позже.' };
  }

  return { message: 'Не удалось войти. Попробуйте ещё раз.' };
}
