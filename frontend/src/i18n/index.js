import { computed } from 'vue'
import { createI18n } from 'vue-i18n'
import { APP_BRAND } from './brand.js'
import vi from '../locales/vi.json' with { type: 'json' }
import en from '../locales/en.json' with { type: 'json' }
import ko from '../locales/ko.json' with { type: 'json' }

const storageKey = 'smartcall_locale'
const tags = { vi: 'vi-VN', en: 'en', ko: 'ko-KR' }
export const supportedLanguages = Object.keys(tags)

/** Đọc ngôn ngữ đã chọn. Nếu trình duyệt chặn truy cập bộ nhớ, dùng tiếng Việt. */
function initialLanguage() {
  try {
    const saved = globalThis.localStorage?.getItem(storageKey)
    return supportedLanguages.includes(saved) ? saved : 'vi'
  } catch {
    return 'vi'
  }
}

export const i18n = createI18n({
  legacy: false,
  globalInjection: false,
  locale: initialLanguage(),
  fallbackLocale: 'vi',
  messages: { vi, en, ko },
})
export const language = i18n.global.locale

/** Trả mã locale phù hợp cho các bộ định dạng ngày giờ và thuộc tính lang. */
export const languageTag = computed(() => tags[language.value])

/** Đổi bản dịch trong phiên hiện tại và lưu lựa chọn nếu trình duyệt cho phép. */
export function setLanguage(value) {
  if (!supportedLanguages.includes(value)) return
  language.value = value
  try {
    globalThis.localStorage?.setItem(storageKey, value)
  } catch {
    // Lựa chọn vẫn áp dụng cho trang đang mở khi bộ nhớ trình duyệt bị chặn.
  }
}

/** Bổ sung tham số thương hiệu mặc định vào mọi lời gọi dịch i18n; vẫn cho phép caller ghi đè khi cần. */
function withBrandParams(params = {}) {
  return {
    brand: APP_BRAND.name,
    webTitle: APP_BRAND.webTitle,
    versionLabel: APP_BRAND.settingsVersion,
    appMark: APP_BRAND.mark,
    ...params,
  }
}

export { APP_BRAND }

/** Tra key trong ba bộ từ điển. Gọi từ template hoặc computed để cập nhật khi đổi ngôn ngữ. */
export function t(key, params = {}) {
  return i18n.global.t(key, withBrandParams(params))
}

/** Tạo lỗi có key và tham số để giao diện có thể dịch lại khi người dùng đổi ngôn ngữ. */
export function localizedError(key, params = {}, options) {
  const resolvedParams = withBrandParams(params)
  return Object.assign(new Error(t(key, resolvedParams), options), {
    messageKey: key,
    messageParams: resolvedParams,
  })
}

/** Ưu tiên mã lỗi chuẩn của API hoặc key của lỗi Web. Lỗi lạ dùng bản dịch dự phòng của màn hình. */
export function translateError(error, fallbackKey = 'errors.generic', params = {}) {
  const detail = error?.details || error?.detail
  const code = error?.code || detail?.code
  const messageKey = code && `errors.backend.${code}`
  if (messageKey && i18n.global.te(messageKey)) {
    const substitutions =
      code === 'WAZO_APPROVAL_REQUIRED'
        ? { contact: detail?.contact || t('errors.defaultApprovalContact'), ...params }
        : params
    return t(messageKey, substitutions)
  }
  if (error?.messageKey && i18n.global.te(error.messageKey)) {
    return t(error.messageKey, { ...error.messageParams, ...params })
  }
  return t(fallbackKey, params)
}
