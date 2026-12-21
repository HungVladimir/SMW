<template>
  <div v-if="isOpen" class="modal-overlay" @click.self="$emit('close')">
    <div class="modal-card modal-card-lg" role="dialog" aria-labelledby="settings-dialog-title">
      <div class="modal-head">
        <div class="head-title">
          <h2 id="settings-dialog-title">{{ t('settingsUi.modalTitle') }}</h2>
          <small>{{ t('brand.settingsVersion') }}</small>
        </div>
        <button
          type="button"
          class="btn-close"
          :aria-label="t('settingsUi.closeDialog')"
          @click="$emit('close')"
        >
          <UiIcon name="close" />
        </button>
      </div>

      <!-- Âm thanh & WebRTC (Thiết bị thật từ máy tính) -->
      <div class="st-panel">
        <div class="st-panel-title">
          <UiIcon name="microphone" />
          <span>{{ t('settingsUi.audio') }}</span>
        </div>

        <div class="st-field-group">
          <label class="st-label" for="settings-microphone">{{
            t('settingsUi.microphoneInput')
          }}</label>
          <select
            id="settings-microphone"
            v-model="selectedMic"
            class="st-select"
            @change="restartMicMeter"
          >
            <option v-for="mic in availableMics" :key="mic.deviceId" :value="mic.deviceId">
              {{
                mic.label ||
                t('settingsUi.microphoneFallback', {
                  number: mic.number,
                  device: mic.deviceId.slice(0, 8),
                })
              }}
            </option>
            <option v-if="availableMics.length === 0" value="default">
              {{ t('settingsUi.defaultMicrophone') }}
            </option>
          </select>

          <div class="mic-meter-box">
            <span class="meter-text">{{ t('settingsUi.microphoneMeter') }}</span>
            <div class="mic-meter-bar">
              <div class="mic-meter-fill" :style="{ width: `${micLevel}%` }"></div>
            </div>
            <span class="meter-status" :class="{ active: isVoiceActive }">
              {{ micStatusText }}
            </span>
          </div>
        </div>

        <div class="st-field-group">
          <label class="st-label" for="settings-speaker">{{ t('settingsUi.speakerOutput') }}</label>
          <div class="output-row">
            <select id="settings-speaker" v-model="selectedSpeaker" class="st-select">
              <option value="default">{{ t('settingsUi.defaultSpeaker') }}</option>
              <option v-for="spk in availableSpeakers" :key="spk.deviceId" :value="spk.deviceId">
                {{
                  spk.label ||
                  t('settingsUi.speakerFallback', {
                    number: spk.number,
                    device: spk.deviceId.slice(0, 8),
                  })
                }}
              </option>
            </select>
            <button
              type="button"
              class="btn-test-sound"
              :disabled="testingSpeaker"
              @click="testSound"
            >
              {{ t('settingsUi.testSpeaker') }}
            </button>
          </div>
        </div>

        <div class="st-notifications">
          <div>
            <p class="st-label">{{ t('settingsUi.callNotifications') }}</p>
            <p class="st-notifications-help" role="status">
              {{ t(`settingsUi.callNotificationStatus.${notificationStatus}`) }}
            </p>
          </div>
          <button
            v-if="notificationStatus !== 'blocked' && notificationStatus !== 'unsupported'"
            class="btn-secondary"
            type="button"
            :disabled="notificationRequesting"
            @click="$emit('toggle-notifications')"
          >
            {{
              t(
                notificationStatus === 'on'
                  ? 'settingsUi.disableCallNotifications'
                  : 'settingsUi.enableCallNotifications',
              )
            }}
          </button>
        </div>
      </div>

      <div class="modal-foot">
        <button type="button" class="btn-secondary" @click="$emit('close')">
          {{ t('common.close') }}
        </button>
        <button type="button" class="btn-primary" :disabled="saving" @click="handleSave">
          <LoadingIndicator v-if="saving">{{ t('settingsUi.saving') }}</LoadingIndicator>
          <template v-else><UiIcon name="check" /> {{ t('settingsUi.save') }}</template>
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { t, translateError } from '@/i18n/index.js'
import UiIcon from '@/components/common/UiIcon.vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import { useMicrophoneMeter } from '../../composables/useMicrophoneMeter.js'
import { ref, watch, onMounted, onUnmounted } from 'vue'
import { phoneAdapter } from '@/services/index.js'
import { logger } from '@/services/common/loggerService.js'
import { userSessionState } from '@/state/sessionState.js'
import { captureSessionContext, isSessionContextCurrent } from '@/services/auth/sessionScope.js'

const props = defineProps({
  isOpen: Boolean,
  notificationStatus: { type: String, default: 'unsupported' },
  notificationRequesting: Boolean,
})

const emit = defineEmits(['close', 'toggle-notifications'])

// Danh sách thiết bị thật từ máy tính
const availableMics = ref([])
const availableSpeakers = ref([])
const selectedMic = ref(localStorage.getItem('smartcall_selected_mic') || 'default')
const selectedSpeaker = ref(localStorage.getItem('smartcall_selected_speaker') || 'default')
const saving = ref(false)
const testingSpeaker = ref(false)
let speakerTestController = null

/** Chỉ cho phép VU Meter hoạt động khi modal Cài đặt đang mở. */
function isAudioMeterActive() {
  return props.isOpen
}

/** Đọc ID micro đang được chọn trong form cài đặt để mở đúng thiết bị đo. */
function getSelectedMicrophoneId() {
  return selectedMic.value
}

const { micLevel, isVoiceActive, micStatusText, startMicMeter, stopMicMeter } = useMicrophoneMeter({
  isActive: isAudioMeterActive,
  getMicrophoneId: getSelectedMicrophoneId,
})

/** Dừng track micro tạm thời sau khi xin quyền đọc tên thiết bị âm thanh. */
function stopMediaTrack(track) {
  track.stop()
}

/** Kiểm tra thiết bị MediaDeviceInfo là micro đầu vào. */
function isAudioInputDevice(device) {
  return device.kind === 'audioinput'
}

/** Chuẩn hóa thiết bị micro đầu vào thành mục có ID, tên và số thứ tự để hiển thị trong dropdown. */
function mapMicrophoneDevice(device, index) {
  return {
    deviceId: device.deviceId,
    label: device.label,
    number: index + 1,
  }
}

/** Lấy loa chỉ định được; lựa chọn mặc định đã có một dòng riêng trong form. */
function isAudioOutputDevice(device) {
  return device.kind === 'audiooutput' && Boolean(device.deviceId) && device.deviceId !== 'default'
}

/** Chuẩn hóa thiết bị đầu ra thành mục có ID, tên và số thứ tự để hiển thị trong dropdown. */
function mapSpeakerDevice(device, index) {
  return {
    deviceId: device.deviceId,
    label: device.label,
    number: index + 1,
  }
}

/** Quét danh sách thiết bị micro/loa thật của máy khách và chọn mặc định nếu chưa có cấu hình. */
const loadAudioDevices = async () => {
  if (typeof navigator === 'undefined' || !navigator.mediaDevices?.enumerateDevices) return
  const context = captureSessionContext()

  try {
    // Xin quyền nhẹ để trình duyệt cung cấp nhãn thiết bị đầy đủ (label).
    if (navigator.mediaDevices.getUserMedia) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
        stream.getTracks().forEach(stopMediaTrack)
      } catch {
        // Bỏ qua nếu người dùng từ chối quyền mic; vẫn liệt kê danh sách deviceId hiện có.
      }
    }

    const devices = await navigator.mediaDevices.enumerateDevices()
    if (!props.isOpen || !isSessionContextCurrent(context)) return
    const mics = devices.filter(isAudioInputDevice).map(mapMicrophoneDevice)
    const speakers = devices.filter(isAudioOutputDevice).map(mapSpeakerDevice)

    availableMics.value = mics
    availableSpeakers.value = speakers

    if (mics.length > 0 && (!selectedMic.value || selectedMic.value === 'default')) {
      selectedMic.value = mics[0].deviceId
    }
    if (selectedSpeaker.value !== 'default') {
      /** Chỉ giữ đầu ra đã chọn nếu trình duyệt vẫn liệt kê được đúng thiết bị. */
      function isSelectedSpeaker(speaker) {
        return speaker.deviceId === selectedSpeaker.value
      }
      if (!speakers.some(isSelectedSpeaker)) selectedSpeaker.value = 'default'
    }
  } catch (err) {
    logger.warn('AUDIO', 'Lỗi quét thiết bị âm thanh:', err)
  }
}

/** Nạp lại danh sách thiết bị âm thanh rồi khởi động VU meter kiểm tra micro. */
async function loadAudioDevicesAndStartMeter() {
  await loadAudioDevices()
  await startMicMeter()
}

/** Khởi động lại phép đo VU meter khi đổi thiết bị micro trong dropdown. */
const restartMicMeter = () => startMicMeter()

/** Hủy thử loa và giải phóng mic khi đóng Cài đặt hoặc đổi phiên. */
function stopAudioChecks() {
  speakerTestController?.abort()
  speakerTestController = null
  testingSpeaker.value = false
  stopMicMeter()
}

/** Bật hoặc dừng tài nguyên đo micro mỗi khi modal Cài đặt được mở hoặc đóng. */
function onModalVisibilityChange(isModalOpen) {
  if (isModalOpen) {
    void loadAudioDevicesAndStartMeter()
  } else {
    stopAudioChecks()
  }
}

/** Khởi tạo danh sách thiết bị âm thanh nếu SettingsModal đang mở ngay lúc mount. */
function initSettingsOnMount() {
  if (props.isOpen) {
    void loadAudioDevicesAndStartMeter()
  }
}

watch(() => props.isOpen, onModalVisibilityChange)
watch(() => userSessionState.userUuid, stopAudioChecks)
onMounted(initSettingsOnMount)
onUnmounted(stopAudioChecks)

/** Phát âm thanh kiểm tra trên loa được chọn để người dùng xác nhận thiết bị đầu ra. */
async function testSound() {
  if (testingSpeaker.value) return
  speakerTestController?.abort()
  const controller = new AbortController()
  const context = captureSessionContext()
  speakerTestController = controller
  testingSpeaker.value = true
  try {
    const played = await phoneAdapter.testSpeaker(selectedSpeaker.value, controller.signal)
    if (!played || controller.signal.aborted || !isSessionContextCurrent(context)) return
    window.dispatchEvent(
      new CustomEvent('app-toast', {
        detail: { message: t('settingsUi.playingTone'), type: 'info' },
      }),
    )
  } catch (error) {
    if (controller.signal.aborted || !isSessionContextCurrent(context)) return
    logger.warn('AUDIO', 'Lỗi thử loa:', error)
    window.dispatchEvent(
      new CustomEvent('app-toast', {
        detail: { message: translateError(error, 'settingsUi.speakerTestFailed'), type: 'error' },
      }),
    )
  } finally {
    if (speakerTestController === controller) testingSpeaker.value = false
  }
}

/** Lưu cấu hình thiết bị âm thanh và áp dụng vào WebRTC phone adapter. */
const handleSave = async () => {
  if (saving.value) return
  saving.value = true
  const context = captureSessionContext()
  try {
    await phoneAdapter.applyAudioDevices({
      microphoneId: selectedMic.value,
      speakerId: selectedSpeaker.value,
    })
    if (!isSessionContextCurrent(context)) return
    localStorage.setItem('smartcall_selected_mic', selectedMic.value)
    localStorage.setItem('smartcall_selected_speaker', selectedSpeaker.value)
    stopMicMeter()
    emit('close')
    window.dispatchEvent(
      new CustomEvent('app-toast', {
        detail: { type: 'success', message: t('settingsUi.saved') },
      }),
    )
  } catch (error) {
    logger.error('AUDIO', 'Lưu cấu hình âm thanh thất bại:', error)
    if (isSessionContextCurrent(context))
      window.dispatchEvent(
        new CustomEvent('app-toast', {
          detail: { type: 'error', message: translateError(error, 'settingsUi.saveFailed') },
        }),
      )
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.modal-overlay {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  padding: 12px;
  background: rgb(15 23 42 / 48%);
  z-index: 2000;
  display: flex;
  align-items: center;
  justify-content: center;
}

.modal-card {
  display: flex;
  flex-direction: column;
  max-height: calc(100dvh - 24px);
  border: 1px solid #e2e8f0;
  background: #fff;
  border-radius: 16px;
  overflow: hidden;
  box-shadow: 0 16px 44px rgb(15 23 42 / 24%);
}

.modal-card-lg {
  width: min(600px, 100%);
}

.modal-head {
  flex: none;
  gap: 12px;
  padding: 16px 22px;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.head-title {
  min-width: 0;
  color: #1e293b;
}

.head-title h2 {
  margin: 0;
  font-size: 1rem;
  font-weight: 700;
  overflow-wrap: anywhere;
}

.head-title small {
  display: block;
  margin-top: 2px;
  color: #52647b;
  font-size: 0.8rem;
}

.btn-close {
  display: inline-grid;
  flex: 0 0 36px;
  place-items: center;
  width: 36px;
  height: 36px;
  margin: 0;
  padding: 0;
  border: 0;
  border-radius: 8px;
  background: transparent;
  cursor: pointer;
  font-size: 1.1rem;
  color: #475569;
}

.btn-close:hover {
  background: #e2e8f0;
}

.st-panel {
  min-height: 0;
  padding: 18px 22px;
  overflow-y: auto;
}

.st-panel-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.92rem;
  font-weight: 700;
  color: #1e293b;
  margin-bottom: 16px;
  padding-bottom: 10px;
  border-bottom: 1px solid #e2e8f0;
}

.st-panel-title .ui-icon {
  color: #1d4ed8;
}

.st-notifications {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 16px;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid #e2e8f0;
}

.st-notifications-help {
  max-width: 23rem;
  color: #475569;
  font-size: 0.82rem;
  line-height: 1.4;
}

.st-field-group {
  margin-bottom: 16px;
}

.st-field-group:last-child {
  margin-bottom: 0;
}

.st-label {
  display: block;
  font-size: 0.82rem;
  font-weight: 700;
  color: #334155;
  margin-bottom: 6px;
}

.st-select {
  width: 100%;
  min-width: 0;
  min-height: 40px;
  padding: 8px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  color: #1e293b;
  font-size: 0.9rem;
  background: #fff;
}

.st-select:focus-visible,
.modal-card button:focus-visible {
  outline: 2px solid #327fdb;
  outline-offset: 2px;
}

.output-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
}

.mic-meter-box {
  background: #0f172a;
  border-radius: 8px;
  padding: 10px 12px;
  display: grid;
  grid-template-columns: auto minmax(64px, 1fr) minmax(0, auto);
  align-items: center;
  gap: 8px 10px;
  margin-top: 8px;
}

.meter-text {
  font-size: 0.78rem;
  color: #cbd5e1;
}

.mic-meter-bar {
  height: 8px;
  background: #334155;
  border-radius: 4px;
  overflow: hidden;
}

.mic-meter-fill {
  height: 100%;
  background: linear-gradient(90deg, #22c55e 0%, #eab308 70%, #ef4444 100%);
  border-radius: 4px;
  transition: width 0.08s ease-out;
}

.meter-status {
  display: flex;
  align-items: center;
  gap: 6px;
  justify-self: end;
  color: #cbd5e1;
  font-size: 0.78rem;
  font-weight: 500;
  overflow-wrap: anywhere;
}

.meter-status::before {
  content: '';
  flex: 0 0 7px;
  height: 7px;
  border-radius: 50%;
  background: #94a3b8;
}

.meter-status.active {
  color: #4ade80;
  font-weight: 600;
}

.meter-status.active::before {
  background: #4ade80;
}

.modal-foot {
  flex: none;
  padding: 12px 22px;
  background: #f8fafc;
  border-top: 1px solid #e2e8f0;
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 10px;
}

.btn-primary,
.btn-secondary,
.btn-test-sound {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 40px;
  padding: 7px 14px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #fff;
  color: #334155;
  font: inherit;
  font-size: 0.85rem;
  font-weight: 600;
  cursor: pointer;
}

.btn-secondary:hover,
.btn-test-sound:hover:not(:disabled) {
  background: #f0f6fd;
  border-color: #93baf0;
}

.btn-primary {
  border-color: #1d4ed8;
  background: #1d4ed8;
  color: #fff;
}

.btn-primary:hover:not(:disabled) {
  background: #1e40af;
}

.modal-card button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

@media (max-width: 540px) {
  .modal-head,
  .st-panel,
  .modal-foot {
    padding-inline: 16px;
  }

  .mic-meter-box {
    grid-template-columns: minmax(0, 1fr);
  }

  .meter-status {
    justify-self: start;
  }
}

@media (max-width: 420px) {
  .output-row {
    grid-template-columns: minmax(0, 1fr);
  }

  .btn-test-sound {
    justify-self: start;
  }
}
</style>
