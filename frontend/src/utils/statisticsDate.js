const vietnamDay = new Intl.DateTimeFormat('sv-SE', {
  dateStyle: 'short',
  timeZone: 'Asia/Ho_Chi_Minh',
})

/** Trả ngày Việt Nam dạng YYYY-MM-DD cho lịch Admin và mốc ghi nhận online của Web. */
export function getVietnamDate(now = new Date()) {
  return vietnamDay.format(now)
}
