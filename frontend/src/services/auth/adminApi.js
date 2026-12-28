import { localizedError, t, translateError } from '@/i18n/index.js'
import { mapDirectoryContacts } from '../../utils/contactMapper.js'
import {
  formatDirectorySearchNotice,
  localizeDepartmentResult,
} from '../../utils/directorySearch.js'
import { logger } from '../common/loggerService.js'

/** Ghi lỗi HTTP/JSON/Upload của cổng quản trị ra Console (warn cho 401 cần đăng nhập lại, error cho lỗi khác). */
function logAdminApiFailure(target, error) {
  const level = error?.status === 401 ? 'warn' : 'error'
  logger[level]('API', `Admin API ${target} thất bại (HTTP ${error?.status || '?'})`, {
    code: error?.code,
    requestId: error?.requestId,
    message: error?.message,
    serverMessage: error?.serverMessage,
  })
}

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

/** Đọc một trang sự cố đã lọc qua phiên quản trị đang có. */
export function fetchAdminIncidents({ page, days, site, category, q }, signal) {
  const params = new URLSearchParams({ page, days, site, category, q })
  return requestAdmin('/incidents?' + params, { signal })
}

/** Đọc chỉ số từng ngày và tổng của khoảng đã áp dụng qua phiên quản trị. */
export function fetchAdminStatistics({ site, from, to }, signal) {
  return requestAdmin('/statistics?' + new URLSearchParams({ site, from, to }), { signal })
}

/** Đọc bộ đếm trạng thái của site đang chọn. */
export function fetchAdminStatisticsPresence(site, signal) {
  return requestAdmin('/statistics/presence?' + new URLSearchParams({ site }), {
    signal,
  })
}

/** Thêm tài khoản quản trị theo email hoặc local-part. Backend chuẩn hóa và kiểm tra role. */
export function createAdminAccount(account) {
  return requestAdmin('/accounts', { method: 'POST', csrf: true, body: account })
}

/** Xóa hẳn tài khoản quản trị khỏi danh sách quyền trong PostgreSQL. */
export function deleteAdminAccount(email) {
  return requestAdmin('/accounts/' + encodeURIComponent(String(email || '').trim()), {
    method: 'DELETE',
    csrf: true,
  })
}

const ADMIN_PRESENCE_STATES = new Set(['online', 'offline', 'unknown'])

/** Trích xuất thông điệp lỗi chi tiết từ payload JSON của máy chủ quản trị. */
function extractAdminServerMessage(data) {
  if (typeof data?.detail === 'string') return data.detail.trim()
  if (data?.detail?.message) return String(data.detail.message).trim()
  if (data?.error) return String(data.error).trim()
  return ''
}

/** Chuẩn hóa lỗi HTTP từ cổng quản trị và xóa CSRF token nếu phiên đã hết hiệu lực. */
function buildAdminHttpError(status, data) {
  // Khi máy chủ báo chưa xác thực hoặc từ chối quyền Admin, xóa ngay CSRF token trong RAM để buộc xác thực lại.
  if (status === 401 || data?.detail?.code === 'ADMIN_ACCESS_DENIED') adminCsrfToken = ''
  const error = localizedError('logic.admin.requestFailed')
  error.status = status
  error.code = data?.detail?.code
  error.details = data?.detail
  error.serverMessage = extractAdminServerMessage(data)
  error.message = translateError(error)
  return error
}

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
  const requestId = response.headers?.get?.('X-Request-ID') || ''
  let data
  try {
    data = await readAdminJson(response)
  } catch (error) {
    error.requestId = requestId
    logAdminApiFailure(`${method} /api/admin${path}`, error)
    throw error
  }
  if (!response.ok) {
    const error = buildAdminHttpError(response.status, data)
    error.requestId = requestId
    logAdminApiFailure(`${method} /api/admin${path}`, error)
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

/** Đọc phiên Admin qua Single ID và giữ nguyên mã lỗi để view tự chuyển hướng khi cần. */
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

/** Đăng xuất phiên quản trị trên backend và xóa sạch CSRF token trong RAM. */
export async function logoutAdmin() {
  const data = await requestAdmin('/logout', {
    method: 'POST',
    csrf: true,
  })
  adminCsrfToken = ''
  return data
}

/** Lấy danh sách site Wazo đang cấu hình trên backend cho cổng quản trị. */
export async function fetchAdminSites() {
  const data = await requestAdmin('/sites')
  const items = Array.isArray(data?.items) ? data.items : []
  const defaultSite = String(data?.default_site || items[0]?.key || '').trim()
  return { items, defaultSite }
}

/** Chuẩn hóa danh sách và giữ tổng lịch sử do backend trả khi có phân trang. */
function readAdminHistoryList(data) {
  return {
    items: Array.isArray(data?.items) ? data.items : [],
    history: {
      page: data?.history_page || 1,
      pages: data?.history_pages || 1,
      total: data?.history_total ?? null,
    },
  }
}

/** Đọc hàng chờ và một trang lịch sử phê duyệt hoặc từ chối theo site. */
export async function fetchAdminApprovals(
  site = '',
  historyPage,
  historyQuery = '',
  historyStatus = 'approved',
) {
  const cleanSite = String(site || '').trim()
  const params = new URLSearchParams()
  if (cleanSite) params.set('site', cleanSite)
  if (historyPage) params.set('history_page', historyPage)
  if (historyQuery) params.set('history_query', historyQuery)
  if (historyStatus === 'rejected') params.set('history_status', historyStatus)
  const query = params.toString()
  return readAdminHistoryList(await requestAdmin(query ? '/approvals?' + query : '/approvals'))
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

/** Từ chối hồ sơ đăng ký theo email và site để đưa hồ sơ vào lịch sử. */
export async function rejectAdminRegistration(email, csrfToken = '', site = '') {
  const cleanSite = String(site || '').trim()
  const body = cleanSite ? { email, site: cleanSite } : { email }
  const result = await requestAdmin('/approvals/reject', {
    method: 'POST',
    csrf: true,
    csrfToken,
    body,
  })
  // Chỉ gỡ mục đang chờ khi API xác nhận đã xử lý hồ sơ.
  if (result?.deleted !== true) throw localizedError('admin.rejectFailed')
  return result
}

/** Đọc yêu cầu chuyển site, có thể lọc trạng thái và phân trang phần đã xử lý. */
export async function fetchAdminSiteChanges(status = '', historyPage, historyQuery = '') {
  const cleanStatus = String(status || '').trim()
  const params = new URLSearchParams()
  if (cleanStatus) params.set('status', cleanStatus)
  if (historyPage) params.set('history_page', historyPage)
  if (historyQuery) params.set('history_query', historyQuery)
  const query = params.toString()
  return readAdminHistoryList(
    await requestAdmin(query ? '/site-changes?' + query : '/site-changes'),
  )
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
  const result = await requestAdmin('/site-changes/' + encodedId + '/reject', {
    method: 'POST',
    csrf: true,
    csrfToken,
    body: { reason: cleanReason },
  })
  // Dùng đúng trạng thái và ID mà API đã ghi nhận trước khi đổi danh sách.
  if (result?.item?.status !== 'rejected' || result.item.id !== String(requestId).trim()) {
    throw localizedError('admin.siteChangeRejectFailed')
  }
  return result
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

/** Tải danh sách bộ phận phục vụ lọc tra cứu theo site trong màn hình quản trị. */
export async function fetchAdminDirectoryDepartments(params = {}) {
  const query = params && typeof params === 'object' ? params : {}
  const queryParams = new URLSearchParams()
  if (query.refresh ?? query.force) queryParams.set('refresh', 'true')
  const site = String(query.site || '').trim()
  if (site) queryParams.set('site', site)
  const queryString = queryParams.toString()
  const path = queryString ? '/directory/departments?' + queryString : '/directory/departments'
  return localizeDepartmentResult(await requestAdmin(path, { signal: query.signal }))
}

/** Tải danh sách lịch sử phát hành APK và link API kiểm tra cập nhật từ máy chủ quản trị. */
export async function fetchAdminReleases({ signal } = {}) {
  const data = await requestAdmin('/releases', { signal })
  return {
    apiEndpoint: String(data?.apiEndpoint || '').trim(),
    latest: data?.latest || null,
    history: Array.isArray(data?.history) ? data.history : [],
  }
}

/** Tải lên file APK nhị phân bằng XMLHttpRequest để theo dõi phần trăm tiến độ tải lên thực tế. */
export async function uploadAdminRelease({
  versionCode,
  versionName,
  releaseNotes = '',
  forceUpdate = false,
  file,
  csrfToken = '',
  onProgress,
  signal,
} = {}) {
  // Kiểm tra điều kiện đầu vào trước khi mở kết nối stream nhị phân lên backend để tránh gửi yêu cầu rỗng.
  if (!file) throw localizedError('admin.releases.fileRequired')
  const rawFileName = String(file?.name || 'app-release.apk').trim() || 'app-release.apk'
  if (file?.name && !/\.apk$/i.test(rawFileName)) {
    throw localizedError('admin.releases.apkExtensionRequired')
  }
  const parsedVersionCode = Number.parseInt(String(versionCode ?? ''), 10)
  if (!Number.isFinite(parsedVersionCode) || parsedVersionCode <= 0) {
    throw localizedError('admin.releases.invalidVersionCode')
  }
  const cleanedVersionName = String(versionName || '').trim()
  if (!cleanedVersionName) throw localizedError('admin.releases.versionNameRequired')
  if (signal?.aborted) throw localizedError('logic.common.operationCanceled')

  const params = new URLSearchParams({
    versionCode: String(parsedVersionCode),
    versionName: cleanedVersionName,
    releaseNotes: String(releaseNotes || ''),
    forceUpdate: String(Boolean(forceUpdate)),
    fileName: rawFileName,
  })
  const resolvedCsrfToken = String(csrfToken || adminCsrfToken || '')

  return new Promise(function runApkUploadPromise(resolve, reject) {
    const xhr = new globalThis.XMLHttpRequest()

    /** Gỡ đăng ký lắng nghe hủy khi kết nối upload đã kết thúc để tránh giữ tham chiếu thừa. */
    function cleanupUploadSignal() {
      if (signal) signal.removeEventListener('abort', handleAbortSignal)
    }

    /** Hủy yêu cầu tải lên nếu phiên quản trị kết thúc hoặc người dùng rời trang. */
    function handleAbortSignal() {
      xhr.abort()
    }

    /** Tính phần trăm byte đã gửi và báo về giao diện quản trị để cập nhật thanh tiến trình. */
    function handleUploadProgress(event) {
      if (typeof onProgress !== 'function') return
      if (!event.lengthComputable || event.total <= 0) return
      const percent = Math.min(100, Math.max(0, Math.round((event.loaded / event.total) * 100)))
      onProgress(percent)
    }

    /** Phân tích kết quả HTTP sau khi tải file xong và chuẩn hóa lỗi nếu backend từ chối. */
    function handleUploadLoad() {
      cleanupUploadSignal()
      let data = {}
      const rawText = String(xhr.responseText || '').trim()
      if (rawText) {
        try {
          data = JSON.parse(rawText)
        } catch (error) {
          if (xhr.status >= 200 && xhr.status < 300) {
            const invalidJsonError = Object.assign(
              localizedError(
                'logic.admin.backendResponseInvalid',
                { status: xhr.status },
                { cause: error },
              ),
              { status: xhr.status },
            )
            logAdminApiFailure('POST /api/admin/releases', invalidJsonError)
            reject(invalidJsonError)
            return
          }
        }
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(data)
        return
      }
      const uploadError = buildAdminHttpError(xhr.status, data)
      logAdminApiFailure('POST /api/admin/releases', uploadError)
      reject(uploadError)
    }

    /** Báo lỗi mất kết nối khi không thể truyền file APK tới máy chủ quản trị. */
    function handleUploadError() {
      cleanupUploadSignal()
      const networkError = localizedError('admin.networkFailed')
      logAdminApiFailure('POST /api/admin/releases', networkError)
      reject(networkError)
    }

    /** Đưa Promise về trạng thái hủy khi yêu cầu upload bị ngắt giữa chừng. */
    function handleUploadAbort() {
      cleanupUploadSignal()
      reject(localizedError('logic.common.operationCanceled'))
    }

    xhr.open('POST', '/api/admin/releases?' + params.toString())
    xhr.withCredentials = true
    // Đính kèm CSRF token cho thao tác phát hành file và khóa kiểu nội dung nhị phân thuần cho stream backend.
    if (resolvedCsrfToken) {
      xhr.setRequestHeader('X-CSRF-Token', resolvedCsrfToken)
    }
    xhr.setRequestHeader('Content-Type', 'application/vnd.android.package-archive')

    if (xhr.upload) {
      xhr.upload.onprogress = handleUploadProgress
    }
    xhr.onload = handleUploadLoad
    xhr.onerror = handleUploadError
    xhr.onabort = handleUploadAbort
    if (signal) {
      signal.addEventListener('abort', handleAbortSignal)
    }
    xhr.send(file)
  })
}

/** Xóa một phiên bản APK đã phát hành khỏi cơ sở dữ liệu và thư mục lưu trữ trên máy chủ. */
export function deleteAdminRelease(releaseId, csrfToken = '') {
  const encodedId = encodeURIComponent(String(releaseId || '').trim())
  return requestAdmin('/releases/' + encodedId, {
    method: 'DELETE',
    csrf: true,
    csrfToken,
  })
}
