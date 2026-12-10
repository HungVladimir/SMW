/**
 * LoggerService - Hệ thống ghi nhật ký thao tác và sự kiện ra Console trình duyệt sau khi che dữ
 * liệu nhạy cảm (Live Debug Logging).
 */
import { APP_BRAND_NAME } from '../../i18n/brand.js'

/** Che credential, địa chỉ kết nối và dùng tên thương hiệu trên console SmartCall. */
function redactText(value) {
  return String(value)
    .replace(/((?:[?&]|\b)(?:[\w-]*token|password|secret)=)[^\s&#]+/gi, '$1[ĐÃ CHE]')
    .replace(/(Bearer\s+)[\w.~-]+/gi, '$1[ĐÃ CHE]')
    .replace(/(\/api\/auth\/0\.1\/token\/)[^/?\s]+/gi, '$1[ĐÃ CHE]')
    .replace(/\bsips?:[^\s<>"']+/gi, '[ĐÃ CHE ĐỊA CHỈ]')
    .replace(/\b(?:https?|wss?):\/\/[^/?#\s<>"']+/gi, '[ĐÃ CHE ĐỊA CHỈ]')
    .replace(/\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b/g, '[ĐÃ CHE ĐỊA CHỈ]')
    .replace(/\bwazo\b/gi, () => APP_BRAND_NAME)
}

/**
 * Chụp dữ liệu log thành object có thể xuất JSON, che credential và giới hạn vòng tham chiếu/độ
 * sâu.
 */
function snapshotDetails(value, seen = new WeakSet(), depth = 0) {
  if (typeof value === 'string') return redactText(value)
  if (value == null || typeof value === 'number' || typeof value === 'boolean') return value
  if (typeof value === 'bigint') return String(value)
  if (typeof value !== 'object') return '[Không tuần tự hóa]'
  if (seen.has(value)) return '[Tham chiếu vòng]'
  if (depth >= 5) return '[Giới hạn độ sâu]'
  seen.add(value)
  const result = Array.isArray(value) ? [] : {}
  const keys =
    value instanceof Error
      ? ['name', 'message', 'stack', ...Object.keys(value)]
      : Object.keys(value)
  for (const key of keys.slice(0, 100)) {
    if (/token|password|authorization|cookie|secret|credential|sdp/i.test(key)) {
      result[key] = '[ĐÃ CHE]'
      continue
    }
    try {
      result[key] = snapshotDetails(value[key], seen, depth + 1)
    } catch {
      result[key] = '[Không đọc được]'
    }
  }
  return result
}

class LoggerService {
  /**
   * Ghi log thao tác hệ thống
   * @param {string} category - Danh mục: 'AUTH' | 'SIP' | 'CALL' | 'AUDIO' | 'API' | 'UI' | 'SYSTEM'
   * @param {string} message - Nội dung tóm tắt thao tác
   * @param {any} details - Dữ liệu chi tiết đi kèm (nếu có)
   * @param {'info'|'success'|'warn'|'error'} level - Mức độ log
   */
  log(category = 'SYSTEM', message = '', details = null, level = 'info') {
    const now = new Date()
    /** Thêm số 0 ở đầu để các phần giờ/phút/giây có đủ hai chữ số khi hiển thị. */
    const pad = (n) => String(n).padStart(2, '0')
    const timeStr = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}.${String(now.getMilliseconds()).padStart(3, '0')}`

    const entry = {
      id: `log-${Date.now()}-${Math.random().toString(36).substr(2, 5)}`,
      time: timeStr,
      timestamp: now.getTime(),
      category: category.toUpperCase(),
      message: redactText(message),
      details: snapshotDetails(details),
      level,
    }

    // In log có định dạng màu sắc chuyên nghiệp trên Console F12
    this._printToConsole(entry)

    return entry
  }

  /** Ghi một sự kiện thông tin qua cùng bộ lọc credential rồi in ra console. */
  info(category, message, details) {
    return this.log(category, message, details, 'info')
  }

  /**
   * Ghi entry ở cấp success qua cơ chế logger dùng chung; việc xác nhận nghiệp vụ do caller chịu
   * trách nhiệm.
   */
  success(category, message, details) {
    return this.log(category, message, details, 'success')
  }

  /** Ghi cảnh báo có thể phục hồi để theo dõi lỗi mà không làm dừng luồng đang chạy. */
  warn(category, message, details) {
    return this.log(category, message, details, 'warn')
  }

  /** Ghi lỗi với bản chụp dữ liệu đã che credential ra console, phục vụ debug. */
  error(category, message, details) {
    return this.log(category, message, details, 'error')
  }

  /** Giữ phương thức tương thích cho AuthService khi dọn phiên; logger hiện chỉ ghi ra console. */
  clearLogs() {}

  /** In entry đã được lọc ra console với màu/cấp độ tương ứng, không đưa object SDK thô vào log. */
  _printToConsole(entry) {
    const badgeColors = {
      AUTH: 'background: #2563eb; color: #fff;',
      SIP: 'background: #059669; color: #fff;',
      CALL: 'background: #7c3aed; color: #fff;',
      AUDIO: 'background: #d97706; color: #fff;',
      API: 'background: #0284c7; color: #fff;',
      UI: 'background: #475569; color: #fff;',
      SYSTEM: 'background: #334155; color: #fff;',
    }

    const levelIcons = {
      info: 'ℹ️',
      success: '✅',
      warn: '⚠️',
      error: '❌',
    }

    const badgeStyle = `padding: 2px 6px; border-radius: 3px; font-weight: 600; font-size: 11px; ${badgeColors[entry.category] || badgeColors.SYSTEM}`
    const timeStyle = 'color: #94a3b8; font-size: 11px;'
    const msgStyle =
      entry.level === 'error'
        ? 'color: #ef4444; font-weight: bold;'
        : entry.level === 'warn'
          ? 'color: #f59e0b; font-weight: bold;'
          : 'color: #0f172a;'

    const prefix = `${levelIcons[entry.level] || 'ℹ️'} %c${entry.time}%c %c[${entry.category}]%c ${entry.message}`

    if (entry.level === 'error') {
      console.error(prefix, timeStyle, '', badgeStyle, msgStyle, entry.details || '')
    } else if (entry.level === 'warn') {
      console.warn(prefix, timeStyle, '', badgeStyle, msgStyle, entry.details || '')
    } else {
      console.log(prefix, timeStyle, '', badgeStyle, msgStyle, entry.details || '')
    }
  }
}

export const logger = new LoggerService()
