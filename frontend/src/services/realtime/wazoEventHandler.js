import { logger } from '../common/loggerService.js'
import { callState } from '../../state/callState.js'
import { localizeGroupNotice, normalizeExtension } from '../../utils/callPolicy.js'
import { captureSessionContext, isSessionContextCurrent } from '../auth/sessionScope.js'

/** Xử lý envelope theo protocol Wazo; transport không chứa quy tắc cuộc gọi hoặc nhóm. */
export function handleWazoEvent(context, envelope) {
  try {
    if (!context.authService.isAuthenticated() || context.authService.isSessionRevoked) return
    const msg = envelope
    const ev = msg.op === 'event' ? msg.data : msg
    const name = ev?.name || ''
    const data = ev?.data || {}

    // Cập nhật presence cho toàn hệ thống và kiểm tra tín hiệu gọi nhóm / đa thiết bị
    if (name.includes('presence')) {
      context.contactService.updateSinglePresence(data)

      handleGroupPresenceSignal(context, data)

      // Single Device Login: Nếu presence của chính user chứa Session ID / Client ID mới từ thiết
      // bị khác hoặc thiết bị Android
      const myUuid = context.authService.getCurrentUserUuid()
      const targetUuid = data?.uuid || data?.user_uuid
      if (myUuid && targetUuid === myUuid && data?.status) {
        const statusStr = String(data.status)
        // Bỏ qua nếu đây là thẻ tín hiệu hệ thống nội bộ gọi nhóm
        const isGroupCallTag =
          statusStr.includes('[GROUP:') ||
          statusStr.includes('[RINGING_GROUP:') ||
          statusStr.includes('[GROUP_SYNC:') ||
          statusStr.includes('[ADD_REQ:') ||
          statusStr.includes('[NOTICE:') ||
          statusStr.includes('[LEFT:')

        // Bỏ qua nếu là sự kiện chuyển sang trạng thái Ngoại tuyến / Logout của thiết bị khác
        const isOfflineStatus =
          data?.state === 'unavailable' ||
          statusStr.includes('Ngoại tuyến') ||
          statusStr.includes('offline')

        if (!isGroupCallTag && !isOfflineStatus) {
          const isAndroidDevice = statusStr.includes('smartcall-android')
          const isOtherWebDevice =
            statusStr.includes('smartcall-web') &&
            context.authService.clientId &&
            !statusStr.includes(context.authService.clientId)
          const isLegacyOtherWeb =
            statusStr.includes('sess_') &&
            context.authService.mySessionId &&
            !statusStr.includes(context.authService.mySessionId) &&
            (!context.authService.clientId || !statusStr.includes(context.authService.clientId))

          if (isAndroidDevice || isOtherWebDevice || isLegacyOtherWeb) {
            logger.warn(
              'AUTH',
              `⚡ Phát hiện phiên đăng nhập mới (${statusStr}) từ thiết bị khác. Thực hiện đăng xuất tức thì (0.1s)!`,
            )
            context.authService.handleSessionRevocation()
            return
          }
        }
      }
    }

    // Khi có nhánh nghe máy trong cuộc gọi nhóm, tự động kích hoạt đồng bộ Ad-hoc Conference (Đã
    // có debounce 350ms)
    if (
      (name === 'call_answered' || name === 'call_updated') &&
      context.groupCallService.state.isGroupCall &&
      context.groupCallService.state.isGroupHost
    ) {
      context.groupCallService.syncActiveCallsToAdhocConference()
    } else if (name === 'call_answered' || name === 'call_updated') {
      context.callService.observeDirectCallPeer(data)
    }

    handleConferenceEvent(context, name, data)

    // call_ended có thể chỉ là chuyển kênh vào ConfBridge; việc rời nhóm do event hội nghị xác nhận.
  } catch (error) {
    logger.warn('CALL', 'Bỏ qua sự kiện WebSocket Wazo không thể xử lý:', error?.message || error)
  }
}

/** Thu thập các UUID đã biết trong phiên gắn với cùng máy lẻ để kiểm tra tính duy nhất. */
function readKnownExtensionOwners(contactService, extension) {
  const owners = new Set()
  for (const item of contactService.getKnownContacts()) {
    if (normalizeExtension(item.number) === extension) owners.add(item.uuid)
  }
  return owners
}

/** Chỉ dùng UUID do envelope server cung cấp, không suy người phát từ alias hoặc tag text. */
function resolveSender(context, data) {
  const uuid = data.user_uuid || data.uuid
  // Thiếu hoặc mâu thuẫn UUID server thì bỏ tín hiệu; không suy người phát từ tên hiển thị hay nội
  // dung tag.
  if (!uuid || (data.user_uuid && data.uuid && data.user_uuid !== data.uuid)) return null
  if (uuid === context.authService.getCurrentUserUuid()) return null // Echo của chính Web không cấp lại vai trò.
  const contact = context.contactService.findContactByUuid(uuid)
  if (!contact || contact.uuid !== uuid) return null
  const extension = normalizeExtension(contact.number)
  if (!extension) return null
  if (context.contactService.isPagedIdentity(contact))
    return context.contactService.isVerifiedExtensionOwner(contact) ? { uuid, extension } : null
  const owners = readKnownExtensionOwners(context.contactService, extension)
  // Một máy lẻ phải thuộc duy nhất UUID đã xác minh; danh bạ trùng máy lẻ không đủ an toàn để cấp
  // quyền điều khiển.
  if (owners.size !== 1 || !owners.has(uuid)) return null
  return { uuid, extension }
}

/** Tra UUID của tín hiệu nhóm hợp lệ về định dạng khi người phát chưa có trong trang hiện tại. */
async function resolveMissingGroupSender(context, data, call, rosterSequence) {
  const uuid = data.user_uuid || data.uuid
  if (
    !uuid ||
    uuid === context.authService.getCurrentUserUuid() ||
    (data.user_uuid && data.uuid && data.user_uuid !== data.uuid)
  )
    return
  const session = captureSessionContext()
  const generation = context.callService.callGeneration
  const sip = context.callService.getSipSessionId(call.session || call.rawSession)
  try {
    await context.contactService.hydrateContactsByUuid([uuid])
    const candidate = context.contactService.findContactByUuid(uuid)
    if (!candidate?.number) return
    const owner = await context.contactService.getOrLookupContact(candidate.number)
    const current = callState.activeCall || callState.incomingCall
    // Chỉ phát lại trong đúng cuộc gọi. Hàm chính kiểm tra lại vai trò và chống trùng.
    if (
      owner?.uuid === uuid &&
      isSessionContextCurrent(session) &&
      generation === context.callService.callGeneration &&
      (current === call ||
        (sip &&
          sip === context.callService.getSipSessionId(current?.session || current?.rawSession)))
    )
      // Khi phải tra danh bạ, gói Mobile cũ có thể hoàn tất sau khi roster mới hơn đã được áp dụng.
      handleGroupPresenceSignal(context, data, rosterSequence)
  } catch {
    // Không xác minh được người phát thì giữ nguyên quyền và trạng thái cuộc gọi.
  }
}

/**
 * Tách danh sách máy lẻ trong tag presence, chuẩn hóa và loại đầu vào rỗng/sai định dạng/trùng
 * lặp.
 */
function extensions(value) {
  const list = value.split(',').map(normalizeExtension)
  if (list.some((item) => !item || item.includes(':') || item.includes(']') || /\s/.test(item)))
    return null
  return [...new Set(list)]
}

/** Ghi log khi lệnh mời thành viên được ủy quyền từ thành viên nhóm thất bại bất đồng bộ. */
function logDelegatedInviteFailure(error) {
  logger.warn('CALL', 'Không thể thực hiện yêu cầu mời từ thành viên:', error.message)
}

/** Đọc hai danh sách của cùng một bản tin. Mỗi tag phải thuộc đúng máy lẻ đã xác minh. */
function readGroupRoster(tags, senderExtension) {
  const roster = {}
  for (const [, kind, payload] of tags) {
    const [host, csv, ...extra] = payload.split(':')
    const members = csv && extensions(csv)
    // Một host không thể có hai danh sách cùng loại trong một bản tin.
    if (roster[kind] || extra.length || host !== senderExtension || !members?.includes(host))
      return null
    roster[kind] = members
  }
  if (roster.GROUP && roster.RINGING_GROUP) {
    /** Chỉ chấp nhận danh sách mời nếu nó chứa toàn bộ người đã vào hội nghị. */
    function isMissingFromRinging(extension) {
      return !roster.RINGING_GROUP.includes(extension)
    }
    if (roster.GROUP.some(isMissingFromRinging)) return null
  }
  return roster
}

/** Lưu các avatar xem trước, bỏ máy đang nhận và chủ phòng vì modal đã có ảnh chủ phòng. */
function setIncomingGroupPreview(call, participants, myExtension) {
  const callerExtension = normalizeExtension(call.number || call.extension)
  /** Chỉ giữ người sẽ xuất hiện bên cạnh avatar lớn của người gọi. */
  function isOtherInvitee(extension) {
    return extension !== myExtension && extension !== callerExtension
  }
  call.isGroupInvitation = true
  call.incomingGroupExtensions = participants.filter(isOtherInvitee)
}

/** Bỏ phần xem trước của lời mời vừa bị rút, trong lúc SIP tự xử lý nhánh đổ chuông. */
function clearIncomingGroupPreview(call) {
  call.isGroupInvitation = false
  call.incomingGroupExtensions = []
  call.groupPreviewFromCache = false
}

/** Bắt lại lời mời nếu Presence đến trước SIP; bản tin đã lưu chỉ được dùng cho màn nhận. */
export function restoreIncomingGroupInvitation(context) {
  const call = callState.incomingCall
  const uuid = call?.peerUuid
  // Chỉ dùng tín hiệu sát thời điểm đổ chuông để tránh dùng lại lời mời của cuộc gọi trước.
  if (!uuid) return
  const data = context.contactService.getRecentContactPresence(uuid, 3000)
  const sender = data && resolveSender(context, data)
  if (sender?.extension !== normalizeExtension(call.number) || typeof data?.status !== 'string')
    return
  const tags = [...data.status.matchAll(/\[(GROUP|RINGING_GROUP):([^\]]+)\]/g)]
  const roster = readGroupRoster(tags, sender.extension)
  const me = context.authService.getCurrentExtension()
  // Dùng cùng bộ kiểm tra revision với WebSocket để bản tin cũ đến sau SIP không làm mất avatar.
  if (roster?.RINGING_GROUP?.includes(me) && !roster.GROUP?.includes(me))
    applyGroupRoster(context, data.status, tags, sender, call, 'cache')
}

/** Lấy Presence mới từ Chatd khi SIP hoặc thao tác nghe máy có thể đã đi trước WebSocket. */
export async function refreshIncomingGroupInvitation(context, call, signal) {
  const { authService, callService, contactService, groupCallService: group } = context
  const session = captureSessionContext()
  const generation = callService.callGeneration
  const peer = normalizeExtension(call.number || call.extension)
  const host = group.state.groupHostExtension || peer
  const rosterVersion = group._groupRosterVersion

  /** Chỉ cập nhật nhánh còn hiển thị trong phiên cũ, vì REST có thể trả về sau khi đã nghe/cúp. */
  function isCurrentCall() {
    return (
      !signal.aborted &&
      isSessionContextCurrent(session) &&
      generation === callService.callGeneration &&
      call === (callState.activeCall || callState.incomingCall)
    )
  }

  if (!host || !authService.isAuthenticated() || !isCurrentCall()) return false
  const knownHost = contactService.findContactByExtension(host)
  let sender = knownHost && resolveSender(context, { uuid: knownHost.uuid })
  if (!sender) {
    const verifiedHost = await contactService.getOrLookupContact(host)
    sender = verifiedHost && resolveSender(context, { uuid: verifiedHost.uuid })
  }
  // Máy lẻ có thể vừa được cấp cho UUID khác. Chỉ hỏi Presence của người gọi đã xác minh.
  if (
    !isCurrentCall() ||
    sender?.extension !== host ||
    (host === peer && call.peerUuid && call.peerUuid !== sender.uuid)
  )
    return false

  const hostSequence = group._groupRosterSocketByUuid.get(sender.uuid)
  const data = await contactService.readContactPresence(sender.uuid, signal)
  // Cả Mobile (không có revision) và Web đều không được ghi đè gói đã nhận trong lúc chờ REST.
  if (!isCurrentCall()) return false
  if (group._groupRosterVersion !== rosterVersion)
    return call === callState.incomingCall || group.state.isGroupCall
  if (group._groupRosterSocketByUuid.get(sender.uuid) !== hostSequence) return false
  if (typeof data?.status !== 'string' || resolveSender(context, data)?.uuid !== sender.uuid)
    return false
  const tags = [...data.status.matchAll(/\[(GROUP|RINGING_GROUP):([^\]]+)\]/g)]
  // Cache sát nhau vẫn có thể chứa lời mời của cuộc trước. Chỉ gỡ phần xem trước tạm từ cache
  // khi GET xác nhận host hiện không phát roster mời.
  if (
    call === callState.incomingCall &&
    call.groupPreviewFromCache &&
    !data.status.includes('[RINGING_GROUP:')
  ) {
    clearIncomingGroupPreview(call)
    return false
  }
  return applyGroupRoster(context, data.status, tags, sender, call, 'rest')
}

/** Áp dụng xác nhận nhóm hoặc chỉ gắn nhãn lời mời, tùy thành viên đã ghép vào hội nghị hay chưa. */
function applyGroupRoster(context, status, tags, sender, call, source = 'socket') {
  const group = context.groupCallService
  const state = group.state
  const me = context.authService.getCurrentExtension()
  const peer = normalizeExtension(call.number || call.extension)
  const isIncoming = call === callState.incomingCall
  const expectedHost = state.groupHostExtension || peer
  // Chỉ người gọi ban đầu được phát snapshot cho phiên nhận cuộc gọi này.
  if (
    state.isGroupHost ||
    sender.extension !== expectedHost ||
    (call.peerUuid && peer === sender.extension && call.peerUuid !== sender.uuid) ||
    (!state.groupHostExtension && !isIncoming && call.direction !== 'inbound')
  )
    return false

  const roster = readGroupRoster(tags, sender.extension)
  // Khi đổ chuông hoặc phục hồi qua REST, GROUP cũ không đủ để nhận diện/hủy lời mời.
  if (!roster || ((isIncoming || source === 'rest') && !roster.RINGING_GROUP)) return false
  const participants = roster.RINGING_GROUP || roster.GROUP
  if (!participants) return false
  const includesMe = participants.includes(me)
  // Nếu host rút lời mời, giữ revision mới để gói cũ không hiện lại các avatar vừa bị gỡ.
  if (!includesMe && !(isIncoming && call.isGroupInvitation)) return false

  // Mobile dùng hai tag danh sách. Snapshot Web có thêm mã nhóm, revision và ACK yêu cầu đồng bộ.
  const snapshots = [...status.matchAll(/\[GROUP_STATE:([^\]]+)\]/g)]
  const replacesCachedSnapshot = source === 'rest' && group._groupSnapshotFromCache && includesMe
  let connected = roster.GROUP || []
  if (status.includes('[GROUP_STATE:') && snapshots.length !== 1) return false
  if (snapshots.length === 1) {
    const [groupId, revisionText, connectedCsv, acknowledgement, ...unknown] =
      snapshots[0][1].split(':')
    const revision = Number(revisionText)
    connected = connectedCsv && extensions(connectedCsv)
    /** Chặn snapshot chứa máy chưa được host mời hoặc khác danh sách GROUP đã công bố. */
    function isUnexpectedMember(extension) {
      return (
        !participants.includes(extension) ||
        (roster.RINGING_GROUP && roster.GROUP && !roster.GROUP.includes(extension))
      )
    }
    if (
      unknown.length ||
      !/^[A-Za-z0-9_-]{1,64}$/.test(groupId) ||
      !/^\d+$/.test(revisionText) ||
      !Number.isSafeInteger(revision) ||
      revision < 1 ||
      !connected?.includes(sender.extension) ||
      connected.some(isUnexpectedMember) ||
      (roster.RINGING_GROUP && roster.GROUP && connected.length !== roster.GROUP.length) ||
      (acknowledgement !== undefined && !/^[A-Za-z0-9_-]{1,80}$/.test(acknowledgement))
    )
      return false
    const freshReply = acknowledgement && group._groupSyncRequestIds.has(acknowledgement)
    // Cache vừa đọc lúc INVITE có thể là phòng trước của cùng host. Chỉ REST trực tiếp hoặc ACK
    // đồng bộ mới được thay ID đã lấy từ cache.
    if (
      group._groupSnapshotId &&
      group._groupSnapshotId !== groupId &&
      !freshReply &&
      !replacesCachedSnapshot
    )
      return false
    if (group._groupSnapshotId === groupId && revision <= group._groupSnapshotRevision) {
      if (
        revision === group._groupSnapshotRevision &&
        source !== 'cache' &&
        group._groupSnapshotFromCache
      ) {
        group._groupSnapshotFromCache = false
        if (isIncoming) call.groupPreviewFromCache = false
        group._groupRosterVersion++
      }
      return isIncoming && includesMe
    }
    group._groupSnapshotId = groupId
    group._groupSnapshotRevision = revision
    group._groupSnapshotFromCache = source === 'cache'
    if (freshReply) group._groupSyncRequestIds.delete(acknowledgement)
  } else if (group._groupSnapshotId) {
    if (!replacesCachedSnapshot) return false
    group._groupSnapshotId = ''
    group._groupSnapshotRevision = 0
    group._groupSnapshotFromCache = false
  }
  group._groupRosterVersion++
  if (source === 'rest') group._lastAppliedRosterSocketSequence = group._groupRosterSocketSequence

  // Máy đang đổ chuông nhận danh sách mới từ cùng host cả khi người khác được mời hoặc hủy mời.
  if (isIncoming) {
    if (includesMe) {
      setIncomingGroupPreview(call, participants, me)
      call.groupPreviewFromCache = source === 'cache'
    } else clearIncomingGroupPreview(call)
    return true
  }
  // Cặp A/B đang nói chuyện vẫn là 1–1, kể cả khi RINGING_GROUP đã có C/D.
  const isReady =
    roster.GROUP &&
    connected.includes(me) &&
    (state.isGroupCall || !roster.RINGING_GROUP || connected.length >= 3)
  if (!isReady) {
    if (!state.isGroupCall && connected.includes(me)) {
      /** Tính pending từ cùng bản tin để cập nhật nhãn chờ ngay cả khi A/B vẫn ở màn 1–1. */
      function isPending(extension) {
        return !connected.includes(extension)
      }
      call.groupPendingExtensions = participants.filter(isPending)
    }
    return false
  }
  state.isGroupCall = true
  state.isGroupHost = false
  state.groupHostExtension = sender.extension
  state.groupParticipantExtensions = participants
  state.groupConnectedExtensions = connected
  group._syncGroupDisplayState()
  return true
}

/**
 * Ràng buộc group signal với người phát và peer/nhóm đang hoạt động; không tự nhận chuyển quyền
 * host.
 */
function handleGroupPresenceSignal(context, data, replaySequence) {
  if (!context.authService.isAuthenticated()) return
  const currentCall = callState.activeCall || callState.incomingCall
  if (!currentCall || !context.callService.hasActiveCall() || typeof data.status !== 'string')
    return
  const rosterTags = [...data.status.matchAll(/\[(GROUP|RINGING_GROUP):([^\]]+)\]/g)]
  const matches = [...data.status.matchAll(/\[(GROUP_SYNC|ADD_REQ|NOTICE|LEFT):([^\]]+)\]/g)]
  // State có thể kèm NOTICE, còn lệnh điều khiển phải đứng riêng để giữ ràng buộc vai trò.
  const hasRoster = rosterTags.length > 0
  const group = context.groupCallService
  let rosterSequence = replaySequence
  if (hasRoster) {
    if (
      rosterTags.length > 2 ||
      matches.length > 1 ||
      (matches.length && matches[0][1] !== 'NOTICE')
    )
      return
    // Ghi nhận thứ tự từ socket trước khi tra định danh, vì hai lượt tra có thể hoàn tất ngược nhau.
    if (rosterSequence === undefined) {
      rosterSequence = ++group._groupRosterSocketSequence
      const uuid = data.user_uuid || data.uuid
      if (uuid && (!data.user_uuid || !data.uuid || data.user_uuid === data.uuid))
        group._groupRosterSocketByUuid.set(uuid, rosterSequence)
    }
  } else if (matches.length !== 1) return
  const sender = resolveSender(context, data)
  if (!sender) {
    const uuid = data.user_uuid || data.uuid
    const cached = context.contactService.findContactByUuid(uuid)
    if (replaySequence === undefined && (!cached || context.contactService.isPagedIdentity(cached)))
      void resolveMissingGroupSender(context, data, currentCall, rosterSequence ?? 0)
    return
  }
  if (hasRoster) {
    const rosterArrivedLate =
      rosterSequence < group._lastAppliedRosterSocketSequence &&
      !data.status.includes('[GROUP_STATE:')
    if (!rosterArrivedLate) {
      const appliedVersion = group._groupRosterVersion
      applyGroupRoster(context, data.status, rosterTags, sender, currentCall)
      if (appliedVersion !== group._groupRosterVersion)
        group._lastAppliedRosterSocketSequence = Math.max(
          rosterSequence,
          group._lastAppliedRosterSocketSequence,
        )
    }
    if (!matches.length) return
  }
  const [, kind, payload] = matches[0]
  const state = group.state
  const me = context.authService.getCurrentExtension()
  const peer = normalizeExtension(currentCall.number || currentCall.extension)
  const host = state.groupHostExtension
  const established = state.isGroupCall && Boolean(host)
  const member = established && state.groupParticipantExtensions.includes(sender.extension)

  if (kind === 'GROUP_SYNC') {
    // Người vừa nhận SIP incoming có thể đã lỡ GROUP gửi trước đó; chỉ host trả lời thành viên đã mời.
    const [requestId, targetHost, ...extra] = payload.split(':')
    if (
      !member ||
      !state.isGroupHost ||
      host !== me ||
      targetHost !== me ||
      extra.length ||
      !/^[A-Za-z0-9_-]{1,80}$/.test(requestId)
    )
      return
    const key = sender.uuid + ':' + requestId
    if (group._processedGroupSyncIds.has(key)) return
    group._processedGroupSyncIds.add(key)
    group.broadcastGroupStateViaPresence(requestId)
    return
  }
  // B đang nhận cuộc gọi của A được yêu cầu A nâng lên nhóm, dù GROUP chưa được tạo.
  const initialPeerRequest =
    !state.isGroupCall &&
    currentCall.direction === 'outbound' &&
    currentCall.status === 'connected' &&
    currentCall.peerConfirmed === true &&
    peer === sender.extension
  if (!member && !(kind === 'ADD_REQ' && initialPeerRequest)) return
  if (kind === 'LEFT') {
    if (payload !== sender.extension || payload === me) return
    group.handleParticipantLeftGroupCall(sender.extension)
    return
  }
  if (kind === 'ADD_REQ') {
    if (!initialPeerRequest && (!state.isGroupHost || host !== me)) return
    // ACK SIP có thể thuộc nhánh phát thông báo, nên chỉ nhận yêu cầu từ người đã xác nhận.
    const connectedMember =
      initialPeerRequest || state.groupConnectedExtensions.includes(sender.extension)
    if (!connectedMember) return
    const parts = payload.split(':')
    if (parts.length !== 2 && parts.length !== 3) return
    const [requestId, targetHost, csv] = parts.length === 3 ? parts : ['', ...parts]
    const requested = extensions(csv)
    if (targetHost !== me || !requested) return

    /** Loại chính mình, peer đang gọi và người đã có trong danh sách nhóm trước khi mời thêm. */
    function isNewInviteTarget(extension) {
      return (
        extension !== me &&
        extension !== peer &&
        !state.groupParticipantExtensions.includes(extension)
      )
    }

    const targets = requested.filter(isNewInviteTarget)
    if (!targets.length) return
    // Android cũ không có request ID: giới hạn một nội dung yêu cầu/người phát trong cuộc gọi hiện tại.
    const key = sender.uuid + ':' + (requestId || csv)
    if (group._processedAddReqIds.has(key)) return
    group._processedAddReqIds.add(key)
    Promise.resolve(group.addParticipantsToGroupCall(targets)).catch(logDelegatedInviteFailure)
    return
  }
  if (kind === 'NOTICE') {
    const [noticeId, declaredHost, ...message] = payload.split(':')
    if (
      state.isGroupHost ||
      sender.extension !== host ||
      declaredHost !== host ||
      !noticeId ||
      !message.length
    )
      return
    const key = sender.uuid + ':' + noticeId
    if (group._processedNoticeIds.has(key)) return
    group._processedNoticeIds.add(key)
    /** Tra tên theo cache của người nhận sau khi đã xác nhận NOTICE đến từ chủ phòng. */
    function getParticipantLabel(extension) {
      return group.getParticipantLabel(extension)
    }
    window.dispatchEvent(
      new CustomEvent('app-toast', {
        detail: {
          message: '🔔 ' + localizeGroupNotice(message.join(':'), getParticipantLabel),
          type: 'warning',
        },
      }),
    )
  }
}

/** Không dùng một event hội nghị bất kỳ để kết thúc cuộc gọi hiện tại. */
function handleConferenceEvent(context, name, data) {
  const group = context.groupCallService.state
  if (!group.isGroupCall || !context.callService.hasActiveCall()) return
  const conferenceId =
    data?.conference_id ||
    data?.conference_uuid ||
    (name === 'adhoc_conference_deleted' ? data?.id : '')
  if (!conferenceId) return
  if (name === 'adhoc_conference_participant_left' || name === 'conference_user_participant_left') {
    // Chỉ gỡ theo call_id của đúng hội nghị; không đoán từ participant_id/id.
    if (
      group.isGroupHost &&
      group.activeAdhocConferenceId &&
      String(conferenceId) === String(group.activeAdhocConferenceId) &&
      data.call_id != null
    )
      context.groupCallService.handleParticipantLeftGroupCall(String(data.call_id))
    return
  }
  if (
    name === 'adhoc_conference_participant_joined' ||
    name === 'conference_user_participant_joined'
  ) {
    const callId =
      context.callService.currentCallSession?.callId || callState.activeCall?.session?.callId
    // Đối chiếu ID nhánh/hội nghị hiện tại; không dùng sự kiện hoặc kết quả của cuộc gọi khác để
    // đổi state.
    if (
      callId &&
      data.call_id &&
      String(callId) === String(data.call_id) &&
      (!group.activeAdhocConferenceId ||
        String(group.activeAdhocConferenceId) === String(conferenceId))
    )
      group.activeAdhocConferenceId = String(conferenceId)
  }
  // Đối chiếu ID nhánh/hội nghị hiện tại; không dùng sự kiện hoặc kết quả của cuộc gọi khác để đổi
  // state.
  if (
    name === 'adhoc_conference_deleted' &&
    !group.isGroupHost &&
    group.activeAdhocConferenceId &&
    String(group.activeAdhocConferenceId) === String(conferenceId)
  )
    context.callService.hangupCurrentCall()
}
