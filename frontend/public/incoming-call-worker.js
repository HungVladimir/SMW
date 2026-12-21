const pendingNotifications = new Map()

// Xử lý tuần tự thao tác hiện và đóng cho cùng banner để cuộc gọi đã kết thúc không hiện lại.
async function updateNotification(tag, clientId, data) {
  if (data.type === 'incoming-call:close') {
    const notifications = await self.registration.getNotifications({ tag })
    for (const notification of notifications) notification.close()
    return
  }

  // Worker có thể thức dậy sau khi tab đã đóng hoặc thời gian đổ chuông đã hết.
  const startedAt = performance.now()
  if (data.expiresAt <= Date.now()) return
  const client = await self.clients.get(clientId)
  if (!client || data.expiresAt <= Date.now()) return
  await self.registration.showNotification(data.title, {
    body: data.body,
    tag,
    silent: true,
    data: { clientId, id: data.id, expiresAt: data.expiresAt },
  })
  reportNotificationTiming(client, data.id, 'show', startedAt)
}

// Báo thời gian xử lý về đúng tab để phân biệt bước gửi banner và bước Windows hiển thị.
function reportNotificationTiming(client, id, stage, startedAt) {
  client.postMessage({
    type: 'incoming-call:timing',
    id,
    stage,
    elapsedMs: Math.round(performance.now() - startedAt),
  })
}

// Lấy ID từ nguồn do trình duyệt cung cấp để banner luôn gắn với cửa sổ đã nhận cuộc gọi.
function receiveNotificationRequest(event) {
  const { source, data } = event
  if (source?.type !== 'window' || !data || typeof data.id !== 'string') return
  if (data.type !== 'incoming-call:show' && data.type !== 'incoming-call:close') return
  if (
    data.type === 'incoming-call:show' &&
    (!Number.isFinite(data.expiresAt) ||
      typeof data.title !== 'string' ||
      typeof data.body !== 'string')
  )
    return

  const tag = `smartcall-incoming:${source.id}:${data.id}`
  const previous = pendingNotifications.get(tag) ?? Promise.resolve()

  // Chỉ chạy sau khi thao tác trước đó hoàn tất, kể cả khi Windows từ chối hiện banner.
  function runUpdate() {
    return updateNotification(tag, source.id, data)
  }

  // Quyền thông báo có thể bị thu hồi ngay lúc hệ điều hành xử lý. Cuộc gọi vẫn ở tab gốc.
  function ignoreNotificationError() {}

  // Chỉ gỡ hàng chờ nếu đây vẫn là thao tác cuối cùng của banner này.
  function clearQueue() {
    if (pendingNotifications.get(tag) === task) pendingNotifications.delete(tag)
  }

  const task = previous.then(runUpdate).catch(ignoreNotificationError).finally(clearQueue)
  pendingNotifications.set(tag, task)
  event.waitUntil(task)
}

// Đưa đúng tab gốc lên trước, giữ nguyên phiên SIP và vị trí điều hướng của tab.
async function focusCallTab({ clientId, id, expiresAt }) {
  if (!clientId || expiresAt <= Date.now()) return
  const startedAt = performance.now()
  const client = await self.clients.get(clientId)
  if (client?.type !== 'window' || expiresAt <= Date.now()) return
  const focusedClient = await client.focus()
  reportNotificationTiming(focusedClient, id, 'focus', startedAt)
}

// Bấm thông báo chỉ đưa tab lên trước. Tab đã đóng hoặc cuộc gọi hết hạn thì dừng ở đây.
function handleNotificationClick(event) {
  const notification = event.notification
  if (!notification.tag.startsWith('smartcall-incoming:')) return
  notification.close()
  if (Number.isFinite(notification.data?.expiresAt)) {
    event.waitUntil(focusCallTab(notification.data))
  }
}

self.addEventListener('message', receiveNotificationRequest)
self.addEventListener('notificationclick', handleNotificationClick)
