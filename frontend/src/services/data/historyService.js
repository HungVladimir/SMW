import { localizedError, t, translateError } from '@/i18n/index.js'
import { reactive } from 'vue'
import { mapCallHistoryRecord } from '../../utils/callHistoryMapper.js'
import { userSessionState } from '../../state/sessionState.js'
import {
  captureSessionContext,
  isSessionContextCurrent,
  createSessionFetch,
} from '../auth/sessionScope.js'
import { logger } from '../common/loggerService.js'

const DEFAULT_HISTORY_LIMIT = 50
const LOCAL_PENDING_RETENTION_MS = 5 * 60 * 1000

/** Thêm số 0 ở đầu để các phần ngày/giờ hiển thị đủ hai chữ số. */
function padTwoDigits(value) {
  return String(value).padStart(2, '0')
}

/** Định dạng đối tượng Date sang chuỗi yyyy-MM-dd theo giờ máy khách. */
function formatLocalDate(date) {
  return `${date.getFullYear()}-${padTwoDigits(date.getMonth() + 1)}-${padTwoDigits(date.getDate())}`
}

/** Định dạng thời điểm cuộc gọi tạm thành chuỗi yyyy-MM-dd HH:mm:ss theo giờ máy khách. */
function formatLocalTimestamp(date) {
  return `${formatLocalDate(date)} ${padTwoDigits(date.getHours())}:${padTwoDigits(date.getMinutes())}:${padTwoDigits(date.getSeconds())}`
}

/**
 * Tính mốc đầu và cuối của khoảng 1 tháng gần nhất (từ 00:00:00 giờ máy khách của cùng ngày
 * tháng trước, tự kẹp về cuối tháng nếu tháng trước có ít ngày hơn).
 */
export function getRecentHistoryRange(referenceDate = new Date()) {
  const today = new Date(referenceDate)
  const targetYear = today.getFullYear()
  const targetMonth = today.getMonth() - 1
  const lastDayOfTargetMonth = new Date(targetYear, targetMonth + 1, 0).getDate()
  const startDay = Math.min(today.getDate(), lastDayOfTargetMonth)
  const rangeStart = new Date(targetYear, targetMonth, startDay, 0, 0, 0, 0)
  return {
    minDate: formatLocalDate(rangeStart),
    maxDate: formatLocalDate(today),
    fromIso: rangeStart.toISOString(),
    cutoffMs: rangeStart.getTime(),
  }
}

/** Chuyển chuỗi thời gian trên bản ghi CDR sang mili-giây theo giờ máy khách để so sánh mốc lọc. */
function parseRecordTimestamp(dateText) {
  const text = String(dateText || '').trim()
  if (!text) return Number.NaN
  const normalized = /^\d{4}-\d{2}-\d{2}$/.test(text) ? `${text}T00:00:00` : text.replace(' ', 'T')
  return new Date(normalized).getTime()
}

/** Kiểm tra bản ghi CDR có nằm từ mốc thời gian cho phép (mặc định 1 tháng gần nhất) trở lại đây. */
export function isRecordWithinRange(record, range = getRecentHistoryRange()) {
  if (!range) return true
  const timestamp = parseRecordTimestamp(record?.date)
  if (Number.isFinite(timestamp)) {
    return timestamp >= range.cutoffMs
  }
  return false
}

/** Chuẩn hóa tham số `from` tùy chọn thành chuỗi thời điểm ISO hợp lệ để gửi lên Call-Logd. */
function resolveFromParameter(from, withinOneMonth) {
  if (from instanceof Date) {
    return Number.isNaN(from.getTime()) ? '' : from.toISOString()
  }
  if (typeof from === 'string' && from.trim()) {
    return from.trim()
  }
  if (withinOneMonth) {
    return getRecentHistoryRange().fromIso
  }
  return ''
}

/** Tạo mốc lọc client-side tương ứng với tham số `from` hoặc chế độ 1 tháng gần nhất. */
function resolveFilterRange(fromParameter, withinOneMonth) {
  if (fromParameter) {
    const parsed = new Date(fromParameter)
    if (!Number.isNaN(parsed.getTime())) {
      return {
        minDate: formatLocalDate(parsed),
        cutoffMs: parsed.getTime(),
      }
    }
  }
  if (withinOneMonth) {
    return getRecentHistoryRange()
  }
  return null
}

/** Xác định khóa và tham số hiển thị từ lỗi mạng hoặc mã HTTP của Wazo Call-Logd. */
function resolveHistoryLoadMessage(error) {
  if (!error) return ['logic.history.loadFailed']
  if (error.status === 401 || error.status === 403) return ['logic.history.accessDenied']
  if (error.status) return ['logic.history.httpError', { status: error.status }]
  if (error.name === 'TimeoutError' || error.name === 'AbortError') {
    return ['logic.history.loadTimedOut']
  }
  return ['logic.history.connectionFailed']
}

/** Kiểm tra bản ghi có phải cuộc gọi đến để lọc tab danh sách lịch sử. */
function isInboundRecord(record) {
  return record.direction === 'inbound'
}

/** Kiểm tra bản ghi có phải cuộc gọi đi để lọc tab danh sách lịch sử. */
function isOutboundRecord(record) {
  return record.direction === 'outbound'
}

/** Kiểm tra bản ghi có phải cuộc gọi nhỡ (trạng thái missed hoặc gọi đến chưa bắt máy). */
function isMissedRecord(record) {
  return record.status === 'missed' || (record.direction === 'inbound' && !record.answered)
}

/** So sánh hai bản ghi CDR theo thời gian giảm dần để bản ghi mới nhất hiển thị đầu tiên. */
function compareRecordsByDateDesc(firstRecord, secondRecord) {
  return (
    (parseRecordTimestamp(secondRecord?.date) || 0) - (parseRecordTimestamp(firstRecord?.date) || 0)
  )
}

/**
 * Giữ lại các bản ghi tạm vừa phát sinh trong RAM khi làm mới để không làm mất cuộc gọi vừa kết
 * thúc khi Wazo Call-Logd chưa kịp ghi xong CDR.
 */
function isRetainedLocalRecord(record, forceRefresh, nowMs = Date.now()) {
  if (!forceRefresh) return true
  if (!record?.isLocalPending) return false
  const createdAtMs = Number(record.createdAtMs)
  const recordMs = Number.isFinite(createdAtMs) ? createdAtMs : parseRecordTimestamp(record.date)
  return Number.isFinite(recordMs) && nowMs - recordMs < LOCAL_PENDING_RETENTION_MS
}

/** Nạp lịch sử từ máy chủ và giữ các bản ghi vừa kết thúc tạm thời trong RAM. */
export class HistoryService {
  /** Đọc thông báo lỗi tải CDR gần nhất của phiên hiện tại. */
  get loadError() {
    return this.state.loadFailure ? translateError(this.state.loadFailure) : ''
  }

  /** Giữ dependency và cache CDR theo thế hệ request để response cũ không ghi đè lần tải mới. */
  constructor({ authService }) {
    Object.assign(this, { authService })
    this.localHistory = []
    this._fetchingHistoryPromise = null
    this._fetchingFrom = ''
    this.historyGeneration = 0
    this.state = reactive({ loadFailure: null })
  }

  /**
   * Bỏ cache CDR hiện tại và chủ động tải lại nền với cùng giới hạn màn Lịch sử; lỗi được lưu vào
   * state thay vì làm vỡ tiến trình khởi động phiên.
   */
  async reload() {
    this.localHistory = []
    this._fetchingHistoryPromise = null
    this._fetchingFrom = ''
    try {
      return await this.getHistory({ limit: DEFAULT_HISTORY_LIMIT, forceRefresh: true })
    } catch {
      // reload() được AuthService gọi nền không await; lỗi đã được ghi nhận trong state.loadFailure.
      return this.localHistory || []
    }
  }

  /**
   * Ghi tạm một cuộc gọi vừa kết thúc vào RAM trong lúc chờ CDR server xuất hiện; không lưu lịch
   * sử nghiệp vụ vào storage.
   */
  addRecord({
    name = '',
    extension = '',
    peerUuid = '',
    dept = '',
    duration = 0,
    direction = 'outbound',
    status = 'success',
    answered = true,
  } = {}) {
    if (!this.localHistory) {
      this.localHistory = []
    }
    const dateStr = formatLocalTimestamp(new Date())
    const directionLabel = t(
      direction === 'inbound' ? 'logic.history.inbound' : 'logic.history.outbound',
    )
    const statusLabel = t(
      status === 'missed'
        ? 'logic.history.missed'
        : status === 'declined'
          ? 'logic.history.declined'
          : 'logic.history.success',
    )

    const nowMs = Date.now()
    const newCdr = {
      id: `cdr-${nowMs}`,
      createdAtMs: nowMs,
      isLocalPending: true,
      date: dateStr,
      name:
        name ||
        (extension ? t('logic.common.extension', { extension }) : t('logic.common.anonymous')),
      nameIsFallback: !name,
      extension: String(extension || ''),
      peerUuid: String(peerUuid || '').trim(),
      dept,
      duration: Math.max(0, parseInt(duration, 10) || 0),
      direction,
      directionLabel,
      status,
      statusLabel,
      answered: Boolean(answered),
    }

    this.localHistory.unshift(newCdr)
    window.dispatchEvent(new CustomEvent('smartcall-cdr-updated', { detail: newCdr }))
    return newCdr
  }

  /** Định dạng số giây của một bản ghi thành thời lượng dễ đọc. */
  formatDuration(seconds) {
    if (!seconds || seconds <= 0) return '00:00'
    const mins = Math.floor(seconds / 60)
    const secs = seconds % 60
    return `${padTwoDigits(mins)}:${padTwoDigits(secs)}`
  }

  /** Đọc cache RAM theo tab hiện tại (và tùy chọn giới hạn 1 tháng gần nhất) mà không gọi HTTP. */
  getLocalHistory({ tab = 'all', withinOneMonth = false } = {}) {
    if (!this.localHistory) {
      this.localHistory = []
    }
    const range = withinOneMonth ? getRecentHistoryRange() : null
    return this._filterList(this.localHistory, tab, range).slice(0, DEFAULT_HISTORY_LIMIT)
  }

  /**
   * Tải CDR, chuẩn hóa theo máy lẻ hiện tại và ghép bản ghi RAM; chỉ request mới nhất được cập
   * nhật cache và thông báo lỗi ra caller khi máy chủ/mạng gặp sự cố.
   */
  async getHistory({
    tab = 'all',
    limit = DEFAULT_HISTORY_LIMIT,
    forceRefresh = false,
    from = '',
    withinOneMonth = false,
  } = {}) {
    const sessionContext = captureSessionContext()
    const fetch = createSessionFetch(sessionContext)
    const effectiveFrom = resolveFromParameter(from, withinOneMonth)
    const filterRange = resolveFilterRange(effectiveFrom, withinOneMonth)

    if (forceRefresh) {
      // Hủy tham chiếu request nền cũ để gọi lại server ngay, nhưng giữ nguyên localHistory hiện
      // có cho đến khi server phản hồi thành công nhằm tránh mất bản ghi tạm hoặc trắng danh sách khi lỗi.
      this._fetchingHistoryPromise = null
      this._fetchingFrom = ''
    }

    // Chỉ dùng lại request đang bay khi cùng bộ lọc thời gian `from` để tránh màn Lịch sử nhận
    // nhầm tập bản ghi không giới hạn từ lượt khởi động nền.
    if (this._fetchingHistoryPromise && this._fetchingFrom === effectiveFrom) {
      const merged = await this._fetchingHistoryPromise
      return this._filterList(merged, tab, filterRange).slice(0, limit)
    }

    const requestGeneration = ++this.historyGeneration
    this._fetchingFrom = effectiveFrom
    this._fetchingHistoryPromise = this._fetchAndMergeHistory({
      limit,
      forceRefresh,
      from: effectiveFrom,
      sessionContext,
      requestGeneration,
      fetch,
    })

    const list = await this._fetchingHistoryPromise
    // Giới hạn cả sau khi ghép CDR tạm trong RAM, vì danh sách có thể dài hơn phản hồi Call-Logd.
    return this._filterList(list, tab, filterRange).slice(0, limit)
  }

  /**
   * Gọi Wazo Call-Logd lấy danh sách CDR, chuẩn hóa và hợp nhất bản ghi RAM tạm thời; chỉ cập nhật
   * cache khi request vẫn thuộc đúng phiên và thế hệ mới nhất, và truyền lỗi thật về cho caller.
   */
  async _fetchAndMergeHistory({
    limit,
    forceRefresh,
    from = '',
    sessionContext,
    requestGeneration,
    fetch,
  }) {
    try {
      if (isSessionContextCurrent(sessionContext) && requestGeneration === this.historyGeneration) {
        this.state.loadFailure = null
      }

      const token = this.authService.getToken()
      // Thiếu token thì dừng trước khi gọi server; không gửi request bằng credential rỗng hoặc
      // tự tạo token thay thế.
      if (!token) {
        throw Object.assign(localizedError('logic.auth.sessionInvalid'), { status: 401 })
      }

      const host = this.authService.getHostUrl()
      const params = new URLSearchParams({
        limit: String(limit),
        order: 'start',
        direction: 'desc',
      })
      if (from) {
        params.set('from', from)
      }
      const url = `${host}/api/call-logd/1.0/users/me/cdr?${params}`
      const res = await fetch(url, {
        headers: {
          'X-Auth-Token': token,
          Accept: 'application/json',
        },
        signal: AbortSignal.timeout(8000),
      })

      // Chỉ sử dụng response HTTP thành công; mã lỗi đi qua nhánh xử lý thất bại thay vì báo
      // thành công giả hoặc trả mảng rỗng che giấu sự cố.
      if (!res.ok) {
        throw Object.assign(new Error(`HTTP error ${res.status}`), { status: res.status })
      }

      const data = await res.json()
      // Chỉ tác vụ/callback còn thuộc đúng phiên và đúng thế hệ được dùng kết quả; bỏ dữ liệu
      // đến muộn sau hủy/đổi phiên.
      if (
        !isSessionContextCurrent(sessionContext) ||
        requestGeneration !== this.historyGeneration
      ) {
        return this.localHistory || []
      }
      // Nếu phản hồi không chứa danh sách bản ghi CDR, giữ lại cache RAM hiện có thay vì xóa trắng.
      if (!Array.isArray(data?.items)) return this.localHistory || []

      const myExtension = this.authService.getCurrentExtension() || userSessionState.extension || ''
      const mapped = this._mapServerCdrItems(data.items, myExtension)
      const merged = this._mergeWithLocalHistory(mapped, forceRefresh)
      this.state.loadFailure = null
      this.localHistory = merged
      return merged
    } catch (error) {
      // Bỏ qua lỗi hủy do đổi phiên hoặc request cũ đã bị thế hệ mới hơn thay thế để không xóa
      // dữ liệu hoặc ghi đè trạng thái lỗi của phiên/lượt tải hiện tại.
      if (
        error?.name === 'StaleSessionError' ||
        !isSessionContextCurrent(sessionContext) ||
        requestGeneration !== this.historyGeneration
      ) {
        return this.localHistory || []
      }
      logger.warn('API', 'Không thể nạp CDR từ Wazo call-logd:', error.message)
      const [key, params] = resolveHistoryLoadMessage(error)
      const propagatedError = localizedError(key, params, { cause: error })
      if (error?.status) propagatedError.status = error.status
      this.state.loadFailure = propagatedError
      throw propagatedError
    } finally {
      // Chỉ tác vụ/callback còn thuộc đúng phiên và đúng thế hệ được dọn trạng thái request đang
      // bay; tránh request cũ giải phóng nhầm promise của request mới hơn.
      if (isSessionContextCurrent(sessionContext) && requestGeneration === this.historyGeneration) {
        this._fetchingHistoryPromise = null
        this._fetchingFrom = ''
      }
    }
  }

  /** Chuẩn hóa từng bản ghi CDR thô từ Wazo Call-Logd theo máy lẻ của người dùng hiện tại. */
  _mapServerCdrItems(items, myExtension) {
    /** Chuyển một phần tử CDR từ API sang cấu trúc hiển thị chuẩn của SmartCall Web. */
    const mapRecord = (cdrRecord, index) => mapCallHistoryRecord(cdrRecord, { myExtension, index })
    return items.map(mapRecord)
  }

  /**
   * Ghép các bản ghi vừa kết thúc còn giữ trong RAM nếu server Call-Logd chưa kịp đồng bộ, rồi
   * sắp xếp theo thời gian mới nhất lên đầu.
   */
  _mergeWithLocalHistory(mappedRecords, forceRefresh = false) {
    const merged = [...mappedRecords]
    if (Array.isArray(this.localHistory)) {
      const nowMs = Date.now()
      for (const localRecord of this.localHistory) {
        if (!isRetainedLocalRecord(localRecord, forceRefresh, nowMs)) continue
        const localMs = parseRecordTimestamp(localRecord.date)

        /** Kiểm tra bản ghi server có trùng ID hoặc cùng số máy lẻ trong cửa sổ 2 phút với bản ghi RAM. */
        const matchesLocalRecord = (serverRecord) => {
          if (serverRecord.id === localRecord.id) return true
          if (serverRecord.extension !== localRecord.extension) return false
          const serverMs = parseRecordTimestamp(serverRecord.date)
          return (
            Number.isFinite(serverMs) &&
            Number.isFinite(localMs) &&
            Math.abs(serverMs - localMs) < 120000
          )
        }

        if (!merged.some(matchesLocalRecord)) {
          merged.push(localRecord)
        }
      }
    }
    merged.sort(compareRecordsByDateDesc)
    return merged
  }

  /** Lọc danh sách CDR theo khoảng thời gian (nếu có) và tab hiện tại. */
  _filterList(list, tab, range = null) {
    if (!Array.isArray(list)) return []
    /** Giữ lại các bản ghi nằm từ mốc thời gian cho phép trở lại đây. */
    function matchesRange(record) {
      return isRecordWithinRange(record, range)
    }
    const scopedList = range ? list.filter(matchesRange) : list
    if (tab === 'inbound' || tab === 'incomings') {
      return scopedList.filter(isInboundRecord)
    }
    if (tab === 'outbound' || tab === 'outgoings') {
      return scopedList.filter(isOutboundRecord)
    }
    if (tab === 'missed') {
      return scopedList.filter(isMissedRecord)
    }
    return scopedList
  }

  /**
   * Tăng thế hệ request và xóa cache lịch sử RAM cùng lỗi phiên cũ khi phiên kết thúc để response
   * cũ không khôi phục dữ liệu.
   */
  reset() {
    this.historyGeneration += 1
    this.localHistory = []
    this._fetchingHistoryPromise = null
    this._fetchingFrom = ''
    this.state.loadFailure = null
    window.dispatchEvent(new CustomEvent('smartcall-cdr-updated'))
  }
}
