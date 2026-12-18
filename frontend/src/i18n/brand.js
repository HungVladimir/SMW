/**
 * Nguồn chân lý duy nhất cho tên hiển thị thương hiệu trên toàn bộ ứng dụng Web.
 * Khi muốn đổi tên hiển thị (ví dụ từ SmartCall sang tên mới), chỉ cần sửa APP_BRAND_NAME tại file này.
 */
export const APP_BRAND_NAME = 'SmartCall 2.0'

/** Bộ nhãn hiển thị dẫn xuất từ APP_BRAND_NAME để đồng bộ giao diện, tiêu đề tab trình duyệt và các câu i18n. */
export const APP_BRAND = Object.freeze({
  name: APP_BRAND_NAME,
  webTitle: APP_BRAND_NAME,
  settingsVersion: `• ${APP_BRAND_NAME}`,
  mark: 'S',
  developmentTeam: 'AI Transformation Part',
  developmentUnit: 'SDV',
})
