// Danh sách chỉ số hoạt động trong kỳ dùng chung cho giao diện và bảng sao chép.
export const statisticsMetrics = [
  { group: 'accounts', key: 'total_accounts', icon: 'people' },
  { group: 'web', key: 'web_visits', icon: 'eye' },
  { group: 'android', key: 'android_logins', icon: 'mobile' },
  { group: 'active_users', key: 'active_users', icon: 'people' },
  { group: 'calls', key: 'total_calls', icon: 'phone-outline' },
  { group: 'calls', key: 'outgoing_calls', icon: 'call-outbound' },
  { group: 'calls', key: 'answered_calls', icon: 'call-inbound' },
  { group: 'calls', key: 'missed_calls', icon: 'call-missed' },
  {
    group: 'calls',
    key: 'talk_seconds',
    icon: 'history-outline',
    clipboardLabel: 'talkSecondsClipboard',
  },
]

/** Hiển thị thời lượng dạng giờ:phút:giây kể cả khi tổng số giờ vượt 24. */
export function displayStatisticsMetric(report, metric) {
  const value = report?.[metric.group]?.[metric.key]
  if (metric.key !== 'talk_seconds' || value == null) return value ?? '—'
  // Chặn chuỗi rỗng, giá trị âm hoặc NaN/Infinity từ phản hồi lỗi để không hiển thị giờ sai lệch.
  if (typeof value === 'string' && !value.trim()) return '—'
  const numericSeconds = Number(value)
  if (!Number.isFinite(numericSeconds) || numericSeconds < 0) return '—'
  const roundedSeconds = Math.round(numericSeconds)
  const hours = Math.floor(roundedSeconds / 3600)
  const minutes = Math.floor((roundedSeconds % 3600) / 60)
  const seconds = roundedSeconds % 60
  return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
}
