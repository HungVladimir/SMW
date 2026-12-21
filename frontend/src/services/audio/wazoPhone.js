import { localizedError, t, translateError } from '@/i18n/index.js'
import { logger } from '../common/loggerService.js'

const MAX_CALL_OUTPUT_VOLUME = 1

/** Trình duyệt dùng chuỗi rỗng để chọn đầu ra mặc định của hệ thống. */
function normalizeSpeakerId(deviceId) {
  return deviceId && deviceId !== 'default' ? deviceId : ''
}

const SPEAKER_INCIDENT_CODES = {
  'settingsUi.speakerPermissionDenied': 'SPEAKER_PERMISSION',
  'settingsUi.speakerSelectionUnsupported': 'SPEAKER_UNSUPPORTED',
}

/** Hiện lý do chuyển loa ngay trên Web vì lỗi phát âm thanh xảy ra ở trình duyệt. */
export function notifyDefaultSpeaker(error) {
  window.dispatchEvent(
    new CustomEvent('smartcall-client-incident', {
      detail: { code: SPEAKER_INCIDENT_CODES[error?.messageKey] || 'SPEAKER_UNAVAILABLE' },
    }),
  )
  window.dispatchEvent(
    new CustomEvent('app-toast', {
      detail: {
        type: 'warning',
        message: t('settingsUi.speakerDefaultFallback', { reason: translateError(error) }),
      },
    }),
  )
}

/** Cô lập thiết bị, luồng audio và cách khắc phục auto-hold của SDK. */
export class PhoneAdapter {
  /**
   * Giữ SDK và hàm kiểm tra có cuộc gọi, phục vụ đổi thiết bị/phát stream mà không giữ state cuộc
   * gọi riêng.
   */
  constructor({ sdk, isCallActive }) {
    this.sdk = sdk
    this.isCallActive = isCallActive
    this.activeSpeakerId = ''
  }

  /** Dùng cùng thiết bị ghi âm và đề nghị trình duyệt tự cân mức mic khi kiểm tra và gọi. */
  getCallMediaConstraints(microphoneId) {
    const mic = microphoneId || localStorage.getItem('smartcall_selected_mic') || 'default'
    const audio = { autoGainControl: true }
    if (mic !== 'default') audio.deviceId = { exact: mic }
    return { audio, video: false }
  }

  /** Thử mở mic thực tế trước khi nghe máy và trả thiết bị ngay để SDK có thể mở lại. */
  async checkMicrophone() {
    const mediaDevices = globalThis.navigator?.mediaDevices
    if (!mediaDevices?.getUserMedia) {
      throw new DOMException('Microphone API unavailable', 'NotSupportedError')
    }
    const stream = await mediaDevices.getUserMedia(this.getCallMediaConstraints())
    for (const track of stream.getTracks()) track.stop()
  }

  /** Định tuyến một phần tử audio và trả mã lỗi dễ hiểu nếu trình duyệt từ chối. */
  async setAudioOutput(audio, speakerId) {
    const sinkId = normalizeSpeakerId(speakerId)
    if (typeof audio.setSinkId !== 'function') {
      if (sinkId) throw localizedError('settingsUi.speakerSelectionUnsupported')
      return
    }
    if (audio.sinkId === sinkId) return
    try {
      await audio.setSinkId(sinkId)
    } catch (error) {
      if (error?.name === 'NotAllowedError') {
        throw localizedError('settingsUi.speakerPermissionDenied')
      }
      throw localizedError('settingsUi.speakerUnavailable')
    }
  }

  /** Xác minh loa đã lưu trước khi tạo phần tử phát của SDK, kể cả khi chưa có cuộc gọi. */
  async resolveStartupSpeaker() {
    const speakerId = normalizeSpeakerId(localStorage.getItem('smartcall_selected_speaker'))
    try {
      if (speakerId) await this.setAudioOutput(document.createElement('audio'), speakerId)
      return { speakerId }
    } catch (error) {
      return { speakerId: '', error }
    }
  }

  /** Đặt mức phát tối đa của trình duyệt và thử loa mặc định nếu thiết bị đã chọn gặp lỗi. */
  async applyStartupSpeaker({ speakerId, error: probeError }) {
    const phone = this.sdk.Phone?.phone
    try {
      phone?.changeAudioVolume?.(MAX_CALL_OUTPUT_VOLUME)
      await this.routeCallAudio(speakerId)
      return probeError
    } catch (error) {
      // Loa có thể bị rút giữa lúc kiểm tra và lúc SDK chuẩn bị đầu ra. Không đổi loa của phiên mới.
      if (speakerId && phone === this.sdk.Phone?.phone) {
        try {
          await this.routeCallAudio('')
          return error
        } catch (fallbackError) {
          logger.warn('AUDIO', 'Không áp dụng được loa mặc định khi kết nối thoại:', fallbackError)
        }
      } else {
        logger.warn('AUDIO', 'Không áp dụng được đầu ra khi kết nối thoại:', error)
      }
      return null
    }
  }

  /** Đồng bộ đầu ra của các cuộc gọi kế tiếp, các thẻ của SDK và luồng phát dự phòng đang có. */
  async routeCallAudio(speakerId) {
    const phone = this.sdk.Phone?.phone
    const sdkAudio = Object.values(phone?.client?.audioElements || {})
    // SDK gọi setSinkId trực tiếp trên mọi thẻ. Trình duyệt thiếu API này đã dùng loa hệ thống.
    if (speakerId || !sdkAudio.length || globalThis.HTMLMediaElement?.prototype.setSinkId) {
      await phone?.changeAudioDevice?.(speakerId)
    }
    if (phone !== this.sdk.Phone?.phone) return
    // SDK tự bỏ qua lỗi của từng thẻ audio; đọc lại đầu ra và áp dụng trực tiếp nếu thẻ chưa đổi.
    for (const audio of sdkAudio) {
      await this.setAudioOutput(audio, speakerId)
      if (phone !== this.sdk.Phone?.phone) return
    }
    const fallbackAudio = document.getElementById('wazo-remote-audio')
    if (fallbackAudio) await this.setAudioOutput(fallbackAudio, speakerId)
    if (phone === this.sdk.Phone?.phone) this.activeSpeakerId = speakerId
  }

  /** Kiểm tra loa trước khi đổi cấu hình và khôi phục đầu ra cũ nếu đổi dở giữa các thẻ audio. */
  async applyAudioDevices({ microphoneId, speakerId } = {}) {
    const mic = microphoneId || localStorage.getItem('smartcall_selected_mic') || 'default'
    const speaker = normalizeSpeakerId(
      speakerId ?? localStorage.getItem('smartcall_selected_speaker'),
    )
    if (speaker) await this.setAudioOutput(document.createElement('audio'), speaker)
    const previousSpeaker = this.activeSpeakerId
    try {
      await this.routeCallAudio(speaker)
      const phone = this.sdk.Phone?.phone
      phone?.setMediaConstraints?.(this.getCallMediaConstraints(mic))
      if (phone && this.isCallActive()) await phone.changeAudioInputDevice?.(mic)
    } catch (error) {
      try {
        await this.routeCallAudio(previousSpeaker)
      } catch (restoreError) {
        logger.warn('AUDIO', 'Không khôi phục được đầu ra âm thanh trước đó:', restoreError)
      }
      throw error
    }
  }

  /** Phát ba nốt thử trên một thẻ audio được định tuyến giống tiếng cuộc gọi. */
  async testSpeaker(speakerId, signal) {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext
    if (!AudioContextClass) throw localizedError('settingsUi.speakerTestFailed')
    if (signal?.aborted) return false
    const context = new AudioContextClass()
    const audio = document.createElement('audio')
    let stream
    let stopped = false

    /** Ghi lỗi giải phóng AudioContext cục bộ mà không tạo lỗi Promise sau khi đóng modal. */
    function logSpeakerTestCleanupError(error) {
      logger.warn('AUDIO', 'Không thể giải phóng thiết bị thử loa:', error)
    }

    /** Giải phóng thẻ, track và AudioContext khi phát xong hoặc hộp cài đặt đóng. */
    function stopSpeakerTest() {
      if (stopped) return
      stopped = true
      signal?.removeEventListener('abort', stopSpeakerTest)
      audio.pause()
      audio.srcObject = null
      for (const track of stream?.getTracks() || []) track.stop()
      if (context.state !== 'closed') {
        void context.close().catch(logSpeakerTestCleanupError)
      }
    }

    signal?.addEventListener('abort', stopSpeakerTest, { once: true })
    try {
      const output = context.createMediaStreamDestination()
      stream = output.stream
      await this.setAudioOutput(audio, speakerId)
      // Nếu modal đã đóng trong lúc trình duyệt chọn thiết bị thì không phát kết quả cũ.
      if (signal?.aborted) return false
      audio.srcObject = stream
      const notes = [523.25, 659.25, 783.99]
      // Lập lịch trước khi chờ play() vì trình duyệt có thể đợi stream bắt đầu có dữ liệu.
      const start = context.currentTime + 0.05
      for (const [index, frequency] of notes.entries()) {
        const oscillator = context.createOscillator()
        const gain = context.createGain()
        const time = start + index * 0.16
        oscillator.frequency.setValueAtTime(frequency, time)
        gain.gain.setValueAtTime(0.2, time)
        gain.gain.exponentialRampToValueAtTime(0.001, time + 0.28)
        oscillator.connect(gain)
        gain.connect(output)
        if (index === notes.length - 1) oscillator.onended = stopSpeakerTest
        oscillator.start(time)
        oscillator.stop(time + 0.28)
      }
      await Promise.all([context.resume(), audio.play()])
      return !signal?.aborted
    } catch (error) {
      stopSpeakerTest()
      if (signal?.aborted) return false
      throw error
    }
  }

  /** Bịt tiếng nhánh mời ngay khi SDK tạo thẻ audio, trước khi SDK gắn early media hoặc stream đã trả lời. */
  guardGroupInviteAudio(shouldMuteSipAudio) {
    const client = this.sdk.Phone?.phone?.client
    if (!client?.createAudioElementFor || this.guardedAudioClient === client) return
    this.guardedAudioClient = client
    const createAudioElement = client.createAudioElementFor.bind(client)
    /** Giữ nhánh chờ ở trạng thái muted kể cả khi tạo audio phải đợi chọn thiết bị đầu ra. */
    async function createGuardedAudioElement(sipId) {
      const startedMuted = shouldMuteSipAudio(sipId)
      const audio = await createAudioElement(sipId)
      if (shouldMuteSipAudio(sipId, startedMuted)) audio.muted = true
      return audio
    }
    client.createAudioElementFor = createGuardedAudioElement
  }

  /** Chỉ mở tiếng thẻ SDK của nhánh đã xác minh, để SDK tiếp tục sở hữu phần tử và cleanup. */
  allowGroupInviteAudio(sipId) {
    const audio = this.sdk.Phone?.phone?.client?.audioElements?.[sipId]
    if (!audio) return false
    audio.muted = false
    return true
  }

  /** Tắt thẻ SDK của nhánh cũ khi chuyển đường nghe sang nhánh chính hoặc hội nghị khác. */
  muteGroupInviteAudio(sipId) {
    const audio = this.sdk.Phone?.phone?.client?.audioElements?.[sipId]
    if (audio) audio.muted = true
  }

  /** Giới hạn can thiệp auto-hold trong adapter để có thể kiểm tra lại khi nâng SDK. */
  disableSdkAutomaticHold() {
    try {
      if (this.sdk.Phone) {
        this.sdk.Phone.hold = () => Promise.resolve()
        this.sdk.Phone.unhold = () => Promise.resolve()
        this.sdk.Phone.resume = () => Promise.resolve()
      }

      const phoneInstance = this.sdk.Phone?.phone
      const WebRTCPhoneClass = phoneInstance?.constructor
      if (WebRTCPhoneClass && WebRTCPhoneClass.prototype) {
        WebRTCPhoneClass.prototype.holdSipSession = async function () {
          logger.info(
            'CALL',
            '🛡️ Đã chặn lệnh holdSipSession tự động từ SDK (triệt tiêu Hold & Music On Hold)',
          )
          return Promise.resolve()
        }
        WebRTCPhoneClass.prototype.hold = function () {
          return Promise.resolve()
        }
        WebRTCPhoneClass.prototype.unholdSipSession = async function () {
          return Promise.resolve()
        }
        WebRTCPhoneClass.prototype.unhold = function () {
          return Promise.resolve()
        }
      }

      if (phoneInstance) {
        phoneInstance.holdSipSession = async function () {
          logger.info(
            'CALL',
            '🛡️ Đã chặn lệnh holdSipSession trên instance (triệt tiêu Hold & Music On Hold)',
          )
          return Promise.resolve()
        }
        phoneInstance.hold = () => Promise.resolve()
        phoneInstance.unhold = () => Promise.resolve()
      }
    } catch (err) {
      logger.warn('CALL', 'Không thể cấu hình triệt tiêu SDK auto-hold:', err)
    }
  }

  /** Phát remote MediaStream qua phần tử audio dự phòng của Web. */
  async playCallAudio(stream) {
    let audioElement = document.getElementById('wazo-remote-audio')
    if (!audioElement) {
      audioElement = document.createElement('audio')
      audioElement.id = 'wazo-remote-audio'
      document.body.appendChild(audioElement)
    }
    audioElement.autoplay = false
    audioElement.volume = MAX_CALL_OUTPUT_VOLUME
    const speaker = this.activeSpeakerId
    audioElement.srcObject = stream
    try {
      await this.setAudioOutput(audioElement, speaker)
    } catch (error) {
      // Thiết bị cũng có thể biến mất sau khi kết nối SDK. Chỉ chuyển đầu ra của luồng còn sống.
      if (audioElement.srcObject !== stream || speaker !== this.activeSpeakerId) return
      try {
        await this.routeCallAudio('')
      } catch (fallbackError) {
        logger.warn('AUDIO', 'Không thể chuyển cuộc gọi sang loa mặc định:', fallbackError)
        // SDK lỗi đổi loa vẫn có thể phát qua thẻ dự phòng đang hoạt động.
        if (audioElement.srcObject !== stream) return
        try {
          await this.setAudioOutput(audioElement, '')
        } catch (audioError) {
          logger.warn('AUDIO', 'Không thể dùng loa mặc định cho thẻ dự phòng:', audioError)
          return
        }
      }
      if (audioElement.srcObject === stream) notifyDefaultSpeaker(error)
    }
    // Đợi đầu ra được xác nhận mới phát. Không bật lại audio khi cuộc gọi đã kết thúc.
    if (audioElement.srcObject !== stream) return
    try {
      await audioElement.play()
    } catch (error) {
      if (audioElement.srcObject === stream && error?.name !== 'AbortError') {
        window.dispatchEvent(
          new CustomEvent('smartcall-client-incident', {
            detail: { code: 'WEBRTC_AUDIO_FAILED' },
          }),
        )
      }
      logger.warn('AUDIO', 'Không phát được luồng âm thanh cuộc gọi:', error)
    }
  }

  /** Dừng phần tử audio dự phòng và gỡ MediaStream đang gắn. */
  stopCallAudio() {
    const audioElement = document.getElementById('wazo-remote-audio')
    if (audioElement) {
      audioElement.pause()
      audioElement.srcObject = null
    }
  }
}
