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
