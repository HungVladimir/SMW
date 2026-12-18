const vietnamDay = new Intl.DateTimeFormat('sv-SE', {
  dateStyle: 'short',
  timeZone: 'Asia/Ho_Chi_Minh',
})

/** Trả ngày Việt Nam dạng YYYY-MM-DD cho lịch Admin và mốc ghi nhận online của Web. */
export function getVietnamDate(now = new Date()) {
  return vietnamDay.format(now)
}

/** Định dạng ngày lịch đã chọn, không dời sang ngày khác theo múi giờ máy đang xem. */
export function formatStatisticsDate(day, locale) {
  return new Intl.DateTimeFormat(locale, { dateStyle: 'short', timeZone: 'UTC' }).format(
    new Date(`${day}T00:00:00Z`),
  )
}
