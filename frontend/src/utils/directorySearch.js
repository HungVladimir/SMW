import { t, translateError } from '@/i18n/index.js'
/** Số chữ số máy lẻ chuẩn theo biến môi trường cấu hình danh bạ (4 hoặc 5). */
export const DEFAULT_DIRECTORY_EXTENSION_DIGITS =
  import.meta.env?.VITE_DIRECTORY_EXTENSION_DIGITS === '5' ? 5 : 4

/** Chuẩn hóa số chữ số máy lẻ hợp lệ (4 hoặc 5), rơi về mặc định môi trường khi thiếu. */
export function resolveExtensionDigits(extensionDigits) {
  const numeric = Number(extensionDigits)
  if (numeric === 4 || numeric === 5) return numeric
  return DEFAULT_DIRECTORY_EXTENSION_DIGITS
}

/** Kiểm tra điều kiện tìm trước khi tạo request từ danh bạ hoặc modal mời. */
export function directorySearchHint(field, term, extensionDigits) {
  if (!term) return ''
  const digits = resolveExtensionDigits(extensionDigits)
  if (field === 'extension' && (!/^\d+$/.test(term) || term.length !== digits))
    return t('logic.directory.exactExtension', { digits })
  return term.length < 2 ? t('logic.directory.minimumSearch') : ''
}

const LEGACY_DIRECTORY_NOTICE_CODES = new Map([
  ['Tài khoản chưa có quyền đọc đầy đủ bộ phận từ Wazo.', 'DIRECTORY_DEPARTMENTS_PARTIAL_ACCESS'],
  ['Chưa cập nhật được một phần bộ phận từ Wazo.', 'DIRECTORY_DEPARTMENTS_UPDATE_INCOMPLETE'],
  ['Wazo chưa trả đủ dữ liệu bộ phận.', 'DIRECTORY_DEPARTMENTS_DATA_INCOMPLETE'],
])

/** Dịch cảnh báo thiếu dữ liệu, hỗ trợ backend cũ chỉ gửi câu thông báo tiếng Việt. */
export function formatDirectoryNotice(data) {
  const code = data.notice_code || LEGACY_DIRECTORY_NOTICE_CODES.get(data.notice)
  if (!code && !data.notice) return ''
  return translateError({ code }, 'logic.directory.partialResults')
}

/** Giữ số kết quả chính xác khi chuyển ngôn ngữ và ghép thông báo bổ sung từ máy chủ. */
export function formatDirectorySearchNotice(data, count) {
  const limited = data.limited || (Number.isInteger(data.total) && data.total > count)
  return [
    limited ? t('logic.directory.limitedResults', { count }) : '',
    formatDirectoryNotice(data),
  ]
    .filter(Boolean)
    .join(' ')
}

/** Giữ dữ liệu phản hồi bộ phận và dịch cảnh báo tại thời điểm giao diện đọc. */
export function localizeDepartmentResult(data) {
  if (!data.notice_code && !data.notice) return data
  return {
    ...data,
    /** Dịch cảnh báo dựa trên dữ liệu gốc đã được giữ lại từ phản hồi. */
    get notice() {
      return formatDirectoryNotice(data)
    },
  }
}
