import { localizedError, translateError } from '@/i18n/index.js'
import { createSessionFetch, captureSessionContext } from './sessionScope.js'
import { resolveExtensionDigits } from '../../utils/directorySearch.js'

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
  const data = await readSingleIdJson(response)
  if (!response.ok) {
    throw buildSingleIdError(data, response.status)
  }
  return data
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
  const data = await readSingleIdJson(response)
  if (!response.ok) {
    throw buildSingleIdError(data, response.status)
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
