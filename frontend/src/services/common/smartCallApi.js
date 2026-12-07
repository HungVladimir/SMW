import { localizedError, translateError } from '@/i18n/index.js'
import { createSessionFetch } from '../auth/sessionScope.js'
import { logger } from './loggerService.js'

/** Ghi chi tiết lỗi HTTP/JSON từ API SmartCall ra Console trình duyệt để hỗ trợ tra cứu sự cố. */
function logSmartCallApiFailure(method, path, status, code, message, details = null) {
  logger.error('API', `${method} /api/${path} thất bại (HTTP ${status})`, {
    code: code || undefined,
    message,
    details: details || undefined,
  })
}

/** Gọi backend cùng origin bằng token Wazo hiện tại, giữ guard phiên cả khi đọc body. */
export async function requestSmartCall(path, token, { method = 'GET', body, signal } = {}) {
  const timeout = AbortSignal.timeout(25000)
  const response = await createSessionFetch()('/api/' + path, {
    method,
    credentials: 'same-origin',
    headers: { 'X-Auth-Token': token, ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
  })
  let data
  try {
    data = await response.json()
  } catch (error) {
    // Proxy có thể trả body rỗng hoặc HTML. Giữ lại mã HTTP và để lỗi hủy/đổi phiên đi tiếp.
    if (!(error instanceof SyntaxError)) throw error
    const wrapped = Object.assign(
      localizedError(
        'logic.common.backendResponseInvalid',
        { status: response.status },
        { cause: error },
      ),
      { status: response.status },
    )
    logSmartCallApiFailure(method, path, response.status, 'INVALID_JSON', wrapped.message)
    throw wrapped
  }
  if (!response.ok) {
    const detail = data?.detail
    const error = Object.assign(localizedError('logic.common.requestFailed'), {
      code: detail?.code,
      status: response.status,
      details: detail,
    })
    error.message = translateError(error)
    logSmartCallApiFailure(method, path, response.status, error.code, error.message, detail)
    throw error
  }
  return data
}
