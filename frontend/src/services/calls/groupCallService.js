import { localizedError, t } from '@/i18n/index.js'
import { captureSessionContext, isSessionContextCurrent } from '../auth/sessionScope.js'
import { callState, createGroupCallState } from '../../state/callState.js'
import { normalizeExtension } from '../../utils/callPolicy.js'
import { resolveCallParticipantName } from '../../utils/contactMapper.js'
import { logger } from '../common/loggerService.js'

const SKIPPABLE_PRIMARY_FAILURES = new Set([
  'TARGET_BUSY',
  'TARGET_RINGING',
  'TARGET_OFFLINE',
  'TARGET_CHANGED',
  'TARGET_NOT_FOUND',
  'TARGET_STATUS_UNKNOWN',
])
const GROUP_PRESENCE_RETRY_MS = 750
const CONFERENCE_RETRY_MS = 750
const CONFERENCE_JOIN_TIMEOUT_MS = 12_000

/** Bỏ qua lỗi promise khi thu hồi nhánh mời bị hủy giữa chừng để không chặn dọn phiên gọi. */
function ignoreLateInviteHangupError() {
  /* Nhánh mời có thể chưa thiết lập xong hoặc đã đóng khi cuộc gọi bị hủy. */
}

/** Trả giá trị true sau khi lệnh dọn nhánh SDK hoàn tất thành công. */
function markPhoneCleanupSucceeded() {
  return true
}

/** Điều phối hội nghị và các nhánh gọi; dùng AuthService để lấy thông tin phiên. */
export class GroupCallService {
  /**
   * Nhận các dependency gọi nhóm và tạo state/timer/danh sách tín hiệu đã xử lý riêng cho vòng đời
   * hội nghị.
   */
  constructor({
    sdk,
    authService,
    callService,
    contactService,
    callControlApi,
    phoneAdapter,
    callToneService,
    readHostGroupPresence,
  }) {
    Object.assign(this, {
      sdk,
      authService,
      callService,
      contactService,
      callControlApi,
      phoneAdapter,
      callToneService,
      readHostGroupPresence,
    })
    this.state = createGroupCallState()
    this._conferenceChecks = new Map()
    this._syncAdhocRetryTimer = null
    this._terminatingSecondarySipIds = new Set()
    this._isSyncingAdhoc = false
    this.isCreatingConference = false
    this._conferenceSyncRequested = false
    this._syncAdhocDebounceTimer = null
    this._secondaryInviteTimers = new Map()
    this._primaryInviteTimer = null
    this.initialInvites = null
    this.pendingInviteExtensions = new Map()
    this._processedAddReqIds = new Set()
    this._processedNoticeIds = new Set()
    this._pendingConferenceTerminations = new Map()
    this.audibleGroupSipId = ''
    this._groupSnapshotId = ''
    this._groupSnapshotRevision = 0
    this._groupSnapshotFromCache = false
    this._groupRosterVersion = 0
    this._groupRosterSocketSequence = 0
    this._groupRosterSocketByUuid = new Map()
    this._lastAppliedRosterSocketSequence = 0
    this._groupPresenceRead = null
    this._groupSyncRequestIds = new Set()
    this._groupSyncRequestKeys = new Set()
    this._groupSyncRetryTimers = new Set()
    this._processedGroupSyncIds = new Set()
  }

  /** Chọn tên cho toast nhóm từ danh bạ hoặc người đang gọi; máy lẻ chỉ dùng khi chưa có tên. */
  getParticipantLabel(extension) {
    const number = normalizeExtension(extension)
    if (!/^[0-9*#+]+$/.test(number)) return t('logic.common.colleague')
    const active = callState.activeCall
    const isCurrentPeer = normalizeExtension(active?.number) === number
    const contact = this.contactService.findContactByExtension(number)
    // Nếu cuộc gọi giữ UUID, không mượn tên của tài khoản mới được cấp lại cùng máy lẻ.
    const sameOwner = !isCurrentPeer || !active.peerUuid || active.peerUuid === contact?.uuid
    const name = resolveCallParticipantName(
      sameOwner ? contact : null,
      isCurrentPeer ? active.name : '',
    )
    return name || t('logic.common.extension', { extension: number })
  }

  /** Chỉ cho người dùng mời thêm khi đã có người đối thoại trong cuộc gọi hiện tại. */
  canInviteParticipants() {
    const active = callState.activeCall
    if (!active || active.status !== 'connected') return false
    if (!this.state.isGroupCall || !this.state.isGroupHost) return active.peerConfirmed === true
    const myExtension = this.authService.getCurrentExtension()
    return this.state.groupConnectedExtensions.some((extension) => extension !== myExtension)
  }

  /** Bịt riêng thẻ audio của nhánh mời cho tới khi chọn được nhánh đàm thoại; không đổi âm thanh 1-1. */
  shouldMuteSipAudio(sipId, startedMuted = false) {
    return (
      (startedMuted || (this.state.isGroupCall && this.state.isGroupHost)) &&
      (!sipId || String(sipId) !== this.audibleGroupSipId)
    )
  }

  /** Giữ đúng một nhánh phát âm thanh ở host, kể cả khi có nhiều nhánh SIP đã trả lời. */
  selectGroupAudio(session) {
    const sipId = this.callService.getSipSessionId(session)
    if (!sipId || this.audibleGroupSipId === sipId) return
    this.phoneAdapter.muteGroupInviteAudio(this.audibleGroupSipId)
    this.phoneAdapter.stopCallAudio()
    this.audibleGroupSipId = sipId
    if (this.phoneAdapter.allowGroupInviteAudio(sipId)) return
    const stream = this.sdk.Phone.getRemoteStream(session)
    if (stream) this.phoneAdapter.playCallAudio(stream)
  }

  /** Nhả đường nghe sau khi nhánh thực sự kết thúc để có thể chọn nhánh còn lại. */
  releaseGroupAudio(session) {
    const sipId = this.callService.getSipSessionId(session)
    if (!sipId || sipId !== this.audibleGroupSipId) return
    this.phoneAdapter.muteGroupInviteAudio(sipId)
    this.phoneAdapter.stopCallAudio()
    this.audibleGroupSipId = ''
    this.syncActiveCallsToAdhocConference()
  }

  /** ACK SIP mở một lượt chờ riêng cho nhánh vừa nghe. Chỉ Calld mới xác nhận được người thật. */
  observeGroupSipAnswer(session) {
    const sipId = this.callService.getSipSessionId(session)
    if (!sipId || this.callService.answeredSipIds.has(sipId)) return
    if (!this._conferenceChecks.has(sipId))
      this._conferenceChecks.set(sipId, { deadline: Date.now() + CONFERENCE_JOIN_TIMEOUT_MS })
    this.syncActiveCallsToAdhocConference()
  }

  /** Thử lại khi còn nhánh đợi dữ liệu Calld hoặc đợi ghép, theo giới hạn riêng của từng nhánh. */
  scheduleConferenceRetry(epoch) {
    if (this._syncAdhocRetryTimer || !this._conferenceChecks.size) return
    const groupService = this
    const session = captureSessionContext()

    /** Thử đồng bộ lại hội nghị Ad-hoc nếu vẫn đang ở đúng thế hệ cuộc gọi đã lên lịch. */
    function retryAdhocConferenceSync() {
      groupService._syncAdhocRetryTimer = null
      // Chỉ tác vụ/callback còn thuộc đúng phiên và đúng thế hệ được dùng kết quả; bỏ dữ liệu đến
      // muộn sau hủy/đổi phiên.
      if (epoch === groupService.callService.callGeneration && isSessionContextCurrent(session))
        groupService.syncActiveCallsToAdhocConference()
    }

    this._syncAdhocRetryTimer = setTimeout(retryAdhocConferenceSync, CONFERENCE_RETRY_MS)
  }

  /** Kiểm tra chống xung đột trước khi bắt đầu một cuộc gọi nhóm mới. */
  _hasConflictingCallForGroupStart() {
    // BUG-08: Chặn xung đột khi đang có cuộc gọi, đang gọi nhóm hoặc đang trong lượt quay số trước.
    if (
      this.state.isGroupCall ||
      this.callService.hasActiveCall() ||
      callState.activeCall ||
      this.callService.isDialing
    ) {
      logger.warn(
        'CALL',
        'Chặn bắt đầu gọi nhóm: Đã có cuộc gọi đang hoạt động hoặc cuộc gọi nhóm đang diễn ra (already_in_call).',
      )
      return true
    }
    return false
  }

  /** Chuẩn hóa danh sách máy lẻ cần mời, loại bỏ chính người gọi và các số trùng lặp. */
  _normalizeUniqueGroupTargets(targetExtensions, myExt) {
    const cleanList = []
    for (const ext of targetExtensions) {
      const normalized = String(ext || '').trim()
      if (normalized && normalized !== myExt && !cleanList.includes(normalized)) {
        cleanList.push(normalized)
      }
    }
    return cleanList
  }

  /** Xác minh danh bạ/trạng thái thực tế của từng máy lẻ và loại bỏ người đang bận hoặc offline. */
  async _resolveAndFilterGroupTargets(cleanList, sessionContext, generation) {
    const groupService = this

    /** Xác định máy lẻ còn cần tra Dird/Chatd trước khi đánh giá khả dụng. */
    function isUnresolvedExtension(extension) {
      return groupService.needsInviteTarget(extension)
    }

    const unresolved = cleanList.filter(isUnresolvedExtension)
    const verified = new Set()
    if (unresolved.length) {
      const result = await this.contactService.prepareGroupTargets(unresolved)
      for (const extension of result.extensions) verified.add(extension)
      // Trong lúc kiểm tra đích, người dùng có thể đã thực hiện cuộc gọi khác hoặc đăng xuất.
      if (
        !isSessionContextCurrent(sessionContext) ||
        generation !== this.callService.callGeneration ||
        this.callService.hasActiveCall() ||
        this.callService.isDialing ||
        this.state.isGroupCall
      )
        return { canceled: true, availableTargets: [] }
    }

    // Lọc loại bỏ máy lẻ đang bận (talking/holding), đang đổ chuông hoặc offline.
    const availableTargets = []
    const busyTargets = []
    for (const ext of cleanList) {
      if (
        (!unresolved.includes(ext) || verified.has(ext)) &&
        this.contactService.isContactAvailableForCall(ext)
      ) {
        availableTargets.push(ext)
      } else {
        busyTargets.push(this.getParticipantLabel(ext))
      }
    }

    if (busyTargets.length > 0) {
      logger.warn(
        'CALL',
        `Các máy lẻ bận/không khả dụng bị loại khỏi gọi nhóm: ${busyTargets.join(', ')}`,
      )
      window.dispatchEvent(
        new CustomEvent('app-toast', {
          detail: {
            message: t('logic.groups.someTargetsDropped', { targets: busyTargets.join(', ') }),
            type: 'warning',
          },
        }),
      )
    }

    return { canceled: false, availableTargets }
  }

  /** Khởi tạo trạng thái host cho cuộc gọi nhóm; người đang đổ chuông chưa tính là đã kết nối. */
  _initializeHostGroupState(myExt, sessionContext, callEpoch) {
    // Người gọi ban đầu luôn giữ vai trò host trong suốt vòng đời cuộc gọi nhóm.
    this.state.isGroupHost = true
    this.state.groupHostExtension = myExt
    this.state.isGroupCall = true
    this.state.activeAdhocConferenceId = ''
    this.state.extensionToWazoCallIdMap.clear()
    this.state.mergedCallIds.clear()
    this.state.secondaryCallSessions.clear()

    // Chỉ bản thân host đã ở trong nhóm; các máy đang đổ chuông nằm ở danh sách pending.
    this.state.groupConnectedExtensions = [myExt]
    const attempt = { timer: null, terminal: null, callEpoch, sessionContext }
    this.initialInvites = attempt
    return attempt
  }

  /** Thử quay nhánh chính đầu tiên trong danh sách khả dụng; bỏ qua đích lỗi trước bước SIP. */
  async _dialPrimaryGroupLeg(availableTargets, myExt, meta, sessionContext, callEpoch) {
    let firstTarget
    let callResult
    while (availableTargets.length > 1) {
      this.state.groupParticipantExtensions = [myExt, ...availableTargets]
      firstTarget = availableTargets.shift()
      const expectedUuid = this.contactService.findContactByExtension(firstTarget)?.uuid
      callResult = await this.callService.startCall(firstTarget, {
        ...meta,
        expectedUuid,
        isGroupCall: true,
        isGroupHost: true,
        groupHostExtension: myExt,
        groupParticipants: this.state.groupParticipantExtensions,
      })

      // Dừng ngay nếu phiên đăng nhập hoặc thế hệ cuộc gọi đã bị hủy trong lúc chờ quay nhánh đầu.
      if (!isSessionContextCurrent(sessionContext) || callEpoch !== this.callService.callGeneration)
        return { status: 'canceled' }
      if (callResult?.success) return { status: 'started', firstTarget }
      // Chỉ thử đích khác khi lỗi chắc chắn ở bước xác minh đích, trước khi gửi SIP.
      if (!SKIPPABLE_PRIMARY_FAILURES.has(callResult?.reason)) {
        this.resetGroupState()
        return { status: 'failed', result: callResult }
      }
      this.callService.cancelPendingDial()
    }

    const extension = availableTargets[0]
    this.resetGroupState()
    return {
      status: 'availability_changed',
      result: {
        success: false,
        reason: 'TARGET_AVAILABILITY_CHANGED',
        extension,
        expectedUuid: this.contactService.findContactByExtension(extension)?.uuid,
      },
    }
  }

  /** Gắn thông tin nhóm và người chủ phòng lên activeCall ngay khi nhánh chính bắt đầu đổ chuông. */
  _applyHostGroupMetadataToActiveCall(myExt) {
    if (!callState.activeCall) return
    callState.activeCall.isGroupCall = true
    callState.activeCall.isGroupHost = true
    callState.activeCall.groupHostExtension = myExt
    callState.activeCall.groupParticipantExtensions = [...this.state.groupParticipantExtensions]
  }

  /** Lên lịch mời các thành viên còn lại sau nhánh đầu và phát lại lỗi nhánh đầu nếu xảy ra sớm. */
  _scheduleRemainingGroupInvites(availableTargets, attempt, sessionContext, callEpoch) {
    const groupService = this

    /** Mời các đích còn lại rồi phát lại kết thúc nhánh chính để dùng cơ chế chuyển nhánh sẵn có. */
    async function inviteRemainingParticipants() {
      // Bỏ qua nếu phiên/thế hệ cuộc gọi đã thay đổi hoặc lượt mời ban đầu đã bị hủy.
      if (
        !isSessionContextCurrent(sessionContext) ||
        callEpoch !== groupService.callService.callGeneration ||
        groupService.initialInvites !== attempt
      )
        return
      try {
        await groupService.dialGroupParticipants(availableTargets)
      } catch (error) {
        logger.warn('CALL', 'Không thể mời thành viên:', error.message)
      } finally {
        if (groupService.initialInvites === attempt) {
          groupService.initialInvites = null
          if (attempt.terminal)
            groupService.callService.finalizeCallTermination(
              attempt.terminal.reason,
              attempt.terminal.session,
            )
        }
      }
    }

    // Giữ khoảng chờ SDP khi nhánh đầu đang rung. Nếu SIP đã xác nhận nhánh lỗi, mời tiếp ngay.
    attempt.timer = setTimeout(inviteRemainingParticipants, attempt.terminal ? 0 : 700)
  }

  /**
   * Khởi tạo cuộc gọi nhóm tức thời (Ad-hoc Group Call)
   * @param {string[]} targetExtensions - Danh sách số máy lẻ thành viên
   * @param {object} meta - Thông tin bổ sung (groupTitle, roomId...)
   */
  async startGroupCall(targetExtensions = [], meta = {}) {
    const sessionContext = captureSessionContext()
    if (this._hasConflictingCallForGroupStart())
      return { success: false, reason: 'already_in_call' }
    if (!targetExtensions || targetExtensions.length === 0)
      return { success: false, reason: 'EMPTY' }

    const myExt = this.authService.getCurrentExtension()
    const cleanList = this._normalizeUniqueGroupTargets(targetExtensions, myExt)
    if (cleanList.length === 0) {
      logger.warn('CALL', 'Danh sách máy lẻ hợp lệ để gọi nhóm rỗng.')
      return { success: false, reason: 'NO_VALID_TARGETS' }
    }

    const generation = this.callService.callGeneration
    const targetCheck = await this._resolveAndFilterGroupTargets(
      cleanList,
      sessionContext,
      generation,
    )
    // Sau await kiểm tra đích, xác minh lại phiên/thế hệ và xung đột để tránh 2 lượt gọi đè nhau.
    if (
      targetCheck.canceled ||
      !isSessionContextCurrent(sessionContext) ||
      generation !== this.callService.callGeneration
    )
      return { success: false, reason: 'CANCELED' }
    if (this._hasConflictingCallForGroupStart())
      return { success: false, reason: 'already_in_call' }

    const { availableTargets } = targetCheck
    if (availableTargets.length === 0) {
      logger.warn('CALL', 'Không còn máy lẻ nào khả dụng để bắt đầu cuộc gọi nhóm.')
      return { success: false, reason: 'NO_AVAILABLE_TARGETS' }
    }

    if (availableTargets.length === 1) {
      const extension = availableTargets[0]
      const expectedUuid = this.contactService.findContactByExtension(extension)?.uuid
      if (meta.requireGroupConfirmation && cleanList.length > 1)
        return { success: false, reason: 'TARGET_AVAILABILITY_CHANGED', extension, expectedUuid }
      logger.info(
        'CALL',
        `Chỉ còn 1 máy lẻ khả dụng [${extension}]. Chuyển sang cuộc gọi thoại 1-1.`,
      )
      return this.callService.startCall(extension, expectedUuid ? { ...meta, expectedUuid } : meta)
    }

    logger.info(
      'CALL',
      `👥 Bắt đầu gọi nhóm (Ad-hoc) tới ${availableTargets.length} thành viên khả dụng: ${availableTargets.join(', ')}`,
    )

    const callEpoch = this.callService.callGeneration
    const attempt = this._initializeHostGroupState(myExt, sessionContext, callEpoch)
    const primaryOutcome = await this._dialPrimaryGroupLeg(
      availableTargets,
      myExt,
      meta,
      sessionContext,
      callEpoch,
    )
    // Nếu lượt gọi vừa bị hủy hoặc thay thế trong lúc quay nhánh chính, tuyệt đối không đặt timer hay gắn metadata.
    if (
      primaryOutcome.status === 'canceled' ||
      (primaryOutcome.status === 'started' &&
        (this.initialInvites !== attempt ||
          !isSessionContextCurrent(sessionContext) ||
          callEpoch !== this.callService.callGeneration))
    ) {
      if (this.initialInvites === attempt) this.resetGroupState()
      return { success: false, reason: 'CANCELED' }
    }
    if (primaryOutcome.status !== 'started') return primaryOutcome.result

    // Đặt bộ đếm Timeout 30 giây cho nhánh chính đầu tiên
    this.startPrimaryInviteTimeout(primaryOutcome.firstTarget)
    this._applyHostGroupMetadataToActiveCall(myExt)
    this._scheduleRemainingGroupInvites(availableTargets, attempt, sessionContext, callEpoch)

    // Phát trạng thái nhóm lên Presence
    this.broadcastGroupStateViaPresence()

    return { success: true }
  }

  /** Giữ nhóm khi nhánh đầu kết thúc trước lúc SDK trả xong các nhánh còn lại. */
  deferInitialPrimaryTermination(reason, session) {
    const attempt = this.initialInvites
    const sipId = this.callService.getSipSessionId(session)
    if (
      !attempt ||
      attempt.callEpoch !== this.callService.callGeneration ||
      !isSessionContextCurrent(attempt.sessionContext) ||
      this.state.activeAdhocConferenceId ||
      session.answered ||
      this.callService.answeredSipIds.has(sipId) ||
      (callState.activeCall?.status !== 'ringing' && !attempt.terminal)
    )
      return false
    attempt.terminal ??= { reason, session }
    return true
  }

  /**
   * Thêm các máy lẻ vào cuộc gọi nhóm đang diễn ra
   */
  async addParticipantsToGroupCall(extensions = []) {
    // Modal có thể còn mở sau khi nhánh thoại kết thúc hoặc tổng đài chỉ phát thông báo.
    if (!this.canInviteParticipants()) throw localizedError('logic.groups.peerUnconfirmed')
    const groupService = this

    /** Xác định máy lẻ còn thiếu thông tin danh bạ hoặc presence trước khi quay nhánh mời. */
    function isUnresolvedInviteTarget(extension) {
      return groupService.needsInviteTarget(extension)
    }

    const unresolved = extensions.filter(isUnresolvedInviteTarget)
    let eligible = extensions
    if (unresolved.length) {
      const context = captureSessionContext()
      const generation = this.callService.callGeneration
      const callId = callState.activeCall?.callId
      const result = await this.contactService.prepareGroupTargets(unresolved)
      // Không tiếp tục mời nếu cuộc gọi hoặc phiên đã đổi trong lúc tra danh bạ/trạng thái.
      if (
        !isSessionContextCurrent(context) ||
        generation !== this.callService.callGeneration ||
        callState.activeCall?.callId !== callId ||
        !this.canInviteParticipants()
      )
        return

      /** Chỉ giữ lại máy lẻ đã sẵn sàng hoặc vừa vượt qua bước xác minh presence. */
      function isEligibleAfterPrepare(extension) {
        return !unresolved.includes(extension) || result.extensions.includes(extension)
      }

      eligible = extensions.filter(isEligibleAfterPrepare)
      if (result.rejected.length)
        window.dispatchEvent(
          new CustomEvent('app-toast', {
            detail: {
              type: 'warning',
              message: t('logic.groups.inviteRejected', { targets: result.rejected.join(', ') }),
            },
          }),
        )
    }
    if (eligible.length) return this.dialGroupParticipants(eligible)
  }

  /** Host có thể nhận yêu cầu mời máy lẻ chưa từng thấy khi thành viên chọn từ trang khác. */
  needsInviteTarget(extension) {
    const contact = this.contactService.findContactByExtension(extension)
    if (this.contactService.isPagedIdentity(contact))
      return (
        !this.contactService.isVerifiedExtensionOwner(contact) ||
        this.contactService.directoryContactStatus(contact.uuid).status === 'unknown'
      )
    return !contact && !this.contactService.isContactAvailableForCall(extension)
  }

  /** Nâng cuộc gọi 1-1 chiều gọi đi lên thành cuộc gọi nhóm và giữ quyền host cho người gọi ban đầu. */
  _upgradeDirectCallToGroupHost(myExt) {
    logger.info('CALL', '👥 Nâng cấp cuộc gọi 1-1 lên cuộc gọi nhóm Ad-hoc Conference...')
    this.state.isGroupCall = true
    this.state.isGroupHost = true
    this.audibleGroupSipId = this.callService.getSipSessionId(this.callService.currentCallSession)
    this.state.groupHostExtension = myExt
    const peerExt = String(callState.activeCall?.number || '').trim()
    this.state.groupParticipantExtensions = [myExt]
    if (peerExt && !this.state.groupParticipantExtensions.includes(peerExt)) {
      this.state.groupParticipantExtensions.push(peerExt)
    }
    this.state.groupConnectedExtensions = [...this.state.groupParticipantExtensions]
    if (callState.activeCall) {
      callState.activeCall.isGroupCall = true
      callState.activeCall.isGroupHost = true
      callState.activeCall.groupHostExtension = myExt
      callState.activeCall.groupParticipantExtensions = [...this.state.groupParticipantExtensions]
    }
  }

  /**
   * Đảm bảo người gọi ban đầu luôn giữ host; máy nhận cuộc gọi chỉ gửi ADD_REQ tới host chứ không
   * tự quay số hoặc tự tạo phòng.
   */
  _ensureHostOrDelegateInvite(extensions, myExt) {
    // A gọi B thì A luôn là host. B chỉ gửi ADD_REQ cho A, không tự gọi C hoặc tự tạo phòng.
    if (!this.state.isGroupCall && callState.activeCall.direction === 'inbound') {
      if (callState.activeCall.status !== 'connected')
        throw localizedError('logic.groups.callNotConnected')
      return {
        delegated: true,
        promise: this.delegateAddParticipantsToHost(
          normalizeExtension(callState.activeCall.number),
          extensions,
        ),
      }
    }

    // Người gọi ban đầu nâng cuộc gọi 1-1 thành nhóm và tiếp tục giữ quyền host.
    if (!this.state.isGroupCall && this.callService.hasActiveCall()) {
      if (callState.activeCall.direction !== 'outbound')
        throw localizedError('logic.groups.originalCallerUnknown')
      this._upgradeDirectCallToGroupHost(myExt)
      return { delegated: false }
    }

    if (!this.state.isGroupHost) {
      const hostExt = this.state.groupHostExtension || callState.activeCall?.number
      if (hostExt && hostExt !== myExt) {
        return {
          delegated: true,
          promise: this.delegateAddParticipantsToHost(hostExt, extensions),
        }
      }
    }

    return { delegated: false }
  }

  /** Lọc danh sách mời theo presence khả dụng hiện tại, cảnh báo các máy bận và cập nhật danh sách mời. */
  _partitionGroupInviteTargets(extensions, myExt) {
    const toInvite = []
    const busyOrUnavailable = []
    for (const rawExt of extensions) {
      const ext = String(rawExt || '').trim()
      if (!ext || ext === myExt) continue

      if (!this.contactService.isContactAvailableForCall(ext)) {
        busyOrUnavailable.push({ ext, label: this.getParticipantLabel(ext) })
        continue
      }

      if (!this.state.groupParticipantExtensions.includes(ext)) {
        this.state.groupParticipantExtensions.push(ext)
      }
      if (!toInvite.includes(ext)) {
        toInvite.push(ext)
      }
    }

    if (busyOrUnavailable.length > 0) {
      const busyLabels = []
      const busyExtensions = []
      for (const entry of busyOrUnavailable) {
        busyLabels.push(entry.label)
        busyExtensions.push(entry.ext)
      }
      const busyNames = busyLabels.join(', ')
      logger.warn('CALL', `Không thể mời các máy lẻ bận/không khả dụng vào nhóm: ${busyNames}`)
      window.dispatchEvent(
        new CustomEvent('app-toast', {
          detail: {
            message: t('logic.groups.cannotInviteUnavailable', { targets: busyNames }),
            type: 'warning',
          },
        }),
      )
      this.broadcastNoticeToGroup(`Máy lẻ ${busyExtensions.join(', ')} đang bận`)
    }

    return toInvite
  }

  /** Gỡ máy lẻ không quay được khỏi danh sách mời và thông báo cập nhật cho các thành viên khác. */
  _rollbackFailedGroupInvite(ext) {
    /** Loại máy lẻ vừa thất bại khỏi danh sách tham gia của host. */
    function isOtherParticipant(member) {
      return member !== ext
    }

    this.state.groupParticipantExtensions =
      this.state.groupParticipantExtensions.filter(isOtherParticipant)
    this.clearParticipantInviteTimeout(ext)
    this.state.secondaryCallSessions.delete(ext)
    this.broadcastGroupStateViaPresence()
    this.broadcastNoticeToGroup(`Không thể kết nối máy lẻ ${ext}`)
  }

  /**
   * Quay một nhánh phụ qua WebRTC mà không gửi hold lên nhánh đang hoạt động; trả false nếu cuộc
   * gọi hiện tại đã kết thúc hoặc đổi phiên.
   */
  async _dialSecondaryGroupLeg(ext, isStillCurrentCall) {
    if (!isStillCurrentCall()) return false
    // Lời mời ban đầu và ADD_REQ có thể đến đồng thời; chỉ giữ một nhánh SIP cho cùng một đích.
    if (
      !this.state.groupParticipantExtensions.includes(ext) ||
      this.pendingInviteExtensions.has(ext) ||
      this.state.secondaryCallSessions.has(ext) ||
      this.state.groupConnectedExtensions.includes(ext) ||
      normalizeExtension(callState.activeCall?.number) === ext
    )
      return true

    const invite = Symbol()
    this.pendingInviteExtensions.set(ext, invite)
    const phoneInstance = this.sdk.Phone?.phone
    const prevSipSession = phoneInstance?.currentSipSession
    const prevCallSession = phoneInstance?.currentCallSession
    try {
      logger.info('CALL', `Đang gửi tín hiệu gọi nhánh thành viên: ${ext}...`)

      // Bảo vệ nhánh đầu tiên: tạm tách currentSipSession để SDK không gửi lệnh hold sai lên nhánh đang rung.
      if (phoneInstance && phoneInstance.currentSipSession) {
        phoneInstance.currentSipSession = null
      }

      const session = await this.callService.requestSdkCall(ext)
      // Nếu cuộc gọi gốc đã kết thúc trong lúc chờ SDK quay số thì thu hồi nhánh đến muộn.
      if (!isStillCurrentCall()) {
        if (session) await this.sdk.Phone.hangup(session).catch(ignoreLateInviteHangupError)
        return false
      }

      if (!session) throw localizedError('logic.groups.participantSessionMissing')
      this.state.secondaryCallSessions.set(ext, session)
      this.startParticipantInviteTimeout(ext, session)
      this.callService.replayPendingCallEvents(session)
      // Phát lại sau khi có nhánh SIP để máy nhận vẫn thấy lời mời nếu bỏ lỡ bản tin trước INVITE.
      if (isStillCurrentCall()) this.broadcastGroupStateViaPresence()
    } catch (err) {
      if (!isStillCurrentCall()) return false
      logger.warn('CALL', `Không thể gọi nhánh ${ext}:`, err.message || err)
      this._rollbackFailedGroupInvite(ext)
    } finally {
      if (this.pendingInviteExtensions.get(ext) === invite) this.pendingInviteExtensions.delete(ext)
      if (isStillCurrentCall() && phoneInstance && prevSipSession) {
        phoneInstance.currentSipSession = prevSipSession
        phoneInstance.currentCallSession = prevCallSession
      }
    }
    return true
  }

  /** Điều phối các nhánh đã yêu cầu, gồm lời mời ban đầu khi cả nhóm còn đang đổ chuông. */
  async dialGroupParticipants(extensions) {
    const groupService = this
    const sessionContext = captureSessionContext()
    const callEpoch = this.callService.callGeneration
    const callId = callState.activeCall?.callId

    /** Kiểm tra thao tác quay nhánh mời vẫn thuộc đúng phiên và đúng cuộc gọi ban đầu. */
    function isStillCurrentCall() {
      return (
        isSessionContextCurrent(sessionContext) &&
        callEpoch === groupService.callService.callGeneration &&
        callState.activeCall?.callId === callId
      )
    }

    if (!callState.activeCall) return
    const myExt = this.authService.getCurrentExtension()

    const roleCheck = this._ensureHostOrDelegateInvite(extensions, myExt)
    if (roleCheck.delegated) return roleCheck.promise

    const toInvite = this._partitionGroupInviteTargets(extensions, myExt)
    if (toInvite.length === 0) {
      this.broadcastGroupStateViaPresence()
      return
    }

    logger.info('CALL', `Mời thêm thành viên vào nhóm: ${toInvite.join(', ')}`)
    if (callState.activeCall) {
      callState.activeCall.isGroupCall = true
      callState.activeCall.groupParticipantExtensions = [...this.state.groupParticipantExtensions]
    }
    // Ghi cả danh sách đang mời trước khi quay SIP để máy nhận không đọc phải danh sách cũ.
    // Nếu Chatd lỗi hoặc quá hạn, vẫn mời qua SIP; bộ nhận còn có thể xin lại trạng thái.
    await this.broadcastGroupStateViaPresence()
    if (!isStillCurrentCall()) return

    // Khởi tạo từng nhánh gọi thành viên mà không hold các nhánh trước đó.
    for (const ext of toInvite) {
      const shouldContinue = await this._dialSecondaryGroupLeg(ext, isStillCurrentCall)
      if (!shouldContinue) return
    }
  }

  /** Đặt thời hạn chờ trả lời của nhánh gọi đầu tiên. */
  startPrimaryInviteTimeout(targetExt) {
    if (
      this.callService.answeredSipIds.has(
        this.callService.getSipSessionId(this.callService.currentCallSession),
      )
    )
      return
    const groupService = this
    this.clearPrimaryInviteTimeout()

    /** Hủy lời mời nhánh chính khi quá 30 giây không nhận được phản hồi nghe máy. */
    function handlePrimaryInviteTimeout() {
      groupService.cancelPrimaryInvite(targetExt)
    }

    this._primaryInviteTimer = setTimeout(handlePrimaryInviteTimeout, 30000)
    logger.info('CALL', `⏱️ Đã đặt bộ đếm Timeout 30 giây cho nhánh chính [${targetExt}].`)
  }

  /** Hủy timer chờ nhánh đầu tiên sau khi kết nối hoặc kết thúc. */
  clearPrimaryInviteTimeout() {
    if (this._primaryInviteTimer) {
      clearTimeout(this._primaryInviteTimer)
      this._primaryInviteTimer = null
    }
  }

  /** Kết thúc nhánh mời chính khi hết thời gian chờ và gỡ bộ đếm tương ứng. */
  cancelPrimaryInvite(targetExt) {
    this.clearPrimaryInviteTimeout()
    const primary = this.callService.currentCallSession
    // Một nhánh khác nghe máy không có nghĩa nhánh chính đã nghe; kiểm tra riêng từng lời mời.
    const answered =
      this.state.groupConnectedExtensions.includes(targetExt) ||
      this.callService.answeredSipIds.has(this.callService.getSipSessionId(primary))
    if (this.state.isGroupCall && this.state.isGroupHost && callState.activeCall && !answered) {
      logger.warn(
        'CALL',
        `Nhánh chính [${targetExt}] quá 30 giây không nhấc máy. Tiến hành ngắt kết nối nhánh chính.`,
      )
      const groupService = this
      const session = this.callService.currentCallSession
      if (session) {
        /** Gửi lệnh hangup tới SDK cho nhánh chính đã quá thời gian chờ. */
        function hangupTimedOutPrimarySession() {
          return groupService.sdk.Phone.hangup(session)
        }

        try {
          this._runPhoneCleanup(hangupTimedOutPrimarySession)
        } catch {
          /* _runPhoneCleanup đã báo cảnh báo; tiếp tục gỡ nhánh chính quá hạn khỏi nhóm. */
        }
      }

      /** Lọc bỏ máy lẻ nhánh chính vừa quá hạn khỏi danh sách tham gia. */
      function isNotTimedOutPrimary(extension) {
        return extension !== targetExt
      }

      this.state.groupParticipantExtensions =
        this.state.groupParticipantExtensions.filter(isNotTimedOutPrimary)
      if (callState.activeCall) {
        callState.activeCall.groupParticipantExtensions = [...this.state.groupParticipantExtensions]
      }
      this.broadcastGroupStateViaPresence()

      window.dispatchEvent(
        new CustomEvent('app-toast', {
          detail: {
            message: t('logic.groups.extensionTimedOut', {
              name: this.getParticipantLabel(targetExt),
            }),
            type: 'warning',
          },
        }),
      )
      this.broadcastNoticeToGroup(`Máy lẻ ${targetExt} không trả lời sau 30 giây`)

      // Nếu còn nhánh phụ đang hoạt động hoặc đang đổ chuông, chuyển nhánh phụ lên
      if (this.state.secondaryCallSessions.size > 0) {
        const [nextExt, nextSession] = this.state.secondaryCallSessions.entries().next().value
        logger.info(
          'CALL',
          `Tự động chuyển nhánh [${nextExt}] lên làm nhánh chính tiếp tục cuộc gọi nhóm.`,
        )
        this.state.secondaryCallSessions.delete(nextExt)
        this.callService.currentCallSession = nextSession
        if (callState.activeCall) {
          callState.activeCall.session = nextSession
          this.callService.syncActiveCallIdentity(nextExt)
        }
        this.broadcastGroupStateViaPresence()
      } else if (!this.isAnyParticipantConnected()) {
        logger.warn('CALL', 'Tất cả thành viên đều không trả lời cuộc gọi nhóm. Kết thúc cuộc gọi.')
        window.dispatchEvent(
          new CustomEvent('app-toast', {
            detail: {
              message: t('logic.groups.noParticipantAnswered'),
              type: 'warning',
            },
          }),
        )
        this.callService.hangupCurrentCall()
      }
    }
  }

  /** Kiểm tra nhóm đã có ít nhất một người tham gia kết nối. */
  isAnyParticipantConnected() {
    return this.callService.hasActiveCall() && this.canInviteParticipants()
  }

  /** Đặt thời hạn chờ trả lời cho một máy lẻ được mời. */
  startParticipantInviteTimeout(ext, session) {
    if (this.callService.answeredSipIds.has(this.callService.getSipSessionId(session))) return
    const groupService = this
    this.clearParticipantInviteTimeout(ext)

    /** Hủy lời mời nhánh phụ khi quá 30 giây không nghe máy. */
    function handleParticipantInviteTimeout() {
      groupService.cancelParticipantInvite(ext)
    }

    const timer = setTimeout(handleParticipantInviteTimeout, 30000)
    this._secondaryInviteTimers.set(ext, timer)
    logger.info('CALL', `⏱️ Đã đặt bộ đếm Timeout 30 giây cho nhánh phụ [${ext}].`)
  }

  /** Hủy timer lời mời của máy lẻ đã có kết quả. */
  clearParticipantInviteTimeout(ext) {
    if (this._secondaryInviteTimers.has(ext)) {
      clearTimeout(this._secondaryInviteTimers.get(ext))
      this._secondaryInviteTimers.delete(ext)
    }
  }

  /** Thu hồi toàn bộ timer lời mời khi cuộc gọi nhóm kết thúc. */
  clearAllParticipantInviteTimeouts() {
    for (const [, timer] of this._secondaryInviteTimers.entries()) {
      clearTimeout(timer)
    }
    this._secondaryInviteTimers.clear()
  }

  /** Hủy lời mời đang chờ của một người, giữ nguyên các nhánh gọi còn lại. */
  cancelParticipantInvite(targetExt) {
    this.clearParticipantInviteTimeout(targetExt)
    const session = this.state.secondaryCallSessions.get(targetExt)
    if (
      this.state.groupConnectedExtensions.includes(targetExt) ||
      this.callService.answeredSipIds.has(this.callService.getSipSessionId(session))
    )
      return
    if (session) {
      const groupService = this
      const sipId = session.sipCallId || (session.getId && session.getId()) || session.id
      if (sipId) {
        this._terminatingSecondarySipIds.add(String(sipId))
      }
      logger.warn(
        'CALL',
        `Nhánh phụ [${targetExt}] quá 30 giây không nhấc máy. Tiến hành ngắt kết nối nhánh phụ.`,
      )

      /** Gửi lệnh hangup tới SDK cho nhánh phụ đã quá thời gian chờ. */
      function hangupTimedOutSecondarySession() {
        return groupService.sdk.Phone.hangup(session)
      }

      try {
        this._runPhoneCleanup(hangupTimedOutSecondarySession)
      } catch {
        /* _runPhoneCleanup đã báo cảnh báo; tiếp tục gỡ nhánh phụ quá hạn khỏi nhóm. */
      }
      // Không delete khỏi this.state.secondaryCallSessions ngay để finalizeCallTermination nhận diện được nhánh phụ!
    }

    // Gỡ khỏi groupParticipantExtensions nếu chưa bao giờ kết nối
    const idx = this.state.groupParticipantExtensions.indexOf(targetExt)
    if (idx >= 0) {
      this.state.groupParticipantExtensions.splice(idx, 1)
      if (callState.activeCall) {
        callState.activeCall.groupParticipantExtensions = [...this.state.groupParticipantExtensions]
      }
      this.broadcastGroupStateViaPresence()
    }

    // Phát thông báo UI cục bộ và phát thẻ NOTICE cho cả nhóm
    window.dispatchEvent(
      new CustomEvent('app-toast', {
        detail: {
          message: t('logic.groups.extensionTimedOut', {
            name: this.getParticipantLabel(targetExt),
          }),
          type: 'warning',
        },
      }),
    )
    this.broadcastNoticeToGroup(`Máy lẻ ${targetExt} không trả lời sau 30 giây`)

    // Kiểm tra: Nếu tất cả thành viên khác đều không nghe máy và không còn ai đang kết nối
    const myExt = this.authService.getCurrentExtension()

    /** Xác định thành viên khác ngoài host hiện tại còn nằm trong danh sách nhóm. */
    function isRemainingOtherMember(extension) {
      return extension !== myExt
    }

    const remainingOthers = this.state.groupParticipantExtensions.filter(isRemainingOtherMember)
    if (
      remainingOthers.length === 0 &&
      !this.isAnyParticipantConnected() &&
      (!this.callService.currentCallSession || callState.activeCall?.status !== 'ringing')
    ) {
      logger.warn('CALL', 'Tất cả thành viên đều không trả lời cuộc gọi nhóm. Kết thúc cuộc gọi.')
      window.dispatchEvent(
        new CustomEvent('app-toast', {
          detail: {
            message: t('logic.groups.noParticipantAnswered'),
            type: 'warning',
          },
        }),
      )
      this.callService.hangupCurrentCall()
    }
  }

  /**
   * Thành viên ủy quyền cho Chủ phòng đứng ra quay số và gộp vào nhóm
   * Phát thẻ [ADD_REQ:reqId:hostExt:ext1,ext2] lên Presence
   */
  async delegateAddParticipantsToHost(hostExt, targetExtensions) {
    if (!hostExt || !targetExtensions || targetExtensions.length === 0) return
    const sessionContext = captureSessionContext()
    const callEpoch = this.callService.callGeneration
    const callId = callState.activeCall?.callId
    const myExt = this.authService.getCurrentExtension()
    const toInviteNow = []
    const dropped = []

    for (const rawExt of targetExtensions) {
      const ext = String(rawExt || '').trim()
      if (!ext || ext === myExt || ext === hostExt) continue
      if (this.contactService.isContactAvailableForCall(ext)) {
        toInviteNow.push(ext)
      } else {
        dropped.push(this.getParticipantLabel(ext))
      }
    }

    if (dropped.length > 0) {
      window.dispatchEvent(
        new CustomEvent('app-toast', {
          detail: {
            message: t('logic.groups.cannotRequestUnavailable', { targets: dropped.join(', ') }),
            type: 'warning',
          },
        }),
      )
    }

    if (toInviteNow.length === 0) return

    const reqId = Date.now()
    const reqTag = `[ADD_REQ:${reqId}:${hostExt}:${toInviteNow.join(',')}]`
    logger.info('CALL', `Máy thành viên ủy quyền cho Chủ phòng (${hostExt}) mời thêm: ${reqTag}`)
    const sent = await this.authService.updatePresence('unavailable', `Đang bận ${reqTag}`)
    // ACK của cuộc gọi cũ không được báo thành công/lỗi sau khi người dùng đã cúp hoặc đổi phiên.
    if (
      !isSessionContextCurrent(sessionContext) ||
      callEpoch !== this.callService.callGeneration ||
      callState.activeCall?.callId !== callId
    )
      return
    if (!sent) throw localizedError('logic.groups.hostInviteRequestFailed')
    window.dispatchEvent(
      new CustomEvent('app-toast', {
        detail: {
          message: t('logic.groups.hostInviteRequestSent', {
            name: this.getParticipantLabel(hostExt),
          }),
          type: 'info',
        },
      }),
    )
  }

  /** Phát thông báo cuộc gọi tới các thành viên theo kênh presence. */
  broadcastNoticeToGroup(message) {
    // Chỉ host mới được phát thẻ NOTICE lên presence để tránh thành viên tự phát thông báo giả.
    if (!this.state.isGroupCall || !this.state.isGroupHost) return
    const noticeId = Date.now()
    const myExt = this.authService.getCurrentExtension()
    const noticeTag = `[NOTICE:${noticeId}:${myExt}:${message}]`
    // Presence chỉ giữ status cuối. Gửi cùng danh sách để NOTICE không làm mất lời mời lúc SIP tới.
    this.broadcastGroupStateViaPresence('', noticeTag)
  }

  /** Gộp các yêu cầu đồng bộ hội nghị để tránh thực hiện song song. */
  syncActiveCallsToAdhocConference() {
    // Chọn đúng nhánh host/thành viên trước khi điều phối hội nghị hoặc gửi tín hiệu nhóm.
    if (!this.callService.hasActiveCall() || !this.state.isGroupCall || !this.state.isGroupHost)
      return

    // Giữ yêu cầu đến trong khi đang chờ HTTP. Nhiều event liên tiếp không được đẩy lùi lần chạy.
    if (this._isSyncingAdhoc) {
      this._conferenceSyncRequested = true
      return
    }
    if (this._syncAdhocDebounceTimer) return

    const groupService = this
    const session = captureSessionContext()
    const callEpoch = this.callService.callGeneration

    /** Thực thi một lượt đồng bộ Ad-hoc Conference sau debounce và phát lại nhánh kết thúc chờ. */
    async function runDebouncedConferenceSync() {
      groupService._syncAdhocDebounceTimer = null
      // Không mở thêm request nếu timer thuộc phiên hoặc cuộc gọi đã đóng.
      if (
        callEpoch !== groupService.callService.callGeneration ||
        !isSessionContextCurrent(session)
      )
        return
      groupService._isSyncingAdhoc = true
      try {
        await groupService.synchronizeActiveCalls()
      } catch (err) {
        logger.warn('CALL', 'Lỗi trong quá trình đồng bộ Ad-hoc Conference:', err)
      } finally {
        // Callback của cuộc gọi cũ không được thay đổi hàng đợi/cuộc gọi mới.
        if (
          callEpoch === groupService.callService.callGeneration &&
          isSessionContextCurrent(session)
        ) {
          groupService._isSyncingAdhoc = false
          const requestedAgain = groupService._conferenceSyncRequested
          groupService._conferenceSyncRequested = false
          groupService._flushPendingConferenceTerminations()
          if (callEpoch === groupService.callService.callGeneration) {
            groupService._expireConferenceChecks()
            // Dọn nhánh hết hạn cũng có thể kết thúc nhóm nếu lúc đó không còn người khác.
            if (callEpoch === groupService.callService.callGeneration) {
              if (requestedAgain) groupService.syncActiveCallsToAdhocConference()
              else groupService.scheduleConferenceRetry(callEpoch)
            }
          }
        }
      }
    }

    this._syncAdhocDebounceTimer = setTimeout(runDebouncedConferenceSync, 350)
  }

  /** Dọn việc chờ khi nhánh rời đi, đã ghép hoặc hết hạn mà tổng đài chưa xác nhận vào phòng. */
  _expireConferenceChecks() {
    const legs = new Map()
    const primary = this.callService.currentCallSession
    if (primary) legs.set(this.callService.getSipSessionId(primary), { session: primary })
    for (const [extension, session] of this.state.secondaryCallSessions)
      legs.set(this.callService.getSipSessionId(session), { extension, session })

    for (const [sipId, check] of this._conferenceChecks) {
      const leg = legs.get(sipId)
      if (leg && check.deadline > Date.now()) continue
      this._conferenceChecks.delete(sipId)
      // Nhánh chưa được Calld xác thực dùng timeout đổ chuông hiện có. Chỉ đóng riêng nhánh
      // phụ đã nối nhưng ghép thất bại, để cuộc đàm thoại đang chạy của host không bị cắt.
      if (!leg?.extension || !check.peerId || this.state.mergedCallIds.has(check.peerId)) continue
      if (this.state.groupConnectedExtensions.includes(leg.extension)) continue
      logger.warn('CALL', 'Hết thời gian ghép nhánh đã trả lời vào hội nghị.', leg.extension)
      /** Đóng nhánh SIP phụ khi không thể đưa nhánh vào phòng chung. */
      const hangupUnmergedLeg = () => this.sdk.Phone.hangup(leg.session)
      this.callService.finalizeCallTermination('failed', leg.session)
      this._runPhoneCleanup(hangupUnmergedLeg)
    }
  }

  /** Phát lại kết thúc nhánh sau REST: ghép thành công thì giữ thành viên, thất bại thì dọn nhánh. */
  _flushPendingConferenceTerminations() {
    const pending = [...this._pendingConferenceTerminations.values()]
    this._pendingConferenceTerminations.clear()
    for (const { reason, session } of pending)
      this.callService.finalizeCallTermination(reason, session)
  }

  /** Đối chiếu các nhánh tại tổng đài với hội nghị của host trước khi cập nhật trạng thái nhóm. */
  async synchronizeActiveCalls() {
    const groupService = this
    const sessionContext = captureSessionContext()
    if (!this.callService.hasActiveCall() || !this.state.isGroupCall || !this.state.isGroupHost)
      return

    const callEpoch = this.callService.callGeneration

    /** Bỏ kết quả Calld đến muộn sau khi cuộc gọi hoặc phiên đã thay đổi. */
    function isSyncStillCurrent() {
      return (
        callEpoch === groupService.callService.callGeneration &&
        isSessionContextCurrent(sessionContext) &&
        groupService.callService.hasActiveCall()
      )
    }

    const activeCalls = await this.callControlApi.listActiveCalls()
    if (!isSyncStillCurrent()) return
    if (!activeCalls || activeCalls.length === 0) return

    const active = callState.activeCall
    if (!active) return
    const primarySession = this.callService.currentCallSession
    const primarySipId = this.callService.getSipSessionId(primarySession)
    const hostCall = activeCalls.find(
      (call) => primarySipId && String(call.sip_call_id) === primarySipId,
    )
    const hostCallId = hostCall?.id || hostCall?.call_id
    const legs = new Map()
    if (primarySession && active.number) legs.set(active.number, primarySession)
    for (const [extension, session] of this.state.secondaryCallSessions)
      legs.set(extension, session)

    // Chỉ ghi ID phía đối tác sau khi đúng nhánh SIP có bridge với đúng người được gọi.
    for (const [extension, session] of legs) {
      const sipId = this.callService.getSipSessionId(session)
      if (!sipId || !this.state.groupParticipantExtensions.includes(extension)) continue
      const serverCall = activeCalls.find((call) => String(call.sip_call_id) === sipId)
      const peerId = this.callService.findConnectedPeer(serverCall, session, extension)
      if (!peerId || peerId === hostCallId) continue
      const knownId = this.state.extensionToWazoCallIdMap.get(extension)
      if (knownId && this.state.mergedCallIds.has(knownId)) continue
      this.state.extensionToWazoCallIdMap.set(extension, peerId)
      this.callService.answeredSipIds.add(sipId)
      if (session === primarySession) {
        this.clearPrimaryInviteTimeout()
        this._conferenceChecks.delete(sipId)
      } else {
        this.clearParticipantInviteTimeout(extension)
        // Bắt đầu thời hạn ghép khi Calld lần đầu xác nhận đúng người ở nhánh phụ.
        if (!this._conferenceChecks.get(sipId)?.peerId)
          this._conferenceChecks.set(sipId, {
            peerId,
            deadline: Date.now() + CONFERENCE_JOIN_TIMEOUT_MS,
          })
      }

      // Trước khi tạo phòng, chỉ phát một nhánh đã nối thật. Các nhánh còn lại đợi kết quả ghép.
      if (!this.audibleGroupSipId && !this.state.activeAdhocConferenceId) {
        this.selectGroupAudio(session)
        active.status = 'connected'
        if (!active.startTime) {
          active.startTime = Date.now()
          this.callService.startCallDurationTimer()
        }
        this.callToneService.stopRingbackTone()
        this._markGroupParticipantConnected(extension)
      }
    }

    const participantCallIds = [...new Set(this.state.extensionToWazoCallIdMap.values())].filter(
      (id) => id && id !== hostCallId,
    )
    // Không dùng phần tử đầu danh sách làm host khi Calld chưa trả đúng nhánh chính đã xác minh.
    if (
      !this.state.activeAdhocConferenceId &&
      (participantCallIds.length < 2 ||
        !hostCallId ||
        !this.state.extensionToWazoCallIdMap.has(active.number))
    )
      return

    logger.info(
      'CALL',
      `👥 Bắt đầu đồng bộ Ad-hoc Conference: Host=[${hostCallId}], Participants=[${participantCallIds.join(', ')}]`,
    )

    // Nếu đã có activeAdhocConferenceId: Thêm các participant chưa merge
    if (this.state.activeAdhocConferenceId) {
      for (const pId of participantCallIds) {
        if (!this.state.mergedCallIds.has(pId) && pId !== hostCallId) {
          const added = await this.callControlApi.addConferenceParticipant(
            this.state.activeAdhocConferenceId,
            pId,
          )
          if (!isSyncStillCurrent()) return
          if (added) {
            this.state.conferenceConfirmed = true
            this.state.mergedCallIds.add(pId)
            this.markMergedParticipantConnected(pId)
          }
        }
      }
      this.broadcastGroupStateViaPresence()
      return
    }

    // Chưa có conference_id: Tạo mới Ad-hoc Conference khi có ít nhất 2 thành viên
    const toMerge = participantCallIds.filter((id) => id !== hostCallId)
    if (toMerge.length >= 2 && hostCallId) {
      this.isCreatingConference = true
      let confId
      try {
        confId = await this.callControlApi.createConference(hostCallId, toMerge)
      } finally {
        if (callEpoch === this.callService.callGeneration) this.isCreatingConference = false
      }
      if (!isSyncStillCurrent()) {
        if (confId && isSessionContextCurrent(sessionContext))
          await this.callControlApi.deleteConference(confId)
        return
      }
      if (confId) {
        this.state.activeAdhocConferenceId = confId
        this.state.conferenceConfirmed = true
        this.selectGroupAudio(primarySession)
        for (const id of toMerge) {
          this.state.mergedCallIds.add(id)
          this.markMergedParticipantConnected(id)
        }
        if (callState.activeCall) {
          callState.activeCall.activeAdhocConferenceId = confId
        }
        this.broadcastGroupStateViaPresence()
      }
    }
  }

  /**
   * Xử lý khi có thành viên rời phòng họp nhóm (Callee cúp máy hoặc nhận thẻ [LEFT:])
   * Cập nhật danh sách nhóm và nếu chỉ còn 1 người thì tự động kết thúc cuộc gọi
   */
  handleParticipantLeftGroupCall(leftCallIdOrExt) {
    if (!this.state.isGroupCall) return

    let leftExt = null
    const targetStr = String(leftCallIdOrExt).trim()

    // 1. Kiểm tra xem có khớp thẳng với extension không
    if (this.state.groupParticipantExtensions.includes(targetStr)) {
      leftExt = targetStr
    } else {
      // 2. Tìm trong extensionToWazoCallIdMap
      for (const [ext, cId] of this.state.extensionToWazoCallIdMap.entries()) {
        if (String(cId) === targetStr) {
          leftExt = ext
          break
        }
      }
    }

    if (!leftExt) return

    const myExt = this.authService.getCurrentExtension()
    // Tuyệt đối không tự xóa chính mình khỏi nhóm
    if (leftExt === myExt) return
    const name = this.getParticipantLabel(leftExt)

    // Hủy timer timeout nếu còn
    this.clearParticipantInviteTimeout(leftExt)

    logger.info('CALL', `Thành viên [${leftExt}] đã rời cuộc gọi nhóm.`)
    const cId = this.state.extensionToWazoCallIdMap.get(leftExt)
    if (cId) this.state.mergedCallIds.delete(cId)
    this.state.extensionToWazoCallIdMap.delete(leftExt)
    this.state.secondaryCallSessions.delete(leftExt)

    /** Loại thành viên vừa rời khỏi danh sách tham gia hiện tại. */
    function isNotLeftParticipant(extension) {
      return extension !== leftExt
    }

    /** Lọc danh sách các thành viên còn lại khác với máy hiện tại. */
    function isOtherParticipant(extension) {
      return extension !== myExt
    }

    this.state.groupParticipantExtensions =
      this.state.groupParticipantExtensions.filter(isNotLeftParticipant)
    if (callState.activeCall) {
      callState.activeCall.groupParticipantExtensions = [...this.state.groupParticipantExtensions]

      // Khi một thành viên rời đi, nếu activeCall.number đang trỏ vào thành viên đó, chuyển sang thành viên tiếp theo còn lại
      if (callState.activeCall.number === leftExt) {
        const remainingOthers = this.state.groupParticipantExtensions.filter(isOtherParticipant)
        if (remainingOthers.length > 0) {
          this.callService.syncActiveCallIdentity(remainingOthers[0])
        }
      }
    }

    this._syncGroupDisplayState()
    // Nếu máy này là thành viên và nhận tin Chủ phòng rời khỏi cuộc gọi -> kết thúc cuộc gọi
    if (!this.state.isGroupHost && leftExt === this.state.groupHostExtension) {
      logger.info(
        'CALL',
        `Chủ phòng (${this.state.groupHostExtension}) đã kết thúc cuộc gọi -> Ngắt máy thành viên.`,
      )
      window.dispatchEvent(
        new CustomEvent('app-toast', {
          detail: { message: t('logic.groups.hostEndedCall'), type: 'info' },
        }),
      )
      this.callService.hangupCurrentCall()
      return
    }

    if (this.state.isGroupHost) {
      this.broadcastGroupStateViaPresence()

      // Nếu trong nhóm chỉ còn lại đúng 1 người (chính là Host) và không còn nhánh phụ nào đang đổ chuông
      const remainingOthers = this.state.groupParticipantExtensions.filter(isOtherParticipant)
      if (remainingOthers.length === 0 && this.state.secondaryCallSessions.size === 0) {
        logger.info('CALL', 'Tất cả thành viên đã rời nhóm. Tự động kết thúc cuộc gọi.')
        this.callService.hangupCurrentCall()
      }
    }

    window.dispatchEvent(
      new CustomEvent('app-toast', {
        detail: {
          message: t('logic.groups.participantLeft', { name }),
          type: 'info',
        },
      }),
    )
  }

  /** Tạo ID ngắn cho snapshot/request; không dùng tên hiển thị để ràng buộc một cuộc gọi. */
  _createGroupSignalId() {
    return (
      globalThis.crypto?.randomUUID?.().replace(/-/g, '').slice(0, 24) ||
      Date.now().toString(36) + '_' + Math.random().toString(36).slice(2)
    )
  }

  /** Một nguồn dữ liệu hiển thị: thành viên được mời, đã kết nối và còn đổ chuông là các tập riêng. */
  _syncGroupDisplayState() {
    if (!this.state.isGroupCall) return
    const groupService = this
    this.state.groupParticipantExtensions = [
      ...new Set(this.state.groupParticipantExtensions.map(normalizeExtension)),
    ]

    /** Chỉ giữ lại máy lẻ đã kết nối nằm trong danh sách thành viên hiện hành của nhóm. */
    function isActiveParticipant(ext) {
      return groupService.state.groupParticipantExtensions.includes(ext)
    }

    /** Tách riêng các máy lẻ đang được mời/đổ chuông nhưng chưa kết nối đàm thoại. */
    function isPendingParticipant(ext) {
      return !groupService.state.groupConnectedExtensions.includes(ext)
    }

    const connected = this.state.groupConnectedExtensions.filter(isActiveParticipant)
    if (
      this.state.isGroupHost &&
      this.state.groupParticipantExtensions.includes(this.authService.getCurrentExtension())
    )
      connected.unshift(this.authService.getCurrentExtension())
    this.state.groupConnectedExtensions = [...new Set(connected)]
    this.state.groupPendingExtensions =
      this.state.groupParticipantExtensions.filter(isPendingParticipant)
    for (const call of [callState.activeCall, callState.incomingCall]) {
      if (!call) continue
      Object.assign(call, {
        isGroupCall: true,
        isGroupHost: this.state.isGroupHost,
        groupHostExtension: this.state.groupHostExtension,
        groupParticipantExtensions: [...this.state.groupParticipantExtensions],
        groupConnectedExtensions: [...this.state.groupConnectedExtensions],
        groupPendingExtensions: [...this.state.groupPendingExtensions],
      })
    }
  }

  /** Sau ACK ghép, công bố đúng thành viên đã được Calld nối vào hội nghị. */
  markMergedParticipantConnected(callId) {
    for (const [extension, peerId] of this.state.extensionToWazoCallIdMap) {
      if (peerId !== callId) continue
      const session = this.state.secondaryCallSessions.get(extension)
      this._conferenceChecks.delete(this.callService.getSipSessionId(session))
      this._markGroupParticipantConnected(extension, false)
    }
  }

  /** Chỉ host xác nhận kết nối sau ACK nhánh; mời/đổ chuông không làm tăng số người đã vào nhóm. */
  _markGroupParticipantConnected(extension, publish = true) {
    const ext = normalizeExtension(extension)
    if (
      !this.state.isGroupCall ||
      !this.state.isGroupHost ||
      !this.state.groupParticipantExtensions.includes(ext)
    )
      return false
    if (this.state.groupConnectedExtensions.includes(ext)) return false
    this.state.groupConnectedExtensions.push(ext)
    this._syncGroupDisplayState()
    if (publish) this.broadcastGroupStateViaPresence()
    return true
  }

  /** Đọc Presence nền ở máy nhận, thử lại một lần nếu host chưa có danh sách dùng được. */
  refreshIncomingGroupRoster(phase) {
    const call = callState.activeCall || callState.incomingCall
    // Bên gọi đi và host không nhận roster qua REST. Mỗi lần nhận/nghe chỉ mở một lượt đọc.
    if (
      !call ||
      (callState.activeCall && call.direction !== 'inbound') ||
      this.state.isGroupHost ||
      !this.authService.isAuthenticated() ||
      (phase !== 'reconnect' &&
        this._groupPresenceRead?.phase === phase &&
        this._groupPresenceRead.call === call)
    )
      return
    this.cancelIncomingGroupRosterRead()
    const session = captureSessionContext()
    const generation = this.callService.callGeneration
    const request = { call, phase, controller: new AbortController(), timer: null }
    this._groupPresenceRead = request
    const group = this

    /** Giữ tác vụ trong đúng cuộc gọi và giai đoạn, kể cả khi timer chạy sau lúc người dùng cúp. */
    function isCurrentRead() {
      return (
        group._groupPresenceRead === request &&
        isSessionContextCurrent(session) &&
        generation === group.callService.callGeneration &&
        call === (callState.activeCall || callState.incomingCall)
      )
    }

    /** Đọc lại sau một khoảng ngắn nếu SIP đi trước lúc host cập nhật hoặc merge ConfBridge. */
    function retryPresenceRead() {
      request.timer = null
      if (isCurrentRead()) void readPresence(true)
    }

    /** Đọc roster từ Chatd, để cuộc gọi SIP tiếp tục độc lập với lỗi của request phụ này. */
    async function readPresence(retried = false) {
      let applied = false
      try {
        applied = await group.readHostGroupPresence(call, request.controller.signal)
      } catch (error) {
        if (retried && isCurrentRead())
          logger.warn('CALL', 'Chưa đọc được Presence nhóm:', error.message)
      }
      if (!applied && !retried && isCurrentRead())
        request.timer = setTimeout(retryPresenceRead, GROUP_PRESENCE_RETRY_MS)
    }

    void readPresence()
  }

  /** Hủy cả GET đang chờ và lần thử lại khi đổi giai đoạn hoặc dọn cuộc gọi đến. */
  cancelIncomingGroupRosterRead() {
    const request = this._groupPresenceRead
    if (!request) return
    this._groupPresenceRead = null
    clearTimeout(request.timer)
    request.controller.abort()
  }

  /** Máy nhận yêu cầu snapshot khi incoming/accepted, tránh mất GROUP phát trước khi SIP tạo nhánh. */
  async _requestGroupStateSync(phase, retry = false) {
    const call = callState.activeCall || callState.incomingCall
    if (
      !call ||
      (callState.activeCall && call.direction !== 'inbound') ||
      this.state.isGroupHost ||
      !this.authService.isAuthenticated()
    )
      return false
    const session = call.rawSession || call.session || this.callService.currentCallSession
    const sipId = this.callService.getSipSessionId(session)
    if (!sipId) return false
    const context = captureSessionContext(),
      epoch = this.callService.callGeneration
    const key = epoch + ':' + sipId + ':' + phase
    if (this._groupSyncRequestKeys.has(key)) return false
    const host = this.state.groupHostExtension || normalizeExtension(call.number || call.extension)
    let contact = this.contactService.findContactByExtension(host)
    if (!contact?.uuid && typeof this.contactService.getOrLookupContact === 'function')
      contact = await this.contactService.getOrLookupContact(host)
    // Kiểm tra lại phiên, thế hệ gọi và session quản lý trước khi phát yêu cầu đồng bộ nhóm.
    if (
      !contact?.uuid ||
      !isSessionContextCurrent(context) ||
      epoch !== this.callService.callGeneration ||
      !this.callService.isManagedCallSession(session) ||
      this._groupSyncRequestKeys.has(key)
    )
      return false
    const requestId = this._createGroupSignalId()
    this._groupSyncRequestKeys.add(key)
    this._groupSyncRequestIds.add(requestId)
    const sent = await this.authService.updatePresence(
      'unavailable',
      `[GROUP_SYNC:${requestId}:${host}]`,
    )
    if (!sent && epoch === this.callService.callGeneration) {
      this._groupSyncRequestKeys.delete(key)
      this._groupSyncRequestIds.delete(requestId)
    }
    if (
      !retry &&
      (phase === 'incoming' || phase === 'accepted') &&
      epoch === this.callService.callGeneration &&
      (!sent || this._groupSyncRequestIds.has(requestId))
    ) {
      const group = this
      /** Gửi thêm một lần nếu host chưa ACK, giới hạn theo đúng phiên và giai đoạn SIP. */
      function retryGroupSync() {
        group._groupSyncRetryTimers.delete(timer)
        if (
          !isSessionContextCurrent(context) ||
          epoch !== group.callService.callGeneration ||
          !group.callService.isManagedCallSession(session) ||
          (sent && !group._groupSyncRequestIds.has(requestId)) ||
          group.state.isGroupCall ||
          (phase === 'incoming' && !callState.incomingCall)
        )
          return
        // Giữ ID cũ để phản hồi đến muộn vẫn được nhận, nhưng host cần ID mới để khỏi lọc trùng.
        group._groupSyncRequestKeys.delete(key)
        void group._requestGroupStateSync(phase, true).catch(ignoreLateInviteHangupError)
      }
      const timer = setTimeout(retryGroupSync, 1000)
      this._groupSyncRetryTimers.add(timer)
    }
    return sent
  }

  /** Lệnh dọn nhánh có thể reject bất đồng bộ; try/catch bên ngoài không bắt được Promise. */
  _runPhoneCleanup(command) {
    const groupService = this
    const context = captureSessionContext()

    /** Ghi cảnh báo và thông báo cho người dùng nếu thao tác kết thúc nhánh thoại chưa được xác nhận. */
    function handlePhoneCleanupFailure(error) {
      logger.warn(
        'SIP',
        'Chưa xác nhận được thao tác kết thúc nhánh thoại:',
        error?.message || 'Lỗi chưa xác định',
      )
      if (isSessionContextCurrent(context) && groupService.authService.isAuthenticated()) {
        window.dispatchEvent(
          new CustomEvent('app-toast', {
            detail: {
              type: 'warning',
              message: t('logic.groups.hangupUnconfirmed'),
            },
          }),
        )
      }
      return false
    }

    try {
      return Promise.resolve(command()).then(markPhoneCleanupSucceeded, handlePhoneCleanupFailure)
    } catch (error) {
      return Promise.resolve(handlePhoneCleanupFailure(error))
    }
  }

  /** Phát người đã ghép và danh sách lời mời trong một bản tin, giữ revision cho đồng bộ Web. */
  broadcastGroupStateViaPresence(acknowledgement = '', noticeTag = '') {
    if (!this.state.isGroupCall || !this.state.isGroupHost) return
    this._syncGroupDisplayState()
    if (!this._groupSnapshotId) this._groupSnapshotId = this._createGroupSignalId()
    const revision = ++this._groupSnapshotRevision
    const myExt = this.authService.getCurrentExtension()
    const hostExt = this.state.groupHostExtension || myExt
    const connectedExtensions = this.state.groupConnectedExtensions
    const connected = connectedExtensions.join(',')
    // Công bố cặp A/B đã nối khi mời thêm người; chỉ đưa người thứ ba vào GROUP sau ACK ghép phòng.
    const groupTag =
      this.state.conferenceConfirmed || connectedExtensions.length >= 2
        ? `[GROUP:${hostExt}:${connected}]`
        : ''
    const ringing = this.state.groupParticipantExtensions.join(',') || hostExt
    const ringingTag = `[RINGING_GROUP:${hostExt}:${ringing}]`
    const stateTag = `[GROUP_STATE:${this._groupSnapshotId}:${revision}:${connected}${acknowledgement ? ':' + acknowledgement : ''}]`
    return this.authService.updatePresence(
      'unavailable',
      `Đang gọi nhóm ${groupTag}${ringingTag}${stateTag}${noticeTag}`,
    )
  }

  /** Tăng thế hệ cuộc gọi và dọn state, timer, Map của hội nghị. */
  resetGroupState() {
    clearTimeout(this.initialInvites?.timer)
    this.initialInvites = null
    this.pendingInviteExtensions.clear()
    this.callService.callGeneration += 1
    this.state.groupConnectedExtensions = []
    this.state.groupPendingExtensions = []
    this._groupSnapshotId = ''
    this._groupSnapshotRevision = 0
    this._groupSnapshotFromCache = false
    this._groupRosterVersion = 0
    this._groupRosterSocketSequence = 0
    this._groupRosterSocketByUuid.clear()
    this._lastAppliedRosterSocketSequence = 0
    this.cancelIncomingGroupRosterRead()
    this._groupSyncRequestIds.clear()
    this._groupSyncRequestKeys.clear()
    for (const timer of this._groupSyncRetryTimers) clearTimeout(timer)
    this._groupSyncRetryTimers.clear()
    this._processedGroupSyncIds.clear()
    this._pendingConferenceTerminations.clear()
    this.callService.pendingCallEvents.clear()
    this.audibleGroupSipId = ''
    this.callService.answeredSipIds.clear()
    clearTimeout(this._syncAdhocRetryTimer)
    this._syncAdhocRetryTimer = null
    this._conferenceChecks.clear()
    this._conferenceSyncRequested = false
    if (this._syncAdhocDebounceTimer) {
      clearTimeout(this._syncAdhocDebounceTimer)
      this._syncAdhocDebounceTimer = null
    }
    this.clearAllParticipantInviteTimeouts()
    this.clearPrimaryInviteTimeout()
    this._processedAddReqIds.clear()
    this._processedNoticeIds.clear()
    this._terminatingSecondarySipIds.clear()
    this._isSyncingAdhoc = false
    this.isCreatingConference = false
    this.state.activeAdhocConferenceId = ''
    this.state.conferenceConfirmed = false
    this.state.isGroupCall = false
    this.state.isGroupHost = false
    this.state.groupHostExtension = ''
    this.state.groupParticipantExtensions = []
    this.state.extensionToWazoCallIdMap.clear()
    this.state.mergedCallIds.clear()
    this.state.secondaryCallSessions.clear()
  }
}
