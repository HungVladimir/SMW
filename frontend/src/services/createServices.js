import {
  handleWazoEvent,
  refreshIncomingGroupInvitation,
  restoreIncomingGroupInvitation,
} from './realtime/wazoEventHandler.js'
import { AuthService } from './auth/authService.js'
import { ContactService } from './data/contactService.js'
import { HistoryService } from './data/historyService.js'
import { CallService } from './calls/callService.js'
import { GroupCallService } from './calls/groupCallService.js'
import { PhoneAdapter } from './audio/wazoPhone.js'
import { CallControlApi } from './calls/callApi.js'
import { EventConnection } from './realtime/wazoEvents.js'
import { callState } from '../state/callState.js'
import { callToneService } from './audio/audioService.js'

/** Tạo và nối các dịch vụ tại một nơi; test có thể truyền SDK giả ở ranh giới. */
export function createServices(sdk) {
  const phoneAdapter = new PhoneAdapter({ sdk, isCallActive: () => Boolean(callState.activeCall) })
  const authService = new AuthService({ sdk, phoneAdapter })
  const contactService = new ContactService({ authService })
  const historyService = new HistoryService({ authService })
  const callControlApi = new CallControlApi({ authService })
  const callService = new CallService({
    sdk,
    authService,
    phoneAdapter,
    contactService,
    historyService,
    callToneService,
    callControlApi,
  })
  const groupCallService = new GroupCallService({
    sdk,
    authService,
    callService,
    contactService,
    callControlApi,
    phoneAdapter,
    callToneService,
    readHostGroupPresence,
  })
  const eventContext = {
    authService,
    callService,
    groupCallService,
    contactService,
  }
  /** Nhận lại tín hiệu Presence của đúng người gọi khi SIP đến sau WebSocket. */
  function restoreEarlyGroupInvitation() {
    restoreIncomingGroupInvitation(eventContext)
  }
  /** Đưa phản hồi REST qua cùng bộ xác minh roster của WebSocket. */
  function readHostGroupPresence(call, signal) {
    return refreshIncomingGroupInvitation(eventContext, call, signal)
  }
  callService.attachGroupCoordinator(groupCallService, restoreEarlyGroupInvitation)
  const eventConnection = new EventConnection({
    authService,
    onEnvelope: (envelope) => handleWazoEvent(eventContext, envelope),
    onConnected: resyncConnectedServices,
    onDisconnected: markDirectoryPresenceStale,
  })
  /** Trạng thái từ socket cũ không còn đủ tin cậy sau khi mất kết nối. */
  function markDirectoryPresenceStale() {
    contactService.invalidateDirectoryPresence()
  }
  /** Khôi phục hội nghị và yêu cầu các view đang mở đồng bộ lại presence sau reconnect. */
  function resyncConnectedServices() {
    window.dispatchEvent(new Event('smartcall-directory-reconnect'))
    groupCallService.refreshIncomingGroupRoster('reconnect')
    return groupCallService
      ._requestGroupStateSync('socket-' + groupCallService._createGroupSignalId())
      .catch(() => {})
  }
  authService.attachLifecycle({
    callService,
    eventConnection,
    contactService,
    historyService,
  })
  return {
    authService,
    contactService,
    callControlApi,
    historyService,
    callService,
    groupCallService,
    eventConnection,
    phoneAdapter,
  }
}
