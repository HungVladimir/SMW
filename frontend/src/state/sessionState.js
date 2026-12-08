import { reactive } from 'vue'
import { resolveExtensionDigits } from '../utils/directorySearch.js'

/**
 * Đọc giá trị đầu tiên không rỗng từ localStorage theo thứ tự khóa ưu tiên; dùng nội bộ để ưu
 * tiên khóa chuẩn nhưng vẫn tương thích dữ liệu phiên cũ.
 */
function readStoredSessionValue(...keys) {
  for (const key of keys) {
    try {
      const value = localStorage.getItem(key)
      if (value) return value
    } catch {
      /* Bỏ qua nếu trình duyệt hạn chế quyền đọc localStorage. */
    }
  }
  return ''
}

/** Đọc độ dài số máy lẻ (4 hoặc 5 chữ số) đã lưu cho site của phiên hiện tại. */
function readStoredExtensionDigits() {
  return resolveExtensionDigits(readStoredSessionValue('smartcall_extension_digits'))
}

/** Hồ sơ của phiên Web; tách khỏi trạng thái đăng ký SIP và dữ liệu nghiệp vụ. */
export const userSessionState = reactive({
  extension: readStoredSessionValue('smartcall_extension', 'smartcall_user_exten'),
  userUuid: readStoredSessionValue('smartcall_user_uuid'),
  displayName: readStoredSessionValue('smartcall_username'),
  department: readStoredSessionValue('smartcall_department', 'smartcall_user_department'),
  directoryDepartment: '',
  email: '',
  siteKey: readStoredSessionValue('smartcall_site_key'),
  siteLabel: readStoredSessionValue('smartcall_site_label'),
  extensionDigits: readStoredExtensionDigits(),
})
