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
    return `Nhập đúng ${digits} chữ số máy lẻ.`
  return term.length < 2 ? 'Nhập ít nhất 2 ký tự để tìm.' : ''
}
