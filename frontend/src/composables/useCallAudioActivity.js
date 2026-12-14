import { onMounted, onScopeDispose, ref, watch } from 'vue'

const SAMPLE_INTERVAL_MS = 125
const ACTIVITY_HOLD_MS = 375
const ACTIVITY_THRESHOLD = 0.018

/** Tính mức tín hiệu của cửa sổ vừa qua, dùng số đo tức thời khi chưa có hai mẫu. */
function measureAudioLevel(sample, previous) {
  if (previous && sample.timestamp <= previous.timestamp) return 0
  if (previous) {
    const duration = sample.totalSamplesDuration - previous.totalSamplesDuration
    const energy = sample.totalAudioEnergy - previous.totalAudioEnergy
    if (duration === 0) return 0
    if (duration > 0 && energy >= 0) return Math.sqrt(energy / duration)
  }
  return Number.isFinite(sample.audioLevel) ? sample.audioLevel : 0
}

/** Chọn tiếng nhận và nguồn mic gắn với luồng gửi trong chính phiên WebRTC đang đo. */
function readAudioLevels(report, previousSamples) {
  const outgoingSources = new Set()
  const localSamples = []
  const levels = { own: null, peer: null }
  const samples = new Map()
  let hasOutgoingAudio = false

  for (const sample of typeof report?.values === 'function' ? report.values() : []) {
    if ((sample.kind || sample.mediaType) !== 'audio') continue
    if (sample.type === 'outbound-rtp') {
      hasOutgoingAudio = true
      if (sample.mediaSourceId) outgoingSources.add(sample.mediaSourceId)
    } else if (sample.type === 'media-source') {
      localSamples.push(sample)
    } else if (sample.type === 'inbound-rtp') {
      samples.set(sample.id, sample)
      levels.peer = Math.max(
        levels.peer ?? 0,
        measureAudioLevel(sample, previousSamples.get(sample.id)),
      )
    }
  }

  for (const sample of localSamples) {
    // Khi trình duyệt thiếu mediaSourceId, chỉ dùng nguồn duy nhất của phiên có luồng gửi audio.
    const isOutgoingSource = outgoingSources.size
      ? outgoingSources.has(sample.id)
      : hasOutgoingAudio && localSamples.length === 1
    if (!isOutgoingSource) continue
    samples.set(sample.id, sample)
    levels.own = Math.max(
      levels.own ?? 0,
      measureAudioLevel(sample, previousSamples.get(sample.id)),
    )
  }
  return { levels, samples }
}

/** Đo tín hiệu từ thống kê cuộc gọi 1–1 để bật viền avatar, không gắn hoặc điều khiển luồng tiếng. */
export function useCallAudioActivity(call, readStats) {
  const ownAudioActive = ref(false)
  const peerAudioActive = ref(false)
  const visible = ref(false)
  let muteRevision = 0

  /** Khi tắt mic, xóa hiển thị ngay và vô hiệu hóa mẫu mic đang chờ bên SDK. */
  function resetOwnIndicator() {
    muteRevision += 1
    ownAudioActive.value = false
  }

  /** Theo dõi thay đổi phiên SIP trong cùng một bản ghi cuộc gọi. */
  function currentSipSession() {
    return call.value?.session
  }

  /** Đọc trực tiếp trạng thái mute để tắt viền mic không cần đợi lần lấy mẫu tiếp theo. */
  function isMuted() {
    return Boolean(call.value?.isMuted)
  }

  /** Tắt luôn vòng lấy mẫu khi tab nằm nền. */
  function updateVisibility() {
    visible.value = document.visibilityState !== 'hidden'
  }

  /** Đăng ký khi đã có document và đồng bộ ngay trạng thái lúc vào màn gọi. */
  function observeVisibility() {
    document.addEventListener('visibilitychange', updateVisibility)
    updateVisibility()
  }

  /** Tháo listener khi màn bị hủy, watcher cũng sẽ dừng bộ hẹn giờ còn chờ. */
  function stopObservingVisibility() {
    document.removeEventListener('visibilitychange', updateVisibility)
  }

  /** Khởi động lượt đo của đúng SIP session và tự hủy khi đổi cuộc gọi, rời màn hoặc chuyển sang nhóm. */
  function observeCall([activeCall, session, isVisible], _previous, onCleanup) {
    ownAudioActive.value = false
    peerAudioActive.value = false
    if (!activeCall || !session || !isVisible) return

    let stopped = false
    let timer
    let previousSamples = new Map()
    let ownActiveUntil = 0
    let peerActiveUntil = 0
    let sampledMuteRevision = muteRevision

    /** Hủy vòng lấy mẫu và bỏ qua cả promise đang chờ từ phiên này. */
    function stopSampling() {
      stopped = true
      clearTimeout(timer)
    }
    onCleanup(stopSampling)

    /** Lấy mẫu tuần tự và giữ viền một nhịp ngắn để âm tiết ngắt quãng không làm nhấp nháy. */
    async function sampleCall() {
      const startMuteRevision = muteRevision
      let report
      try {
        report = await readStats(activeCall)
      } catch {
        // SDK có thể chưa sẵn sàng khi nối lại media. Để cuộc gọi chạy và thử đọc ở nhịp sau.
      }
      // Báo cáo có thể trả về sau khi cúp, đổi nhánh, bật/tắt mic hoặc quay lại từ tab nền.
      if (stopped || call.value !== activeCall || currentSipSession() !== session || !visible.value)
        return

      const { levels, samples } = readAudioLevels(report, previousSamples)
      previousSamples = samples
      const now = performance.now()
      // Mẫu đầu tiên sau khi bật mic chỉ làm mốc để không dùng mức âm còn dư trước khi tắt.
      if (
        isMuted() ||
        startMuteRevision !== muteRevision ||
        startMuteRevision !== sampledMuteRevision ||
        levels.own === null
      )
        ownActiveUntil = 0
      else if (levels.own >= ACTIVITY_THRESHOLD) ownActiveUntil = now + ACTIVITY_HOLD_MS
      sampledMuteRevision = startMuteRevision
      if (levels.peer === null) peerActiveUntil = 0
      else if (levels.peer >= ACTIVITY_THRESHOLD) peerActiveUntil = now + ACTIVITY_HOLD_MS

      ownAudioActive.value = ownActiveUntil > now
      peerAudioActive.value = peerActiveUntil > now
      timer = setTimeout(sampleCall, SAMPLE_INTERVAL_MS)
    }

    void sampleCall()
  }

  watch(isMuted, resetOwnIndicator, { flush: 'sync' })
  watch([call, currentSipSession, visible], observeCall, { flush: 'sync' })
  onMounted(observeVisibility)
  onScopeDispose(stopObservingVisibility)
  return { ownAudioActive, peerAudioActive }
}
