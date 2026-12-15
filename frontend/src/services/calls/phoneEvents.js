import { t } from '@/i18n/index.js'
import { callState } from '../../state/callState.js'
import { userSessionState } from '../../state/sessionState.js'
import { normalizeExtension } from '../../utils/callPolicy.js'
import { isWazoUserUuid } from '../../utils/contactMapper.js'
import { captureSessionContext, isSessionContextCurrent } from '../auth/sessionScope.js'
import { logger } from '../common/loggerService.js'

/** Bỏ qua lỗi khi xin đồng bộ snapshot nhóm ở bước phụ trợ, không chặn luồng nhận cuộc gọi. */
function ignoreGroupStateSyncError() {
  /* Yêu cầu đồng bộ nhóm qua presence có thể thất bại tạm thời mà không làm hỏng cuộc gọi đến. */
}

/** Kiểm tra phần tử audio của SDK đã có srcObject và đang tự phát để tránh mở thêm loa dự phòng. */
function isActiveSdkAudioElement(audioElement) {
  return (
    audioElement.id !== 'wazo-remote-audio' &&
    Boolean(audioElement.srcObject) &&
    !audioElement.paused
  )
}

/** Ghi cảnh báo khi thao tác từ chối nhánh gọi đến lúc đang bận gặp lỗi từ SDK. */
function handleBusyIncomingRejectError(error) {
  logger.warn('CALL', 'Không thể từ chối nhanh cuộc gọi đến khi đang bận:', error)
}

/** Từ chối nhánh gọi đến bị trùng khi máy hiện tại đang bận đàm thoại và ghi nhận cuộc gọi nhỡ. */
function rejectBusyIncomingCall(callService, callSession, extension) {
  logger.warn('CALL', `Đang bận đàm thoại. Tự động từ chối cuộc gọi đến từ máy lẻ ${extension}`)
  try {
    if (callSession && typeof callSession.reject === 'function') {
      Promise.resolve(callSession.reject()).catch(handleBusyIncomingRejectError)
    } else if (callSession && typeof callService.sdk?.Phone?.reject === 'function') {
      // Gọi reject trực tiếp trên SDK Phone thay vì callService.rejectSdkCall() để không kích hoạt
      // stopAllTones() hoặc finalizeCallTermination() lên cuộc gọi đi đang hoạt động.
      Promise.resolve(callService.sdk.Phone.reject(callSession)).catch(
        handleBusyIncomingRejectError,
      )
    }
  } catch (error) {
    handleBusyIncomingRejectError(error)
  }

  const contact = callService.contactService.findContactByExtension(extension)
  const name =
    contact?.name ||
    (extension ? t('logic.common.extension', { extension }) : t('logic.common.colleague'))
  const dept = contact?.dept || ''
  callService.historyService.addRecord({
    name: contact?.name,
    extension,
    peerUuid: contact?.uuid || '',
    dept,
    duration: 0,
    direction: 'inbound',
    status: 'missed',
    answered: false,
  })
  window.dispatchEvent(
    new CustomEvent('app-toast', {
      detail: { message: t('logic.calls.missedWhenBusy', { name }), type: 'warning' },
    }),
  )
}

/** Tạo callback có tên; CallService sở hữu đăng ký/gỡ để không nhân đôi listeners. */
export function createPhoneEventHandlers(callService) {
  const context = captureSessionContext()
  const generation = callService.listenerGeneration
  const handlers = {
    _onRegisteredHandler: createRegisteredHandler(callService),
    _onUnregisteredHandler: createUnregisteredHandler(callService),
    _onProgressHandler: createProgressHandler(callService),
    _onCallIncomingHandler: createCallIncomingHandler(callService),
    _onCallAcceptedHandler: createCallAcceptedHandler(callService),
    _onCallEndedHandler: createCallEndedHandler(callService),
    _onCallFailedHandler: createCallFailedHandler(callService),
    _onCallRejectedHandler: createCallRejectedHandler(callService),
    _onCallCanceledHandler: createCallCanceledHandler(callService),
  }

  /** Bọc handler SDK để callback xếp hàng của phiên/thế hệ cũ không sửa state của phiên mới. */
  function wrapHandlerWithSessionGuard(handler) {
    /** Chỉ chuyển tiếp sự kiện khi listener vẫn đúng thế hệ đăng ký và phiên xác thực. */
    function invokeScopedHandler(...args) {
      // Kể cả khi SDK đã đưa callback vào hàng đợi, phiên cũ không được sửa state của phiên mới.
      if (generation === callService.listenerGeneration && isSessionContextCurrent(context))
        return handler(...args)
    }
    return invokeScopedHandler
  }

  const scopedHandlers = {}
  for (const [name, handler] of Object.entries(handlers)) {
    scopedHandlers[name] = wrapHandlerWithSessionGuard(handler)
  }
  return scopedHandlers
}

/** Tạo handler đánh dấu SIP đã đăng ký và cập nhật hồ sơ người dùng hiện tại. */
function createRegisteredHandler(callService) {
  /** Cập nhật SIP registered và hồ sơ đang dùng sau khi SDK xác nhận đăng ký thành công. */
  function onPhoneRegistered() {
    callService.cancelPhoneReconnect()
    callState.isRegistered = true
    userSessionState.extension = callService.authService.getCurrentExtension()
    userSessionState.userUuid = callService.authService.getCurrentUserUuid()
    userSessionState.displayName = callService.authService.getCurrentDisplayName()
    logger.success('SIP', '🟢 Wazo WebRTC SIP Phone: Registered thành công!')
  }

  return onPhoneRegistered
}

/** Tạo handler đánh dấu mất đăng ký SIP và lên lịch kết nối lại có kiểm chứng phiên. */
function createUnregisteredHandler(callService) {
  /** Đánh dấu mất đăng ký và kiểm chứng phiên trước khi kết nối lại WebRTC Phone. */
  function onPhoneUnregistered() {
    callState.isRegistered = false
    logger.warn('SIP', '🔴 Wazo WebRTC SIP Phone: Unregistered!')
    callService.schedulePhoneReconnect()
  }

  return onPhoneUnregistered
}

/** Tạo handler xử lý sự kiện đổ chuông (180 Ringing / ON_PROGRESS) cho nhánh đang quản lý. */
function createProgressHandler(callService) {
  /** Cập nhật đổ chuông và phát ringback, nhưng không hạ cuộc gọi đã kết nối trước đó. */
  function onCallProgress(callSession) {
    // Chỉ xử lý event đã khớp nhánh SIP đang quản lý; event tới sớm được giữ tạm, event của nhánh
    // khác bị bỏ qua.
    if (!callService.acceptManagedCallEvent('progress', callSession)) return
    logger.info('CALL', '🔔 Sự kiện Wazo: Đường dây đang đổ chuông (ON_PROGRESS / 180 Ringing)')
    if (callState.activeCall && callState.activeCall.status !== 'connected') {
      callState.activeCall.status = 'ringing'
      callService.callToneService.startRingbackTone()
    }
  }

  return onCallProgress
}

/** Tạo handler chuẩn hóa cuộc gọi đến, chống đụng cuộc gọi đang hoạt động và tra tên người gọi. */
function createCallIncomingHandler(callService) {
  /** Chuẩn hóa cuộc gọi đến vào incomingCall hoặc từ chối ngay nếu thiết bị đang bận. */
  function onCallIncoming(callSession) {
    const ext = callSession?.number || callSession?.callerNumber || callSession?.extension || ''
    logger.info('CALL', '🔔 Có cuộc gọi đến.')

    const currentIncoming = callState.incomingCall
    const sipId = callService.getSipSessionId(callSession)
    // Một INVITE được SDK báo lại không được dựng modal mới và làm mất roster đã khôi phục.
    if (
      currentIncoming &&
      (currentIncoming.rawSession === callSession ||
        (sipId && sipId === callService.getSipSessionId(currentIncoming.rawSession)))
    )
      return
    // Chặn cuộc gọi đến thứ hai khi đang có activeCall hoặc incomingCall khác để tránh ghi đè nhánh hiện tại.
    if (
      callState.activeCall ||
      (callState.incomingCall && callState.incomingCall.rawSession !== callSession)
    ) {
      rejectBusyIncomingCall(callService, callSession, ext)
      return
    }

    callService.currentCallSession = callSession
    const contact = callService.contactService.findContactByExtension(ext)
    // Ưu tiên tên chuẩn trong danh bạ (Họ đệm + Tên) trước chuỗi SIP displayName của tổng đài vốn ghép ngược tên.
    const name =
      (contact?.nameIsFallback ? '' : contact?.name || '') ||
      callSession?.displayName ||
      callSession?.realDisplayName ||
      callSession?.name ||
      ''
    const dept = contact?.dept || callSession?.dept || ''

    callState.incomingCall = {
      rawSession: callSession,
      session: callSession,
      number: ext,
      extension: ext,
      peerUuid: contact?.uuid || '',
      peerEmail: contact?.email || '',
      name,
      dept,
    }

    callService.restoreIncomingGroupInvitation?.()
    callService.groupCallService.refreshIncomingGroupRoster('incoming')
    callService.groupCallService._requestGroupStateSync('incoming').catch(ignoreGroupStateSyncError)
    // Tra thêm khi thiếu liên hệ hoặc chưa có phòng ban; hồ sơ đã xác nhận trống không cần tra lại.
    if (!ext || (contact && (dept || contact.departmentState === 'empty'))) return
    const context = captureSessionContext()
    const generation = callService.callGeneration
    const directory = callService.contactService

    /** Chỉ trả nhánh ban đầu nếu vẫn thuộc cùng phiên và cuộc gọi, kể cả sau khi nghe máy. */
    function getCurrentCallerCall() {
      const current = callState.incomingCall || callState.activeCall
      // Phản hồi danh bạ đến muộn không được cập nhật thông tin cho một cuộc gọi khác.
      if (
        !current ||
        !sipId ||
        !isSessionContextCurrent(context) ||
        generation !== callService.callGeneration ||
        sipId !== callService.getSipSessionId(current.session || current.rawSession)
      ) {
        return null
      }
      return current
    }

    /** Bổ sung hồ sơ theo máy lẻ, rồi dùng UUID để đọc phòng ban nếu kết quả tra số chưa có Part. */
    async function resolveCallerProfile() {
      try {
        const found = isWazoUserUuid(contact?.uuid)
          ? contact
          : await directory.getOrLookupContact(ext)
        const current = getCurrentCallerCall()
        if (!found || !current) return
        if (found.name && !found.nameIsFallback) current.name = found.name
        current.dept = found.dept || current.dept
        current.peerUuid = found.uuid || ''
        current.peerEmail = found.email || ''

        const uuid = found.uuid
        if (current.dept || found.departmentState === 'empty' || !isWazoUserUuid(uuid)) return
        await directory.hydrateContactsByUuid([uuid])
        const updatedCall = getCurrentCallerCall()
        const member = directory.findContactByUuid(uuid)
        // Cùng UUID nhưng máy lẻ đã đổi thì không ghép phòng ban vào bản ghi đang hiển thị.
        if (
          updatedCall?.peerUuid === uuid &&
          member?.dept &&
          normalizeExtension(member.number) === normalizeExtension(ext)
        ) {
          updatedCall.dept = member.dept
        }
      } catch {
        // Kết quả tra phòng ban không quyết định khả năng nghe hoặc từ chối cuộc gọi.
      }
    }

    void resolveCallerProfile()
  }

  return onCallIncoming
}

/** Tạo handler xử lý ACK SIP khi đầu dây nhận máy, bắt đầu đồng hồ và gắn audio an toàn. */
function createCallAcceptedHandler(callService) {
  /** Nhận ACK SDK, bắt đầu đồng hồ đàm thoại và gắn luồng âm thanh đúng thế hệ cuộc gọi. */
  function onCallAccepted(callSession) {
    // Chỉ xử lý event đã khớp nhánh SIP đang quản lý; event tới sớm được giữ tạm, event của nhánh
    // khác bị bỏ qua.
    if (!callService.acceptManagedCallEvent('accepted', callSession)) return
    // Không dựng lại cuộc gọi từ event đến muộn khi cả nhánh active và incoming đã được dọn.
    if (!callState.activeCall && !callState.incomingCall) return
    const acceptedEpoch = callService.callGeneration
    const acceptedContext = captureSessionContext()
    // SIP accepted có thể là Playback/voicemail. Với host gọi nhóm, chỉ Calld được xác nhận
    // người nghe và mở audio. Giữ timer mời để nhánh chỉ có thông báo vẫn được dọn.
    if (
      callService.groupCallService.state.isGroupCall &&
      callService.groupCallService.state.isGroupHost
    ) {
      callService.groupCallService.syncActiveCallsToAdhocConference()
      callService.groupCallService.scheduleConferenceRetry(acceptedEpoch)
      return
    }

    callService.answeredSipIds.add(callService.getSipSessionId(callSession))
    callService.currentCallSession = callSession
    logger.success('CALL', '🟢 Sự kiện Wazo: Phiên SIP đã trả lời, có thể phát âm thanh.')
    callService.callToneService.stopRingbackTone()

    if (callState.incomingCall) {
      callState.incomingCall = null
    }

    if (callState.activeCall) {
      callState.activeCall.session = callSession
      callState.activeCall.status = 'connected'
      if (!callState.activeCall.startTime) {
        callState.activeCall.startTime = Date.now()
        callState.activeCall.duration = 0
      }
      if (!callState.activeCall.callId) {
        callState.activeCall.callId = `rec-${Date.now()}`
      }
    } else {
      const ext = callSession?.number || callSession?.callerNumber || callSession?.extension || ''
      const contact = callService.contactService.findContactByExtension(ext)
      callState.activeCall = {
        session: callSession,
        callId: `rec-${Date.now()}`,
        number: ext,
        peerUuid: contact?.uuid || '',
        peerEmail: contact?.email || '',
        name: contact?.nameIsFallback ? '' : contact?.name || '',
        dept: contact?.dept || '',
        direction: 'inbound',
        status: 'connected',
        startTime: Date.now(),
        duration: 0,
        isMuted: false,
      }
    }

    callService.startCallDurationTimer()
    // Người nhận đã bấm nghe trên Web; phía gọi đi phải đợi đúng người đối thoại từ Calld.
    if (callState.activeCall.direction === 'inbound') {
      callState.activeCall.peerConfirmed = true
      callService.groupCallService.refreshIncomingGroupRoster('accepted')
      callService.groupCallService
        ._requestGroupStateSync('accepted')
        .catch(ignoreGroupStateSyncError)
    } else {
      void callService.confirmDirectCallPeer()
    }

    // Gắn luồng âm thanh đàm thoại WebRTC ngay khi nhận ACK nếu SDK đã có sẵn stream.
    try {
      const immediateStream = callService.sdk.Phone.getRemoteStream(callSession)
      if (immediateStream) {
        callService.phoneAdapter.playCallAudio(immediateStream)
      }
    } catch {
      /* Luồng audio có thể chưa gắn kịp lúc ACK; kiểm tra dự phòng sau 600ms sẽ đồng bộ lại. */
    }

    /** Kiểm tra sau 600ms xem SDK đã tự phát audio chưa; nếu chưa thì kích hoạt thẻ loa dự phòng. */
    function syncFallbackRemoteAudio() {
      // Chỉ tác vụ/callback còn thuộc đúng phiên và đúng thế hệ được dùng kết quả; bỏ dữ liệu đến
      // muộn sau hủy/đổi phiên.
      if (
        acceptedEpoch !== callService.callGeneration ||
        !isSessionContextCurrent(acceptedContext) ||
        !callState.activeCall
      )
        return
      try {
        const sdkAudios = [...document.querySelectorAll('audio')].filter(isActiveSdkAudioElement)
        if (sdkAudios.length > 0) {
          logger.info('AUDIO', 'Luồng âm thanh WebRTC đã được phát tự động bởi Wazo SDK.')
          return
        }
        const stream = callService.sdk.Phone.getRemoteStream(callSession)
        if (stream) {
          callService.phoneAdapter.playCallAudio(stream)
          logger.info('AUDIO', 'Đã kích hoạt luồng âm thanh đàm thoại 2 chiều dự phòng.')
        }
      } catch (error) {
        logger.warn('AUDIO', 'Cảnh báo đồng bộ luồng âm thanh:', error)
      }
    }

    setTimeout(syncFallbackRemoteAudio, 600)
  }

  return onCallAccepted
}

/** Tạo handler chuyển sự kiện kết thúc cuộc gọi về vòng đời cleanup chung của CallService. */
function createCallEndedHandler(callService) {
  /** Chuyển sự kiện kết thúc từ SDK về lifecycle cleanup dùng chung. */
  function onCallEnded(callSession) {
    // Chỉ xử lý event đã khớp nhánh SIP đang quản lý; event tới sớm được giữ tạm, event của nhánh
    // khác bị bỏ qua.
    if (!callService.acceptManagedCallEvent('ended', callSession)) return
    logger.info('CALL', '⏹️ Sự kiện Wazo: Cuộc gọi đã kết thúc (ON_CALL_ENDED)')
    callService.finalizeCallTermination('ended', callSession)
  }

  return onCallEnded
}

/** Tạo handler xử lý sự kiện thất bại (máy bận, offline, từ chối) cho nhánh đang quản lý. */
function createCallFailedHandler(callService) {
  /** Kết thúc nhánh hoặc toàn cuộc gọi khi SDK báo cuộc gọi thất bại. */
  function onCallFailed(callSession) {
    // Chỉ xử lý event đã khớp nhánh SIP đang quản lý; event tới sớm được giữ tạm, event của nhánh
    // khác bị bỏ qua.
    if (!callService.acceptManagedCallEvent('failed', callSession)) return
    logger.error(
      'CALL',
      '❌ Sự kiện Wazo: Cuộc gọi thất bại (ON_CALL_FAILED - Máy bận, offline hoặc từ chối)',
    )
    callService.finalizeCallTermination('failed', callSession)
  }

  return onCallFailed
}

/** Tạo handler xử lý sự kiện từ chối cuộc gọi qua cùng đường cleanup. */
function createCallRejectedHandler(callService) {
  /** Dọn nhánh hoặc cuộc gọi khi tổng đài hoặc đầu dây từ chối lời mời. */
  function onCallRejected(callSession) {
    // Chỉ xử lý event đã khớp nhánh SIP đang quản lý; event tới sớm được giữ tạm, event của nhánh
    // khác bị bỏ qua.
    if (!callService.acceptManagedCallEvent('rejected', callSession)) return
    logger.warn('CALL', '🚫 Sự kiện Wazo: Cuộc gọi bị từ chối (ON_CALL_REJECTED)')
    callService.finalizeCallTermination('rejected', callSession)
  }

  return onCallRejected
}

/** Tạo handler phân biệt hủy cuộc gọi thông thường với chuyển kênh ConfBridge / thiết bị khác. */
function createCallCanceledHandler(callService) {
  /** Phân biệt hủy thông thường và tín hiệu completed elsewhere để không ngắt nhầm cuộc đã nối. */
  function onCallCanceled(callSession, elsewhere) {
    // Chỉ xử lý event đã khớp nhánh SIP đang quản lý; event tới sớm được giữ tạm, event của nhánh
    // khác bị bỏ qua.
    if (!callService.acceptManagedCallEvent('canceled', callSession)) return
    logger.warn('CALL', '⚠️ Sự kiện Wazo: Cuộc gọi bị hủy (ON_CALL_CANCELED)', { elsewhere })
    // Nếu thiết bị đã nhấc máy và có cờ elsewhere (cause=26 completed elsewhere do chuyển kênh
    // sang ConfBridge hoặc thiết bị khác đã nhận cuộc), bỏ qua để không ngắt nhầm cuộc gọi.
    if (elsewhere && callState.activeCall && callState.activeCall.status === 'connected') {
      logger.info(
        'CALL',
        'Bỏ qua ON_CALL_CANCELED vì cuộc gọi đã được kết nối (completed elsewhere / bridged).',
      )
      return
    }
    callService.finalizeCallTermination('canceled', callSession)
  }

  return onCallCanceled
}
