import {
  AxiosError,
  AxiosHeaders,
  CanceledError,
  type AxiosResponse,
  type InternalAxiosRequestConfig,
} from 'axios';

function createConfig(): InternalAxiosRequestConfig {
  return {
    headers: new AxiosHeaders(),
  };
}

export function axiosResponse<T>(data: T, status = 200): AxiosResponse<T> {
  return {
    data,
    status,
    statusText: status === 204 ? 'No Content' : 'OK',
    headers: {},
    config: createConfig(),
  };
}

export function axiosHttpError(data: unknown, status: number): AxiosError {
  const config = createConfig();
  return new AxiosError(
    `Request failed with status code ${status}`,
    status >= 500 ? AxiosError.ERR_BAD_RESPONSE : AxiosError.ERR_BAD_REQUEST,
    config,
    undefined,
    {
      data,
      status,
      statusText: '',
      headers: {},
      config,
    },
  );
}

export function axiosCanceledError(): CanceledError<unknown> {
  return new CanceledError('canceled', createConfig());
}
