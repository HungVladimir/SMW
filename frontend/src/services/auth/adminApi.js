import { localizedError, t, translateError } from '@/i18n/index.js'
import { mapDirectoryContacts } from '../../utils/contactMapper.js'
import {
  formatDirectorySearchNotice,
  localizeDepartmentResult,
} from '../../utils/directorySearch.js'

let adminCsrfToken = ''

/** Gửi thông tin cấp tài khoản bằng phiên Admin và CSRF hiện tại. */
export function createAdminUser(profile) {
  return requestAdmin('/users', { method: 'POST', csrf: true, body: profile })
}

/** Xóa đúng người dùng của site đã xác nhận trên giao diện. */
export function deleteAdminUser(site, uuid) {
  return requestAdmin('/sites/' + encodeURIComponent(site) + '/users/' + encodeURIComponent(uuid), {
    method: 'DELETE',
    csrf: true,
  })
}

/** Tải tài khoản và trạng thái quyền của danh sách Admin bằng phiên quản trị hiện tại. */
export function fetchAdminAccounts() {
  return requestAdmin('/accounts')
}

/** Cấp quyền quản trị cho một địa chỉ email. Backend đảm bảo role và danh tính hợp lệ. */
export function createAdminAccount(account) {
  return requestAdmin('/accounts', { method: 'POST', csrf: true, body: account })
}

/** Thu hồi hoặc cấp lại quyền và trả trạng thái đã được backend ghi nhận. */
export function setAdminAccountStatus(account) {
  return requestAdmin('/accounts/status', { method: 'PATCH', csrf: true, body: account })
}

const ADMIN_PRESENCE_STATES = new Set(['online', 'offline', 'unknown'])

/** Đọc JSON an toàn từ response quản trị; giữ nguyên mã HTTP nếu proxy trả body rỗng/HTML. */
async function readAdminJson(response) {
  try {
    return await response.json()
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error
    throw Object.assign(
      localizedError(
        'logic.admin.backendResponseInvalid',
        { status: response.status },
        { cause: error },
      ),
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
    if (response.status === 401 || data?.detail?.code === 'ADMIN_ACCESS_DENIED') adminCsrfToken = ''
    const error = localizedError('logic.admin.requestFailed')
    error.status = response.status
    error.code = data?.detail?.code
    error.details = data?.detail
    error.message = translateError(error)
    throw error
  }
  return data
}

/** Gắn trạng thái hiện diện cho liên hệ quản trị nếu backend trả kèm trạng thái từ Chatd. */
function applyAdminContactPresence(contact, rawItem, stateMap) {
  const rawStatus =
    rawItem?.presence || rawItem?.status || (contact.uuid ? stateMap?.[contact.uuid] : '')
  return ADMIN_PRESENCE_STATES.has(rawStatus)
    ? { ...contact, status: rawStatus, statusLabel: t('logic.presence.' + rawStatus) }
    : contact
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

/** Đọc phiên Admin và giữ nguyên tín hiệu cần Single ID để view tự chuyển hướng. */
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
    if (error?.status === 401 && error.code !== 'ADMIN_SINGLE_ID_REQUIRED') return null
    throw error
  }
}

/** Điều hướng cả cửa sổ để bắt đầu OIDC và nhận cookie callback của phiên Admin. */
export function startAdminSingleId() {
  window.location.assign('/api/admin/sso/login')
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
  if (!mapped) throw localizedError('logic.admin.invalidDirectory')

  const rawItems = Array.isArray(data?.items) ? data.items : []
  const stateMap = data?.states && typeof data.states === 'object' ? data.states : null

  /** Đồng bộ trạng thái hiện diện kèm theo từng mục đã chuẩn hóa từ danh bạ quản trị. */
  function attachPresence(contact, index) {
    return applyAdminContactPresence(contact, rawItems[index], stateMap)
  }

  const contacts = mapped.map(attachPresence)
  return {
    contacts,
    /** Dịch cảnh báo khi giao diện đọc, kể cả sau khi người dùng đổi ngôn ngữ. */
    get notice() {
      return formatDirectorySearchNotice(data, contacts.length)
    },
  }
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
  return localizeDepartmentResult(await requestAdmin(path, { signal }))
}

/** Bí danh tương thích ngược cho fetchAdminDirectoryDepartments. */
export async function loadAdminDepartments(signal, force = false, site = '') {
  return fetchAdminDirectoryDepartments({ signal, force, site })
}
