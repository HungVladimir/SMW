import writeExcelFile from 'write-excel-file/universal-single-thread'
import { languageTag, t } from '@/i18n/index.js'
import { formatStatisticsDate } from '@/utils/statisticsDate.js'
import { statisticsMetrics } from '@/utils/statisticsMetrics.js'

/** Tạo bảng Excel từ kết quả đang hiển thị; không đưa dữ liệu hiện diện hoặc danh sách người dùng vào file. */
export function buildStatisticsWorkbook(report, siteLabel) {
  const { from, to, days } = report
  const rangeLabel = t('admin.statistics.reportRange', {
    from: formatStatisticsDate(from, languageTag.value),
    to: formatStatisticsDate(to, languageTag.value),
  })
  const labels = [t('admin.statistics.day')]
  for (const { key } of statisticsMetrics) labels.push(t(`admin.statistics.${key}`))

  /** Định dạng hàng tiêu đề đồng nhất và giữ số liệu ở kiểu số cho Excel. */
  function makeHeader(label) {
    return {
      value: label,
      fontWeight: 'bold',
      textColor: '#FFFFFF',
      backgroundColor: '#243247',
      height: 24,
    }
  }

  const width = labels.length
  const rows = [
    [
      {
        value: t('admin.statistics.reportTitle'),
        span: width,
        fontWeight: 'bold',
        fontSize: 16,
        height: 26,
      },
    ],
    [{ value: `${siteLabel} · ${rangeLabel}`, span: width }],
    [{ value: t('admin.incidents.timeZone'), span: width }],
  ]
  if (!report.calls) rows.push([{ value: t('admin.statistics.callsUnavailable'), span: width }])
  rows.push(labels.map(makeHeader))
  const stickyRowsCount = rows.length
  for (const day of days) {
    const row = [{ value: new Date(`${day.date}T00:00:00Z`), format: 'dd/mm/yyyy' }]
    for (const { group, key } of statisticsMetrics) row.push(day[group]?.[key] ?? null)
    rows.push(row)
  }

  /** Cấp đủ chiều rộng cho cột tiếng Việt, Anh và Hàn. */
  function columnWidth(label, index) {
    return { width: index === 0 ? 15 : Math.max(19, label.length + 4) }
  }

  return writeExcelFile(
    rows,
    { sheet: t('admin.statistics.tab'), columns: labels.map(columnWidth), stickyRowsCount },
    { fontFamily: 'Arial' },
  ).toBlob()
}

/** Đưa file đã kiểm tra còn thuộc bộ lọc hiện tại vào cơ chế tải file của trình duyệt. */
export function downloadStatisticsWorkbook(blob, report) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `SmartCall-${report.site}-${report.from}_${report.to}.xlsx`
  document.body.append(link)
  link.click()
  link.remove()
  /** Chờ trình duyệt nhận URL trước khi giải phóng dữ liệu file. */
  function releaseUrl() {
    URL.revokeObjectURL(url)
  }
  setTimeout(releaseUrl, 1000)
}
