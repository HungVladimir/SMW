import { mapDirectoryContacts } from '../../utils/contactMapper.js'

let adminCsrfToken = ''

const ADMIN_PRESENCE_LABELS = {
  online: { status: 'online', statusLabel: 'Trực tuyến' },
  offline: { status: 'offline', statusLabel: 'Ngoại tuyến' },
  unknown: { status: 'unknown', statusLabel: 'Chưa rõ' },
}

/** Trích thông điệp lỗi dễ hiểu từ payload phản hồi JSON của FastAPI. */
function extractAdminErrorMessage(data, fallback) {
  const detail = data?.detail
  if (typeof detail === 'string' && detail.trim()) return detail
  if (typeof detail?.message === 'string' && detail.message.trim()) return detail.message
  return fallback
}

/** Đọc JSON an toàn từ response quản trị; giữ nguyên mã HTTP nếu proxy trả body rỗng/HTML. */
async function readAdminJson(response) {
  try {
    return await response.json()
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error
    throw Object.assign(
      new Error(`Phản hồi từ máy chủ quản trị không hợp lệ (HTTP ${response.status}).`),
      { status: response.status },
    )
  }
}

/** Gửi HTTP request tới cụm API quản trị bằng cookie phiên riêng và CSRF token trong RAM. */
async function requestAdmin(
  path,
  { method = 'GET', body, csrf = false, csrfToken = '', signal } = {},
) {
  const headers = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const resolvedCsrfToken = String(csrfToken || adminCsrfToken || '')
  // Luôn đính kèm CSRF token cho thao tác ghi để bảo vệ phiên cookie quản trị khỏi giả mạo request.
  if ((csrf || csrfToken) && resolvedCsrfToken) {
    headers['X-CSRF-Token'] = resolvedCsrfToken
  }

  const response = await globalThis.fetch('/api/admin' + path, {
    method,
    credentials: 'same-origin',
    cache: 'no-store',
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal,
  })
  const data = await readAdminJson(response)
  if (!response.ok) {
    // Khi máy chủ báo chưa xác thực, xóa ngay CSRF token trong RAM để buộc đăng nhập lại.
    if (response.status === 401) adminCsrfToken = ''
    const error = new Error(extractAdminErrorMessage(data, 'Yêu cầu quản trị thất bại.'))
    error.status = response.status
    error.code = data?.detail?.code
    error.details = data?.detail
    throw error
  }
  return data
}

/** Gắn trạng thái hiện diện cho liên hệ quản trị nếu backend trả kèm trạng thái từ Chatd. */
function applyAdminContactPresence(contact, rawItem, stateMap) {
  const rawStatus =
    rawItem?.presence || rawItem?.status || (contact.uuid ? stateMap?.[contact.uuid] : '')
  const mapped = rawStatus ? ADMIN_PRESENCE_LABELS[rawStatus] : null
  return mapped ? { ...contact, ...mapped } : contact
}

/** Chuẩn hóa tham số tải bộ phận quản trị để hỗ trợ cả dạng object mới và dạng tham số vị trí cũ. */
function normalizeDepartmentRequestParams(paramsOrSignal, legacyForce, legacySite) {
  if (paramsOrSignal && typeof paramsOrSignal === 'object' && !('aborted' in paramsOrSignal)) {
    return {
      signal: paramsOrSignal.signal,
      refresh: Boolean(paramsOrSignal.refresh ?? paramsOrSignal.force),
      site: String(paramsOrSignal.site || '').trim(),
    }
  }
  return {
    signal: paramsOrSignal,
    refresh: Boolean(legacyForce),
    site: String(legacySite || '').trim(),
  }
}

/** Kiểm tra phiên quản trị hiện tại; trả null khi 401 để giao diện hiện form đăng nhập. */
export async function getAdminSession() {
  try {
    const data = await requestAdmin('/me')
    if (!data?.authenticated) {
      adminCsrfToken = ''
      return null
    }
    adminCsrfToken = String(data.csrf_token || '')
    return data
  } catch (error) {
    if (error?.status === 401) return null
    throw error
  }
}

/** Đăng nhập quản trị SmartCall và lưu CSRF token chỉ trong RAM của phiên hiện tại. */
export async function loginAdmin(username, password) {
  const data = await requestAdmin('/login', {
    method: 'POST',
    body: { username, password },
  })
  adminCsrfToken = String(data?.csrf_token || '')
  return data
}

/** Đăng xuất phiên quản trị trên backend và xóa sạch CSRF token trong RAM. */
export async function logoutAdmin() {
  const data = await requestAdmin('/logout', {
    method: 'POST',
    csrf: true,
  })
  adminCsrfToken = ''
  return data
}

/** Lấy danh sách site Wazo đang cấu hình trên backend; trả rỗng nếu backend cũ chưa có endpoint 404. */
export async function fetchAdminSites() {
  try {
    const data = await requestAdmin('/sites')
    const items = Array.isArray(data?.items) ? data.items : []
    const defaultSite = String(data?.default_site || items[0]?.key || '').trim()
    return { items, defaultSite }
  } catch (error) {
    // Nếu backend cũ chưa triển khai /api/admin/sites (404), hạ cấp về danh sách trống để không chặn console.
    if (error?.status === 404) {
      return { items: [], defaultSite: '' }
    }
    throw error
  }
}

/** Tải danh sách tài khoản chờ phê duyệt và đã phê duyệt từ cơ sở dữ liệu backend, hỗ trợ lọc theo site. */
export async function fetchAdminApprovals(site = '') {
  const cleanSite = String(site || '').trim()
  const path = cleanSite
    ? '/approvals?' + new URLSearchParams({ site: cleanSite }).toString()
    : '/approvals'
  const data = await requestAdmin(path)
  return {
    items: Array.isArray(data?.items) ? data.items : [],
  }
}

/** Bí danh tương thích ngược cho fetchAdminApprovals. */
export async function listApprovals(site = '') {
  return fetchAdminApprovals(site)
}

/** Phê duyệt một tài khoản Single ID theo email và site để lần đăng nhập sau được cấp tài khoản Wazo. */
export async function approveAdminRegistration(email, csrfToken = '', site = '') {
  const cleanSite = String(site || '').trim()
  const body = cleanSite ? { email, site: cleanSite } : { email }
  return requestAdmin('/approvals/approve', {
    method: 'POST',
    csrf: true,
    csrfToken,
    body,
  })
}

/** Bí danh tương thích ngược cho approveAdminRegistration dùng CSRF token lưu trong RAM. */
export async function approveRegistration(email, site = '') {
  return approveAdminRegistration(email, '', site)
}

/** Từ chối hoặc xóa yêu cầu đăng ký khỏi danh sách chờ phê duyệt trên backend theo email và site. */
export async function rejectAdminRegistration(email, csrfToken = '', site = '') {
  const cleanSite = String(site || '').trim()
  const body = cleanSite ? { email, site: cleanSite } : { email }
  return requestAdmin('/approvals/reject', {
    method: 'POST',
    csrf: true,
    csrfToken,
    body,
  })
}

/** Bí danh tương thích ngược cho rejectAdminRegistration dùng CSRF token lưu trong RAM. */
export async function rejectRegistration(email, site = '') {
  return rejectAdminRegistration(email, '', site)
}

/** Tải danh sách yêu cầu chuyển site của người dùng, có thể lọc theo trạng thái nếu truyền tham số. */
export async function fetchAdminSiteChanges(status = '') {
  const cleanStatus = String(status || '').trim()
  const path = cleanStatus
    ? '/site-changes?' + new URLSearchParams({ status: cleanStatus }).toString()
    : '/site-changes'
  try {
    const data = await requestAdmin(path)
    return {
      items: Array.isArray(data?.items) ? data.items : [],
    }
  } catch (error) {
    // Nếu backend cũ chưa bật /api/admin/site-changes (404), trả danh sách rỗng để màn hình vẫn hoạt động.
    if (error?.status === 404) {
      return { items: [] }
    }
    throw error
  }
}

/** Phê duyệt yêu cầu chuyển site hoặc thử lại bước tạo tài khoản đích khi trạng thái là migration_partial. */
export async function approveAdminSiteChange(requestId, csrfToken = '') {
  const encodedId = encodeURIComponent(String(requestId || '').trim())
  return requestAdmin('/site-changes/' + encodedId + '/approve', {
    method: 'POST',
    csrf: true,
    csrfToken,
  })
}

/** Từ chối yêu cầu chuyển site đang chờ duyệt kèm lý do tùy chọn gửi về backend. */
export async function rejectAdminSiteChange(requestId, csrfToken = '', reason = '') {
  const encodedId = encodeURIComponent(String(requestId || '').trim())
  const cleanReason = String(reason || '').trim()
  return requestAdmin('/site-changes/' + encodedId + '/reject', {
    method: 'POST',
    csrf: true,
    csrfToken,
    body: { reason: cleanReason },
  })
}

/** Tra cứu danh bạ toàn hệ thống ở chế độ quản trị theo site (chỉ đọc, không dùng token Wazo cá nhân). */
export async function fetchAdminDirectoryContacts(query = {}) {
  const term = String(query.term || '').trim()
  const department = String(query.department || '')
  const site = String(query.site || '').trim()
  const field = query.field || (query.tab === 'department' && !term ? 'department' : '')
  const params = new URLSearchParams({ term, department })
  if (field) params.set('field', field)
  else params.set('limit', String(query.limit || 50))
  if (query.offset) params.set('offset', String(query.offset))
  if (query.refresh) params.set('refresh', 'true')
  if (site) params.set('site', site)

  const data = await requestAdmin('/directory/contacts?' + params.toString(), {
    signal: query.signal,
  })
  const mapped = mapDirectoryContacts(data)
  if (!mapped) throw new Error('Backend trả danh bạ quản trị không hợp lệ.')

  const rawItems = Array.isArray(data?.items) ? data.items : []
  const stateMap = data?.states && typeof data.states === 'object' ? data.states : null

  /** Đồng bộ trạng thái hiện diện kèm theo từng mục đã chuẩn hóa từ danh bạ quản trị. */
  function attachPresence(contact, index) {
    return applyAdminContactPresence(contact, rawItems[index], stateMap)
  }

  const contacts = mapped.map(attachPresence)
  const notice = [
    data.limited || (Number.isInteger(data.total) && data.total > contacts.length)
      ? `Đang hiện ${contacts.length} kết quả đầu. Hãy nhập cụ thể hơn để thu hẹp.`
      : '',
    data.notice,
  ]
    .filter(Boolean)
    .join(' ')

  return { contacts, notice }
}

/** Bí danh tương thích ngược cho fetchAdminDirectoryContacts. */
export async function loadAdminDirectoryContacts(query = {}) {
  return fetchAdminDirectoryContacts(query)
}

/** Tải danh sách bộ phận phục vụ lọc tra cứu theo site trong màn hình quản trị. */
export async function fetchAdminDirectoryDepartments(
  paramsOrSignal = {},
  legacyForce = false,
  legacySite = '',
) {
  const { signal, refresh, site } = normalizeDepartmentRequestParams(
    paramsOrSignal,
    legacyForce,
    legacySite,
  )
  const params = new URLSearchParams()
  if (refresh) params.set('refresh', 'true')
  if (site) params.set('site', site)
  const queryString = params.toString()
  const path = queryString ? '/directory/departments?' + queryString : '/directory/departments'
  return requestAdmin(path, { signal })
}

/** Bí danh tương thích ngược cho fetchAdminDirectoryDepartments. */
export async function loadAdminDepartments(signal, force = false, site = '') {
  return fetchAdminDirectoryDepartments({ signal, force, site })
}
