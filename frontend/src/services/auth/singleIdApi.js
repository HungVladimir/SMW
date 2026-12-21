import { localizedError, translateError } from '@/i18n/index.js'
import { createSessionFetch, captureSessionContext } from './sessionScope.js'
import { resolveExtensionDigits } from '../../utils/directorySearch.js'
import { logger } from '../common/loggerService.js'

/** Ghi chi tiết lỗi Single ID ra Console (warn cho 401 chưa đăng nhập và error cho các lỗi còn lại). */
function logSingleIdFailure(endpoint, error) {
  const level = error?.status === 401 ? 'warn' : 'error'
  logger[level]('AUTH', `${endpoint} thất bại (HTTP ${error?.status || '?'})`, {
    code: error?.code,
    requestId: error?.requestId,
    message: error?.message,
    details: error?.details,
  })
}

/** Đọc JSON an toàn từ response Single ID; ném lỗi có mã HTTP nếu proxy trả về body không phải JSON. */
async function readSingleIdJson(response) {
  try {
    return await response.json()
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error
    throw Object.assign(
      localizedError(
        'logic.auth.backendResponseInvalid',
        { status: response.status },
        { cause: error },
      ),
      { status: response.status },
    )
  }
}

/** Tạo Error chuẩn hóa kèm code, status và details để CallbackView đọc thông tin chi tiết từ backend. */
function buildSingleIdError(data, status) {
  const detail = data?.detail
  const error = localizedError('logic.auth.singleIdFailed')
  error.code = detail?.code
  error.status = status
  error.details = detail
  error.message = translateError(error)
  return error
}

/** Chuẩn hóa một bản ghi site công khai từ GET /api/sites. */
function normalizePublicSite(item) {
  const key = String(item?.key || '').trim()
  if (!key) return null
  return {
    key,
    label: String(item?.label || key.toUpperCase()).trim(),
    wazo_url: String(item?.wazo_url || '').trim(),
    extension_digits: resolveExtensionDigits(item?.extension_digits),
  }
}

/** Gọi API cùng origin; chỉ gửi cookie phiên ứng dụng, không gửi credential quản trị tới Web. */
export async function requestSingleId(path, options = {}, context = captureSessionContext()) {
  const request = context ? createSessionFetch(context) : globalThis.fetch
  const response = await request('/api/auth/' + path, {
    ...options,
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...options.headers },
  })
  if (response.status === 204) return null
  const requestId = response.headers?.get?.('X-Request-ID') || ''
  let data
  try {
    data = await readSingleIdJson(response)
  } catch (error) {
    error.requestId = requestId
    logSingleIdFailure('/api/auth/' + path, error)
    throw error
  }
  if (!response.ok) {
    const error = buildSingleIdError(data, response.status)
    error.requestId = requestId
    logSingleIdFailure('/api/auth/' + path, error)
    throw error
  }
  return data
}

/** Đọc quyền hiển thị lối tắt Admin của phiên Web bằng cookie Single ID hiện hành. */
export function fetchAdminShortcutAccess(signal) {
  return requestSingleId('admin-access', { signal })
}

/** Tải danh sách site tổng đài công khai; trả rỗng an toàn nếu backend/mock cũ trả 404. */
export async function fetchPublicSites() {
  const response = await globalThis.fetch('/api/sites', {
    credentials: 'same-origin',
    cache: 'no-store',
    headers: { Accept: 'application/json' },
  })
  if (response.status === 404) {
    return { items: [], default_site: '' }
  }
  let data
  try {
    data = await readSingleIdJson(response)
  } catch (error) {
    logSingleIdFailure('/api/sites', error)
    throw error
  }
  if (!response.ok) {
    const error = buildSingleIdError(data, response.status)
    logSingleIdFailure('/api/sites', error)
    throw error
  }
  const rawItems = Array.isArray(data?.items) ? data.items : []
  const items = rawItems.map(normalizePublicSite).filter(Boolean)
  const defaultSite = String(data?.default_site || items[0]?.key || '').trim()
  return { items, default_site: defaultSite }
}

/** Gửi yêu cầu chuyển site của người dùng đã xác thực Single ID tới hàng chờ quản trị viên. */
export async function requestSiteChange(
  toSite,
  reason = '',
  csrfToken = '',
  context = captureSessionContext(),
) {
  const headers = csrfToken ? { 'X-CSRF-Token': csrfToken } : {}
  return requestSingleId(
    'site-change-request',
    {
      method: 'POST',
      headers,
      body: JSON.stringify({
        to_site: String(toSite || '').trim(),
        reason: String(reason || '').trim(),
      }),
    },
    context,
  )
}
