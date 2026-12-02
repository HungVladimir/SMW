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
async function requestAdmin(path, { method = 'GET', body, csrf = false, signal } = {}) {
  const headers = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (csrf && adminCsrfToken) headers['X-CSRF-Token'] = adminCsrfToken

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

/** Tải danh sách tài khoản chờ phê duyệt và đã phê duyệt từ cơ sở dữ liệu backend. */
export async function listApprovals() {
  const data = await requestAdmin('/approvals')
  return {
    items: Array.isArray(data?.items) ? data.items : [],
  }
}

/** Phê duyệt một tài khoản Single ID theo email để lần đăng nhập sau được cấp tài khoản Wazo. */
export async function approveRegistration(email) {
  return requestAdmin('/approvals/approve', {
    method: 'POST',
    csrf: true,
    body: { email },
  })
}

/** Từ chối hoặc xóa yêu cầu đăng ký khỏi danh sách chờ phê duyệt trên backend. */
export async function rejectRegistration(email) {
  return requestAdmin('/approvals/reject', {
    method: 'POST',
    csrf: true,
    body: { email },
  })
}

/** Tra cứu danh bạ toàn hệ thống ở chế độ quản trị (chỉ đọc, không dùng token Wazo cá nhân). */
export async function loadAdminDirectoryContacts(query = {}) {
  const term = String(query.term || '').trim()
  const department = String(query.department || '')
  const field = query.field || (query.tab === 'department' && !term ? 'department' : '')
  const params = new URLSearchParams({ term, department })
  if (field) params.set('field', field)
  else params.set('limit', '50')
  if (query.refresh) params.set('refresh', 'true')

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

/** Tải danh sách bộ phận phục vụ lọc tra cứu trong màn hình quản trị. */
export async function loadAdminDepartments(signal, force = false) {
  const path = force ? '/directory/departments?refresh=true' : '/directory/departments'
  return requestAdmin(path, { signal })
}
