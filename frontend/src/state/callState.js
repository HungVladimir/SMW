import { reactive, shallowReactive } from 'vue'

/** Nguồn state cuộc gọi Web dùng chung; component đọc state và gửi lệnh qua controller. */
export const callState = reactive({
  isRegistered: false,
  dialing: false,
  activeCall: null,
  incomingCall: null,
})

/** Tạo state hội nghị; Map dùng shallowReactive để tránh bọc sâu SIP session của SDK. */
export function createGroupCallState() {
  return shallowReactive({
    activeAdhocConferenceId: '',
    conferenceConfirmed: false,
    isGroupCall: false,
    isGroupHost: false,
    groupHostExtension: '',
    groupParticipantExtensions: [],
    groupConnectedExtensions: [],
    groupPendingExtensions: [],
    extensionToWazoCallIdMap: new Map(),
    mergedCallIds: new Set(),
    secondaryCallSessions: shallowReactive(new Map()),
  })
}
